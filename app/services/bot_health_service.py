import os
import sys
import time
import calendar
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Dict, Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from linebot.v3.messaging import Configuration, ApiClient, MessagingApi

from app.config import settings
from app.models import Transaction, Budget, SavingsGoal, RecurringBill
from app.services import scheduler_service, broadcaster

logger = logging.getLogger("money_tracker.bot_health")

# บันทึกเวลาที่เซิร์ฟเวอร์เริ่มทำงาน
_SERVER_START_TIME = time.time()

# In-memory cache สำหรับลดภาระการเรียก LINE Messaging API ซ้ำๆ (TTL 15 วินาที)
_HEALTH_CACHE: Optional[Dict[str, Any]] = None
_CACHE_TIMESTAMP: float = 0.0
CACHE_TTL_SECONDS = 15.0

THAI_MONTHS_ABBR = [
    "", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
    "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."
]

def format_uptime(seconds: int) -> str:
    """แปลงจำนวนวินาที uptime เป็นข้อความภาษาไทยที่อ่านง่าย"""
    days = seconds // 86400
    hours = (seconds % 86400) // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    
    parts = []
    if days > 0:
        parts.append(f"{days} วัน")
    if hours > 0:
        parts.append(f"{hours} ชั่วโมง")
    if minutes > 0:
        parts.append(f"{minutes} นาที")
    if not parts or secs > 0:
        parts.append(f"{secs} วินาที")
    return " ".join(parts[:3])

async def check_database_metrics(session: AsyncSession) -> Dict[str, Any]:
    """ตรวจสอบความเร็วและปริมาณข้อมูลในฐานข้อมูล"""
    t0 = time.time()
    try:
        t_count = (await session.execute(select(func.count(Transaction.id)))).scalar() or 0
        b_count = (await session.execute(select(func.count(Budget.id)))).scalar() or 0
        s_count = (await session.execute(select(func.count(SavingsGoal.id)))).scalar() or 0
        r_count = (await session.execute(select(func.count(RecurringBill.id)))).scalar() or 0
        latency_ms = round((time.time() - t0) * 1000, 2)
        
        is_postgres = "postgresql" in settings.DATABASE_URL
        db_type = "Supabase PostgreSQL (AWS Cloud)" if is_postgres else "Local SQLite (Disk)"
        
        # ขนาดไฟล์ Database (กรณี SQLite)
        db_file_size_kb = 0
        if not is_postgres and os.path.exists("money_tracker.db"):
            db_file_size_kb = round(os.path.getsize("money_tracker.db") / 1024, 1)
        
        # ตรวจสอบสลิปที่ถูกแคชไว้ใน Persistent Volume
        slip_count = 0
        slip_storage_path = settings.SLIP_STORAGE_DIR
        if os.path.exists(slip_storage_path):
            try:
                slip_count = len([f for f in os.listdir(slip_storage_path) if os.path.isfile(os.path.join(slip_storage_path, f))])
            except Exception:
                slip_count = 0

        return {
            "status": "connected",
            "type": db_type,
            "latency_ms": latency_ms,
            "db_size_kb": db_file_size_kb,
            "transactions_count": t_count,
            "budgets_count": b_count,
            "savings_count": s_count,
            "recurring_bills_count": r_count,
            "slips_cached_count": slip_count,
            "slip_storage_dir": slip_storage_path
        }
    except Exception as e:
        logger.error(f"Error checking database metrics: {e}")
        return {
            "status": "error",
            "type": "Unknown",
            "latency_ms": 0,
            "error": str(e)
        }

