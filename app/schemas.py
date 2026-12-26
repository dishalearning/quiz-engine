from datetime import datetime
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from app.enums import QuestionDifficulty, QuestionType, TestAttemptStatus
from app.regexes import MOBILE_NUMBER_PATTERN, MOBILE_NUMBER_RE


def _validate_mobile_number(value: str) -> str:
    if not MOBILE_NUMBER_RE.fullmatch(value):
        raise ValueError(
            "mobileNumber must be a 10-digit mobile number without +91 or country code"
        )
    return value


MobileNumber = Annotated[
    str,
    StringConstraints(strip_whitespace=True),
    AfterValidator(_validate_mobile_number),
    Field(
        description="10-digit mobile number without +91 or country code",
        json_schema_extra={"pattern": MOBILE_NUMBER_PATTERN},
    ),
]

### base


class GlobalResponse[T](BaseModel):
    success: bool = True
    data: T | None = None
    error: Any = None
    trace_id: str | None = None


# user / leads


class UserCreationRequest(BaseModel):
    mobileNumber: MobileNumber
    name: str
    grade: int
    interestedSubjects: list[str]


class UserCreationResponse(BaseModel):
    lead_id: int
    mobile_number: str
    message: str


class OtpValidationRequest(BaseModel):
    mobileNumber: MobileNumber
    otp: int


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    mobile_number: str
    name: str
    grade: int
    interested_subjects: list[str]
    is_verified: bool
    created_at: datetime
    updated_at: datetime


class OtpValidationResponse(BaseModel):
    verified: bool
    lead: LeadOut | None = None


class SendOtpRequest(BaseModel):
    mobileNumber: MobileNumber


class SendOtpResponse(BaseModel):
    mobile_number: str
    message: str


class LoginRequest(BaseModel):
    mobileNumber: MobileNumber
    otp: int


class UserStrengthsUpdate(BaseModel):
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)


class TopicPerformanceOut(BaseModel):
    chapter_id: int | None = None
    topic: str
    question_count: int
    earned_score: float
    max_score: float
    accuracy: float
    status: str


class UserTopicPerformanceResponse(BaseModel):
    strengths: list[str]
    weaknesses: list[str]
    topics: list[TopicPerformanceOut]


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    lead_id: int
    free_test_attempts: int
    strengths: list[str]
    weaknesses: list[str]
    lead: LeadOut | None = None
    created_at: datetime
    updated_at: datetime


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


# chapters


class ChapterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    book_id: int
    grade: int | None = None
    subject: str | None = None


# questions


class QuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    chapter_id: int
    difficulty: QuestionDifficulty
    type: QuestionType
    question: str
    answer: str


# tests


class TestGenerationRequest(BaseModel):
    grade: int
    subject: str
    difficulty: list[QuestionDifficulty] = Field(
        default_factory=lambda: [QuestionDifficulty.HARD],
        min_length=1,
    )
    type: list[QuestionType] = Field(
        default_factory=lambda: [QuestionType.MCQ],
        min_length=1,
    )
    chapters: list[int] = Field(min_length=1)
    total_questions: int = Field(default=40, ge=1, le=100)


class TestQuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    position: int
    chapter_id: int | None = None
    difficulty: QuestionDifficulty
    type: QuestionType
    topic: str | None = None
    question: str
    max_score: float


class TestQuestionResultOut(TestQuestionOut):
    correct_answer: str
    user_answer: str | None = None
    is_correct: bool | None = None
    awarded_score: float | None = None
    feedback: str | None = None


class TestAttemptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    grade: int
    subject: str
    chapter_ids: list[int]
    status: TestAttemptStatus
    started_at: datetime
    questions: list[TestQuestionOut] = Field(default_factory=list)


class TestAttemptSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    grade: int
    subject: str
    chapter_ids: list[int]
    status: TestAttemptStatus
    score: float | None = None
    max_score: float | None = None
    started_at: datetime
    submitted_at: datetime | None = None


class TestAttemptResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    grade: int
    subject: str
    chapter_ids: list[int]
    status: TestAttemptStatus
    score: float | None = None
    max_score: float | None = None
    started_at: datetime
    submitted_at: datetime | None = None
    questions: list[TestQuestionResultOut] = Field(default_factory=list)


class TestAnswerSubmission(BaseModel):
    question_id: int
    answer: str


class TestSubmitRequest(BaseModel):
    answers: list[TestAnswerSubmission] = Field(default_factory=list)
