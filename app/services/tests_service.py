import random
from collections.abc import Sequence
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, selectinload

from app.config import settings
from app.db import AsyncSessionLocal
from app.enums import QuestionDifficulty, QuestionType, TestAttemptStatus
from app.models import Chapter, Lead, Question, TestAttempt, TestQuestion, User
from app.regexes import MCQ_ANSWER_RE, MCQ_LETTER_RE
from app.schemas import (
    GlobalResponse,
    TestAttemptOut,
    TestAttemptResultOut,
    TestAttemptSummaryOut,
    TestGenerationRequest,
    TestSubmitRequest,
    TopicPerformanceOut,
    UserTopicPerformanceResponse,
)


async def _fetch_balanced_questions(
    db: AsyncSession,
    *,
    chapter_ids: list[int],
    difficulties: Sequence[QuestionDifficulty],
    types: Sequence[QuestionType],
    total: int,
    exclude_ids: Sequence[int] | None = None,
) -> list[Question]:
    if total <= 0:
        return []

    filters = [
        Question.is_active.is_(True),
        Question.chapter_id.in_(chapter_ids),
        Question.difficulty.in_(difficulties),
        Question.type.in_(types),
    ]
    if exclude_ids:
        filters.append(Question.id.not_in(exclude_ids))

    ranked = (
        select(
            Question.id.label("q_id"),
            func.row_number()
            .over(partition_by=Question.chapter_id, order_by=func.random())
            .label("rn"),
        )
        .where(*filters)
        .subquery()
    )

    stmt = (
        select(Question)
        .join(ranked, Question.id == ranked.c.q_id)
        .order_by(ranked.c.rn.asc(), func.random())
        .limit(total)
    )
    return list((await db.scalars(stmt)).all())


async def generate_test(
    current_user: User, payload: TestGenerationRequest
) -> GlobalResponse[TestAttemptOut]:
    chapter_ids = list(dict.fromkeys(payload.chapters))

    async with AsyncSessionLocal() as db, db.begin():
        user = await db.scalar(
            select(User)
            .join(User.lead)
            .options(contains_eager(User.lead))
            .where(
                User.id == current_user.id,
                User.is_active.is_(True),
                Lead.is_active.is_(True),
            )
            .with_for_update(of=User)
        )
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )

        if not user.lead.is_verified:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only verified users can generate tests",
            )

        if user.free_test_attempts + 1 > settings.MAX_FREE_TEST_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Free test attempt limit reached "
                    f"(max {settings.MAX_FREE_TEST_ATTEMPTS})"
                ),
            )

        chapter_rows = (
            await db.execute(
                select(Chapter.id, Chapter.name).where(
                    Chapter.is_active.is_(True),
                    Chapter.id.in_(chapter_ids),
                )
            )
        ).all()
        chapter_names = {row.id: row.name for row in chapter_rows}
        missing = [cid for cid in chapter_ids if cid not in chapter_names]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Chapters not found: {missing}",
            )

        seen_ids = list(
            (
                await db.scalars(
                    select(TestQuestion.source_question_id)
                    .join(TestAttempt, TestQuestion.attempt_id == TestAttempt.id)
                    .where(
                        TestAttempt.user_id == user.id,
                        TestQuestion.source_question_id.is_not(None),
                    )
                )
            ).all()
        )
        seen_question_ids = [qid for qid in seen_ids if qid is not None]

        questions = await _fetch_balanced_questions(
            db,
            chapter_ids=chapter_ids,
            difficulties=payload.difficulty,
            types=payload.type,
            total=payload.total_questions,
            exclude_ids=seen_question_ids,
        )

        if len(questions) < payload.total_questions and seen_question_ids:
            picked_ids = [q.id for q in questions]
            extra = await _fetch_balanced_questions(
                db,
                chapter_ids=chapter_ids,
                difficulties=payload.difficulty,
                types=payload.type,
                total=payload.total_questions - len(questions),
                exclude_ids=picked_ids,
            )
            questions.extend(extra)

        if not questions:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No matching questions found for the selected chapters and filters",
            )

        random.shuffle(questions)

        attempt = TestAttempt(
            user_id=user.id,
            grade=payload.grade,
            subject=payload.subject.strip(),
            chapter_ids=chapter_ids,
            status=TestAttemptStatus.IN_PROGRESS,
            max_score=float(len(questions)),
            questions=[
                TestQuestion(
                    chapter_id=q.chapter_id,
                    source_question_id=q.id,
                    position=idx,
                    difficulty=q.difficulty,
                    type=q.type,
                    topic=chapter_names.get(q.chapter_id),
                    question=q.question,
                    correct_answer=q.answer,
                )
                for idx, q in enumerate(questions, start=1)
            ],
        )
        db.add(attempt)
        user.free_test_attempts += 1
        await db.flush()

        loaded_attempt = await db.scalar(
            select(TestAttempt)
            .options(selectinload(TestAttempt.questions))
            .where(TestAttempt.id == attempt.id)
        )
        attempt_out = TestAttemptOut.model_validate(loaded_attempt)

    return GlobalResponse(data=attempt_out)


