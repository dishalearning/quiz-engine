from fastapi import APIRouter

from app.auth import CurrentUser
from app.schemas import (
    GlobalResponse,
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
    UserTopicPerformanceResponse,
)
from app.services import tests_service, users_service

router = APIRouter(prefix="/users")


@router.post("/create")
async def create_user(
    payload: UserCreationRequest,
) -> GlobalResponse[UserCreationResponse]:
    return await users_service.register_user(payload)


@router.post("/sendOtp")
async def send_otp(
    payload: SendOtpRequest,
) -> GlobalResponse[SendOtpResponse]:
    return await users_service.send_otp(payload)


@router.post("/validateOtp")
async def valid_otp(
    payload: OtpValidationRequest,
) -> GlobalResponse[OtpValidationResponse]:
    return await users_service.validate_otp(payload)


@router.post("/login")
async def login(
    payload: LoginRequest,
) -> GlobalResponse[LoginResponse]:
    return await users_service.login(payload)


@router.get("/me")
async def get_me(current_user: CurrentUser) -> GlobalResponse[UserOut]:
    return await users_service.get_user_profile(current_user)


@router.put("/me/strengths")
async def update_my_strengths(
    payload: UserStrengthsUpdate, current_user: CurrentUser
) -> GlobalResponse[UserOut]:
    return await users_service.update_user_strengths(current_user, payload)


@router.get("/me/performance")
async def get_my_performance(
    current_user: CurrentUser,
) -> GlobalResponse[UserTopicPerformanceResponse]:
    return await tests_service.get_user_topic_performance(current_user)
