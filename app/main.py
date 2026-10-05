import os
import logging
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from typing import Optional, List, Dict, Any

from fastapi import FastAPI, Request, Header, HTTPException, Depends, Query, status
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, desc

from starlette.middleware.gzip import GZipMiddleware

from linebot.v3.exceptions import InvalidSignatureError

from app.config import settings
from app.database import init_db, get_db, AsyncSessionLocal
from app.models import Transaction
from app.services import expense_service, line_service, scheduler_service

# Logging Setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("money_tracker.main")

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Initializing Money Tracker Bot & Dashboard...")
    await init_db()
    scheduler_service.start_scheduler()
    yield
    logger.info("Shutting down Money Tracker...")
    scheduler_service.shutdown_scheduler()

app = FastAPI(
    title="Money Tracker AI Bot & Dashboard",
    description="LINE Bot บันทึกรายรับ-รายจ่าย รองรับข้อความและสลิปโอนเงิน พร้อมเว็บ Dashboard และ Push แจ้งเตือน",
    version="1.0.0",
    lifespan=lifespan
)
# GZip compression for faster JSON transfers
app.add_middleware(GZipMiddleware, minimum_size=500)

# Mount Static Files
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.mount("/static/slips", StaticFiles(directory=settings.SLIP_STORAGE_DIR), name="slips")

# Templates
templates = Jinja2Templates(directory="app/templates")

# ========================================================
# Web Pages
# ========================================================

@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/dashboard")

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_view(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={"admin_user_id": settings.LINE_ADMIN_USER_ID}
    )

# ========================================================
# LINE Messaging API Webhook
# ========================================================

@app.post("/callback")
async def line_webhook(
    request: Request,
    x_line_signature: str = Header(None, alias="X-Line-Signature")
):
    """Webhook Endpoint สำหรับรับ Event จาก LINE Platform"""
    if not x_line_signature:
        raise HTTPException(status_code=400, detail="Missing X-Line-Signature")

    body_bytes = await request.body()
    body_str = body_bytes.decode("utf-8")

    try:
        events = line_service.parser.parse(body_str, x_line_signature)
    except InvalidSignatureError:
        logger.error("Invalid LINE signature")
        raise HTTPException(status_code=400, detail="Invalid signature")

    # กำหนด Base URL จาก Request Header เพื่อให้ส่ง Link Dashboard ใน LINE ได้ถูกต้อง
    base_url = str(request.base_url).rstrip("/")
    if "localhost" not in base_url and not base_url.startswith("https"):
        # สำหรับ reverse proxy หรือ tunnel
        forwarded_proto = request.headers.get("x-forwarded-proto", "https")
        forwarded_host = request.headers.get("x-forwarded-host", request.headers.get("host"))
        base_url = f"{forwarded_proto}://{forwarded_host}"

    async with AsyncSessionLocal() as session:
        for event in events:
            try:
                await line_service.handle_line_event(event, session, base_url)
            except Exception as e:
                logger.error(f"Error handling event {event}: {e}", exc_info=True)

    return "OK"

# ========================================================
# REST API Endpoints for Dashboard
# ========================================================

@app.get("/api/summary")
async def get_summary_api(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_db)
):
    """ดึงยอดสรุป KPI และข้อมูลสำหรับกราฟ"""
    tz = ZoneInfo(settings.TIMEZONE)
    start_dt = None
    end_dt = None

    if start_date:
        d = datetime.strptime(start_date, "%Y-%m-%d").date()
        start_dt = datetime.combine(d, time.min, tzinfo=tz)
    if end_date:
        d = datetime.strptime(end_date, "%Y-%m-%d").date()
        end_dt = datetime.combine(d, time.max, tzinfo=tz)

    summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=end_dt)

    # คำนวณแนวโน้มรายวัน (Daily Trend) สำหรับกราฟเส้น/แท่ง
    conditions = []
    if user_id:
        conditions.append(Transaction.user_id == user_id)
    if start_dt:
        conditions.append(Transaction.transaction_datetime >= start_dt)
    if end_dt:
        conditions.append(Transaction.transaction_datetime <= end_dt)

    where_clause = and_(*conditions) if conditions else True

    stmt = (
        select(
            func.date(Transaction.transaction_datetime).label("t_date"),
            Transaction.type,
            func.sum(Transaction.amount).label("amount")
        )
        .where(where_clause)
        .group_by("t_date", Transaction.type)
        .order_by("t_date")
    )
    rows = (await session.execute(stmt)).all()

    daily_dict: Dict[str, Dict[str, float]] = {}
    for r in rows:
        d_str = str(r[0])
        t_type = r[1]
        amt = float(r[2] or 0.0)
        if d_str not in daily_dict:
            daily_dict[d_str] = {"expense": 0.0, "income": 0.0}
        if t_type == "expense":
            daily_dict[d_str]["expense"] += amt
        elif t_type == "income":
            daily_dict[d_str]["income"] += amt

    daily_trend = []
    for d_str in sorted(daily_dict.keys()):
        daily_trend.append({
            "date": d_str,
            "expense": daily_dict[d_str]["expense"],
            "income": daily_dict[d_str]["income"]
        })

    summary["daily_trend"] = daily_trend
    return summary