async def fetch_line_api_metrics() -> Dict[str, Any]:
    """ดึงข้อมูลสถานะบอท โควตา และประวัติการส่ง Push Message จาก LINE Messaging API"""
    if not settings.LINE_CHANNEL_ACCESS_TOKEN:
        return {
            "connected": False,
            "status_text": "ไม่ได้ตั้งค่า LINE Channel Access Token",
            "error": "LINE_CHANNEL_ACCESS_TOKEN is missing"
        }

    t0 = time.time()
    def _call():
        cfg = Configuration(access_token=settings.LINE_CHANNEL_ACCESS_TOKEN)
        with ApiClient(cfg) as api_client:
            client = MessagingApi(api_client)
            quota_resp = client.get_message_quota()
            consumption_resp = client.get_message_quota_consumption()
            bot_info_resp = client.get_bot_info()
            return quota_resp, consumption_resp, bot_info_resp

    try:
        import asyncio
        quota_resp, consumption_resp, bot_info_resp = await asyncio.to_thread(_call)
        latency_ms = round((time.time() - t0) * 1000, 1)

        # คำนวณวันและโควตา
        tz = ZoneInfo(settings.TIMEZONE)
        now = datetime.now(tz)
        _, days_in_month = calendar.monthrange(now.year, now.month)
        days_remaining = max(0, days_in_month - now.day)
        
        # วันที่รีเซ็ตโควตารอบถัดไป (วันที่ 1 ของเดือนหน้า)
        if now.month == 12:
            next_reset = datetime(now.year + 1, 1, 1, tzinfo=tz)
        else:
            next_reset = datetime(now.year, now.month + 1, 1, tzinfo=tz)
        
        reset_month_abbr = THAI_MONTHS_ABBR[next_reset.month]
        reset_year_th = next_reset.year + 543
        reset_date_str = f"1 {reset_month_abbr} {reset_year_th}"

        quota_type = getattr(quota_resp, "type", "limited")
        if hasattr(quota_type, "value"):
            quota_type_str = quota_type.value
        else:
            quota_type_str = str(quota_type)

        quota_limit = getattr(quota_resp, "value", 300) or 300
        used = getattr(consumption_resp, "total_usage", 0) or 0
        remaining = max(0, quota_limit - used)
        usage_pct = round((used / quota_limit) * 100, 1) if quota_limit > 0 else 0.0

        # ระดับสถานะความปลอดภัยของโควตา
        if used >= quota_limit:
            status_level = "exceeded"
            status_text = "เกินโควตา (Limit Exceeded)"
            badge_color = "rose"
        elif usage_pct >= 90:
            status_level = "critical"
            status_text = "วิกฤต (ใกล้หมดโควตา)"
            badge_color = "rose"
        elif usage_pct >= 70:
            status_level = "warning"
            status_text = "เฝ้าระวัง (ใช้ไปมากกว่า 70%)"
            badge_color = "amber"
        else:
            status_level = "safe"
            status_text = "ปลอดภัย (โควตาเพียงพอ)"
            badge_color = "emerald"

        # อัตราการใช้จ่ายเฉลี่ยต่อวัน และประมาณการสิ้นเดือน
        current_day = max(1, now.day)
        daily_avg = round(used / current_day, 1)
        projected_month_end = round(daily_avg * days_in_month)

        return {
            "connected": True,
            "latency_ms": latency_ms,
            "bot_info": {
                "display_name": getattr(bot_info_resp, "display_name", "LINE Bot"),
                "basic_id": getattr(bot_info_resp, "basic_id", "-"),
                "picture_url": getattr(bot_info_resp, "picture_url", ""),
                "chat_mode": getattr(bot_info_resp, "chat_mode", "bot"),
                "mark_as_read_mode": getattr(bot_info_resp, "mark_as_read_mode", "auto")
            },
            "admin_user_id": settings.LINE_ADMIN_USER_ID,
            "quota": {
                "type": quota_type_str,
                "limit": quota_limit,
                "used": used,
                "remaining": remaining,
                "usage_percent": usage_pct,
                "status_level": status_level,
                "status_text": status_text,
                "badge_color": badge_color,
                "daily_avg_usage": daily_avg,
                "projected_month_end": projected_month_end,
                "days_until_reset": days_remaining,
                "reset_date_str": reset_date_str
            }
        }
    except Exception as e:
        logger.error(f"Error fetching LINE API metrics: {e}")
        return {
            "connected": False,
            "status_text": "เชื่อมต่อ LINE API ไม่สำเร็จ",
            "error": str(e),
            "quota": {
                "limit": 300,
                "used": 0,
                "remaining": 300,
                "usage_percent": 0.0,
                "status_level": "unknown",
                "status_text": "ไม่สามารถดึงข้อมูลโควตาได้"
            }
        }

