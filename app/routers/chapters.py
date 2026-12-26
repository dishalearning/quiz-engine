from fastapi import APIRouter

from app.schemas import ChapterOut, GlobalResponse
from app.services import chapters_service

router = APIRouter(prefix="/chapters")


@router.get("")
async def get_chapters(
    grade: int | None = None, subject: str | None = None
) -> GlobalResponse[list[ChapterOut]]:
    return await chapters_service.get_chapters(grade=grade, subject=subject)
