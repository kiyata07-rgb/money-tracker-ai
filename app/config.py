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
    BASE_URL: str = "http://localhost:8000"
    NOTIFICATION_API_KEY: str = "moneytracker-secret-key"

    # Feature Flags (ควบคุมระบบตรวจจับและส่งข้อความอัตโนมัติ)
    ENABLE_EMAIL_SYNC: bool = False             # ปิดระบบดึงอีเมลธนาคารอัตโนมัติ (Default: False)
    ENABLE_EMAIL_LINE_PUSH: bool = False        # ปิดการส่ง LINE Push อัตโนมัติจากอีเมล (Default: False)
    ENABLE_BANK_NOTIFICATION_PUSH: bool = False # ปิดการส่ง LINE Push อัตโนมัติจากตัวดักแจ้งเตือน (Default: False)

    # IMAP Email Sync (Gmail / Outlook)
    IMAP_HOST: str = "imap.gmail.com"
    IMAP_PORT: int = 993
    IMAP_USER: str = ""
    IMAP_PASSWORD: str = ""
    IMAP_POLL_INTERVAL_MINUTES: int = 2
    IMAP_POLL_INTERVAL_SECONDS: int = 30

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
