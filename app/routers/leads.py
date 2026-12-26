from fastapi import APIRouter, Depends

from app.auth import get_current_user
from app.schemas import GlobalResponse, LeadOut
from app.services import leads_service

router = APIRouter(prefix="/leads", dependencies=[Depends(get_current_user)])


@router.get("/all")
async def get_all_leads(
    page: int = 1, size: int = 20
) -> GlobalResponse[list[LeadOut]]:
    return await leads_service.get_all_leads(page=page, size=size)
