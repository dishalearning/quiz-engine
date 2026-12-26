
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    
    DB_URL: str
    OTP_EXPIRY_MINUTES: int = 10
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60
    MAX_FREE_TEST_ATTEMPTS: int = 5
    STRONG_TOPIC_THRESHOLD: float = 0.7
    WEAK_TOPIC_THRESHOLD: float = 0.5
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:3001",
        "https://dishalearning.in",
        "https://www.dishalearning.in",
    ]
    
    
settings = Settings()