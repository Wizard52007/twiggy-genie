"""Authentication, evaluation-token minting, profile, and address domain services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from app.core.security import (
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.catalog import Restaurant
from app.models.user import Address, AuthToken, User, UserProfile
from app.schemas.auth import (
    AddressCreateRequest,
    AddressOut,
    AddressUpdateRequest,
    EvalTokenRequest,
    LoginRequest,
    ProfileUpdateRequest,
    SignupRequest,
    UserOut,
    UserProfileOut,
)
from app.services.geo import CITY_FALLBACK_COORDS
from app.services.policy import normalize_allergens, normalize_diet
from app.services.pricing import paise_to_rupees, rupees_to_paise

# Dummy Argon2id hash generated lazily to mitigate email-enumeration timing leaks.
_DUMMY_PASSWORD_HASH: str | None = None


def _get_dummy_hash() -> str:
    global _DUMMY_PASSWORD_HASH
    if _DUMMY_PASSWORD_HASH is None:
        _DUMMY_PASSWORD_HASH = hash_password("not-a-valid-user-password-timing-guard")
    return _DUMMY_PASSWORD_HASH


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Authenticated user, profile, and active bearer token row."""

    user: User
    profile: UserProfile
    token: AuthToken


def serialize_address(address: Address) -> AddressOut:
    return AddressOut(
        id=address.id,
        label=address.label,
        city=address.city,
        line1=address.line1,
        lat=address.lat,
        lng=address.lng,
        is_default=address.is_default,
        created_at=address.created_at,
    )


def serialize_profile(profile: UserProfile) -> UserProfileOut:
    return UserProfileOut(
        diet=profile.diet,  # type: ignore[arg-type]
        allergens=list(profile.allergens),
        city=profile.city,
        budget_inr=(
            paise_to_rupees(profile.budget_paise) if profile.budget_paise is not None else None
        ),
    )


def serialize_user(user: User) -> UserOut:
    if user.profile is None:
        msg = f"User '{user.id}' is missing a UserProfile row."
        raise RuntimeError(msg)
    addresses = sorted(user.addresses, key=lambda a: (not a.is_default, a.created_at))
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        is_eval_user=user.is_eval_user,
        profile=serialize_profile(user.profile),
        addresses=[serialize_address(a) for a in addresses],
    )


async def resolve_city_centroid(session: AsyncSession, city: str) -> tuple[float, float]:
    """Compute default `(lat, lng)` from restaurants in `city`, or fallback map."""
    stmt = select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(
        func.lower(Restaurant.city) == city.strip().lower()
    )
    row = (await session.execute(stmt)).one()
    if row[0] is not None and row[1] is not None:
        return round(float(row[0]), 5), round(float(row[1]), 5)
    return CITY_FALLBACK_COORDS.get(city.strip().lower(), (12.9716, 77.5946))


async def _load_user_full(session: AsyncSession, user_id: UUID) -> User:
    user = await session.scalar(
        select(User)
        .options(selectinload(User.profile), selectinload(User.addresses))
        .where(User.id == user_id)
    )
    if user is None:
        raise NotFoundError("User not found.")
    return user


async def _mint_token(
    session: AsyncSession,
    *,
    user_id: UUID,
    label: str,
    now_utc: datetime,
    settings: Settings,
) -> tuple[str, datetime]:
    raw_token = generate_opaque_token(32)
    expires_at = now_utc + timedelta(hours=settings.access_token_ttl_hours)
    session.add(
        AuthToken(
            user_id=user_id,
            token_hash=hash_token(raw_token),
            label=label,
            expires_at=expires_at,
            created_at=now_utc,
        )
    )
    return raw_token, expires_at


