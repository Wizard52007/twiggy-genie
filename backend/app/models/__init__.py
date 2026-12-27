"""SQLAlchemy 2.0 ORM model registry (imported by Alembic and app startup)."""

from app.models.ai import Conversation, Message
from app.models.catalog import Dish, Restaurant
from app.models.commerce import (
    Cart,
    CartItem,
    Confirmation,
    Order,
    OrderEvent,
    OrderItem,
    OrderTracking,
)
from app.models.user import Address, AuthToken, User, UserProfile

__all__ = [
    "Address",
    "AuthToken",
    "Cart",
    "CartItem",
    "Confirmation",
    "Conversation",
    "Dish",
    "Message",
    "Order",
    "OrderEvent",
    "OrderItem",
    "OrderTracking",
    "Restaurant",
    "User",
    "UserProfile",
]
