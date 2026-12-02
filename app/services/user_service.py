import hashlib
import hmac
import secrets
import time
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from app.models import User
from app.config import settings

logger = logging.getLogger("money_tracker.user")
_RUNTIME_FALLBACK_SECRET = secrets.token_hex(32)


def _get_session_signing_key() -> bytes:
    """Derive HMAC signing key for stateless signed admin session tokens."""
    seed = f"{settings.SESSION_SECRET}:{settings.LINE_CHANNEL_SECRET}:{settings.DASHBOARD_PASSCODE}"
    if seed == "::":
        seed = _RUNTIME_FALLBACK_SECRET
    return hashlib.sha256(seed.encode("utf-8")).digest()


def verify_passcode_constant_time(candidate: Optional[str]) -> bool:
    """Verify the admin master passcode using constant-time comparison."""
    configured = (settings.DASHBOARD_PASSCODE or "").strip()
    provided = (candidate or "").strip()
    if not configured or not provided:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), configured.encode("utf-8"))


def create_admin_session_token(ttl_seconds: int = 86400) -> str:
    """Create an HMAC-SHA256 signed admin session token with expiration."""
    exp = int(time.time()) + ttl_seconds
    nonce = secrets.token_hex(8)
    payload = f"adm.{exp}.{nonce}"
    sig = hmac.new(_get_session_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_admin_session_token(token: Optional[str]) -> bool:
    """Verify signature and expiration of a signed admin session token."""
    if not token or not isinstance(token, str):
        return False
    parts = token.strip().split(".")
    if len(parts) != 4 or parts[0] != "adm":
        return False
    try:
        exp = int(parts[1])
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    payload = f"{parts[0]}.{parts[1]}.{parts[2]}"
    expected_sig = hmac.new(_get_session_signing_key(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_sig, parts[3])

def generate_secure_token() -> str:
    """สร้าง Magic Token ความยาว 32 bytes (URL safe) สำหรับล็อกอิน Dashboard"""
    return secrets.token_urlsafe(32)

def generate_numeric_pin(length: int = 6) -> str:
    """สร้างรหัสผ่านตัวเลข 6 หลักสำหรับเข้าสู่ระบบบน PC"""
    # เลข 6 หลัก 100000 - 999999
    return str(secrets.randbelow(900000) + 100000)

async def get_or_create_user(
    session: AsyncSession,
    user_id: str,
    display_name: Optional[str] = None,
    picture_url: Optional[str] = None
) -> Tuple[User, bool]:
    """
    ดึงข้อมูลผู้ใช้ หรือสร้างผู้ใช้ใหม่อัตโนมัติ (Zero-Friction Auto-Registration)
    คืนค่า (user, is_created)
    """
    if not user_id:
        raise ValueError("user_id is required")

    stmt = select(User).where(User.id == user_id)
    res = await session.execute(stmt)
    user = res.scalar_one_or_none()

    now = datetime.now(ZoneInfo(settings.TIMEZONE))
    is_admin = bool(settings.LINE_ADMIN_USER_ID and user_id == settings.LINE_ADMIN_USER_ID)
    is_created = False

    try:
        if user is None:
            user = User(
                id=user_id,
                display_name=display_name or "ผู้ใช้งาน",
                picture_url=picture_url or "",
                role="admin" if is_admin else "user",
                auth_token=generate_secure_token(),
                last_active_at=now
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            is_created = True
            logger.info(f"Auto-registered new user: {user.display_name} ({user.id}) [role={user.role}]")
        else:
            # อัปเดตข้อมูลล่าสุดถ้ามีการเปลี่ยนแปลง
            updated = False
            if display_name and user.display_name != display_name:
                user.display_name = display_name
                updated = True
            if picture_url and user.picture_url != picture_url:
                user.picture_url = picture_url
                updated = True
            if not user.auth_token:
                user.auth_token = generate_secure_token()
                updated = True
            if is_admin and user.role != "admin":
                user.role = "admin"
                updated = True

            user.last_active_at = now
            await session.commit()
            if updated:
                await session.refresh(user)

        return user, is_created
    except Exception as e:
        await session.rollback()
        raise e

async def get_user_by_token(session: AsyncSession, token: str) -> Optional[User]:
    """ค้นหาผู้ใช้จาก Magic Token"""
    if not token or not token.strip():
        return None
    stmt = select(User).where(User.auth_token == token.strip())
    res = await session.execute(stmt)
    return res.scalar_one_or_none()

async def get_user_by_id(session: AsyncSession, user_id: str) -> Optional[User]:
    """ค้นหาผู้ใช้จาก LINE User ID"""
    if not user_id:
        return None
    stmt = select(User).where(User.id == user_id)
    res = await session.execute(stmt)
    return res.scalar_one_or_none()

async def generate_pc_login_pin(session: AsyncSession, user_id: str, valid_minutes: int = 5) -> str:
    """
    สร้างรหัส OTP 6 หลักสำหรับเข้าสู่ระบบ PC มีอายุ 5 นาที
    """
    user, _ = await get_or_create_user(session, user_id=user_id)
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    expires_at = now + timedelta(minutes=valid_minutes)

    # Retry to avoid active PIN collisions across users
    pin = generate_numeric_pin()
    for _ in range(5):
        collision_stmt = select(User.id).where(
            and_(
                User.otp_code == pin,
                User.otp_expires_at >= now,
                User.id != user_id,
            )
        ).limit(1)
        if (await session.execute(collision_stmt)).scalar_one_or_none() is None:
            break
        pin = generate_numeric_pin()

    user.otp_code = pin
    user.otp_expires_at = expires_at
    if not user.auth_token:
        user.auth_token = generate_secure_token()

    await session.commit()
    logger.info(f"Generated PC login PIN for user {user.id} (valid for {valid_minutes}m)")
    return pin

async def verify_pc_login_pin(session: AsyncSession, pin: str) -> Optional[User]:
    """
    ตรวจสอบรหัส 6 หลัก หากถูกต้องจะคืนค่า User และลบรหัส OTP ทิ้งทันที (One-Time Use)
    """
    clean_pin = pin.strip() if pin else ""
    if not clean_pin or len(clean_pin) != 6:
        return None

    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)

    stmt = select(User).where(
        and_(
            User.otp_code == clean_pin,
            User.otp_expires_at >= now
        )
    )
    res = await session.execute(stmt)
    user = res.scalar_one_or_none()

    if user:
        # ล้าง OTP ทิ้งทันทีเพื่อความปลอดภัย
        user.otp_code = None
        user.otp_expires_at = None
        user.last_active_at = now
        if not user.auth_token:
            user.auth_token = generate_secure_token()
        await session.commit()
        await session.refresh(user)
        logger.info(f"Verified PC login PIN successfully for user {user.display_name} ({user.id})")
        return user

    return None
