"""Commerce ORM models: Cart, CartItem, Confirmation, Order, OrderItem, OrderEvent."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.core.types import BigIntPortable, PortableJSON, PortableUUID, UTCDateTime, utc_now

if TYPE_CHECKING:
    from app.models.catalog import Dish, Restaurant
    from app.models.user import Address, User

ORDER_STATUS_SQL = (
    "('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')"
)


class Cart(Base):
    """Single active cart per user enforcing one restaurant per cart."""

    __tablename__ = "carts"
    __table_args__ = (CheckConstraint("version >= 1", name="version_positive"),)

    id: Mapped[UUID] = mapped_column(PortableUUID, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PortableUUID,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(8),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    user: Mapped[User] = relationship(back_populates="cart")
    restaurant: Mapped[Restaurant | None] = relationship(back_populates="carts")
    items: Mapped[list[CartItem]] = relationship(
        back_populates="cart",
        cascade="all, delete-orphan",
    )


class CartItem(Base):
    """Line item referencing an exact `dish_id` inside a user's cart."""

    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
        CheckConstraint("quantity >= 1 AND quantity <= 50", name="quantity_range"),
        Index("ix_cart_items_cart_id", "cart_id"),
    )

    id: Mapped[UUID] = mapped_column(PortableUUID, primary_key=True, default=uuid4)
    cart_id: Mapped[UUID] = mapped_column(
        PortableUUID,
        ForeignKey("carts.id", ondelete="CASCADE"),
        nullable=False,
    )
    dish_id: Mapped[str] = mapped_column(
        String(8),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quantity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    cart: Mapped[Cart] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship()


class Confirmation(Base):
    """Short-lived preview snapshot backing single-use explicit order confirmation."""

    __tablename__ = "confirmations"
    __table_args__ = (
        CheckConstraint("cart_version >= 1", name="cart_version_positive"),
        CheckConstraint("subtotal_paise >= 0", name="subtotal_non_negative"),
        CheckConstraint("gst_paise >= 0", name="gst_non_negative"),
        CheckConstraint("delivery_fee_paise >= 0", name="delivery_fee_non_negative"),
        CheckConstraint("total_paise >= 0", name="total_non_negative"),
        CheckConstraint("eta_minutes > 0", name="eta_positive"),
        CheckConstraint("distance_km >= 0", name="distance_non_negative"),
        Index("ix_confirmations_user_expires", "user_id", "expires_at"),
    )

    id: Mapped[UUID] = mapped_column(PortableUUID, primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PortableUUID,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restaurant_id: Mapped[str] = mapped_column(
        String(8),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    address_id: Mapped[UUID | None] = mapped_column(
        PortableUUID,
        ForeignKey("addresses.id", ondelete="SET NULL"),
        nullable=True,
    )
    delivery_address_snapshot: Mapped[dict[str, Any]] = mapped_column(
        PortableJSON,
        nullable=False,
    )
    items_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(PortableJSON, nullable=False)
    subtotal_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    gst_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    delivery_fee_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    total_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    pricing_config_snapshot: Mapped[dict[str, Any]] = mapped_column(PortableJSON, nullable=False)
    eta_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    distance_km: Mapped[Decimal] = mapped_column(Numeric(6, 2, asdecimal=True), nullable=False)
    requires_high_value_confirm: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    confirmation_token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    user: Mapped[User] = relationship(back_populates="confirmations")
    restaurant: Mapped[Restaurant] = relationship(back_populates="confirmations")
    address: Mapped[Address | None] = relationship()
    order: Mapped[Order | None] = relationship(back_populates="confirmation", uselist=False)


class Order(Base):
    """Placed order with immutable pricing/address snapshots and lifecycle status.

    Cancellation is allowed only while status is `PLACED` or `ACCEPTED`
    (enforced in the service layer in M2).
    """

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", name="uq_orders_user_idempotency"),
        CheckConstraint(f"status IN {ORDER_STATUS_SQL}", name="status_enum"),
        CheckConstraint("subtotal_paise >= 0", name="subtotal_non_negative"),
        CheckConstraint("gst_paise >= 0", name="gst_non_negative"),
        CheckConstraint("delivery_fee_paise >= 0", name="delivery_fee_non_negative"),
        CheckConstraint("total_paise >= 0", name="total_non_negative"),
        CheckConstraint("eta_minutes > 0", name="eta_positive"),
        Index("ix_orders_user_created", "user_id", "created_at"),
        Index("ix_orders_restaurant_status", "restaurant_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(24), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        PortableUUID,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(8),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    confirmation_id: Mapped[UUID] = mapped_column(
        PortableUUID,
        ForeignKey("confirmations.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="PLACED")
    delivery_address_snapshot: Mapped[dict[str, Any]] = mapped_column(
        PortableJSON,
        nullable=False,
    )
    subtotal_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    gst_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    delivery_fee_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    total_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    eta_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    estimated_delivery_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    cancelled_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
    )

    user: Mapped[User] = relationship(back_populates="orders")
    restaurant: Mapped[Restaurant] = relationship(back_populates="orders")
    confirmation: Mapped[Confirmation] = relationship(back_populates="order")
    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )
    events: Mapped[list[OrderEvent]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )
    tracking: Mapped[OrderTracking | None] = relationship(
        back_populates="order",
        uselist=False,
        cascade="all, delete-orphan",
    )


class OrderItem(Base):
    """Immutable dish snapshot belonging to a placed order."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("veg_type_snapshot IN ('veg', 'egg', 'nonveg')", name="veg_type_enum"),
        CheckConstraint("unit_price_paise > 0", name="unit_price_positive"),
        CheckConstraint("quantity >= 1 AND quantity <= 50", name="quantity_range"),
        CheckConstraint("line_total_paise > 0", name="line_total_positive"),
        Index("ix_order_items_order_id", "order_id"),
    )

    id: Mapped[UUID] = mapped_column(PortableUUID, primary_key=True, default=uuid4)
    order_id: Mapped[str] = mapped_column(
        String(24),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    dish_id: Mapped[str] = mapped_column(
        String(8),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    dish_name_snapshot: Mapped[str] = mapped_column(String(120), nullable=False)
    veg_type_snapshot: Mapped[str] = mapped_column(String(10), nullable=False)
    jain_friendly_snapshot: Mapped[bool] = mapped_column(Boolean, nullable=False)
    allergens_snapshot: Mapped[list[str]] = mapped_column(
        PortableJSON,
        nullable=False,
        default=list,
    )
    unit_price_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)
    quantity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(BigIntPortable, nullable=False)

    order: Mapped[Order] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship(back_populates="order_items")


class OrderEvent(Base):
    """Append-only state transition audit record for an order."""

    __tablename__ = "order_events"
    __table_args__ = (
        CheckConstraint(
            f"from_status IS NULL OR from_status IN {ORDER_STATUS_SQL}",
            name="from_status_enum",
        ),
        CheckConstraint(f"to_status IN {ORDER_STATUS_SQL}", name="to_status_enum"),
        Index("ix_order_events_order_created", "order_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(PortableUUID, primary_key=True, default=uuid4)
    order_id: Mapped[str] = mapped_column(
        String(24),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    from_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    actor: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    order: Mapped[Order] = relationship(back_populates="events")


class OrderTracking(Base):
    """Persisted simulated delivery route and rider position (1:1 with `orders`)."""

    __tablename__ = "order_tracking"
    __table_args__ = (
        CheckConstraint("route_source IN ('osrm', 'fallback')", name="route_source_enum"),
        CheckConstraint("progress >= 0.0 AND progress <= 1.0", name="progress_range"),
        CheckConstraint("eta_minutes >= 0", name="eta_non_negative"),
        CheckConstraint("distance_km >= 0", name="distance_non_negative"),
    )

    order_id: Mapped[str] = mapped_column(
        String(24),
        ForeignKey("orders.id", ondelete="CASCADE"),
        primary_key=True,
    )
    restaurant_lat: Mapped[float] = mapped_column(Float, nullable=False)
    restaurant_lng: Mapped[float] = mapped_column(Float, nullable=False)
    destination_lat: Mapped[float] = mapped_column(Float, nullable=False)
    destination_lng: Mapped[float] = mapped_column(Float, nullable=False)
    rider_lat: Mapped[float] = mapped_column(Float, nullable=False)
    rider_lng: Mapped[float] = mapped_column(Float, nullable=False)
    heading_deg: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    route_points: Mapped[list[list[float]]] = mapped_column(PortableJSON, nullable=False)
    route_source: Mapped[str] = mapped_column(String(16), nullable=False, default="fallback")
    osrm_attempted_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    distance_km: Mapped[Decimal] = mapped_column(Numeric(6, 2, asdecimal=True), nullable=False)
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    eta_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utc_now)

    order: Mapped[Order] = relationship(back_populates="tracking")
