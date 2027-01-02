"""Application configuration management via Pydantic BaseSettings."""

from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Core Environment
    ENVIRONMENT: Literal["development", "test", "staging", "production"] = "development"
    DEBUG: bool = True
    APP_NAME: str = "MaanCamera"
    APP_DOMAIN: str = "localhost"
    FRONTEND_URL: str = "http://localhost:3000"
    BACKEND_URL: str = "http://localhost:8000"
    API_V1_PREFIX: str = "/api/v1"

    # Regional & Localization (India First)
    DEFAULT_COUNTRY: str = "IN"
    DEFAULT_CURRENCY: str = "INR"
    TIMEZONE: str = "Asia/Kolkata"

    # Security
    SECRET_KEY: str = "dev_insecure_maancamera_super_secret_key_change_in_production_32b_min"
    CSRF_SECRET: str = "dev_insecure_csrf_secret_token_1234567890abcdef"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    SESSION_COOKIE_NAME: str = "mc_session"
    CSRF_COOKIE_NAME: str = "mc_csrf"
    COOKIE_SECURE: bool = False
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    TRUSTED_PROXY_IPS: list[str] = ["127.0.0.1", "::1"]
    AUTH_LOCKOUT_MAX_ATTEMPTS: int = 5
    AUTH_LOCKOUT_BASE_MINUTES: int = 5
    REQUIRE_ADMIN_TOTP: bool = False
    TERMS_VERSION: str = "2026-11-27"
    PRIVACY_VERSION: str = "2026-11-27"

    # Rate Limiting (Valkey-backed via slowapi)
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_FAIL_CLOSED: bool = True
    RATE_LIMIT_STORAGE_URI: str | None = None

    # Upload Limits
    MAX_UPLOAD_SIZE_BYTES: int = 15 * 1024 * 1024  # 15 MB

    # CORS
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
    ]

    # Database (DATABASE_URL uses non-owner app role in Postgres; SYNC_DATABASE_URL uses owner role for Alembic)
    APP_DB_USER: str = "maancamera_app"
    APP_DB_PASSWORD: str = "maancamera_app_dev_password"
    DATABASE_URL: str = "postgresql+asyncpg://maancamera:maancamera_local_dev_password@localhost:5432/maancamera_db"
    SYNC_DATABASE_URL: str = "postgresql://maancamera:maancamera_local_dev_password@localhost:5432/maancamera_db"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 10
    DB_STATEMENT_TIMEOUT_MS: int = 10000
    DB_IDLE_IN_TRANSACTION_TIMEOUT_MS: int = 15000
    DB_LOCK_TIMEOUT_MS: int = 5000

    # Notifications / Email & OTP (optional SMTP host; SMS adapter supports log/twilio/msg91/webhook)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "noreply@maancamera.com"
    SMTP_USE_TLS: bool = True
    SMS_PROVIDER: Literal["log", "twilio", "msg91", "webhook"] = "log"
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_FROM_NUMBER: str = ""
    MSG91_AUTH_KEY: str = ""
    MSG91_TEMPLATE_ID: str = ""
    SMS_WEBHOOK_URL: str = ""
    SMS_WEBHOOK_TOKEN: str = ""

    # Marketplace Money Defaults (configurable pending CA / accountant sign-off)
    PLATFORM_COMMISSION_BPS: int = 1000  # 10.00%
    DEFAULT_ADVANCE_PERCENT: int = 25
    MIN_ADVANCE_PERCENT: int = 10
    PAYOUT_HOLD_HOURS_AFTER_COMPLETION: int = 48
    PAYOUT_PROVIDER: Literal["manual", "razorpayx"] = "manual"
    RAZORPAYX_ACCOUNT_NUMBER: str = ""

    # Valkey / Cache
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # SeaweedFS / S3 Object Storage
    S3_ENDPOINT_URL: str = "http://localhost:8333"
    S3_PUBLIC_ENDPOINT_URL: str = "http://localhost:8333"
    S3_ACCESS_KEY_ID: str = "maancamera_s3_admin"
    S3_SECRET_ACCESS_KEY: str = "maancamera_s3_secret_key_dev"
    S3_BUCKET_PUBLIC_PORTFOLIOS: str = "mc-public-portfolios"
    S3_BUCKET_PRIVATE_UPLOADS: str = "mc-private-originals"
    S3_REGION: str = "ap-south-1"

    # AI Runtime (Ollama)
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_LLM_MODEL: str = "qwen2.5:7b"
    OLLAMA_FALLBACK_MODEL: str = "mistral:7b"
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-small-en-v1.5"
    CLIP_MODEL_NAME: str = "ViT-B-32"
    AI_TIMEOUT_SECONDS: int = 15
    AI_ENABLED: bool = True

    # Payments & Error Tracking
    PAYMENT_PROVIDER: str = "mock"
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""
    SENTRY_DSN: str = ""

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        if self.ENVIRONMENT in ("staging", "production"):
            if self.DEBUG:
                raise ValueError(f"DEBUG=True is forbidden in {self.ENVIRONMENT} environment.")
            if self.SECRET_KEY.startswith("dev_") or len(self.SECRET_KEY) < 32:
                raise ValueError(f"Insecure default SECRET_KEY detected in {self.ENVIRONMENT} environment.")
            if self.CSRF_SECRET.startswith("dev_") or len(self.CSRF_SECRET) < 32:
                raise ValueError(f"Insecure default CSRF_SECRET detected in {self.ENVIRONMENT} environment.")
            if "*" in self.CORS_ORIGINS:
                raise ValueError("Wildcard CORS_ORIGINS is forbidden with credentialed sessions in staging/production.")
            if (
                "maancamera_local_dev_password" in self.DATABASE_URL
                or "maancamera_local_dev_password" in self.SYNC_DATABASE_URL
                or "maancamera_app_dev_password" in self.DATABASE_URL
            ):
                raise ValueError(f"Default database credentials are forbidden in {self.ENVIRONMENT} environment.")
            if self.S3_SECRET_ACCESS_KEY == "maancamera_s3_secret_key_dev":
                raise ValueError(f"Default S3 secret key is forbidden in {self.ENVIRONMENT} environment.")
            if self.PAYMENT_PROVIDER == "mock":
                raise ValueError(f"PAYMENT_PROVIDER=mock is forbidden in {self.ENVIRONMENT} environment.")
            if self.PAYMENT_PROVIDER not in ("razorpay", "bank_transfer"):
                raise ValueError("PAYMENT_PROVIDER must be 'razorpay' or 'bank_transfer' in staging/production.")
            if self.PAYMENT_PROVIDER == "razorpay" and (
                not self.RAZORPAY_KEY_ID or not self.RAZORPAY_KEY_SECRET or not self.RAZORPAY_WEBHOOK_SECRET
            ):
                raise ValueError("Razorpay keys and webhook secret must be configured.")
            if self.SMS_PROVIDER == "twilio" and (
                not self.TWILIO_ACCOUNT_SID or not self.TWILIO_AUTH_TOKEN or not self.TWILIO_FROM_NUMBER
            ):
                raise ValueError("Twilio SMS credentials and sender number must be configured.")
            if self.SMS_PROVIDER == "msg91" and (not self.MSG91_AUTH_KEY or not self.MSG91_TEMPLATE_ID):
                raise ValueError("MSG91 auth key and template ID must be configured.")
            if self.SMS_PROVIDER == "webhook":
                webhook_lower = self.SMS_WEBHOOK_URL.strip().lower()
                if not webhook_lower.startswith("https://"):
                    raise ValueError("SMS_WEBHOOK_URL must be an https:// URL in staging/production.")
            if self.PAYOUT_PROVIDER == "razorpayx" and (
                not self.RAZORPAY_KEY_ID or not self.RAZORPAY_KEY_SECRET or not self.RAZORPAYX_ACCOUNT_NUMBER
            ):
                raise ValueError("RazorpayX credentials and account number must be configured.")
            if self.ENVIRONMENT == "production":
                for label, url_val in (
                    ("FRONTEND_URL", self.FRONTEND_URL),
                    ("S3_PUBLIC_ENDPOINT_URL", self.S3_PUBLIC_ENDPOINT_URL),
                ):
                    lower = url_val.strip().lower()
                    if not lower.startswith("https://") or "localhost" in lower or "127.0.0.1" in lower:
                        raise ValueError(f"{label} must be a non-localhost https:// URL in production.")
                for origin in self.CORS_ORIGINS:
                    low_origin = origin.strip().lower()
                    if not low_origin.startswith("https://") or "localhost" in low_origin or "127.0.0.1" in low_origin:
                        raise ValueError("CORS_ORIGINS entries must be non-localhost https:// URLs in production.")
            self.COOKIE_SECURE = True
        return self


settings = Settings()