@app.get("/api/transactions")
async def get_transactions_api(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    type: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(100),
    offset: int = Query(0),
    session: AsyncSession = Depends(get_db)
):
    """ดึงรายการธุรกรรม"""
    tz = ZoneInfo(settings.TIMEZONE)
    start_dt = None
    end_dt = None

    if start_date:
        d = datetime.strptime(start_date, "%Y-%m-%d").date()
        start_dt = datetime.combine(d, time.min, tzinfo=tz)
    if end_date:
        d = datetime.strptime(end_date, "%Y-%m-%d").date()
        end_dt = datetime.combine(d, time.max, tzinfo=tz)

    txs = await expense_service.get_transactions(
        session,
        limit=limit,
        offset=offset,
        tx_type=type,
        category=category,
        search=search,
        start_date=start_dt,
        end_date=end_dt
    )
    return {"transactions": [t.to_dict() for t in txs]}

@app.get("/api/dashboard-data")
async def get_dashboard_data_api(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    type: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(100),
    offset: int = Query(0),
    user_id: Optional[str] = Query(None),
    session: AsyncSession = Depends(get_db)
):
    """
    ดึงข้อมูล Dashboard ทั้งหมดแบบรวมศูนย์ใน Endpoint เดียว (Summary, Daily Trend, และ Transactions)
    เพื่อลด latency และตัด Network Round-trips
    """
    tz = ZoneInfo(settings.TIMEZONE)
    start_dt = None
    end_dt = None

    if start_date:
        d = datetime.strptime(start_date, "%Y-%m-%d").date()
        start_dt = datetime.combine(d, time.min, tzinfo=tz)
    if end_date:
        d = datetime.strptime(end_date, "%Y-%m-%d").date()
        end_dt = datetime.combine(d, time.max, tzinfo=tz)

    # 1. Summary
    summary = await expense_service.get_summary(session, user_id=user_id, start_date=start_dt, end_date=end_dt)

    # 2. Daily Trend
    trend_conditions = []
    if user_id:
        trend_conditions.append(Transaction.user_id == user_id)
    if start_dt:
        trend_conditions.append(Transaction.transaction_datetime >= start_dt)
    if end_dt:
        trend_conditions.append(Transaction.transaction_datetime <= end_dt)

    where_clause = and_(*trend_conditions) if trend_conditions else True

    trend_stmt = (
        select(
            func.date(Transaction.transaction_datetime).label("t_date"),
            Transaction.type,
            func.sum(Transaction.amount).label("amount")
        )
        .where(where_clause)
        .group_by("t_date", Transaction.type)
        .order_by("t_date")
    )
    trend_rows = (await session.execute(trend_stmt)).all()

    daily_dict: Dict[str, Dict[str, float]] = {}
    for r in trend_rows:
        d_str = str(r[0])
        t_type = r[1]
        amt = float(r[2] or 0.0)
        if d_str not in daily_dict:
            daily_dict[d_str] = {"expense": 0.0, "income": 0.0}
        if t_type == "expense":
            daily_dict[d_str]["expense"] += amt
        elif t_type == "income":
            daily_dict[d_str]["income"] += amt

    daily_trend = []
    for d_str in sorted(daily_dict.keys()):
        daily_trend.append({
            "date": d_str,
            "expense": daily_dict[d_str]["expense"],
            "income": daily_dict[d_str]["income"]
        })

    summary["daily_trend"] = daily_trend

    # 3. Transactions
    txs = await expense_service.get_transactions(
        session,
        user_id=user_id,
        limit=limit,
        offset=offset,
        tx_type=type,
        category=category,
        search=search,
        start_date=start_dt,
        end_date=end_dt
    )

    return {
        "summary": summary,
        "transactions": [t.to_dict() for t in txs]
    }

