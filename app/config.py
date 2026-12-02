import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent

class Settings(BaseSettings):
    # LINE Messaging API
    LINE_CHANNEL_SECRET: str = ""
    LINE_CHANNEL_ID: str = ""
    LINE_CHANNEL_ACCESS_TOKEN: str = ""
    LINE_ADMIN_USER_ID: str = ""

    # Supabase / Database
    DATABASE_URL: str = ""
    SUPABASE_URL: str = ""
    SUPABASE_KEY: str = ""
    DB_SCHEMA: str = "public"
    USE_SQLITE_FALLBACK: bool = True

    # Google Gemini AI
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-3.5-flash"

    # App Settings
    PORT: int = 8000
    TIMEZONE: str = "Asia/Bangkok"
    DASHBOARD_PASSCODE: str = "1234"
    SESSION_SECRET: str = ""
    NOTIFICATION_API_KEY: str = ""
    BASE_URL: str = "http://localhost:8000"
    ENABLE_EVENING_NUDGE: bool = False
    LINE_PUSH_ALERT_THRESHOLDS: str = "80,90,97"
    BILLING_CYCLE_DAY: str = "last_day"  # 'last_day' (วันสิ้นเดือน), '1' (เดือนปฏิทิน), หรือระบุวันที่ เช่น '25'
    # Storage
    STORAGE_DIR: str = str(BASE_DIR / "storage")
    SLIP_STORAGE_DIR: str = str(BASE_DIR / "storage" / "slips")

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

settings = Settings()

# Ensure storage directories exist
os.makedirs(settings.STORAGE_DIR, exist_ok=True)
os.makedirs(settings.SLIP_STORAGE_DIR, exist_ok=True)
