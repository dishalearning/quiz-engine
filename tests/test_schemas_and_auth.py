import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import jwt
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import ValidationError

from app.auth import get_current_user
from app.config import settings
from app.enums import QuestionDifficulty, QuestionType, TestAttemptStatus
from app.models import Lead, User
from app.schemas import (
    GlobalResponse,
    LeadOut,
    OtpValidationRequest,
    TestAttemptOut,
    TestGenerationRequest,
    TestQuestionOut,
    UserCreationRequest,
)


class _FakeAuthSession:
    def __init__(self, scalar_value=None):
        self.scalar_value = scalar_value
        self.statements = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def scalar(self, stmt):
        self.statements.append(stmt)
        return self.scalar_value


class SchemaValidationTests(unittest.TestCase):
    def test_mobile_number_accepts_and_strips_valid_10_digit_indian_number(self):
        req = UserCreationRequest(
            mobileNumber=" 9876543210 ",
            name="Aarav Sharma",
            grade=10,
            interestedSubjects=["Mathematics"],
        )
        self.assertEqual(req.mobileNumber, "9876543210")

        otp_req = OtpValidationRequest(mobileNumber="6123456789", otp=123456)
        self.assertEqual(otp_req.mobileNumber, "6123456789")

    def test_mobile_number_rejects_country_code_prefix_and_invalid_formats(self):
        bad_numbers = [
            "+919876543210",
            "919876543210",
            "09876543210",
            "5876543210",
            "98765",
            "98765432101",
            "98765abcde",
        ]
        for bad in bad_numbers:
            with self.subTest(mobileNumber=bad), self.assertRaises(ValidationError):
                UserCreationRequest(
                    mobileNumber=bad,
                    name="Aarav",
                    grade=9,
                    interestedSubjects=["Science"],
                )

    def test_mobile_number_rejects_non_string_input(self):
        with self.assertRaises(ValidationError):
            UserCreationRequest(
                mobileNumber=9876543210,  # type: ignore[arg-type]
                name="Aarav",
                grade=9,
                interestedSubjects=["Science"],
            )

    def test_test_generation_request_defaults_and_bounds(self):
        req = TestGenerationRequest(
            grade=9, subject="Science", chapters=[1, 2, 3]
        )
        self.assertEqual(req.difficulty, [QuestionDifficulty.HARD])
        self.assertEqual(req.type, [QuestionType.MCQ])
        self.assertEqual(req.total_questions, 40)

        for bad_kwargs in [
            {"grade": 9, "subject": "Science", "chapters": []},
            {"grade": 9, "subject": "Science", "chapters": [1], "difficulty": []},
            {"grade": 9, "subject": "Science", "chapters": [1], "type": []},
            {"grade": 9, "subject": "Science", "chapters": [1], "total_questions": 0},
            {"grade": 9, "subject": "Science", "chapters": [1], "total_questions": 101},
        ]:
            with self.subTest(**bad_kwargs), self.assertRaises(ValidationError):
                TestGenerationRequest(**bad_kwargs)  # type: ignore[arg-type]

    def test_lead_out_and_test_attempt_out_omit_sensitive_fields(self):
        now = datetime.now(UTC)
        lead = Lead(
            id=1,
            mobile_number="9876543210",
            name="Aarav",
            grade=9,
            interested_subjects=["Science"],
            otp=654321,
            otp_expires_at=now + timedelta(minutes=10),
            is_verified=True,
            created_at=now,
            updated_at=now,
        )
        lead_dump = LeadOut.model_validate(lead).model_dump()
        self.assertNotIn("otp", lead_dump)
        self.assertNotIn("otp_expires_at", lead_dump)

        q_out = TestQuestionOut(
            id=10,
            position=1,
            chapter_id=2,
            difficulty=QuestionDifficulty.HARD,
            type=QuestionType.MCQ,
            topic="Polynomials",
            question="What is $2+2$?",
            max_score=1.0,
        )
        attempt_out = TestAttemptOut(
            id=5,
            user_id=1,
            grade=9,
            subject="Mathematics",
            chapter_ids=[2],
            status=TestAttemptStatus.IN_PROGRESS,
            started_at=now,
            questions=[q_out],
        )
        self.assertNotIn("correct_answer", attempt_out.model_dump()["questions"][0])

    def test_global_response_defaults(self):
        resp = GlobalResponse(data={"ok": True})
        self.assertTrue(resp.success)
        self.assertIsNone(resp.error)
        self.assertIsNone(resp.trace_id)


class AuthGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_missing_or_non_bearer_credentials(self):
        for creds in [
            None,
            HTTPAuthorizationCredentials(scheme="Basic", credentials="abc"),
        ]:
            with self.assertRaises(HTTPException) as ctx:
                await get_current_user(creds)
            self.assertEqual(ctx.exception.status_code, 401)

    async def test_rejects_expired_invalid_and_non_numeric_sub_tokens(self):
        expired = jwt.encode(
            {"sub": "1", "exp": datetime.now(UTC) - timedelta(minutes=5)},
            settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        )
        non_int_sub = jwt.encode(
            {"sub": "abc", "exp": datetime.now(UTC) + timedelta(minutes=5)},
            settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        )
        missing_sub = jwt.encode(
            {"exp": datetime.now(UTC) + timedelta(minutes=5)},
            settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        )

        for token in ["not.a.jwt", expired, non_int_sub, missing_sub]:
            creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
            with self.assertRaises(HTTPException) as ctx:
                await get_current_user(creds)
            self.assertEqual(ctx.exception.status_code, 401)

    async def test_rejects_when_verified_active_user_not_found(self):
        token = jwt.encode(
            {"sub": "42", "exp": datetime.now(UTC) + timedelta(minutes=10)},
            settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        )
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        fake_db = _FakeAuthSession(scalar_value=None)
        with (
            patch("app.auth.AsyncSessionLocal", return_value=fake_db),
            self.assertRaises(HTTPException) as ctx,
        ):
            await get_current_user(creds)
        self.assertEqual(ctx.exception.status_code, 401)

    async def test_returns_user_when_token_and_db_record_are_valid(self):
        now = datetime.now(UTC)
        lead = Lead(
            id=10,
            mobile_number="9876543210",
            name="Aarav",
            grade=9,
            interested_subjects=["Science"],
            is_verified=True,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        user = User(
            id=7,
            lead_id=10,
            free_test_attempts=1,
            strengths=[],
            weaknesses=[],
            is_active=True,
            lead=lead,
            created_at=now,
            updated_at=now,
        )
        token = jwt.encode(
            {"sub": "7", "exp": now + timedelta(minutes=10)},
            settings.JWT_SECRET_KEY,
            algorithm=settings.JWT_ALGORITHM,
        )
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        fake_db = _FakeAuthSession(scalar_value=user)
        with patch("app.auth.AsyncSessionLocal", return_value=fake_db):
            resolved = await get_current_user(creds)

        self.assertIs(resolved, user)
        self.assertEqual(resolved.lead.mobile_number, "9876543210")
