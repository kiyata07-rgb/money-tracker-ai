import asyncio
import contextvars
import logging
import time
from datetime import datetime
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

from linebot.v3.messaging import TextMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import AsyncSessionLocal
from app.models import SystemAlertState

logger = logging.getLogger("money_tracker.alerts")

_QUOTA_CHECK_COOLDOWN_SECONDS = 300.0
_last_quota_check_ts: float = 0.0
_in_alert_push: contextvars.ContextVar[bool] = contextvars.ContextVar("in_alert_push", default=False)
_background_tasks: set = set()


def parse_alert_thresholds(raw: str) -> List[int]:
    """Parse comma-separated percentage thresholds (e.g. '80,90,97') in ascending order."""
    thresholds: List[int] = []
    for part in (raw or "").split(","):
        cleaned = part.strip().rstrip("%")
        if not cleaned:
            continue
        try:
            val = int(cleaned)
            if 1 <= val <= 100:
                thresholds.append(val)
        except ValueError:
            continue
    return sorted(set(thresholds)) or [80, 90, 97]


def _build_quota_alert_message(
    used: int,
    limit: int,
    remaining: int,
    usage_pct: float,
    tier: int,
    reset_date_str: str,
    projected: int,
) -> str:
    """Format a concise Thai LINE push alert for LINE quota threshold crossings."""
    if tier >= 97:
        header = "🆘 วิกฤต! โควตา LINE Push ใกล้หมดแล้ว"
    elif tier >= 90:
        header = "🚨 ด่วน! โควตา LINE Push ใกล้เต็มขีดจำกัด"
    else:
        header = "⚠️ แจ้งเตือนโควตา LINE Push ใกล้เต็ม"

    return (
        f"{header}\n\n"
        f"• ใช้ไปแล้ว: {used:,} / {limit:,} ข้อความ ({usage_pct}%)\n"
        f"• คงเหลือ: {remaining:,} ข้อความ (เกณฑ์เตือน {tier}%+)\n"
        f"• คาดการณ์สิ้นเดือน: ~{projected:,} ข้อความ\n"
        f"• รีเซ็ตโควตาถัดไป: {reset_date_str}\n\n"
        f"💡 หมายเหตุ: ข้อความตอบกลับในห้องแชท (Reply Token) ยังใช้งานได้ฟรี 100% ไม่จำกัดจำนวนครับ"
    )


async def check_and_notify_line_quota(
    session: AsyncSession,
    force: bool = False,
) -> Dict[str, Any]:
    """Check LINE Push quota usage and send a deduplicated alert to LINE Admin if thresholds cross."""
    global _last_quota_check_ts

    if _in_alert_push.get():
        return {"checked": False, "reason": "reentrant_alert_push"}

    if not settings.LINE_CHANNEL_ACCESS_TOKEN or not settings.LINE_ADMIN_USER_ID:
        return {"checked": False, "reason": "line_not_configured"}

    now_monotonic = time.monotonic()
    if not force and (now_monotonic - _last_quota_check_ts) < _QUOTA_CHECK_COOLDOWN_SECONDS:
        return {"checked": False, "reason": "cooldown"}

    _last_quota_check_ts = now_monotonic

    from app.services import bot_health_service, line_service

    line_metrics = await bot_health_service.fetch_line_api_metrics()
    if not line_metrics.get("connected"):
        return {"checked": False, "reason": "line_api_unavailable", "error": line_metrics.get("error")}

    quota = line_metrics.get("quota") or {}
    used = int(quota.get("used") or 0)
    limit = int(quota.get("limit") or 300)
    remaining = int(quota.get("remaining") or 0)
    usage_pct = float(quota.get("usage_percent") or 0.0)
    reset_date_str = str(quota.get("reset_date_str") or "-")
    projected = int(quota.get("projected_month_end") or 0)

    thresholds = parse_alert_thresholds(settings.LINE_PUSH_ALERT_THRESHOLDS)
    crossed = [t for t in thresholds if usage_pct >= t]
    if not crossed:
        return {
            "checked": True,
            "alerted": False,
            "used": used,
            "limit": limit,
            "usage_percent": usage_pct,
        }

    highest_tier = max(crossed)
    tz = ZoneInfo(settings.TIMEZONE)
    now_dt = datetime.now(tz)
    alert_key = f"line_quota:{now_dt.strftime('%Y-%m')}"

    res = await session.execute(
        select(SystemAlertState).where(SystemAlertState.alert_key == alert_key).limit(1)
    )
    state = res.scalar_one_or_none()
    last_tier = 0
    if state and state.last_value:
        try:
            last_tier = int(state.last_value)
        except ValueError:
            last_tier = 0

    if highest_tier <= last_tier:
        return {
            "checked": True,
            "alerted": False,
            "reason": "already_notified_tier",
            "tier": highest_tier,
            "used": used,
            "limit": limit,
            "usage_percent": usage_pct,
        }

    if remaining <= 0:
        return {
            "checked": True,
            "alerted": False,
            "reason": "no_remaining_quota",
            "used": used,
            "limit": limit,
            "usage_percent": usage_pct,
        }

    # Reserve alert state before sending push to prevent duplicate concurrent alerts
    if state is None:
        state = SystemAlertState(
            alert_key=alert_key,
            status="notified",
            last_value=str(highest_tier),
            fail_count=0,
            last_alert_at=now_dt,
        )
        session.add(state)
    else:
        state.status = "notified"
        state.last_value = str(highest_tier)
        state.last_alert_at = now_dt
    await session.commit()

    msg_text = _build_quota_alert_message(
        used=used,
        limit=limit,
        remaining=remaining,
        usage_pct=usage_pct,
        tier=highest_tier,
        reset_date_str=reset_date_str,
        projected=projected,
    )

    token = _in_alert_push.set(True)
    try:
        await line_service.push_message(
            to_user_id=settings.LINE_ADMIN_USER_ID,
            messages=[TextMessage(text=msg_text)],
        )
    except Exception as e:
        logger.error(f"Failed sending LINE quota alert: {e}", exc_info=True)
        # Roll back tier marker so next run can retry
        state.last_value = str(last_tier)
        await session.commit()
        return {"checked": True, "alerted": False, "error": str(e)}
    finally:
        _in_alert_push.reset(token)

    logger.info(f"Sent LINE push quota alert to admin for tier {highest_tier}% ({used}/{limit})")
    return {
        "checked": True,
        "alerted": True,
        "tier": highest_tier,
        "used": used,
        "limit": limit,
        "usage_percent": usage_pct,
    }


async def _run_quota_check_isolated(force: bool = False) -> None:
    """Open an isolated DB session for background quota checks."""
    try:
        async with AsyncSessionLocal() as session:
            await check_and_notify_line_quota(session, force=force)
    except Exception as e:
        logger.debug(f"Background LINE quota check skipped: {e}")


def schedule_quota_check_after_push() -> None:
    """Schedule non-blocking LINE quota threshold check after a push message."""
    if _in_alert_push.get():
        return
    if not settings.LINE_CHANNEL_ACCESS_TOKEN or not settings.LINE_ADMIN_USER_ID:
        return
    if (time.monotonic() - _last_quota_check_ts) < _QUOTA_CHECK_COOLDOWN_SECONDS:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_run_quota_check_isolated(force=False))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
