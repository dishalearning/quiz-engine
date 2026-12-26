from sqlalchemy import select

from app.db import AsyncSessionLocal
from app.models import Lead
from app.schemas import GlobalResponse, LeadOut


async def get_all_leads(
    *, page: int = 1, size: int = 20
) -> GlobalResponse[list[LeadOut]]:
    async with AsyncSessionLocal() as db:
        offset = max(page - 1, 0) * size
        stmt = (
            select(Lead)
            .where(Lead.is_active.is_(True))
            .order_by(Lead.id.desc())
            .limit(size)
            .offset(offset)
        )
        leads = (await db.scalars(stmt)).all()
        return GlobalResponse(data=[LeadOut.model_validate(lead) for lead in leads])
