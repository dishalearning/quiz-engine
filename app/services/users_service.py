import logging
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.config import settings
from app.db import AsyncSessionLocal
from app.models import Lead, User
from app.schemas import (
    GlobalResponse,
    LeadOut,
    LoginRequest,
    LoginResponse,
    OtpValidationRequest,
    OtpValidationResponse,
    SendOtpRequest,
    SendOtpResponse,
    UserCreationRequest,
    UserCreationResponse,
    UserOut,
    UserStrengthsUpdate,
)

logger = logging.getLogger(__name__)


def _generate_otp() -> int:
    return secrets.randbelow(900_000) + 100_000


def _create_access_token(user: User, lead: Lead) -> tuple[str, int]:
    now = datetime.now(UTC)
    expires_delta = timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    payload = {
        "sub": str(user.id),
        "lead_id": lead.id,
        "mobile_number": lead.mobile_number,
        "iat": now,
        "exp": now + expires_delta,
    }
    token = jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    return token, int(expires_delta.total_seconds())


def _clean_topics(items: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in items:
        topic = item.strip()
        key = topic.lower()
        if topic and key not in seen:
            seen.add(key)
            cleaned.append(topic)
    return cleaned


async def _get_or_create_user(db: AsyncSession, lead_id: int) -> User:
    stmt = (
        select(User)
        .options(joinedload(User.lead))
        .where(User.lead_id == lead_id)
    )
    user = await db.scalar(stmt)
    if user is None:
        user = User(lead_id=lead_id, strengths=[], weaknesses=[])
        db.add(user)
        await db.flush()
        await db.refresh(user, attribute_names=["lead"])
    return user


async def _verify_lead_otp(
    db: AsyncSession, mobile_number: str, otp: int
) -> tuple[Lead, User]:
    stmt = select(Lead).where(
        Lead.is_active.is_(True),
        Lead.mobile_number == mobile_number,
    )
    lead = await db.scalar(stmt)
    if lead is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lead not found",
        )

    if lead.otp is None or lead.otp_expires_at is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active OTP for this lead",
        )

    expires_at = (
        lead.otp_expires_at
        if lead.otp_expires_at.tzinfo is not None
        else lead.otp_expires_at.replace(tzinfo=UTC)
    )
    if datetime.now(UTC) > expires_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OTP has expired",
        )

    if lead.otp != otp:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OTP",
        )

    lead.is_verified = True
    lead.otp = None
    lead.otp_expires_at = None
    await db.flush()
    user = await _get_or_create_user(db, lead.id)
    return lead, user


async def register_user(
    payload: UserCreationRequest,
) -> GlobalResponse[UserCreationResponse]:
    mobile_number = payload.mobileNumber
    otp = _generate_otp()
    otp_expires_at = datetime.now(UTC) + timedelta(
        minutes=settings.OTP_EXPIRY_MINUTES
    )

    async with AsyncSessionLocal() as db, db.begin():
        existing_id = await db.scalar(
            select(Lead.id).where(Lead.mobile_number == mobile_number)
        )
        if existing_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Phone number already exists",
            )

        lead = Lead(
            mobile_number=mobile_number,
            name=payload.name.strip(),
            grade=payload.grade,
            interested_subjects=payload.interestedSubjects,
            otp=otp,
            otp_expires_at=otp_expires_at,
        )
        db.add(lead)
        await db.flush()

    # TODO: integrate SMS/WhatsApp provider to deliver `otp` to `lead.mobile_number`
    logger.info("Generated OTP for lead %s", lead.id)
    return GlobalResponse(
        data=UserCreationResponse(
            lead_id=lead.id,
            mobile_number=lead.mobile_number,
            message="OTP generated successfully",
        )
    )


async def send_otp(
    payload: SendOtpRequest,
) -> GlobalResponse[SendOtpResponse]:
    mobile_number = payload.mobileNumber
    otp = _generate_otp()
    otp_expires_at = datetime.now(UTC) + timedelta(
        minutes=settings.OTP_EXPIRY_MINUTES
    )

    async with AsyncSessionLocal() as db, db.begin():
        stmt = select(Lead).where(
            Lead.is_active.is_(True),
            Lead.mobile_number == mobile_number,
        )
        lead = await db.scalar(stmt)
        if lead is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Lead not found",
            )
        lead.otp = otp
        lead.otp_expires_at = otp_expires_at
        await db.flush()

    # TODO: integrate SMS/WhatsApp provider to deliver `otp` to `lead.mobile_number`
    logger.info("Generated login OTP for lead %s", lead.id)
    return GlobalResponse(
        data=SendOtpResponse(
            mobile_number=lead.mobile_number,
            message="OTP generated successfully",
        )
    )


async def validate_otp(
    payload: OtpValidationRequest,
) -> GlobalResponse[OtpValidationResponse]:
    async with AsyncSessionLocal() as db, db.begin():
        lead, _ = await _verify_lead_otp(db, payload.mobileNumber, payload.otp)
        lead_out = LeadOut.model_validate(lead)

    return GlobalResponse(
        data=OtpValidationResponse(
            verified=True,
            lead=lead_out,
        )
    )


async def login(payload: LoginRequest) -> GlobalResponse[LoginResponse]:
    async with AsyncSessionLocal() as db, db.begin():
        lead, user = await _verify_lead_otp(
            db, payload.mobileNumber, payload.otp
        )
        access_token, expires_in = _create_access_token(user, lead)
        user_out = UserOut.model_validate(user)

    return GlobalResponse(
        data=LoginResponse(
            access_token=access_token,
            expires_in=expires_in,
            user=user_out,
        )
    )


async def get_user_profile(current_user: User) -> GlobalResponse[UserOut]:
    return GlobalResponse(data=UserOut.model_validate(current_user))


async def update_user_strengths(
    current_user: User, payload: UserStrengthsUpdate
) -> GlobalResponse[UserOut]:
    async with AsyncSessionLocal() as db, db.begin():
        stmt = (
            select(User)
            .options(joinedload(User.lead))
            .where(User.id == current_user.id)
        )
        user = await db.scalar(stmt)
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )
        user.strengths = _clean_topics(payload.strengths)
        user.weaknesses = _clean_topics(payload.weaknesses)
        await db.flush()
        user_out = UserOut.model_validate(user)
    return GlobalResponse(data=user_out)