async def check_ai_engine_metrics() -> Dict[str, Any]:
    """ตรวจสอบสถานะของ Google Gemini AI Engine"""
    api_key_set = bool(settings.GEMINI_API_KEY)
    model_name = getattr(settings, "GEMINI_MODEL", "gemini-3.5-flash")
    
    if not api_key_set:
        return {
            "status": "unconfigured",
            "model": model_name,
            "status_text": "ไม่ได้ตั้งค่า GEMINI_API_KEY",
            "badge_color": "rose",
            "vision_active": False,
            "coach_active": False
        }

    # ทดสอบเรียก client แบบเบาๆ เพื่อประเมินสถานะ Quota
    t0 = time.time()
    try:
        from app.services import ai_service
        # เช็คว่า Client สตาร์ทได้
        client = ai_service.get_gemini_client()
        if not client:
            return {
                "status": "error",
                "model": model_name,
                "status_text": "ไม่สามารถเริ่มต้น Gemini Client ได้",
                "badge_color": "rose",
                "vision_active": False,
                "coach_active": False
            }
        
        # ทดสอบการสื่อสารแบบสั้นๆ หรือตรวจสอบโควตา
        try:
            # รัน ping query สั้นๆ เพื่อวัด Latency และ Quota
            resp = await ai_service.answer_financial_query("ping", {"total_expense": 0, "total_income": 0, "balance": 0})
            latency_ms = round((time.time() - t0) * 1000, 1)
            
            # ตรวจสอบว่าคำตอบเป็น Fallback หรือไม่ (เช่น ติดโควตา 429)
            if resp and "ขออภัยครับ ขณะนี้ระบบไม่สามารถวิเคราะห์ข้อมูล" in resp:
                return {
                    "status": "rate_limited",
                    "model": model_name,
                    "status_text": "ติดขีดจำกัดโควตาฟรี (429 Rate Limited - รอรีเซ็ตอัตโนมัติ)",
                    "badge_color": "amber",
                    "latency_ms": latency_ms,
                    "vision_active": True,
                    "coach_active": False,
                    "detail": "Gemini API เกินโควตาคำขอฟรีชั่วคราว ระบบ LINE Bot ยังสามารถบันทึกและตอบกลับคำสั่งพื้นฐานได้ตามปกติ"
                }

            return {
                "status": "ready",
                "model": model_name,
                "status_text": "พร้อมใช้งาน (Operational)",
                "badge_color": "emerald",
                "latency_ms": latency_ms,
                "vision_active": True,
                "coach_active": True
            }
        except Exception as query_err:
            latency_ms = round((time.time() - t0) * 1000, 1)
            err_str = str(query_err)
            if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                return {
                    "status": "rate_limited",
                    "model": model_name,
                    "status_text": "ติดขีดจำกัดโควตาฟรี (429 Rate Limited - จะรีเซ็ตอัตโนมัติ)",
                    "badge_color": "amber",
                    "latency_ms": latency_ms,
                    "vision_active": True,
                    "coach_active": False,
                    "detail": "Gemini API เกินโควตาคำขอฟรีชั่วคราว ระบบ LINE Bot ยังสามารถบันทึกและตอบกลับตามคำสั่งหลักได้ปกติ"
                }
            return {
                "status": "error",
                "model": model_name,
                "status_text": f"ข้อผิดพลาดจาก Gemini API: {err_str[:80]}",
                "badge_color": "amber",
                "latency_ms": latency_ms,
                "vision_active": False,
                "coach_active": False
            }
    except Exception as e:
        return {
            "status": "error",
            "model": model_name,
            "status_text": str(e),
            "badge_color": "rose",
            "vision_active": False,
            "coach_active": False
        }

