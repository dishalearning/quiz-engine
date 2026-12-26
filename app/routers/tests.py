from fastapi import APIRouter, Depends, Query

from app.auth import CurrentUser, get_current_user
from app.enums import TestAttemptStatus
from app.schemas import (
    GlobalResponse,
    TestAttemptOut,
    TestAttemptResultOut,
    TestAttemptSummaryOut,
    TestGenerationRequest,
    TestSubmitRequest,
)
from app.services import tests_service

router = APIRouter(prefix="/tests", dependencies=[Depends(get_current_user)])


@router.post("/generate")
async def create_test(
    payload: TestGenerationRequest, current_user: CurrentUser
) -> GlobalResponse[TestAttemptOut]:
    return await tests_service.generate_test(current_user, payload)


@router.get("/history")
async def get_test_history(
    current_user: CurrentUser,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    status: TestAttemptStatus | None = None,
) -> GlobalResponse[list[TestAttemptSummaryOut]]:
    return await tests_service.get_test_history(
        current_user, page=page, size=size, attempt_status=status
    )


@router.get("/{attempt_id}")
async def get_test_attempt(
    attempt_id: int, current_user: CurrentUser
) -> GlobalResponse[TestAttemptOut | TestAttemptResultOut]:
    return await tests_service.get_test_attempt(current_user, attempt_id)


@router.post("/{attempt_id}/submit")
async def submit_test(
    attempt_id: int,
    payload: TestSubmitRequest,
    current_user: CurrentUser,
) -> GlobalResponse[TestAttemptResultOut]:
    return await tests_service.submit_test(current_user, attempt_id, payload)
