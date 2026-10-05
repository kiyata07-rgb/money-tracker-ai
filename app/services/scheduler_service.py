import logging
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

def start_scheduler():
    """เริ่มต้น APScheduler และตั้งเวลาทำงาน"""
    try:
        # ตั้งเวลารันทุกวันจันทร์ เวลา 08:00 น.
        scheduler.add_job(
            send_weekly_summary_to_admin,
            trigger="cron",
            day_of_week="mon",
            hour=8,
            minute=0,
            id="weekly_summary_monday",
            replace_existing=True
        )
        scheduler.start()
        logger.info("Scheduler started: Weekly summary set for every Monday at 08:00 AM (Asia/Bangkok).")
    except Exception as e:
        logger.error(f"Failed to start scheduler: {e}", exc_info=True)

def shutdown_scheduler():
    """ปิดการทำงานของ Scheduler"""
    if scheduler.running:
        scheduler.shutdown()
        logger.info("Scheduler shut down successfully.")
