import unittest
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Self
from unittest.mock import patch

import jwt
from fastapi import HTTPException

from app.config import settings
from app.enums import QuestionDifficulty, QuestionType, TestAttemptStatus
from app.models import Lead, Question, TestAttempt, TestQuestion, User
from app.schemas import (
    LoginRequest,
    OtpValidationRequest,
    SendOtpRequest,
    TestAnswerSubmission,
    TestAttemptOut,
    TestAttemptResultOut,
    TestGenerationRequest,
    TestSubmitRequest,
    UserCreationRequest,
    UserStrengthsUpdate,
)
from app.services import (
    chapters_service,
    leads_service,
    tests_service,
    users_service,
)


class _FakeScalarsResult:
    def __init__(self, items):
        self._items = items

    def all(self):
        return list(self._items)


class _FakeExecuteResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _FakeTransaction:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.session.committed = exc_type is None


class FakeAsyncSession:
    def __init__(
        self,
        *,
        scalar_queue=None,
        scalars_queue=None,
        execute_queue=None,
    ):
        self.scalar_queue = list(scalar_queue or [])
        self.scalars_queue = list(scalars_queue or [])
        self.execute_queue = list(execute_queue or [])
        self.added = []
        self.statements = []
        self.committed = False
        self.flush_hook: Callable[[Self], None] | None = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def begin(self):
        return _FakeTransaction(self)

    def add(self, obj):
        self.added.append(obj)

    async def flush(self):
        now = datetime.now(UTC)
        next_id = 1
        for obj in self.added:
            if getattr(obj, "id", None) is None:
                obj.id = next_id
                next_id += 1
            if getattr(obj, "created_at", None) is None:
                obj.created_at = now
            if getattr(obj, "updated_at", None) is None:
                obj.updated_at = now
            if isinstance(obj, User):
                if getattr(obj, "free_test_attempts", None) is None:
                    obj.free_test_attempts = 0
                if getattr(obj, "is_active", None) is None:
                    obj.is_active = True
            if isinstance(obj, TestAttempt):
                if getattr(obj, "started_at", None) is None:
                    obj.started_at = now
                for q_idx, q in enumerate(obj.questions, start=1):
                    if getattr(q, "id", None) is None:
                        q.id = 100 + q_idx
                    if getattr(q, "max_score", None) is None:
                        q.max_score = 1.0
        if self.flush_hook is not None:
            self.flush_hook(self)

    async def refresh(self, obj, attribute_names=None):
        if (
            isinstance(obj, User)
            and attribute_names
            and "lead" in attribute_names
            and getattr(obj, "lead", None) is None
        ):
            obj.lead = _make_lead(id=obj.lead_id)

    async def scalar(self, stmt):
        self.statements.append(stmt)
        if not self.scalar_queue:
            return None
        return self.scalar_queue.pop(0)

    async def scalars(self, stmt):
        self.statements.append(stmt)
        items = self.scalars_queue.pop(0) if self.scalars_queue else []
        return _FakeScalarsResult(items)

    async def execute(self, stmt):
        self.statements.append(stmt)
        rows = self.execute_queue.pop(0) if self.execute_queue else []
        return _FakeExecuteResult(rows)