async def signup_user(
    session: AsyncSession,
    payload: SignupRequest,
    *,
    now_utc: datetime,
    settings: Settings,
) -> tuple[str, datetime, UserOut]:
    email = payload.email.strip().lower()
    existing = await session.scalar(select(User.id).where(User.email == email))
    if existing is not None:
        raise ConflictError(
            "EMAIL_ALREADY_EXISTS",
            "An account with this email already exists.",
        )

    diet = normalize_diet(payload.diet)
    allergens = normalize_allergens(payload.allergens)
    city = payload.city.strip()
    budget_paise = rupees_to_paise(payload.budget) if payload.budget is not None else None
    lat, lng = await resolve_city_centroid(session, city)

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name.strip(),
        is_eval_user=False,
        created_at=now_utc,
        updated_at=now_utc,
    )
    profile = UserProfile(
        user=user,
        diet=diet,
        allergens=allergens,
        city=city,
        budget_paise=budget_paise,
        created_at=now_utc,
        updated_at=now_utc,
    )
    default_address = Address(
        user=user,
        label="Default",
        city=city,
        line1=f"{city} City Center (default)",
        lat=lat,
        lng=lng,
        is_default=True,
        created_at=now_utc,
    )
    session.add_all([user, profile, default_address])
    await session.flush()
    user_id = user.id

    raw_token, expires_at = await _mint_token(
        session,
        user_id=user_id,
        label="signup",
        now_utc=now_utc,
        settings=settings,
    )
    await session.commit()
    loaded = await _load_user_full(session, user_id)
    return raw_token, expires_at, serialize_user(loaded)


async def login_user(
    session: AsyncSession,
    payload: LoginRequest,
    *,
    now_utc: datetime,
    settings: Settings,
) -> tuple[str, datetime, UserOut]:
    email = payload.email.strip().lower()
    user = await session.scalar(select(User).where(User.email == email))
    if user is None or user.password_hash is None:
        verify_password(_get_dummy_hash(), payload.password)
        raise UnauthorizedError("Invalid email or password.", code="INVALID_CREDENTIALS")

    if not verify_password(user.password_hash, payload.password):
        raise UnauthorizedError("Invalid email or password.", code="INVALID_CREDENTIALS")

    user_id = user.id
    raw_token, expires_at = await _mint_token(
        session,
        user_id=user_id,
        label="login",
        now_utc=now_utc,
        settings=settings,
    )
    await session.commit()
    loaded = await _load_user_full(session, user_id)
    return raw_token, expires_at, serialize_user(loaded)


async def create_eval_user_and_token(
    session: AsyncSession,
    payload: EvalTokenRequest,
    *,
    now_utc: datetime,
    settings: Settings,
) -> tuple[str, datetime, UUID, UserProfileOut]:
    """Create a fresh isolated evaluation user/profile/address and bearer token."""
    if not settings.eval_token_endpoint_enabled:
        raise ForbiddenError(
            "Evaluation token endpoint is disabled.",
            code="EVAL_ENDPOINT_DISABLED",
        )

    diet = normalize_diet(payload.diet)
    allergens = normalize_allergens(payload.allergens)
    city = payload.city.strip()
    budget_paise = rupees_to_paise(payload.budget) if payload.budget is not None else None
    lat, lng = await resolve_city_centroid(session, city)

    user = User(
        email=None,
        password_hash=None,
        display_name=f"Eval User ({city})",
        is_eval_user=True,
        created_at=now_utc,
        updated_at=now_utc,
    )
    profile = UserProfile(
        user=user,
        diet=diet,
        allergens=allergens,
        city=city,
        budget_paise=budget_paise,
        created_at=now_utc,
        updated_at=now_utc,
    )
    default_address = Address(
        user=user,
        label="Default",
        city=city,
        line1=f"{city} City Center (eval default)",
        lat=lat,
        lng=lng,
        is_default=True,
        created_at=now_utc,
    )
    session.add_all([user, profile, default_address])
    await session.flush()
    user_id = user.id

    raw_token, expires_at = await _mint_token(
        session,
        user_id=user_id,
        label="eval",
        now_utc=now_utc,
        settings=settings,
    )
    await session.commit()
    return raw_token, expires_at, user_id, serialize_profile(profile)


async def authenticate_bearer_token(
    session: AsyncSession,
    raw_token: str,
    *,
    now_utc: datetime,
) -> AuthenticatedPrincipal:
    """Resolve an active, unexpired, unrevoked bearer token from its SHA-256 hash."""
    if not raw_token or not raw_token.strip():
        raise UnauthorizedError("Missing bearer token.", code="MISSING_TOKEN")

    token_digest = hash_token(raw_token.strip())
    token_row = await session.scalar(
        select(AuthToken)
        .options(
            selectinload(AuthToken.user).selectinload(User.profile),
            selectinload(AuthToken.user).selectinload(User.addresses),
        )
        .where(AuthToken.token_hash == token_digest)
    )
    if token_row is None:
        raise UnauthorizedError("Invalid bearer token.", code="INVALID_TOKEN")
    if token_row.revoked_at is not None:
        raise UnauthorizedError("Bearer token has been revoked.", code="TOKEN_REVOKED")
    if token_row.expires_at <= now_utc:
        raise UnauthorizedError("Bearer token has expired.", code="TOKEN_EXPIRED")
    if token_row.user is None or token_row.user.profile is None:
        raise UnauthorizedError("Account profile is missing.", code="INVALID_TOKEN")

    return AuthenticatedPrincipal(
        user=token_row.user,
        profile=token_row.user.profile,
        token=token_row,
    )


