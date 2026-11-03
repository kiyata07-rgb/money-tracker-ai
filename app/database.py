import logging
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy import text
from app.config import settings
from app.models import Base

logger = logging.getLogger("money_tracker.database")

db_url = settings.DATABASE_URL.strip() if settings.DATABASE_URL else ""

# ตรวจสอบและแปลง URL สำหรับ asyncpg
if db_url:
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql+asyncpg://", 1)
    elif db_url.startswith("postgresql://") and not db_url.startswith("postgresql+asyncpg://"):
        db_url = db_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    # asyncpg expects 'ssl=' rather than 'sslmode='
    if "postgresql+asyncpg" in db_url and "sslmode=" in db_url:
        db_url = db_url.replace("sslmode=require", "ssl=require").replace("sslmode=prefer", "ssl=prefer").replace("sslmode=disable", "ssl=disable")
else:
    # Fallback to local SQLite if DATABASE_URL is not yet provided
    logger.info("DATABASE_URL is empty, using local SQLite (money_tracker.db)")
    db_url = "sqlite+aiosqlite:///money_tracker.db"

is_postgres = "postgresql" in db_url
connect_args = {}

if is_postgres:
    connect_args = {
        "server_settings": {
            "search_path": f"{settings.DB_SCHEMA}, public"
        }
    }

engine_kwargs = {
    "echo": False,
    "pool_pre_ping": True,
}
if is_postgres:
    engine_kwargs["pool_size"] = 10
    engine_kwargs["max_overflow"] = 20
    engine_kwargs["pool_recycle"] = 300
    engine_kwargs["pool_timeout"] = 30

engine = create_async_engine(
    db_url,
    connect_args=connect_args,
    **engine_kwargs
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False
)

async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()

async def init_db():
    """สร้างตารางใน Database หากยังไม่มี"""
    global engine, AsyncSessionLocal, is_postgres
    try:
        async with engine.begin() as conn:
            # ถ้าเป็น Postgres และ schema ไม่ใช่ public ให้สร้าง schema ก่อน
            if is_postgres and settings.DB_SCHEMA != "public":
                await conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {settings.DB_SCHEMA};"))
            await conn.run_sync(Base.metadata.create_all)

            # ตรวจสอบและอัปเกรด Schema ของตาราง budgets (รองรับงบรายสัปดาห์ VARCHAR(20) และ period_type)
            if is_postgres:
                try:
                    await conn.execute(text(f"ALTER TABLE {settings.DB_SCHEMA}.budgets ALTER COLUMN month_year TYPE VARCHAR(20);"))
                    await conn.execute(text(f"ALTER TABLE {settings.DB_SCHEMA}.budgets ADD COLUMN IF NOT EXISTS period_type VARCHAR(20) DEFAULT 'monthly';"))
                except Exception as alter_err:
                    logger.debug(f"Postgres column migration note: {alter_err}")
        logger.info(f"Database initialized successfully. Target: {'Supabase PostgreSQL' if is_postgres else 'Local SQLite'}")
    except Exception as e:
        logger.error(f"Error initializing database: {e}", exc_info=True)
        # หากต่อ Postgres ไม่ผ่าน ให้สลับไป SQLite อัตโนมัติ เพื่อให้ระบบไม่ล่ม
        if is_postgres and settings.USE_SQLITE_FALLBACK:
            logger.warning("Falling back to local SQLite due to database connection error...")
            is_postgres = False
            engine = create_async_engine("sqlite+aiosqlite:///money_tracker.db", echo=False)
            AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            logger.info("Initialized fallback SQLite database successfully.")