def _make_lead(**overrides) -> Lead:
    now = datetime.now(UTC)
    defaults = {
        "id": 1,
        "mobile_number": "9876543210",
        "name": "Aarav Sharma",
        "grade": 9,
        "interested_subjects": ["Mathematics", "Science"],
        "otp": None,
        "otp_expires_at": None,
        "is_verified": True,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return Lead(**defaults)


def _make_user(**overrides) -> User:
    now = datetime.now(UTC)
    lead = overrides.pop("lead", None) or _make_lead(id=overrides.get("lead_id", 1))
    defaults = {
        "id": 1,
        "lead_id": lead.id,
        "free_test_attempts": 0,
        "strengths": [],
        "weaknesses": [],
        "is_active": True,
        "created_at": now,
        "updated_at": now,
        "lead": lead,
    }
    defaults.update(overrides)
    return User(**defaults)


class UsersAndLeadsServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_register_user_creates_lead_and_6_digit_otp(self):
        fake_db = FakeAsyncSession(scalar_queue=[None])
        req = UserCreationRequest(
            mobileNumber="9876543210",
            name="  Aarav Sharma ",
            grade=9,
            interestedSubjects=["Science"],
        )
        with (
            patch("app.services.users_service.AsyncSessionLocal", return_value=fake_db),
            patch("app.services.users_service._generate_otp", return_value=456789),
        ):
            res = await users_service.register_user(req)

        self.assertTrue(res.success)
        assert res.data is not None
        self.assertEqual(res.data.lead_id, 1)
        self.assertEqual(res.data.mobile_number, "9876543210")
        created_lead = fake_db.added[0]
        self.assertEqual(created_lead.name, "Aarav Sharma")
        self.assertEqual(created_lead.otp, 456789)
        self.assertTrue(fake_db.committed)

    async def test_register_user_raises_409_when_phone_exists(self):
        fake_db = FakeAsyncSession(scalar_queue=[15])
        req = UserCreationRequest(
            mobileNumber="9876543210",
            name="Aarav",
            grade=9,
            interestedSubjects=["Science"],
        )
        with (
            patch("app.services.users_service.AsyncSessionLocal", return_value=fake_db),
            self.assertRaises(HTTPException) as ctx,
        ):
            await users_service.register_user(req)
        self.assertEqual(ctx.exception.status_code, 409)

    async def test_send_otp_updates_existing_lead_and_404_when_missing(self):
        missing_db = FakeAsyncSession(scalar_queue=[None])
        with (
            patch("app.services.users_service.AsyncSessionLocal", return_value=missing_db),
            self.assertRaises(HTTPException) as ctx,
        ):
            await users_service.send_otp(SendOtpRequest(mobileNumber="9876543210"))
        self.assertEqual(ctx.exception.status_code, 404)

        lead = _make_lead(otp=None, otp_expires_at=None)
        fake_db = FakeAsyncSession(scalar_queue=[lead])
        with (
            patch("app.services.users_service.AsyncSessionLocal", return_value=fake_db),
            patch("app.services.users_service._generate_otp", return_value=112233),
        ):
            res = await users_service.send_otp(SendOtpRequest(mobileNumber="9876543210"))
        assert res.data is not None
        self.assertEqual(lead.otp, 112233)
        self.assertIsNotNone(lead.otp_expires_at)
        self.assertEqual(res.data.mobile_number, "9876543210")

    async def test_validate_otp_rejects_missing_expired_and_wrong_otp(self):
        # Missing active OTP
        lead_no_otp = _make_lead(otp=None, otp_expires_at=None)
        with (
            patch(
                "app.services.users_service.AsyncSessionLocal",
                return_value=FakeAsyncSession(scalar_queue=[lead_no_otp]),
            ),
            self.assertRaises(HTTPException) as ctx,
        ):
            await users_service.validate_otp(
                OtpValidationRequest(mobileNumber="9876543210", otp=123456)
            )
        self.assertEqual(ctx.exception.status_code, 400)

        # Expired naive datetime (simulating driver without tzinfo)
        expired_naive = (datetime.now(UTC) - timedelta(minutes=1)).replace(tzinfo=None)
        lead_expired = _make_lead(otp=123456, otp_expires_at=expired_naive)
        with (
            patch(
                "app.services.users_service.AsyncSessionLocal",
                return_value=FakeAsyncSession(scalar_queue=[lead_expired]),
            ),
            self.assertRaises(HTTPException) as ctx,
        ):
            await users_service.validate_otp(
                OtpValidationRequest(mobileNumber="9876543210", otp=123456)
            )
        self.assertEqual(ctx.exception.status_code, 400)
        self.assertIn("expired", ctx.exception.detail.lower())

        # Wrong OTP
        lead_wrong = _make_lead(
            otp=654321, otp_expires_at=datetime.now(UTC) + timedelta(minutes=5)
        )
        with (
            patch(
                "app.services.users_service.AsyncSessionLocal",
                return_value=FakeAsyncSession(scalar_queue=[lead_wrong]),
            ),
            self.assertRaises(HTTPException) as ctx,
        ):
            await users_service.validate_otp(
                OtpValidationRequest(mobileNumber="9876543210", otp=123456)
            )
        self.assertEqual(ctx.exception.status_code, 400)

    async def test_login_verifies_otp_creates_user_and_returns_valid_jwt(self):
        lead = _make_lead(
            id=10,
            is_verified=False,
            otp=246810,
            otp_expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        # 1st scalar: Lead lookup; 2nd scalar: _get_or_create_user User lookup (None -> creates)
        fake_db = FakeAsyncSession(scalar_queue=[lead, None])
        with patch("app.services.users_service.AsyncSessionLocal", return_value=fake_db):
            res = await users_service.login(
                LoginRequest(mobileNumber="9876543210", otp=246810)
            )

        assert res.data is not None
        self.assertTrue(lead.is_verified)
        self.assertIsNone(lead.otp)
        self.assertIsNone(lead.otp_expires_at)
        self.assertEqual(res.data.token_type, "bearer")
        decoded = jwt.decode(
            res.data.access_token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        self.assertEqual(decoded["sub"], str(res.data.user.id))
        self.assertEqual(decoded["lead_id"], 10)
        self.assertEqual(decoded["mobile_number"], "9876543210")

    async def test_update_user_strengths_deduplicates_case_insensitively(self):
        user = _make_user(id=3, lead_id=10)
        fake_db = FakeAsyncSession(scalar_queue=[user])
        with patch("app.services.users_service.AsyncSessionLocal", return_value=fake_db):
            res = await users_service.update_user_strengths(
                user,
                UserStrengthsUpdate(
                    strengths=[" Algebra ", "algebra", "", "Trigonometry"],
                    weaknesses=[" Optics", "optics "],
                ),
            )
        assert res.data is not None
        self.assertEqual(res.data.strengths, ["Algebra", "Trigonometry"])
        self.assertEqual(res.data.weaknesses, ["Optics"])

    async def test_get_all_leads_returns_serialized_leads(self):
        leads = [_make_lead(id=2, mobile_number="9123456789", otp=999999)]
        fake_db = FakeAsyncSession(scalars_queue=[leads])
        with patch("app.services.leads_service.AsyncSessionLocal", return_value=fake_db):
            res = await leads_service.get_all_leads(page=1, size=10)
        assert res.data is not None
        self.assertEqual(len(res.data), 1)
        self.assertEqual(res.data[0].mobile_number, "9123456789")


class ChaptersServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_get_chapters_filters_and_maps_rows(self):
        rows = [
            SimpleNamespace(
                id=1, name="Linear Polynomials", book_id=1, grade=9, subject="Maths"
            ),
            SimpleNamespace(
                id=9, name="Tissues in Action", book_id=2, grade=9, subject="Science"
            ),
        ]
        for subject in ["Mathematics", "Science", "Both", "Physics", None]:
            fake_db = FakeAsyncSession(execute_queue=[rows])
            with patch(
                "app.services.chapters_service.AsyncSessionLocal", return_value=fake_db
            ):
                res = await chapters_service.get_chapters(grade=9, subject=subject)
            assert res.data is not None
            self.assertEqual(len(res.data), 2)
            self.assertEqual(res.data[0].name, "Linear Polynomials")
            sql_text = str(fake_db.statements[0])
            if subject == "Mathematics":
                self.assertIn("lower(books.subject) like", sql_text.lower())


class TestsServiceTests(unittest.IsolatedAsyncioTestCase):
    def test_is_mcq_answer_correct_handles_all_formats(self):
        correct = "B. Blue and red light"
        self.assertTrue(tests_service._is_mcq_answer_correct("B", correct))
        self.assertTrue(tests_service._is_mcq_answer_correct("b.", correct))
        self.assertTrue(tests_service._is_mcq_answer_correct("(b)", correct))
        self.assertTrue(
            tests_service._is_mcq_answer_correct("B. Blue and red light", correct)
        )
        self.assertTrue(
            tests_service._is_mcq_answer_correct("blue   and red light", correct)
        )
        self.assertFalse(tests_service._is_mcq_answer_correct("A", correct))
        self.assertFalse(tests_service._is_mcq_answer_correct("Green light", correct))
        self.assertFalse(tests_service._is_mcq_answer_correct("   ", correct))

        # Plain-text answer fallback (no letter prefix)
        self.assertTrue(tests_service._is_mcq_answer_correct("42", "42"))
        self.assertFalse(tests_service._is_mcq_answer_correct("41", "42"))

    async def test_generate_test_enforces_verified_and_max_5_attempts(self):
        unverified_user = _make_user(
            free_test_attempts=0, lead=_make_lead(is_verified=False)
        )
        with (
            patch(
                "app.services.tests_service.AsyncSessionLocal",
                return_value=FakeAsyncSession(scalar_queue=[unverified_user]),
            ),
            self.assertRaises(HTTPException) as ctx,
        ):
            await tests_service.generate_test(
                unverified_user,
                TestGenerationRequest(grade=9, subject="Science", chapters=[9]),
            )
        self.assertEqual(ctx.exception.status_code, 403)

        maxed_user = _make_user(
            free_test_attempts=5, lead=_make_lead(is_verified=True)
        )
        with (
            patch(
                "app.services.tests_service.AsyncSessionLocal",
                return_value=FakeAsyncSession(scalar_queue=[maxed_user]),
            ),
            self.assertRaises(HTTPException) as ctx,
        ):
            await tests_service.generate_test(
                maxed_user,
                TestGenerationRequest(grade=9, subject="Science", chapters=[9]),
            )
        self.assertEqual(ctx.exception.status_code, 403)

    async def test_generate_test_404_when_chapters_missing(self):
        user = _make_user(free_test_attempts=0)
        fake_db = FakeAsyncSession(
            scalar_queue=[user],
            execute_queue=[[SimpleNamespace(id=9, name="Science Ch 9")]],
        )
        with (
            patch("app.services.tests_service.AsyncSessionLocal", return_value=fake_db),
            self.assertRaises(HTTPException) as ctx,
        ):
            await tests_service.generate_test(
                user,
                TestGenerationRequest(grade=9, subject="Science", chapters=[9, 99]),
            )
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertIn("99", ctx.exception.detail)

    async def test_generate_test_samples_unseen_then_seen_shuffles_and_increments(self):
        user = _make_user(free_test_attempts=4)
        q1 = Question(
            id=11,
            chapter_id=9,
            difficulty=QuestionDifficulty.HARD,
            type=QuestionType.MCQ,
            question="Q1?\nA. 1\nB. 2\nC. 3\nD. 4",
            answer="A. 1",
        )
        q2 = Question(
            id=12,
            chapter_id=10,
            difficulty=QuestionDifficulty.HARD,
            type=QuestionType.MCQ,
            question="Q2?\nA. 1\nB. 2\nC. 3\nD. 4",
            answer="B. 2",
        )

        # Capture the added TestAttempt on flush so the final selectinload scalar returns it
        attempt_holder = {}

        def _capture_attempt(session):
            for obj in session.added:
                if isinstance(obj, TestAttempt):
                    attempt_holder["attempt"] = obj

        class _CapturingSession(FakeAsyncSession):
            async def scalar(self, stmt):
                if "attempt" in attempt_holder and len(self.scalar_queue) == 0:
                    return attempt_holder["attempt"]
                return await super().scalar(stmt)

        fake_db = _CapturingSession(
            scalar_queue=[user],
            execute_queue=[
                [
                    SimpleNamespace(id=9, name="Ch 9"),
                    SimpleNamespace(id=10, name="Ch 10"),
                ]
            ],
            scalars_queue=[
                [12],  # already seen question 12
                [q1],  # unseen pool returns q1
                [q2],  # fallback pool tops up q2
            ],
        )
        fake_db.flush_hook = _capture_attempt

        with patch("app.services.tests_service.AsyncSessionLocal", return_value=fake_db):
            res = await tests_service.generate_test(
                user,
                TestGenerationRequest(
                    grade=9,
                    subject="Science",
                    chapters=[9, 10, 9],
                    total_questions=2,
                ),
            )

        assert res.data is not None
        self.assertIsInstance(res.data, TestAttemptOut)
        self.assertEqual(user.free_test_attempts, 5)
        self.assertEqual(res.data.chapter_ids, [9, 10])
        self.assertEqual(len(res.data.questions), 2)
        self.assertEqual([q.position for q in res.data.questions], [1, 2])
        self.assertNotIn("correct_answer", res.data.model_dump()["questions"][0])

    async def test_get_test_attempt_hides_answers_while_in_progress(self):
        now = datetime.now(UTC)
        user = _make_user(id=1)
        tq = TestQuestion(
            id=50,
            attempt_id=1,
            chapter_id=9,
            position=1,
            difficulty=QuestionDifficulty.HARD,
            type=QuestionType.MCQ,
            topic="Ch 9",
            question="Q?\nA. 1\nB. 2\nC. 3\nD. 4",
            correct_answer="A. 1",
            max_score=1.0,
        )
        in_prog = TestAttempt(
            id=1,
            user_id=1,
            grade=9,
            subject="Science",
            chapter_ids=[9],
            status=TestAttemptStatus.IN_PROGRESS,
            started_at=now,
            questions=[tq],
        )
        with patch(
            "app.services.tests_service.AsyncSessionLocal",
            return_value=FakeAsyncSession(scalar_queue=[in_prog]),
        ):
            res = await tests_service.get_test_attempt(user, 1)
        self.assertIsInstance(res.data, TestAttemptOut)

        graded = TestAttempt(
            id=1,
            user_id=1,
            grade=9,
            subject="Science",
            chapter_ids=[9],
            status=TestAttemptStatus.GRADED,
            score=1.0,
            max_score=1.0,
            started_at=now,
            submitted_at=now,
            questions=[tq],
        )
        with patch(
            "app.services.tests_service.AsyncSessionLocal",
            return_value=FakeAsyncSession(scalar_queue=[graded]),
        ):
            res_graded = await tests_service.get_test_attempt(user, 1)
        self.assertIsInstance(res_graded.data, TestAttemptResultOut)

    async def test_submit_test_grades_mcqs_rejects_bad_ids_and_syncs_strengths(self):
        now = datetime.now(UTC)
        user = _make_user(id=1)
        q1 = TestQuestion(
            id=101,
            attempt_id=5,
            chapter_id=9,
            position=1,
            difficulty=QuestionDifficulty.HARD,
            type=QuestionType.MCQ,
            topic="Strong Chapter",
            question="Q1",
            correct_answer="A. Right",
            max_score=1.0,
        )
        q2 = TestQuestion(
            id=102,
            attempt_id=5,
            chapter_id=10,
            position=2,
            difficulty=QuestionDifficulty.HARD,
            type=QuestionType.MCQ,
            topic="Weak Chapter",
            question="Q2",
            correct_answer="B. Right",
            max_score=1.0,
        )
        attempt = TestAttempt(
            id=5,
            user_id=1,
            grade=9,
            subject="Science",
            chapter_ids=[9, 10],
            status=TestAttemptStatus.IN_PROGRESS,
            started_at=now,
            questions=[q1, q2],
        )

        # Reject invalid question ID
        with (
            patch(
                "app.services.tests_service.AsyncSessionLocal",
                return_value=FakeAsyncSession(scalar_queue=[attempt]),
            ),
            self.assertRaises(HTTPException) as ctx,
        ):
            await tests_service.submit_test(
                user,
                5,
                TestSubmitRequest(
                    answers=[TestAnswerSubmission(question_id=999, answer="A")]
                ),
            )
        self.assertEqual(ctx.exception.status_code, 400)

        # Reject duplicate question ID
        with (
            patch(
                "app.services.tests_service.AsyncSessionLocal",
                return_value=FakeAsyncSession(scalar_queue=[attempt]),
            ),
            self.assertRaises(HTTPException) as ctx,
        ):
            await tests_service.submit_test(
                user,
                5,
                TestSubmitRequest(
                    answers=[
                        TestAnswerSubmission(question_id=101, answer="A"),
                        TestAnswerSubmission(question_id=101, answer="B"),
                    ]
                ),
            )
        self.assertEqual(ctx.exception.status_code, 400)

        # Happy path: q1 answered A (correct), q2 left unanswered (0.0)
        perf_rows = [
            SimpleNamespace(
                chapter_id=9,
                topic_name="Strong Chapter",
                question_count=1,
                earned_score=1.0,
                max_score=1.0,
            ),
            SimpleNamespace(
                chapter_id=10,
                topic_name="Weak Chapter",
                question_count=1,
                earned_score=0.0,
                max_score=1.0,
            ),
        ]
        fake_db = FakeAsyncSession(
            scalar_queue=[attempt, user],
            execute_queue=[perf_rows],
        )
        with patch("app.services.tests_service.AsyncSessionLocal", return_value=fake_db):
            res = await tests_service.submit_test(
                user,
                5,
                TestSubmitRequest(
                    answers=[TestAnswerSubmission(question_id=101, answer="A")]
                ),
            )

        assert res.data is not None
        self.assertEqual(res.data.status, TestAttemptStatus.GRADED)
        self.assertEqual(res.data.score, 1.0)
        self.assertEqual(res.data.max_score, 2.0)
        self.assertTrue(q1.is_correct)
        self.assertFalse(q2.is_correct)
        self.assertEqual(q2.feedback, "Unanswered")
        self.assertEqual(user.strengths, ["Strong Chapter"])
        self.assertEqual(user.weaknesses, ["Weak Chapter"])

    async def test_submit_test_marks_mixed_attempt_as_submitted_when_subjective_present(self):
        now = datetime.now(UTC)
        user = _make_user(id=1)
        q1 = TestQuestion(
            id=201,
            attempt_id=6,
            chapter_id=9,
            position=1,
            difficulty=QuestionDifficulty.HARD,
            type=QuestionType.MCQ,
            topic="Ch 9",
            question="Q1",
            correct_answer="C. Ans",
            max_score=1.0,
        )
        q2 = TestQuestion(
            id=202,
            attempt_id=6,
            chapter_id=9,
            position=2,
            difficulty=QuestionDifficulty.HARD,
            type=QuestionType.LONG_ANSWER,
            topic="Ch 9",
            question="Explain.",
            correct_answer="Model answer",
            max_score=5.0,
        )
        attempt = TestAttempt(
            id=6,
            user_id=1,
            grade=9,
            subject="Science",
            chapter_ids=[9],
            status=TestAttemptStatus.IN_PROGRESS,
            started_at=now,
            questions=[q1, q2],
        )
        fake_db = FakeAsyncSession(scalar_queue=[attempt, user], execute_queue=[[]])
        with patch("app.services.tests_service.AsyncSessionLocal", return_value=fake_db):
            res = await tests_service.submit_test(
                user,
                6,
                TestSubmitRequest(
                    answers=[
                        TestAnswerSubmission(question_id=201, answer="C"),
                        TestAnswerSubmission(question_id=202, answer="My explanation"),
                    ]
                ),
            )
        assert res.data is not None
        self.assertEqual(res.data.status, TestAttemptStatus.SUBMITTED)
        self.assertIsNone(res.data.score)
        self.assertEqual(q2.feedback, "Pending evaluation")