class CreateTransactionRequest(BaseModel):
    type: str = "income"  # 'income' or 'expense'
    category: str = "ยอดยกมา/เงินตั้งต้น"
    amount: float
    note: Optional[str] = "ยอดยกมาเริ่มต้น"
    payment_method: Optional[str] = "โอนเงิน"
    transaction_datetime: Optional[str] = None

@app.post("/api/transactions")
async def create_transaction_api(
    req: CreateTransactionRequest,
    session: AsyncSession = Depends(get_db)
):
    """สร้างรายการธุรกรรมใหม่จากหน้าเว็บ Dashboard"""
    tz = ZoneInfo(settings.TIMEZONE)
    dt = datetime.now(tz)
    if req.transaction_datetime:
        try:
            dt = datetime.fromisoformat(req.transaction_datetime)
        except Exception:
            pass

    tx_data = {
        "user_id": settings.LINE_ADMIN_USER_ID or "default_user",
        "type": req.type,
        "category": req.category,
        "amount": req.amount,
        "note": req.note,
        "payment_method": req.payment_method,
        "transaction_datetime": dt,
        "source": "manual"
    }
    tx = await expense_service.create_transaction(session, tx_data)
    return {"success": True, "transaction": tx.to_dict()}

class UpdateCategoryRequest(BaseModel):
    category: str

@app.patch("/api/transactions/{tx_id}/category")
async def update_category_api(
    tx_id: int,
    req: UpdateCategoryRequest,
    session: AsyncSession = Depends(get_db)
):
    """แก้ไขหมวดหมู่ของธุรกรรม"""
    updated = await expense_service.update_transaction_category(session, tx_id, req.category)
    if not updated:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"success": True, "transaction": updated.to_dict()}

@app.delete("/api/transactions/{tx_id}")
async def delete_transaction_api(
    tx_id: int,
    session: AsyncSession = Depends(get_db)
):
    """ลบรายการธุรกรรม"""
    deleted = await expense_service.delete_transaction(session, tx_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"success": True, "id": tx_id}

@app.post("/api/test-weekly-push")
async def trigger_test_weekly_push(request: Request):
    """ทดสอบยิง Push Message สรุปการใช้จ่ายเข้า LINE Admin ทันที"""
    admin_id = settings.LINE_ADMIN_USER_ID
    if not admin_id:
        raise HTTPException(status_code=400, detail="LINE_ADMIN_USER_ID is not set in .env")

    base_url = str(request.base_url).rstrip("/")
    if "localhost" not in base_url and not base_url.startswith("https"):
        forwarded_proto = request.headers.get("x-forwarded-proto", "https")
        forwarded_host = request.headers.get("x-forwarded-host", request.headers.get("host"))
        base_url = f"{forwarded_proto}://{forwarded_host}"

    try:
        async with AsyncSessionLocal() as session:
            weekly_data = await expense_service.get_weekly_summary(session, user_id=admin_id)
            dashboard_url = f"{base_url}/dashboard"
            flex_content = line_service.create_weekly_push_flex(weekly_data, dashboard_url)

            from linebot.v3.messaging import FlexMessage
            await line_service.push_message(
                to_user_id=admin_id,
                messages=[
                    FlexMessage(
                        alt_text="☀️ [ทดสอบ] สรุปรายจ่ายสัปดาห์ที่ผ่านมา",
                        contents=flex_content
                    )
                ]
            )
            return {"success": True, "message": f"Pushed weekly digest to {admin_id}"}
    except Exception as e:
        logger.error(f"Error testing push: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"success": False, "error": str(e)}
        )

@app.get("/api/health")
async def health_check():
    return {
        "status": "healthy",
        "app": "Money Tracker PRO",
        "database": "Supabase" if "postgresql" in settings.DATABASE_URL else "Local SQLite",
        "admin_id": settings.LINE_ADMIN_USER_ID[:6] + "..." if settings.LINE_ADMIN_USER_ID else "none"
    }
