import logging
from datetime import datetime, time
from zoneinfo import ZoneInfo
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from linebot.v3.messaging import FlexMessage

from app.config import settings
from app.database import AsyncSessionLocal
from app.services import expense_service, line_service

logger = logging.getLogger("money_tracker.scheduler")
scheduler = AsyncIOScheduler(timezone=ZoneInfo(settings.TIMEZONE))

async def send_weekly_summary_to_admin():
    """ส่ง Push Message สรุปการใช้จ่ายประจำสัปดาห์ไปยัง LINE Admin ทุกวันจันทร์ 8:00 น."""
    admin_id = settings.LINE_ADMIN_USER_ID
    if not admin_id:
        logger.warning("Cannot run weekly push: LINE_ADMIN_USER_ID is not configured.")
        return

    logger.info(f"Starting weekly summary push job for user: {admin_id}")
    try:
        async with AsyncSessionLocal() as session:
            weekly_data = await expense_service.get_weekly_summary(session, user_id=admin_id)
            dashboard_url = f"{settings.BASE_URL}/dashboard"
            flex_content = line_service.create_weekly_push_flex(weekly_data, dashboard_url)
            
            await line_service.push_message(
                to_user_id=admin_id,
                messages=[
                    FlexMessage(
                        alt_text="☀️ สรุปรายจ่ายสัปดาห์ที่ผ่านมา (จันทร์ 08:00 น.)",
                        contents=flex_content
                    )
                ]
            )
            logger.info("Successfully pushed weekly summary to LINE Admin.")
    except Exception as e:
        logger.error(f"Error executing weekly summary push: {e}", exc_info=True)

async def send_evening_nudge_to_admin():
    """ส่ง Push Message เตือนบันทึกรายจ่ายตอน 21:00 น. ทุกวัน"""
    if not settings.ENABLE_EVENING_NUDGE:
        logger.info("Evening nudge push skipped: ENABLE_EVENING_NUDGE is False.")
        return
    admin_id = settings.LINE_ADMIN_USER_ID
    if not admin_id:
        return
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    start_dt = datetime.combine(now.date(), time.min, tzinfo=tz)
    end_dt = datetime.combine(now.date(), time.max, tzinfo=tz)

    try:
        async with AsyncSessionLocal() as session:
            summary = await expense_service.get_summary(session, user_id=admin_id, start_date=start_dt, end_date=end_dt)
            expense = summary.get("total_expense", 0.0)
            count = summary.get("transaction_count", 0)
            dashboard_url = f"{settings.BASE_URL}/dashboard"

            msg_text = (
                f"🌙 เช็คอินยามค่ำ (21:00 น.)\n\n"
                f"วันนี้บันทึกไปแล้ว {count} รายการ (ยอดรวม ฿{expense:,.2f})\n"
                f"มีสลิปโอนเงินหรือรายจ่ายไหนตกหล่นที่ยังไม่ได้ส่งมั้ยครับ? ส่งรูปสลิปหรือพิมพ์บอกบอทได้เลยครับ!\n\n"
                f"🔗 ดูแดชบอร์ด: {dashboard_url}"
            )
            await line_service.push_message(
                to_user_id=admin_id,
                messages=[line_service.TextMessage(text=msg_text)]
            )
            logger.info("Successfully pushed evening nudge to LINE Admin.")
    except Exception as e:
        logger.error(f"Error in evening nudge push: {e}", exc_info=True)

async def check_line_quota_alert_job():
    """ตรวจสอบโควตา LINE Push Message เป็นระยะ และแจ้งเตือน Admin เมื่อใกล้เต็ม"""
    try:
        from app.services import alert_service
        async with AsyncSessionLocal() as session:
            await alert_service.check_and_notify_line_quota(session, force=True)
    except Exception as e:
        logger.error(f"Error in line quota watchdog job: {e}", exc_info=True)

def start_scheduler():
    """เริ่มต้น APScheduler และตั้งเวลาทำงาน"""
    try:
        # 1. ตั้งเวลารันทุกวันจันทร์ เวลา 08:00 น. (Weekly Summary)
        scheduler.add_job(
            send_weekly_summary_to_admin,
            trigger="cron",
            day_of_week="mon",
            hour=8,
            minute=0,
            id="weekly_summary_monday",
            replace_existing=True
        )
        # 2. ตั้งเวลาเตือนก่อนนอนทุกวัน เวลา 21:00 น. (Daily Evening Nudge) ถ้าเปิดใช้งาน
        if settings.ENABLE_EVENING_NUDGE:
            scheduler.add_job(
                send_evening_nudge_to_admin,
                trigger="cron",
                hour=21,
                minute=0,
                id="evening_nudge_daily",
                replace_existing=True
            )
            logger.info("Scheduler started: Weekly summary & Evening nudge active.")
        else:
            logger.info("Scheduler started: Weekly summary active (Evening nudge disabled).")

        # 3. ตรวจสอบโควตา LINE Push Message ทุก 2 ชั่วโมง (Read-only API, ไม่กินโควตา)
        scheduler.add_job(
            check_line_quota_alert_job,
            trigger="interval",
            hours=2,
            id="line_quota_watchdog",
            replace_existing=True
        )
        scheduler.start()
    except Exception as e:
        logger.error(f"Failed to start scheduler: {e}", exc_info=True)

_start_scheduler_fn = start_scheduler

def shutdown_scheduler():
    """ปิดการทำงานของ Scheduler"""
    if scheduler.running:
        scheduler.shutdown()
        logger.info("Scheduler shut down successfully.")

def get_scheduler_status() -> dict:
    """ดึงข้อมูลสถานะและคิวงานของ APScheduler"""
    jobs_info = []
    if scheduler.running:
        tz = ZoneInfo(settings.TIMEZONE)
        thai_day_map = {
            "mon": "จันทร์", "tue": "อังคาร", "wed": "พุธ", "thu": "พฤหัสบดี", "fri": "ศุกร์", "sat": "เสาร์", "sun": "อาทิตย์"
        }
        thai_month_abbr = [
            "", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
            "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."
        ]
        
        job_display_names = {
            "weekly_summary_monday": "สรุปรายจ่ายสัปดาห์ (Weekly Push)",
            "evening_nudge_daily": "เตือนเช็คอินก่อนนอน (Daily Nudge)",
            "bank_emails_poll": "ตรวจจับอีเมลแจ้งเตือนธนาคาร (IMAP)",
            "line_quota_watchdog": "เฝ้าระวังโควตา LINE Push (ทุก 2 ชม.)"
        }

        for job in scheduler.get_jobs():
            next_run_iso = job.next_run_time.isoformat() if job.next_run_time else None
            next_run_th = None
            if job.next_run_time:
                local_next = job.next_run_time.astimezone(tz)
                day_name = ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"][local_next.weekday()]
                month_name = thai_month_abbr[local_next.month]
                year_th = local_next.year + 543
                next_run_th = f"วัน{day_name}ที่ {local_next.day} {month_name} {year_th} เวลา {local_next.strftime('%H:%M น.')}"
            
            jobs_info.append({
                "id": job.id,
                "name": job_display_names.get(job.id, job.name or job.id),
                "next_run_time": next_run_iso,
                "next_run_formatted": next_run_th
            })
            
    return {
        "running": scheduler.running,
        "jobs": jobs_info
    }
