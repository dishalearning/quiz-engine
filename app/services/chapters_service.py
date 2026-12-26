from sqlalchemy import or_, select

from app.db import AsyncSessionLocal
from app.models import Book, Chapter
from app.schemas import ChapterOut, GlobalResponse


async def get_chapters(
    *, grade: int | None = None, subject: str | None = None
) -> GlobalResponse[list[ChapterOut]]:
    async with AsyncSessionLocal() as db:
        stmt = (
            select(
                Chapter.id,
                Chapter.name,
                Chapter.book_id,
                Book.grade,
                Book.subject,
            )
            .join(Book, Chapter.book_id == Book.id)
            .where(
                Chapter.is_active.is_(True),
                Book.is_active.is_(True),
            )
            .order_by(Chapter.id.asc())
        )

        if grade is not None:
            stmt = stmt.where(Book.grade == grade)

        if subject:
            norm = subject.strip().lower()
            if norm in {"math", "maths", "mathematics"}:
                stmt = stmt.where(Book.subject.ilike("%math%"))
            elif norm in {"sci", "science"}:
                stmt = stmt.where(Book.subject.ilike("%sci%"))
            elif norm == "both":
                stmt = stmt.where(
                    or_(
                        Book.subject.ilike("%math%"),
                        Book.subject.ilike("%sci%"),
                    )
                )
            else:
                stmt = stmt.where(Book.subject.ilike(f"%{subject.strip()}%"))

        rows = (await db.execute(stmt)).all()
        chapters = [
            ChapterOut(
                id=row.id,
                name=row.name,
                book_id=row.book_id,
                grade=row.grade,
                subject=row.subject,
            )
            for row in rows
        ]
        return GlobalResponse(data=chapters)