async def get_bot_health_metrics(session: AsyncSession, force_refresh: bool = False) -> Dict[str, Any]:
    """
    รวบรวมข้อมูลสุขภาพบอททั้งหมดแบบครบวงจร
    มีระบบ In-memory Cache 15 วินาที เพื่อประสิทธิภาพสูงสุด
    """
    global _HEALTH_CACHE, _CACHE_TIMESTAMP
    now_ts = time.time()
    
    if not force_refresh and _HEALTH_CACHE is not None and (now_ts - _CACHE_TIMESTAMP < CACHE_TTL_SECONDS):
        # อัปเดตเฉพาะเวลาปัจจุบันและ Uptime ให้สดใหม่เสมอ
        uptime_sec = int(now_ts - _SERVER_START_TIME)
        _HEALTH_CACHE["system"]["uptime_seconds"] = uptime_sec
        _HEALTH_CACHE["system"]["uptime_formatted"] = format_uptime(uptime_sec)
        return _HEALTH_CACHE

    tz = ZoneInfo(settings.TIMEZONE)
    current_dt = datetime.now(tz)
    uptime_sec = int(now_ts - _SERVER_START_TIME)

    # 1. ข้อมูล LINE Messaging API & Push Quota
    line_metrics = await fetch_line_api_metrics()

    # 2. ข้อมูลฐานข้อมูลและการจัดเก็บสลิป
    db_metrics = await check_database_metrics(session)

    # 3. ข้อมูล Gemini AI Engine
    ai_metrics = await check_ai_engine_metrics()

    # 4. ข้อมูล APScheduler Background Tasks
    sched_status = scheduler_service.get_scheduler_status()

    # 5. ข้อมูลการเชื่อมต่อ Inbound & SSE
    sse_clients = broadcaster.get_subscriber_count()

    # 6. ประเมินสถานะโดยรวม (Overall System Health Grade)
    line_ok = line_metrics.get("connected", False)
    db_ok = db_metrics.get("status") == "connected"
    ai_ok = ai_metrics.get("status") in ["ready", "rate_limited"]

    if line_ok and db_ok and ai_metrics.get("status") == "ready":
        overall_status = "operational"
        overall_title = "ระบบทั้งหมดทำงานสมบูรณ์แบบ (All Systems Operational)"
        overall_badge = "emerald"
    elif line_ok and db_ok and ai_metrics.get("status") == "rate_limited":
        overall_status = "degraded"
        overall_title = "ระบบบอททำงานปกติ (AI ติด Rate Limit 429 ชั่วคราว)"
        overall_badge = "amber"
    else:
        overall_status = "needs_attention"
        overall_title = "ระบบต้องการการตรวจสอบ (Needs Attention)"
        overall_badge = "rose"

    result = {
        "overall": {
            "status": overall_status,
            "title": overall_title,
            "badge_color": overall_badge,
            "checked_at": current_dt.strftime("%H:%M:%S น."),
            "checked_at_full": current_dt.strftime("%d/%m/%Y %H:%M:%S น.")
        },
        "line_bot": line_metrics,
        "database": db_metrics,
        "ai_engine": ai_metrics,
        "scheduler": sched_status,
        "inbound_integrations": {
            "macrodroid_webhook_url": f"{settings.BASE_URL}/api/v1/bank-notification",
            "macrodroid_status": "พร้อมรับข้อมูลอัตโนมัติ (Active)",
            "email_sync_enabled": settings.ENABLE_EMAIL_SYNC,
            "email_sync_status": "เปิดใช้งาน" if settings.ENABLE_EMAIL_SYNC else "ปิดใช้งาน (Disabled)",
            "sse_active_subscribers": sse_clients
        },
        "system": {
            "uptime_seconds": uptime_sec,
            "uptime_formatted": format_uptime(uptime_sec),
            "python_version": sys.version.split()[0],
            "server_timezone": settings.TIMEZONE,
            "base_url": settings.BASE_URL
        }
    }

    _HEALTH_CACHE = result
    _CACHE_TIMESTAMP = now_ts
    return result

async def test_line_ping_direct() -> Dict[str, Any]:
    """ทดสอบส่ง Ping วัดความเร็วการเชื่อมต่อกับ LINE API เซิร์ฟเวอร์จริง"""
    t0 = time.time()
    try:
        def _call():
            cfg = Configuration(access_token=settings.LINE_CHANNEL_ACCESS_TOKEN)
            with ApiClient(cfg) as api_client:
                client = MessagingApi(api_client)
                info = client.get_bot_info()
                consumption = client.get_message_quota_consumption()
                return info, consumption

        import asyncio
        info, consumption = await asyncio.to_thread(_call)
        latency_ms = round((time.time() - t0) * 1000, 1)

        return {
            "success": True,
            "latency_ms": latency_ms,
            "display_name": getattr(info, "display_name", "LINE Bot"),
            "basic_id": getattr(info, "basic_id", ""),
            "total_usage": getattr(consumption, "total_usage", 0)
        }
    except Exception as e:
        return {
            "success": False,
            "latency_ms": round((time.time() - t0) * 1000, 1),
            "error": str(e)
        }