async def get_test_history(
    current_user: User,
    *,
    page: int = 1,
    size: int = 20,
    attempt_status: TestAttemptStatus | None = None,
) -> GlobalResponse[list[TestAttemptSummaryOut]]:
    async with AsyncSessionLocal() as db:
        stmt = select(TestAttempt).where(
            TestAttempt.user_id == current_user.id,
            TestAttempt.is_active.is_(True),
        )
        if attempt_status is not None:
            stmt = stmt.where(TestAttempt.status == attempt_status)

        offset = max(page - 1, 0) * size
        stmt = stmt.order_by(TestAttempt.id.desc()).limit(size).offset(offset)
        attempts = (await db.scalars(stmt)).all()
        return GlobalResponse(
            data=[TestAttemptSummaryOut.model_validate(a) for a in attempts]
        )


async def get_test_attempt(
    current_user: User, attempt_id: int
) -> GlobalResponse[TestAttemptOut | TestAttemptResultOut]:
    async with AsyncSessionLocal() as db:
        stmt = (
            select(TestAttempt)
            .options(selectinload(TestAttempt.questions))
            .where(
                TestAttempt.id == attempt_id,
                TestAttempt.user_id == current_user.id,
                TestAttempt.is_active.is_(True),
            )
        )
        attempt = await db.scalar(stmt)
        if attempt is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Test attempt not found",
            )

        if attempt.status == TestAttemptStatus.IN_PROGRESS:
            return GlobalResponse(data=TestAttemptOut.model_validate(attempt))

        return GlobalResponse(data=TestAttemptResultOut.model_validate(attempt))


def _normalize_text(value: str) -> str:
    return " ".join(value.split()).casefold()


def _is_mcq_answer_correct(submitted: str, correct: str) -> bool:
    submitted_clean = submitted.strip()
    if not submitted_clean:
        return False

    correct_match = MCQ_ANSWER_RE.match(correct)
    if correct_match is None:
        return _normalize_text(submitted_clean) == _normalize_text(correct)

    correct_letter = correct_match.group(1).upper()
    correct_body = _normalize_text(correct_match.group(2))

    letter_match = MCQ_LETTER_RE.match(submitted_clean)
    if letter_match is not None:
        return letter_match.group(1).upper() == correct_letter

    submitted_match = MCQ_ANSWER_RE.match(submitted_clean)
    if submitted_match is not None:
        return submitted_match.group(1).upper() == correct_letter

    return _normalize_text(submitted_clean) == correct_body


async def submit_test(
    current_user: User, attempt_id: int, payload: TestSubmitRequest
) -> GlobalResponse[TestAttemptResultOut]:
    async with AsyncSessionLocal() as db, db.begin():
        attempt = await db.scalar(
            select(TestAttempt)
            .options(selectinload(TestAttempt.questions))
            .where(
                TestAttempt.id == attempt_id,
                TestAttempt.user_id == current_user.id,
                TestAttempt.is_active.is_(True),
            )
            .with_for_update(of=TestAttempt)
        )
        if attempt is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Test attempt not found",
            )

        if attempt.status != TestAttemptStatus.IN_PROGRESS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Test attempt has already been submitted",
            )

        questions_by_id = {q.id: q for q in attempt.questions}
        submitted_map: dict[int, str] = {}
        duplicates: list[int] = []
        invalid: list[int] = []

        for item in payload.answers:
            if item.question_id not in questions_by_id:
                invalid.append(item.question_id)
            elif item.question_id in submitted_map:
                duplicates.append(item.question_id)
            else:
                submitted_map[item.question_id] = item.answer

        if invalid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid question IDs for this attempt: {invalid}",
            )
        if duplicates:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate answers for question IDs: {duplicates}",
            )

        total_score = 0.0
        total_max_score = 0.0
        has_pending_subjective = False

        for q in attempt.questions:
            total_max_score += q.max_score
            raw_answer = submitted_map.get(q.id)
            user_answer = (
                raw_answer.strip() if raw_answer is not None else ""
            ) or None
            q.user_answer = user_answer

            if q.type == QuestionType.MCQ:
                if user_answer is None:
                    q.is_correct = False
                    awarded = 0.0
                    q.awarded_score = awarded
                    q.feedback = "Unanswered"
                else:
                    q.is_correct = _is_mcq_answer_correct(
                        user_answer, q.correct_answer
                    )
                    awarded = q.max_score if q.is_correct else 0.0
                    q.awarded_score = awarded
                    q.feedback = (
                        "Correct"
                        if q.is_correct
                        else f"Incorrect. Correct answer: {q.correct_answer}"
                    )
                total_score += awarded
            else:
                has_pending_subjective = True
                q.is_correct = None
                q.awarded_score = None
                q.feedback = (
                    "Unanswered"
                    if user_answer is None
                    else "Pending evaluation"
                )

        attempt.submitted_at = datetime.now(UTC)
        attempt.max_score = total_max_score
        if has_pending_subjective:
            attempt.status = TestAttemptStatus.SUBMITTED
            attempt.score = None
        else:
            attempt.status = TestAttemptStatus.GRADED
            attempt.score = total_score

        await db.flush()
        await _sync_user_strengths(db, current_user.id)
        result_out = TestAttemptResultOut.model_validate(attempt)

    return GlobalResponse(data=result_out)