async def revoke_token(
    session: AsyncSession,
    token_row: AuthToken,
    *,
    now_utc: datetime,
) -> None:
    token_row.revoked_at = now_utc
    await session.commit()


async def update_profile(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
    payload: ProfileUpdateRequest,
    *,
    now_utc: datetime,
) -> UserProfileOut:
    profile = await session.scalar(
        select(UserProfile).where(UserProfile.user_id == principal.user.id)
    )
    if profile is None:
        raise NotFoundError("Profile not found.")

    fields_set = payload.model_fields_set
    if "diet" in fields_set and payload.diet is not None:
        profile.diet = normalize_diet(payload.diet)
    if "allergens" in fields_set and payload.allergens is not None:
        profile.allergens = normalize_allergens(payload.allergens)
    if "city" in fields_set and payload.city is not None:
        profile.city = payload.city.strip()
    if "budget" in fields_set:
        profile.budget_paise = (
            rupees_to_paise(payload.budget) if payload.budget is not None else None
        )
    profile.updated_at = now_utc
    await session.commit()
    return serialize_profile(profile)


async def list_addresses(session: AsyncSession, user_id: UUID) -> list[AddressOut]:
    rows = (
        await session.scalars(
            select(Address)
            .where(Address.user_id == user_id)
            .order_by(Address.is_default.desc(), Address.created_at.asc())
        )
    ).all()
    return [serialize_address(row) for row in rows]


async def create_address(
    session: AsyncSession,
    user_id: UUID,
    payload: AddressCreateRequest,
    *,
    now_utc: datetime,
) -> AddressOut:
    city = payload.city.strip()
    if payload.lat is not None and payload.lng is not None:
        lat, lng = payload.lat, payload.lng
    else:
        lat, lng = await resolve_city_centroid(session, city)

    existing_count = await session.scalar(
        select(func.count(Address.id)).where(Address.user_id == user_id)
    )
    is_default = payload.is_default or (existing_count == 0)
    if is_default:
        await session.execute(
            update(Address).where(Address.user_id == user_id).values(is_default=False)
        )

    address = Address(
        user_id=user_id,
        label=payload.label.strip(),
        city=city,
        line1=payload.line1.strip(),
        lat=lat,
        lng=lng,
        is_default=is_default,
        created_at=now_utc,
    )
    session.add(address)
    await session.commit()
    return serialize_address(address)


async def update_address(
    session: AsyncSession,
    user_id: UUID,
    address_id: UUID,
    payload: AddressUpdateRequest,
) -> AddressOut:
    address = await session.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    if address is None:
        raise NotFoundError("Address not found.")

    fields_set = payload.model_fields_set
    if "label" in fields_set and payload.label is not None:
        address.label = payload.label.strip()
    if "city" in fields_set and payload.city is not None:
        address.city = payload.city.strip()
    if "line1" in fields_set and payload.line1 is not None:
        address.line1 = payload.line1.strip()
    if "lat" in fields_set and payload.lat is not None:
        address.lat = payload.lat
    if "lng" in fields_set and payload.lng is not None:
        address.lng = payload.lng
    if "is_default" in fields_set and payload.is_default is True:
        await session.execute(
            update(Address).where(Address.user_id == user_id).values(is_default=False)
        )
        address.is_default = True
    elif "is_default" in fields_set and payload.is_default is False:
        address.is_default = False

    await session.commit()
    return serialize_address(address)


async def delete_address(
    session: AsyncSession,
    user_id: UUID,
    address_id: UUID,
) -> None:
    address = await session.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    if address is None:
        raise NotFoundError("Address not found.")

    was_default = address.is_default
    await session.delete(address)
    await session.flush()

    if was_default:
        replacement = await session.scalar(
            select(Address)
            .where(Address.user_id == user_id)
            .order_by(Address.created_at.asc())
            .limit(1)
        )
        if replacement is not None:
            replacement.is_default = True

    await session.commit()
