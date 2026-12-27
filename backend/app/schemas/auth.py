"""Pydantic v2 schemas for authentication, evaluation tokens, profiles, and addresses."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

DietLiteral = Literal["veg", "nonveg", "jain", "eggetarian"]


class AddressOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    label: str
    city: str
    line1: str
    lat: float
    lng: float
    is_default: bool
    created_at: datetime


class AddressCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=40)
    city: str = Field(min_length=1, max_length=40)
    line1: str = Field(min_length=1, max_length=300)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    is_default: bool = False


class AddressUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=40)
    city: str | None = Field(default=None, min_length=1, max_length=40)
    line1: str | None = Field(default=None, min_length=1, max_length=300)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    is_default: bool | None = None


class UserProfileOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: DietLiteral
    allergens: list[str]
    city: str
    budget_inr: Decimal | None


class UserOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    email: str | None
    display_name: str
    is_eval_user: bool
    profile: UserProfileOut
    addresses: list[AddressOut]


class SignupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)
    diet: DietLiteral = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=40)
    budget: int | None = Field(default=None, gt=0)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class AuthTokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: UserOut


class ProfileUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diet: DietLiteral | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, min_length=1, max_length=40)
    budget: int | None = Field(default=None, gt=0)


class EvalTokenRequest(BaseModel):
    """Evaluation user minting payload (`POST /api/eval/token`)."""

    model_config = ConfigDict(extra="forbid")

    diet: DietLiteral
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=40)
    budget: int | None = Field(default=None, gt=0)


class EvalTokenResponse(BaseModel):
    """Returns usable bearer token in `token` plus safe profile metadata."""

    model_config = ConfigDict(extra="forbid")

    token: str
    token_type: Literal["bearer"] = "bearer"
    user_id: UUID
    expires_at: datetime
    profile: UserProfileOut
