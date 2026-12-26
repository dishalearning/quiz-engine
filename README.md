<div align="center">

# 📝 Quiz Engine

**OTP-authenticated diagnostic test backend built with FastAPI, async SQLAlchemy, PostgreSQL, and PyJWT.**

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.168%2B-009688?logo=fastapi&logoColor=white)](main.py)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-SQLAlchemy%20Async-4169E1?logo=postgresql&logoColor=white)](app/db.py)
[![PyJWT](https://img.shields.io/badge/Auth-PyJWT%20Bearer-000000?logo=jsonwebtokens&logoColor=white)](app/auth.py)
[![License: PolyForm Noncommercial](https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0-6B7280)](LICENSE)

[What It Does](#-what-it-does) · [Architecture](#-architecture) · [Quick Start](#-quick-start) · [API Reference](#-api-reference) · [Development](#-development)

</div>

---

## 🎯 What It Does

Quiz Engine powers student onboarding, OTP-based JWT authentication, chapter-balanced test generation, MCQ grading, and per-topic strength/weakness tracking against a shared PostgreSQL question bank. Verified users can generate up to 5 free tests (defaulting to 40 `hard` `mcq` questions sampled evenly and shuffled across selected chapters, prioritizing unseen questions), submit answers for scoring, and inspect test history and chapter accuracy breakdowns.

> [!IMPORTANT]
> - **Two env vars are required at boot:** [`app/config.py`](app/config.py) requires `DB_URL` and `JWT_SECRET_KEY` in `.env`; all other settings have defaults.
> - **Shared question-bank tables:** `GET /chapters` and `POST /tests/generate` query `books`, `chapters`, and `questions` populated in PostgreSQL (for example by `knowledge-bank`). On startup, [`main.py`](main.py) runs `Base.metadata.create_all` to create missing tables (`leads`, `users`, `test_attempts`, `test_questions`), while `alembic` is installed without an `alembic/` migrations directory yet.
> - **Current placeholders:** [`users_service.py`](app/services/users_service.py) generates 6-digit OTPs in DB with a `# TODO` for SMS/WhatsApp delivery, and `POST /tests/{attempt_id}/submit` grades `mcq` questions deterministically while marking `short_answer` / `long_answer` items as `"Pending evaluation"` ([`app/prompts/answer_checker.md`](app/prompts/answer_checker.md) is empty).

## ✨ Features

| Feature | Implementation |
|---|---|
| 📱 **Lead Capture & OTP Auth** | Validates 10-digit Indian mobile numbers (`^[6-9]\d{9}$` without `+91`) in [`app/regexes.py`](app/regexes.py), generates 6-digit OTPs, creates `User` rows on verification, and issues `HS256` Bearer JWTs. |
| 🛡️ **Verified-User Guard & Quota** | [`get_current_user`](app/auth.py) enforces Bearer JWT + verified `Lead`, and `generate_test` locks the `User` row (`FOR UPDATE OF users`) to enforce `MAX_FREE_TEST_ATTEMPTS` (`5`). |
| 🎲 **Balanced Shuffled Sampling** | Uses `ROW_NUMBER() OVER (PARTITION BY chapter_id ORDER BY random())` in [`tests_service.py`](app/services/tests_service.py) to split questions evenly across chapters, prioritize unseen items, and shuffle the test order. |
| ✅ **MCQ Grading & Answer Protection** | `GET /tests/{attempt_id}` omits `correct_answer` while `in_progress`; `POST /tests/{attempt_id}/submit` accepts letter (`A`–`D`), `B. <text>`, or full option text via [`MCQ_ANSWER_RE`](app/regexes.py). |
| 📊 **Strength & Weakness Tracking** | Aggregates graded `TestQuestion` accuracy per chapter (`>= 0.7` strong, `< 0.5` weak) into `User.strengths`, `User.weaknesses`, and `GET /users/me/performance`. |

## 🏗 Architecture

```mermaid
flowchart LR
    Client["Frontend or API Client"] -->|GET /chapters| Chapters["chapters_service"]
    Client -->|POST /users/create, sendOtp, login| Users["users_service"]
    Client -->|Bearer JWT -> /tests/*, /users/me*| Auth["auth.get_current_user"]
    Auth --> Tests["tests_service"]
    Auth --> Users
    Auth --> Leads["leads_service"]

    Chapters --> DB[("PostgreSQL")]
    Users --> DB
    Leads --> DB
    Tests --> DB
```

| Layer | Module | Responsibility |
|---|---|---|
| Entry & CORS | [`main.py`](main.py) | Lifespan `create_all` + `SELECT 1`, `CORSMiddleware`, and router registration. |
| Auth & Config | [`app/auth.py`](app/auth.py), [`app/config.py`](app/config.py) | `HTTPBearer` JWT verification (`CurrentUser`) and Pydantic `.env` settings. |
| Routers & Schemas | [`app/routers/`](app/routers), [`app/schemas.py`](app/schemas.py) | `/chapters`, `/users`, `/leads`, `/tests` endpoints wrapped in `GlobalResponse[T]`. |
| Services | [`app/services/`](app/services) | Module-level async business logic (`chapters_service`, `users_service`, `leads_service`, `tests_service`). |
| Persistence | [`app/db.py`](app/db.py), [`app/models.py`](app/models.py), [`app/enums.py`](app/enums.py) | Async SQLAlchemy engine (`pool_pre_ping=True`) and `Lead`, `User`, `Book`, `Chapter`, `Question`, `TestAttempt`, `TestQuestion` models. |

## 🚀 Quick Start

### 1. Prerequisites

- **Python 3.12+** ([`.python-version`](.python-version): `3.12`) and **`uv`**
- **PostgreSQL** (`postgresql+asyncpg://...` recommended on Windows; `postgresql+psycopg://...` requires `SelectorEventLoop` on Windows)

### 2. Environment

Create `.env` in the repository root. `DB_URL` and `JWT_SECRET_KEY` are required in [`app/config.py`](app/config.py):

```env
DB_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/quiz_engine
JWT_SECRET_KEY=replace-with-at-least-32-character-secret
OTP_EXPIRY_MINUTES=10
JWT_ALGORITHM=HS256
JWT_EXPIRE_MINUTES=60
MAX_FREE_TEST_ATTEMPTS=5
STRONG_TOPIC_THRESHOLD=0.7
WEAK_TOPIC_THRESHOLD=0.5
CORS_ORIGINS=["http://localhost:3000","http://localhost:3001","https://dishalearning.in","https://www.dishalearning.in"]
```

### 3. Install & Run

```powershell
# Install dependencies into .venv
uv sync

# Start FastAPI dev server on default port 8000
uv run fastapi dev main.py --port 8000
```

Open **`http://127.0.0.1:8000/docs`** for Swagger UI.

### 4. Verify It Works

```bash
curl "http://127.0.0.1:8000/chapters"
```

Expected response (`GlobalResponse`):

```json
{"success":true,"data":[],"error":null,"trace_id":null}
```

## 📡 API Reference

All endpoints wrap payloads in `GlobalResponse[T]` (`success`, `data`, `error`, `trace_id`). Routes marked **Bearer JWT** require `Authorization: Bearer <access_token>`.

<details open>
<summary><strong>Tests — <code>/tests</code> (Bearer JWT)</strong></summary>

| Method | Path | Request | Response `data` |
|---|---|---|---|
| `POST` | `/tests/generate` | JSON `TestGenerationRequest`: `grade`, `subject`, `chapters` (`list[int]`), optional `difficulty` (`["hard"]`), `type` (`["mcq"]`), `total_questions` (`40`) | `TestAttemptOut` (questions without `correct_answer`) |
| `GET` | `/tests/history` | Query: `page` (`1`), `size` (`20`), optional `status` (`in_progress`\|`submitted`\|`graded`) | `list[TestAttemptSummaryOut]` |
| `GET` | `/tests/{attempt_id}` | Path: `attempt_id` (`int`) | `TestAttemptOut` when `in_progress`, `TestAttemptResultOut` once `submitted`/`graded` |
| `POST` | `/tests/{attempt_id}/submit` | JSON `TestSubmitRequest`: `answers: [{question_id, answer}]` | `TestAttemptResultOut` (`score`, `max_score`, graded `questions`) |

</details>

<details>
<summary><strong>Users &amp; Auth — <code>/users</code></strong></summary>

| Method | Path | Auth | Request / Response `data` |
|---|---|---|---|
| `POST` | `/users/create` | Public | `UserCreationRequest` (`mobileNumber`, `name`, `grade`, `interestedSubjects`) → `UserCreationResponse` |
| `POST` | `/users/sendOtp` | Public | `SendOtpRequest` (`mobileNumber`) → `SendOtpResponse` |
| `POST` | `/users/validateOtp` | Public | `OtpValidationRequest` (`mobileNumber`, `otp`) → `OtpValidationResponse` |
| `POST` | `/users/login` | Public | `LoginRequest` (`mobileNumber`, `otp`) → `LoginResponse` (`access_token`, `token_type`, `expires_in`, `user`) |
| `GET` | `/users/me` | Bearer JWT | `UserOut` (`id`, `lead_id`, `free_test_attempts`, `strengths`, `weaknesses`, `lead`) |
| `PUT` | `/users/me/strengths` | Bearer JWT | `UserStrengthsUpdate` (`strengths`, `weaknesses`) → `UserOut` |
| `GET` | `/users/me/performance` | Bearer JWT | `UserTopicPerformanceResponse` (`strengths`, `weaknesses`, `topics`) |

</details>

<details>
<summary><strong>Chapters &amp; Leads — <code>/chapters</code> &amp; <code>/leads</code></strong></summary>

| Method | Path | Auth | Request / Response `data` |
|---|---|---|---|
| `GET` | `/chapters` | Public | Query: optional `grade` (`int`), `subject` (`str`) → `list[ChapterOut]` |
| `GET` | `/leads/all` | Bearer JWT | Query: `page` (`1`), `size` (`20`) → `list[LeadOut]` |

</details>

## 🧰 Tech Stack

| Component | Technologies |
|---|---|
| Web & Config | FastAPI (`>=0.168.1`), Pydantic (`>=2.14.4`), Pydantic Settings (`>=2.16.4`) |
| Database | PostgreSQL, SQLAlchemy Async (`>=2.1.10`), `asyncpg` (`>=0.32.0`), `psycopg[binary]` (`>=3.3.10`), Alembic (`>=1.20.1`) |
| Auth | PyJWT (`>=2.15.1`), `HTTPBearer` |
| Dev Tooling | `ruff` (`>=0.17.8`), `pyright` (`>=1.1.414`), `uv` |

## 🔧 Development

```powershell
# Run the test suite (31 unit, service, and API route tests)
uv run python -m unittest discover -s tests -v

# Lint
uv run ruff check app main.py tests

# Type-check
uv run pyright app main.py tests
```

## 📜 License

Copyright 2026 Disha Learning. Licensed under the **[PolyForm Noncommercial License 1.0.0](LICENSE)** (`PolyForm-Noncommercial-1.0.0`) — non-commercial study and personal use permitted; commercial use requires written permission from Disha Learning.