async def _compute_topic_performance(
    db: AsyncSession, user_id: int
) -> tuple[list[str], list[str], list[TopicPerformanceOut]]:
    topic_expr = func.coalesce(TestQuestion.topic, Chapter.name)
    stmt = (
        select(
            TestQuestion.chapter_id,
            topic_expr.label("topic_name"),
            func.count(TestQuestion.id).label("question_count"),
            func.coalesce(func.sum(TestQuestion.awarded_score), 0.0).label(
                "earned_score"
            ),
            func.coalesce(func.sum(TestQuestion.max_score), 0.0).label(
                "max_score"
            ),
        )
        .join(TestAttempt, TestQuestion.attempt_id == TestAttempt.id)
        .outerjoin(Chapter, TestQuestion.chapter_id == Chapter.id)
        .where(
            TestAttempt.user_id == user_id,
            TestAttempt.is_active.is_(True),
            TestQuestion.is_active.is_(True),
            TestQuestion.awarded_score.is_not(None),
        )
        .group_by(TestQuestion.chapter_id, topic_expr)
    )
    rows = (await db.execute(stmt)).all()

    topics: list[TopicPerformanceOut] = []
    strong_items: list[tuple[float, str]] = []
    weak_items: list[tuple[float, str]] = []

    for row in rows:
        earned = float(row.earned_score or 0.0)
        possible = float(row.max_score or 0.0)
        accuracy = round(earned / possible, 4) if possible > 0 else 0.0
        topic_name = row.topic_name or (
            f"Chapter {row.chapter_id}"
            if row.chapter_id is not None
            else "General"
        )

        if accuracy >= settings.STRONG_TOPIC_THRESHOLD:
            topic_status = "strong"
            strong_items.append((accuracy, topic_name))
        elif accuracy < settings.WEAK_TOPIC_THRESHOLD:
            topic_status = "weak"
            weak_items.append((accuracy, topic_name))
        else:
            topic_status = "average"

        topics.append(
            TopicPerformanceOut(
                chapter_id=row.chapter_id,
                topic=topic_name,
                question_count=int(row.question_count),
                earned_score=earned,
                max_score=possible,
                accuracy=accuracy,
                status=topic_status,
            )
        )

    topics.sort(key=lambda t: t.accuracy, reverse=True)
    strong_items.sort(key=lambda item: item[0], reverse=True)
    weak_items.sort(key=lambda item: item[0])

    strengths = list(dict.fromkeys(name for _, name in strong_items))
    weaknesses = list(
        dict.fromkeys(
            name for _, name in weak_items if name not in set(strengths)
        )
    )
    return strengths, weaknesses, topics


async def _sync_user_strengths(db: AsyncSession, user_id: int) -> None:
    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None:
        return
    strengths, weaknesses, _ = await _compute_topic_performance(db, user_id)
    user.strengths = strengths
    user.weaknesses = weaknesses
    await db.flush()


async def get_user_topic_performance(
    current_user: User,
) -> GlobalResponse[UserTopicPerformanceResponse]:
    async with AsyncSessionLocal() as db:
        strengths, weaknesses, topics = await _compute_topic_performance(
            db, current_user.id
        )
        return GlobalResponse(
            data=UserTopicPerformanceResponse(
                strengths=strengths,
                weaknesses=weaknesses,
                topics=topics,
            )
        )
