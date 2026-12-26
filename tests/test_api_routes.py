import unittest
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import httpx

import main
from app.auth import get_current_user
from app.enums import QuestionDifficulty, QuestionType, TestAttemptStatus
from app.models import Lead, User
from app.schemas import (
    ChapterOut,
    GlobalResponse,
    LeadOut,
    LoginResponse,
    TestAttemptOut,
    TestAttemptResultOut,
    TestAttemptSummaryOut,
    TestQuestionOut,
    UserCreationResponse,
    UserOut,
    UserTopicPerformanceResponse,
)


def _sample_user() -> User:
    now = datetime.now(UTC)
    lead = Lead(
        id=1,
        mobile_number="9876543210",
        name="Aarav Sharma",
        grade=9,
        interested_subjects=["Science"],
        is_verified=True,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    return User(
        id=1,
        lead_id=1,
        free_test_attempts=1,
        strengths=["Ch 1"],
        weaknesses=["Ch 2"],
        is_active=True,
        lead=lead,
        created_at=now,
        updated_at=now,
    )


class ApiRoutesTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        transport = httpx.ASGITransport(app=main.app)
        self.client = httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        )

    async def asyncTearDown(self):
        main.app.dependency_overrides.clear()
        await self.client.aclose()

    async def test_protected_routes_require_bearer_auth(self):
        for method, path in [
            ("GET", "/leads/all"),
            ("GET", "/users/me"),
            ("PUT", "/users/me/strengths"),
            ("GET", "/users/me/performance"),
            ("POST", "/tests/generate"),
            ("GET", "/tests/history"),
            ("GET", "/tests/1"),
            ("POST", "/tests/1/submit"),
        ]:
            res = await self.client.request(method, path)
            self.assertEqual(res.status_code, 401, f"{method} {path}")

    async def test_cors_allows_configured_frontend_origins(self):
        for origin in ["http://localhost:3000", "http://localhost:3001"]:
            res = await self.client.options(
                "/chapters",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "GET",
                },
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.headers.get("access-control-allow-origin"), origin)

    async def test_get_chapters_passes_query_params_without_trailing_slash(self):
        sample = [
            ChapterOut(
                id=1, name="Linear Polynomials", book_id=1, grade=9, subject="Maths"
            )
        ]
        mock_get = AsyncMock(return_value=GlobalResponse(data=sample))
        with patch("app.routers.chapters.chapters_service.get_chapters", mock_get):
            res = await self.client.get("/chapters?grade=9&subject=Mathematics")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["data"][0]["name"], "Linear Polynomials")
        mock_get.assert_awaited_once_with(grade=9, subject="Mathematics")

    async def test_users_create_rejects_plus91_and_routes_valid_request(self):
        bad_res = await self.client.post(
            "/users/create",
            json={
                "mobileNumber": "+919876543210",
                "name": "Aarav",
                "grade": 9,
                "interestedSubjects": ["Science"],
            },
        )
        self.assertEqual(bad_res.status_code, 422)

        mock_reg = AsyncMock(
            return_value=GlobalResponse(
                data=UserCreationResponse(
                    lead_id=1,
                    mobile_number="9876543210",
                    message="OTP generated successfully",
                )
            )
        )
        with patch("app.routers.users.users_service.register_user", mock_reg):
            ok_res = await self.client.post(
                "/users/create",
                json={
                    "mobileNumber": " 9876543210 ",
                    "name": "Aarav",
                    "grade": 9,
                    "interestedSubjects": ["Science"],
                },
            )
        self.assertEqual(ok_res.status_code, 200)
        self.assertEqual(ok_res.json()["data"]["mobile_number"], "9876543210")

    async def test_users_login_and_authenticated_profile_routes(self):
        user = _sample_user()
        user_out = UserOut.model_validate(user)
        mock_login = AsyncMock(
            return_value=GlobalResponse(
                data=LoginResponse(
                    access_token="tok123",
                    expires_in=3600,
                    user=user_out,
                )
            )
        )
        with patch("app.routers.users.users_service.login", mock_login):
            login_res = await self.client.post(
                "/users/login",
                json={"mobileNumber": "9876543210", "otp": 123456},
            )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(login_res.json()["data"]["token_type"], "bearer")

        main.app.dependency_overrides[get_current_user] = lambda: user
        with patch(
            "app.routers.users.users_service.get_user_profile",
            AsyncMock(return_value=GlobalResponse(data=user_out)),
        ):
            me_res = await self.client.get("/users/me")
        self.assertEqual(me_res.status_code, 200)
        self.assertEqual(me_res.json()["data"]["lead"]["name"], "Aarav Sharma")

        with patch(
            "app.routers.users.tests_service.get_user_topic_performance",
            AsyncMock(
                return_value=GlobalResponse(
                    data=UserTopicPerformanceResponse(
                        strengths=["Ch 1"], weaknesses=["Ch 2"], topics=[]
                    )
                )
            ),
        ):
            perf_res = await self.client.get("/users/me/performance")
        self.assertEqual(perf_res.status_code, 200)
        self.assertEqual(perf_res.json()["data"]["strengths"], ["Ch 1"])

    async def test_authenticated_leads_and_test_routes(self):
        now = datetime.now(UTC)
        user = _sample_user()
        main.app.dependency_overrides[get_current_user] = lambda: user

        lead_out = LeadOut.model_validate(user.lead)
        with patch(
            "app.routers.leads.leads_service.get_all_leads",
            AsyncMock(return_value=GlobalResponse(data=[lead_out])),
        ):
            leads_res = await self.client.get("/leads/all?page=1&size=5")
        self.assertEqual(leads_res.status_code, 200)
        self.assertEqual(len(leads_res.json()["data"]), 1)

        attempt_out = TestAttemptOut(
            id=1,
            user_id=1,
            grade=9,
            subject="Science",
            chapter_ids=[9],
            status=TestAttemptStatus.IN_PROGRESS,
            started_at=now,
            questions=[
                TestQuestionOut(
                    id=10,
                    position=1,
                    chapter_id=9,
                    difficulty=QuestionDifficulty.HARD,
                    type=QuestionType.MCQ,
                    topic="Tissues",
                    question="Q?\nA. 1\nB. 2\nC. 3\nD. 4",
                    max_score=1.0,
                )
            ],
        )
        with patch(
            "app.routers.tests.tests_service.generate_test",
            AsyncMock(return_value=GlobalResponse(data=attempt_out)),
        ):
            gen_res = await self.client.post(
                "/tests/generate",
                json={"grade": 9, "subject": "Science", "chapters": [9]},
            )
        self.assertEqual(gen_res.status_code, 200)
        self.assertEqual(gen_res.json()["data"]["id"], 1)

        summary = TestAttemptSummaryOut(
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
        )
        with patch(
            "app.routers.tests.tests_service.get_test_history",
            AsyncMock(return_value=GlobalResponse(data=[summary])),
        ):
            hist_res = await self.client.get("/tests/history")
        self.assertEqual(hist_res.status_code, 200)
        self.assertEqual(hist_res.json()["data"][0]["status"], "graded")

        result_out = TestAttemptResultOut(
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
            questions=[],
        )
        with patch(
            "app.routers.tests.tests_service.submit_test",
            AsyncMock(return_value=GlobalResponse(data=result_out)),
        ):
            sub_res = await self.client.post(
                "/tests/1/submit",
                json={"answers": [{"question_id": 10, "answer": "A"}]},
            )
        self.assertEqual(sub_res.status_code, 200)
        self.assertEqual(sub_res.json()["data"]["score"], 1.0)
