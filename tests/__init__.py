import os

# Provide fallback test config so the suite runs even in CI without a .env file.
os.environ.setdefault("DB_URL", "postgresql+asyncpg://test:test@localhost:5432/test")
os.environ.setdefault(
    "JWT_SECRET_KEY", "test-only-jwt-secret-key-at-least-32-bytes"
)
