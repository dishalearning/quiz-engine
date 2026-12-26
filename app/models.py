from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.enums import QuestionDifficulty, QuestionType, TestAttemptStatus


def _str_enum(enum_cls: type[StrEnum], *, length: int = 20) -> SAEnum:
    return SAEnum(
        enum_cls,
        values_callable=lambda cls: [item.value for item in cls],
        native_enum=False,
        length=length,
    )


class DefaultMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    created_by: Mapped[str] = mapped_column(default="Avi Default")


class Lead(DefaultMixin, Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    mobile_number: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    grade: Mapped[int]
    interested_subjects: Mapped[list[str]] = mapped_column(JSON, default=list)
    otp: Mapped[int | None] = mapped_column(nullable=True)
    otp_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_verified: Mapped[bool] = mapped_column(default=False)

    user: Mapped["User | None"] = relationship(
        back_populates="lead", uselist=False
    )


class User(DefaultMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id"), unique=True, index=True
    )
    free_test_attempts: Mapped[int] = mapped_column(default=0)
    strengths: Mapped[list[str]] = mapped_column(JSON, default=list)
    weaknesses: Mapped[list[str]] = mapped_column(JSON, default=list)

    lead: Mapped["Lead"] = relationship(back_populates="user")
    test_attempts: Mapped[list["TestAttempt"]] = relationship(
        back_populates="user"
    )


class Book(DefaultMixin, Base):
    """Knowledge-bank book model (mirrors knowledge-bank's books table)."""

    __tablename__ = "books"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    grade: Mapped[int | None] = mapped_column(nullable=True)
    subject: Mapped[str | None] = mapped_column(String(50), nullable=True)

    chapters: Mapped[list["Chapter"]] = relationship(back_populates="book")


class Chapter(DefaultMixin, Base):
    """Knowledge-bank chapter model (mirrors knowledge-bank's chapters table)."""

    __tablename__ = "chapters"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"))

    book: Mapped["Book"] = relationship(back_populates="chapters")
    questions: Mapped[list["Question"]] = relationship(back_populates="chapter")


class Question(DefaultMixin, Base):
    """Knowledge-bank question model (mirrors knowledge-bank's questions table)."""

    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    chapter_id: Mapped[int] = mapped_column(ForeignKey("chapters.id"))
    difficulty: Mapped[QuestionDifficulty] = mapped_column(
        _str_enum(QuestionDifficulty)
    )
    type: Mapped[QuestionType] = mapped_column(_str_enum(QuestionType))
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)

    chapter: Mapped["Chapter"] = relationship(back_populates="questions")


class TestAttempt(DefaultMixin, Base):
    __tablename__ = "test_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    grade: Mapped[int]
    subject: Mapped[str] = mapped_column(String(100))
    chapter_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    status: Mapped[TestAttemptStatus] = mapped_column(
        _str_enum(TestAttemptStatus),
        default=TestAttemptStatus.IN_PROGRESS,
    )
    score: Mapped[float | None] = mapped_column(nullable=True)
    max_score: Mapped[float | None] = mapped_column(nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["User"] = relationship(back_populates="test_attempts")
    questions: Mapped[list["TestQuestion"]] = relationship(
        back_populates="attempt",
        cascade="all, delete-orphan",
        order_by="TestQuestion.position",
    )


class TestQuestion(DefaultMixin, Base):
    __tablename__ = "test_questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("test_attempts.id", ondelete="CASCADE"), index=True
    )
    chapter_id: Mapped[int | None] = mapped_column(
        ForeignKey("chapters.id"), nullable=True
    )
    source_question_id: Mapped[int | None] = mapped_column(
        ForeignKey("questions.id"), nullable=True
    )
    position: Mapped[int]
    difficulty: Mapped[QuestionDifficulty] = mapped_column(
        _str_enum(QuestionDifficulty)
    )
    type: Mapped[QuestionType] = mapped_column(_str_enum(QuestionType))
    topic: Mapped[str | None] = mapped_column(String(200), nullable=True)
    question: Mapped[str] = mapped_column(Text)
    correct_answer: Mapped[str] = mapped_column(Text)
    user_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_correct: Mapped[bool | None] = mapped_column(nullable=True)
    awarded_score: Mapped[float | None] = mapped_column(nullable=True)
    max_score: Mapped[float] = mapped_column(default=1.0)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)

    attempt: Mapped["TestAttempt"] = relationship(back_populates="questions")
