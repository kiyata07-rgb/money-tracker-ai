import os
import hmac
import time as time_pkg
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Optional, List, Dict, Any, Tuple

import re
from fastapi import FastAPI, Request, Header, HTTPException, Depends, Query, status, BackgroundTasks, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response, FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, and_, or_, desc, text

from starlette.middleware.gzip import GZipMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from linebot.v3.exceptions import InvalidSignatureError
from linebot.v3.webhooks import MessageEvent, ImageMessageContent

from app.config import settings
from app.database import init_db, get_db, AsyncSessionLocal
from app.models import Transaction, User
from app.services import expense_service, line_service, scheduler_service, ai_service, notification_service, broadcaster, bot_health_service, user_service, alert_service

# Logging Setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("money_tracker.main")

# Rate Limiter Setup
limiter = Limiter(key_func=get_remote_address, default_limits=["120/minute"])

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
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# GZip compression for faster JSON transfers
app.add_middleware(GZipMiddleware, minimum_size=500)

# Security Headers Middleware (OWASP API Security Best Practices)
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

# Static Asset Caching Middleware (7 days browser cache)
@app.middleware("http")
async def add_cache_control_header(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "public, max-age=604800, stale-while-revalidate=86400")
    return response

# ========================================================
# High-Performance In-Memory Cache (TTL 30s + Instant Invalidation)
# ========================================================
_dashboard_cache: Dict[str, Tuple[float, Any]] = {}
CACHE_TTL_SECONDS = 30.0

def get_cached_data(key: str) -> Optional[Any]:
    now = time_pkg.time()
    if key in _dashboard_cache:
        ts, val = _dashboard_cache[key]
        if now - ts < CACHE_TTL_SECONDS:
            return val
        del _dashboard_cache[key]
    return None

def set_cached_data(key: str, val: Any):
    if len(_dashboard_cache) > 200:
        _dashboard_cache.clear()
    _dashboard_cache[key] = (time_pkg.time(), val)

def invalidate_dashboard_cache():
    _dashboard_cache.clear()

broadcaster.register_cache_clear_callback(invalidate_dashboard_cache)

# ========================================================
# Slip Image Handler (Railway 5GB Volume -> LINE API fallback)
# ========================================================
@app.api_route("/static/slips/{filename}", methods=["GET", "HEAD"])
async def get_slip_image(filename: str, session: AsyncSession = Depends(get_db)):
    """ให้เข้าถึงภาพสลิปได้ตลอดเวลา รองรับทั้ง Railway 5GB Volume, app/static/slips และ LINE API on-demand"""
    # Security: ป้องกัน Path Traversal (CWE-22)
    if not filename or ".." in filename or "/" in filename or "\\" in filename or not re.match(r"^[a-zA-Z0-9_\-\.]+$", filename):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename pattern")

    # 1. เช็คจาก Railway persistent volume disk (/app/storage/slips)
    file_path = os.path.abspath(os.path.join(settings.SLIP_STORAGE_DIR, filename))
    base_slip_dir = os.path.abspath(settings.SLIP_STORAGE_DIR)
    if not file_path.startswith(base_slip_dir):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    if os.path.exists(file_path):
        return FileResponse(file_path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
    
    # 2. เช็คจาก app/static/slips
    alt_path = os.path.join("app", "static", "slips", filename)
    if os.path.exists(alt_path):
        return FileResponse(alt_path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})

    # 3. เช็คจาก Supabase slip_images table (กรณีมีไฟล์เก่าที่เคยบันทึกไว้)
    try:
        from app.models import SlipImage
        result = await session.execute(select(SlipImage).where(SlipImage.filename == filename))
        cached = result.scalar_one_or_none()
        if cached and cached.image_data:
            os.makedirs(settings.SLIP_STORAGE_DIR, exist_ok=True)
            with open(file_path, "wb") as f:
                f.write(cached.image_data)
            return Response(content=cached.image_data, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
    except Exception as e:
        logger.debug(f"Could not load slip from slip_images table: {e}")

    # 4. On-demand fetch จาก LINE Messaging API ผ่าน message_id
    match = re.match(r"slip_(\d+)_", filename)
    if match:
        msg_id = match.group(1)
        try:
            image_bytes = await line_service.download_line_image(msg_id)
            if image_bytes:
                # บันทึกเก็บไว้บน Railway 5GB Persistent Volume อย่างถาวร
                os.makedirs(settings.SLIP_STORAGE_DIR, exist_ok=True)
                with open(file_path, "wb") as f:
                    f.write(image_bytes)
                return Response(content=image_bytes, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
        except Exception as e:
            logger.warning(f"Could not fetch slip on demand from LINE for {filename}: {e}")

    raise HTTPException(status_code=404, detail="Slip image not found")

# Mount General Static Files
app.mount("/static", StaticFiles(directory="app/static"), name="static")

# Templates
templates = Jinja2Templates(directory="app/templates")

# ========================================================
# Dashboard Multi-User Authentication Context & Helpers
# ========================================================

def _extract_request_token(request: Request) -> Optional[str]:
    """Extract bearer/magic/cookie auth token from the incoming request."""
    token = request.query_params.get("token")
    if not token:
        auth_hdr = request.headers.get("authorization", "")
        if auth_hdr.startswith("Bearer "):
            token = auth_hdr.replace("Bearer ", "", 1).strip()
    if not token:
        token = request.headers.get("x-dashboard-token") or request.cookies.get("dashboard_token")
    return token.strip() if token and token.strip() else None


def _is_https_request(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"


def _set_auth_cookie(response: Response, token: str, request: Request) -> None:
    """Attach an HttpOnly session cookie so navigation/CSV/SSE endpoints stay authenticated."""
    response.set_cookie(
        key="dashboard_token",
        value=token,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        max_age=86400,
        path="/",
    )


def _resolve_base_url(request: Request) -> str:
    base_url = str(request.base_url).rstrip("/")
    if "localhost" not in base_url and "127.0.0.1" not in base_url and not base_url.startswith("https"):
        forwarded_proto = request.headers.get("x-forwarded-proto", "https")
        forwarded_host = request.headers.get("x-forwarded-host", request.headers.get("host"))
        if forwarded_host:
            base_url = f"{forwarded_proto}://{forwarded_host}"
    return base_url


def _parse_date_param(date_str: Optional[str], is_end: bool, tz: ZoneInfo) -> Optional[datetime]:
    """Parse YYYY-MM-DD query param into timezone-aware day boundary, raising HTTP 400 on invalid input."""
    if not date_str:
        return None
    try:
        d = datetime.strptime(date_str.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid date format '{date_str}', expected YYYY-MM-DD",
        )
    return datetime.combine(d, time.max if is_end else time.min, tzinfo=tz)


async def get_current_user_context(
    request: Request,
    session: AsyncSession = Depends(get_db)
) -> Optional[Dict[str, Any]]:
    """
    ตรวจจับสิทธิ์ผู้ใช้จาก:
    1. Query param: `?token=...`
    2. Header: `Authorization: Bearer <token>`
    3. Header: `x-dashboard-token` หรือ Cookie: `dashboard_token`
    4. Header: `x-dashboard-passcode` หรือ Cookie: `dashboard_passcode` (Admin Master Passcode)
    """
    token = _extract_request_token(request)
    passcode = request.headers.get("x-dashboard-passcode") or request.cookies.get("dashboard_passcode") or request.query_params.get("passcode")

    # 1. ตรวจสอบ Master Passcode (constant-time comparison)
    if user_service.verify_passcode_constant_time(passcode):
        return {
            "id": settings.LINE_ADMIN_USER_ID or "admin",
            "display_name": "ผู้ดูแลระบบ (Admin)",
            "picture_url": "",
            "role": "admin",
            "is_admin": True,
            "user_id": None
        }

    # 2. ตรวจสอบ Signed Admin Session Token
    if token and user_service.verify_admin_session_token(token):
        return {
            "id": settings.LINE_ADMIN_USER_ID or "admin",
            "display_name": "ผู้ดูแลระบบ (Admin)",
            "picture_url": "",
            "role": "admin",
            "is_admin": True,
            "user_id": None
        }

    # 3. ตรวจสอบ Magic Token ของ User
    if token:
        user = await user_service.get_user_by_token(session, token)
        if user:
            is_admin = bool(user.role == "admin" or (settings.LINE_ADMIN_USER_ID and user.id == settings.LINE_ADMIN_USER_ID))
            return {
                "id": user.id,
                "display_name": user.display_name or "ผู้ใช้งาน",
                "picture_url": user.picture_url or "",
                "role": "admin" if is_admin else "user",
                "is_admin": is_admin,
                "user_id": user.id
            }

    return None


async def require_auth_user(
    auth_ctx: Optional[Dict[str, Any]] = Depends(get_current_user_context)
) -> Dict[str, Any]:
    """Enforce authenticated access on protected API endpoints."""
    if not auth_ctx:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return auth_ctx


async def require_admin_user(
    auth_ctx: Dict[str, Any] = Depends(require_auth_user)
) -> Dict[str, Any]:
    """Enforce admin-only access on administrative endpoints."""
    if not auth_ctx.get("is_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return auth_ctx


def _resolve_read_user_id(auth_ctx: Dict[str, Any], requested_user_id: Optional[str] = None) -> Optional[str]:
    """Resolve user filter for read queries: non-admins are locked to own id; admins may filter or view all."""
    if not auth_ctx.get("is_admin"):
        return auth_ctx["id"]
    return requested_user_id or auth_ctx.get("user_id")


def _resolve_module_user_id(auth_ctx: Dict[str, Any], requested_user_id: Optional[str] = None) -> str:
    """Resolve user_id for user-scoped modules (budgets, goals, bills, wallets, wrapup)."""
    if not auth_ctx.get("is_admin"):
        return auth_ctx["id"]
    return requested_user_id or auth_ctx.get("id") or settings.LINE_ADMIN_USER_ID or "default_user"


def _resolve_ownership_scope(auth_ctx: Dict[str, Any]) -> Optional[str]:
    """Return user_id to enforce record ownership for non-admins, or None for admin override."""
    return None if auth_ctx.get("is_admin") else auth_ctx["id"]

# ========================================================
# Web Pages
# ========================================================

@app.get("/", include_in_schema=False)
async def root():
    return RedirectResponse(url="/dashboard")

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    icon_path = os.path.join("app", "static", "img", "profile_emblem.jpg")
    if os.path.exists(icon_path):
        return FileResponse(icon_path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800"})
    return Response(status_code=204)

@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard_view(
    request: Request,
    auth_ctx: Optional[Dict[str, Any]] = Depends(get_current_user_context)
):
    resp = templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={}
    )
    query_token = request.query_params.get("token")
    if query_token and auth_ctx:
        _set_auth_cookie(resp, query_token.strip(), request)
    return resp

@app.get("/report/monthly", response_class=HTMLResponse)
async def monthly_report_page(
    request: Request,
    month: Optional[str] = None,
    user_id: Optional[str] = None,
    auth_ctx: Optional[Dict[str, Any]] = Depends(get_current_user_context),
    session: AsyncSession = Depends(get_db)
):
    """หน้าเอกสารรายงานสรุปสถานะการเงินประจำเดือน พร้อมจัดพิมพ์ / บันทึกเป็น PDF"""
    if not auth_ctx:
        return HTMLResponse(
            content=(
                "<!DOCTYPE html><html lang='th'><head><meta charset='UTF-8'><title>ต้องเข้าสู่ระบบ</title></head>"
                "<body style='font-family:sans-serif;background:#0B0F17;color:#F8FAFC;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;'>"
                "<div style='background:#121929;border:1px solid #24324E;border-radius:16px;padding:32px;text-align:center;max-width:420px;'>"
                "<h2>🔐 กรุณาเข้าสู่ระบบก่อนดูรายงาน</h2>"
                "<p style='color:#94A3B8;'>เปิดรายงานผ่านปุ่มใน LINE หรือเข้าสู่ระบบบนหน้า Dashboard ก่อนครับ</p>"
                "<a href='/dashboard' style='display:inline-block;margin-top:12px;padding:10px 20px;background:#2563EB;color:#fff;text-decoration:none;border-radius:8px;'>ไปยังหน้า Dashboard</a>"
                "</div></body></html>"
            ),
            status_code=status.HTTP_401_UNAUTHORIZED
        )

    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    
    if month and len(month) == 7 and "-" in month:
        try:
            year, m = map(int, month.split("-"))
        except Exception:
            cur_cycle, _, _ = expense_service.get_current_cycle(now, settings.BILLING_CYCLE_DAY, tz)
            year, m = map(int, cur_cycle.split("-"))
    else:
        cur_cycle, _, _ = expense_service.get_current_cycle(now, settings.BILLING_CYCLE_DAY, tz)
        year, m = map(int, cur_cycle.split("-"))

    target_user_id = _resolve_module_user_id(auth_ctx, user_id)

    start_dt, end_dt = expense_service.get_cycle_range(year, m, settings.BILLING_CYCLE_DAY, tz)

    wrapup = await expense_service.get_monthly_wrapup(session, target_user_id, year, m)
    summary = await expense_service.get_summary(session, user_id=target_user_id, start_date=start_dt, end_date=end_dt)
    transactions = await expense_service.get_transactions(session, user_id=target_user_id, start_date=start_dt, end_date=end_dt, limit=500)

    thai_months = [
        "", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
        "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."
    ]
    available_months = []
    for i in range(6):
        cur_dt = now - timedelta(days=i * 28)
        val = cur_dt.strftime("%Y-%m")
        label = f"{thai_months[cur_dt.month]} {cur_dt.year + 543}"
        if (val, label) not in available_months:
            available_months.append((val, label))

    current_date_str = f"{now.day} {thai_months[now.month]} {now.year + 543}, {now.strftime('%H:%M')} น."

    resp = templates.TemplateResponse(
        request=request,
        name="monthly_report.html",
        context={
            "wrapup": wrapup,
            "category_breakdown": summary.get("category_breakdown", []),
            "transactions": transactions,
            "available_months": available_months,
            "current_date_str": current_date_str,
            "user_id": target_user_id
        }
    )
    query_token = request.query_params.get("token")
    if query_token:
        _set_auth_cookie(resp, query_token.strip(), request)
    return resp

@app.get("/api/v1/reports/monthly-wrapup")
async def get_monthly_wrapup_api(
    month: Optional[str] = None,
    user_id: Optional[str] = None,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """API ดึงข้อมูลสรุปปิดงบประจำเดือน"""
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    if month and len(month) == 7 and "-" in month:
        try:
            year, m = map(int, month.split("-"))
        except Exception:
            cur_cycle, _, _ = expense_service.get_current_cycle(now, settings.BILLING_CYCLE_DAY, tz)
            year, m = map(int, cur_cycle.split("-"))
    else:
        cur_cycle, _, _ = expense_service.get_current_cycle(now, settings.BILLING_CYCLE_DAY, tz)
        year, m = map(int, cur_cycle.split("-"))

    target_user_id = _resolve_module_user_id(auth_ctx, user_id)

    wrapup = await expense_service.get_monthly_wrapup(session, target_user_id, year, m)
    return {"success": True, "data": wrapup}


@app.get("/profile-images", response_class=HTMLResponse)
async def profile_images_page():
    html = """<!DOCTYPE html>
<html lang="th">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>รูปโปรไฟล์บอท | Money Tracker PRO</title>
    <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;600;700&family=Prompt:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <style>
        body {
            margin: 0;
            padding: 40px 20px;
            background: #0B0F17;
            color: #F8FAFC;
            font-family: 'Prompt', 'Plus Jakarta Sans', sans-serif;
            display: flex;
            flex-direction: column;
            align-items: center;
        }
        h1 { font-size: 28px; margin-bottom: 8px; color: #FFFFFF; text-align: center; }
        p.sub { color: #94A3B8; margin-top: 0; margin-bottom: 32px; text-align: center; }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
            gap: 24px;
            max-width: 800px;
            width: 100%;
        }
        .card {
            background: #121929;
            border: 1px solid #24324E;
            border-radius: 24px;
            padding: 30px 24px;
            display: flex;
            flex-direction: column;
            align-items: center;
            box-shadow: 0 10px 30px rgba(0,0,0,0.4);
        }
        .avatar-wrap {
            width: 220px;
            height: 220px;
            border-radius: 50%;
            overflow: hidden;
            box-shadow: 0 8px 24px rgba(0,0,0,0.6);
            border: 4px solid #24324E;
            margin-bottom: 20px;
        }
        .avatar-wrap img {
            width: 100%;
            height: 100%;
            object-fit: cover;
            display: block;
        }
        h2 { font-size: 20px; margin: 0 0 8px 0; color: #F8FAFC; text-align: center; }
        p.desc { font-size: 14px; color: #94A3B8; text-align: center; line-height: 1.5; margin-bottom: 24px; }
        .btn {
            display: inline-flex;
            align-items: center;
            justify-content: center;
            background: #2563EB;
            color: white;
            text-decoration: none;
            padding: 12px 28px;
            border-radius: 12px;
            font-weight: 600;
            font-size: 15px;
            transition: 0.2s;
        }
        .btn:hover { background: #1D4ED8; }
        .btn.mascot { background: #059669; }
        .btn.mascot:hover { background: #047857; }
    </style>
</head>
<body>
    <h1>🎨 เลือกรูปโปรไฟล์ LINE Bot</h1>
    <p class="sub">บันทึกรูปและนำไปตั้งค่าที่ LINE Official Account Manager ได้ทันที</p>
    <div class="grid">
        <div class="card">
            <div class="avatar-wrap" style="border-color: #3B82F6;">
                <img src="/static/img/profile_emblem.jpg" alt="FinTech Growth Emblem">
            </div>
            <h2>แบบที่ 1: FinTech Growth Emblem</h2>
            <p class="desc">เหรียญทองคำมรกต 3D และกราฟทะยานขึ้น สไตล์พรีเมียม ทางการ น่าเชื่อถือสูง</p>
            <a href="/static/img/profile_emblem.jpg" download="profile_emblem.jpg" class="btn">⬇️ ดาวน์โหลดรูปที่ 1</a>
        </div>
        <div class="card">
            <div class="avatar-wrap" style="border-color: #10B981;">
                <img src="/static/img/profile_mascot.jpg" alt="AI Finance Companion">
            </div>
            <h2>แบบที่ 2: AI Finance Companion</h2>
            <p class="desc">หุ่นยนต์ AI ผู้ช่วยอัจฉริยะ ยิ้มแย้มสดใส ถือเหรียญทอง เป็นมิตร ชวนบันทึกเงินทุกวัน</p>
            <a href="/static/img/profile_mascot.jpg" download="profile_mascot.jpg" class="btn mascot">⬇️ ดาวน์โหลดรูปที่ 2</a>
        </div>
    </div>
</body>
</html>"""
    return HTMLResponse(content=html)


# ========================================================
# LINE Messaging API Webhook
# ========================================================

@app.post("/callback")
@limiter.limit("60/minute")
async def line_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_line_signature: str = Header(None, alias="X-Line-Signature")
):
    """Webhook Endpoint สำหรับรับ Event จาก LINE Platform (Fast 200 OK + Async Event Processing)"""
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
        forwarded_proto = request.headers.get("x-forwarded-proto", "https")
        forwarded_host = request.headers.get("x-forwarded-host", request.headers.get("host"))
        base_url = f"{forwarded_proto}://{forwarded_host}"

    async def _process_events(evs: list, b_url: str):
        async with AsyncSessionLocal() as session:
            # จัดกลุ่ม Image Events แยกตาม user_id เพื่อประมวลผลแบบ Batch ขนานกัน
            image_events_by_user: Dict[str, list] = {}
            other_events = []

            for event in evs:
                if isinstance(event, MessageEvent) and isinstance(event.message, ImageMessageContent):
                    uid = getattr(event.source, "user_id", "unknown_user")
                    image_events_by_user.setdefault(uid, []).append(event)
                else:
                    other_events.append(event)

            # ประมวลผล Image Events
            for uid, img_evs in image_events_by_user.items():
                if len(img_evs) > 1:
                    try:
                        await line_service.handle_batch_image_events(img_evs, session, b_url)
                    except Exception as e:
                        logger.error(f"Error handling batch image events for {uid}: {e}", exc_info=True)
                elif len(img_evs) == 1:
                    try:
                        await line_service.handle_line_event(img_evs[0], session, b_url)
                    except Exception as e:
                        logger.error(f"Error handling single image event for {uid}: {e}", exc_info=True)

            # ประมวลผล Event อื่นๆ (ข้อความ, เสียง, postback, follow ฯลฯ)
            for event in other_events:
                try:
                    await line_service.handle_line_event(event, session, b_url)
                except Exception as e:
                    logger.error(f"Error handling event {event}: {e}", exc_info=True)
        invalidate_dashboard_cache()

    background_tasks.add_task(_process_events, events, base_url)
    return Response(content="OK", media_type="text/plain")

def build_continuous_daily_trend(
    rows: List[Any],
    start_dt: Optional[datetime],
    end_dt: Optional[datetime],
    tz: ZoneInfo
) -> List[Dict[str, Any]]:
    """คำนวณสถิติรายวันแบบต่อเนื่องทุกวัน (Continuous Timeline) โดยปรับ Timezone กรุงเทพฯ ป้องกันวันที่กระโดด"""
    daily_dict: Dict[str, Dict[str, float]] = {}
    for r in rows:
        raw_dt, t_type, amt = r[0], r[1], float(r[2] or 0.0)
        if raw_dt is None:
            continue
        if hasattr(raw_dt, "tzinfo") and raw_dt.tzinfo:
            dt = raw_dt.astimezone(tz)
        elif hasattr(raw_dt, "strftime"):
            dt = raw_dt.replace(tzinfo=tz)
        else:
            try:
                dt = datetime.strptime(str(raw_dt)[:10], "%Y-%m-%d").replace(tzinfo=tz)
            except Exception:
                continue
        d_str = dt.strftime("%Y-%m-%d")
        if d_str not in daily_dict:
            daily_dict[d_str] = {"expense": 0.0, "income": 0.0}
        if t_type == "expense":
            daily_dict[d_str]["expense"] += amt
        elif t_type == "income":
            daily_dict[d_str]["income"] += amt

    # สร้างชุดวันที่ต่อเนื่องครบทุกวันตามช่วงปฏิทินที่เลือก
    s_date = start_dt.date() if start_dt else None
    e_date = end_dt.date() if end_dt else None

    if s_date and e_date and s_date <= e_date:
        cur = s_date
        date_keys = []
        while cur <= e_date:
            date_keys.append(cur.strftime("%Y-%m-%d"))
            cur += timedelta(days=1)
    elif daily_dict:
        date_keys = sorted(daily_dict.keys())
    else:
        date_keys = []

    daily_trend = []
    running_balance = 0.0
    for d_str in date_keys:
        val = daily_dict.get(d_str, {"expense": 0.0, "income": 0.0})
        exp = round(val["expense"], 2)
        inc = round(val["income"], 2)
        daily_net = round(inc - exp, 2)
        running_balance = round(running_balance + daily_net, 2)
        daily_trend.append({
            "date": d_str,
            "expense": exp,
            "income": inc,
            "net": daily_net,
            "balance": running_balance
        })
    return daily_trend


async def _query_daily_trend(
    session: AsyncSession,
    effective_user_id: Optional[str],
    start_dt: Optional[datetime],
    end_dt: Optional[datetime],
    tz: ZoneInfo,
) -> List[Dict[str, Any]]:
    """Query daily expense/income trend rows excluding internal wallet transfers."""
    conditions = [
        or_(Transaction.category.is_(None), Transaction.category.not_in(expense_service.TRANSFER_CATEGORIES))
    ]
    if effective_user_id:
        conditions.append(Transaction.user_id == effective_user_id)
    if start_dt:
        conditions.append(Transaction.transaction_datetime >= start_dt)
    if end_dt:
        conditions.append(Transaction.transaction_datetime <= end_dt)

    stmt = (
        select(
            Transaction.transaction_datetime,
            Transaction.type,
            Transaction.amount,
        )
        .where(and_(*conditions))
        .order_by(Transaction.transaction_datetime)
    )
    rows = (await session.execute(stmt)).all()
    return build_continuous_daily_trend(rows, start_dt, end_dt, tz)

# ========================================================
# REST API Endpoints for Dashboard
# ========================================================

@app.get("/api/summary")
async def get_summary_api(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """ดึงยอดสรุป KPI และข้อมูลสำหรับกราฟ"""
    effective_user_id = _resolve_read_user_id(auth_ctx, user_id)

    cache_key = f"sum:{start_date}:{end_date}:{effective_user_id}"
    cached_payload = get_cached_data(cache_key)
    if cached_payload is not None:
        return cached_payload

    tz = ZoneInfo(settings.TIMEZONE)
    start_dt = _parse_date_param(start_date, False, tz)
    end_dt = _parse_date_param(end_date, True, tz)

    summary = await expense_service.get_summary(session, user_id=effective_user_id, start_date=start_dt, end_date=end_dt)
    summary["daily_trend"] = await _query_daily_trend(session, effective_user_id, start_dt, end_dt, tz)
    set_cached_data(cache_key, summary)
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
    user_id: Optional[str] = Query(None),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """ดึงรายการธุรกรรม"""
    effective_user_id = _resolve_read_user_id(auth_ctx, user_id)

    tz = ZoneInfo(settings.TIMEZONE)
    start_dt = _parse_date_param(start_date, False, tz)
    end_dt = _parse_date_param(end_date, True, tz)

    txs = await expense_service.get_transactions(
        session,
        user_id=effective_user_id,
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
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """
    ดึงข้อมูล Dashboard ทั้งหมดแบบรวมศูนย์ใน Endpoint เดียว (Summary, Daily Trend, และ Transactions)
    พร้อม In-Memory Cache โดยใช้ Request DB Session ร่วมกันอย่างปลอดภัย
    """
    effective_user_id = _resolve_read_user_id(auth_ctx, user_id)
    module_user = _resolve_module_user_id(auth_ctx, user_id)

    cache_key = f"dash:{start_date}:{end_date}:{type}:{category}:{search}:{limit}:{offset}:{effective_user_id}:{module_user}"
    cached_payload = get_cached_data(cache_key)
    if cached_payload is not None:
        return cached_payload

    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    cur_cycle, c_start, c_end = expense_service.get_current_cycle(now, settings.BILLING_CYCLE_DAY, tz)

    if start_date:
        start_dt = _parse_date_param(start_date, False, tz)
        cycle_month, _, _ = expense_service.get_cycle_for_date(start_dt, settings.BILLING_CYCLE_DAY)
        month_year = cycle_month
    else:
        month_year = cur_cycle
        start_dt = c_start

    if end_date:
        end_dt = _parse_date_param(end_date, True, tz)
    else:
        end_dt = datetime.combine(now.date(), time.max, tzinfo=tz)

    summary = await expense_service.get_summary(session, user_id=effective_user_id, start_date=start_dt, end_date=end_dt)
    summary["daily_trend"] = await _query_daily_trend(session, effective_user_id, start_dt, end_dt, tz)

    txs = await expense_service.get_transactions(
        session,
        user_id=effective_user_id,
        limit=limit,
        offset=offset,
        tx_type=type,
        category=category,
        search=search,
        start_date=start_dt,
        end_date=end_dt
    )

    budget_status = await expense_service.get_budget_status(session, module_user, month_year)
    weekly_budget_status = await expense_service.get_weekly_budget_status(session, module_user, current_time=now)
    savings_goals = await expense_service.get_savings_goals(session, module_user)
    recurring_bills = await expense_service.get_recurring_bills(session, module_user)
    no_spend_stats = await expense_service.get_no_spend_stats(session, module_user, month_year)
    wallet_balances = await expense_service.get_wallet_balances(session, effective_user_id)

    # 5. Smart AI Financial Advice
    total_exp = summary.get("total_expense", 0.0)
    top_cat = summary.get("category_breakdown", [{}])[0] if summary.get("category_breakdown") else {}
    top_cat_name = top_cat.get("category", "ทั่วไป")
    top_cat_amt = top_cat.get("amount", 0.0)
    top_cat_pct = top_cat.get("percentage", 0.0)

    advice_items = []
    if total_exp > 0 and top_cat_amt > 0:
        advice_items.append(f"หมวดที่ใช้จ่ายสูงสุดคือ **{top_cat_name}** จำนวน ฿{top_cat_amt:,.2f} ({top_cat_pct}% ของรายจ่ายทั้งหมด)")
    if budget_status.get("percentage_used", 0) > 80:
        advice_items.append(f"⚠️ ใช้งบประมาณเดือนนี้ไปแล้ว **{budget_status.get('percentage_used')}%** เหลือให้ใช้ได้อีก ฿{budget_status.get('remaining_amount', 0):,.2f}")
    else:
        advice_items.append(f"✅ คุมงบได้ยอดเยี่ยม ใช้งบไปเพียง **{budget_status.get('percentage_used')}%** ยังเหลือสภาพคล่องอีก ฿{budget_status.get('remaining_amount', 0):,.2f}")
    
    if no_spend_stats.get("no_spend_days", 0) > 0:
        advice_items.append(f"🎯 เยี่ยมมาก! มีวันประหยัดไม่ใช้เงินเลย (No-Spend Days) สะสมแล้ว **{no_spend_stats.get('no_spend_days')} วัน** ในเดือนนี้")
    else:
        advice_items.append("💡 เคล็ดลับ: ลองตั้งเป้าหมาย 'No-Spend Day' สัปดาห์ละ 1-2 วัน จะช่วยประหยัดเงินได้เฉลี่ย 15-20% ต่อเดือน")

    response_payload = {
        "summary": summary,
        "transactions": [t.to_dict() for t in txs],
        "budget": budget_status,
        "weekly_budget": weekly_budget_status,
        "savings_goals": savings_goals,
        "recurring_bills": recurring_bills,
        "no_spend_stats": no_spend_stats,
        "wallets": wallet_balances,
        "ai_advice": advice_items,
        "billing_cycle": {
            "cycle_day": settings.BILLING_CYCLE_DAY,
            "current_cycle": cur_cycle,
            "start_date": c_start.strftime("%Y-%m-%d"),
            "end_date": c_end.strftime("%Y-%m-%d"),
            "period_text": expense_service.format_cycle_period(c_start, c_end)
        }
    }
    set_cached_data(cache_key, response_payload)
    return response_payload

# ========================================================
# Real-Time SSE Stream Endpoint
# ========================================================

@app.get("/api/stream-updates")
async def stream_dashboard_updates(
    request: Request,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user)
):
    """Server-Sent Events (SSE) สำหรับอัปเดตหน้า Dashboard แบบ Real-Time (แยกตามสิทธิ์ผู้ใช้)"""
    import json
    queue = broadcaster.subscribe_dashboard(
        user_id=auth_ctx["id"],
        is_admin=bool(auth_ctx.get("is_admin"))
    )

    async def event_generator():
        try:
            yield f"data: {json.dumps({'event': 'connected'})}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            broadcaster.unsubscribe_dashboard(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )

# ========================================================
# CSV Export Endpoint
# ========================================================

@app.get("/api/export-csv")
async def export_csv_api(
    start_date: Optional[str] = Query(None),
    end_date: Optional[str] = Query(None),
    type: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """ดาวน์โหลดข้อมูลรายรับ-รายจ่ายเป็นไฟล์ CSV (UTF-8 BOM ภาษาไทยสำหรับ Excel 100%)"""
    effective_user_id = _resolve_read_user_id(auth_ctx, user_id)
    tz = ZoneInfo(settings.TIMEZONE)
    start_dt = _parse_date_param(start_date, is_end=False, tz=tz)
    end_dt = _parse_date_param(end_date, is_end=True, tz=tz)

    txs = await expense_service.get_transactions(
        session,
        user_id=effective_user_id,
        limit=5000,
        offset=0,
        tx_type=type,
        category=category,
        search=search,
        start_date=start_dt,
        end_date=end_dt
    )
    csv_text = expense_service.generate_transactions_csv(txs)
    filename = f"money_tracker_export_{datetime.now(tz).strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_text.encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

# ========================================================
# Pydantic Request Models
# ========================================================

class BudgetUpdateRequest(BaseModel):
    monthly_limit: Optional[float] = None
    weekly_limit: Optional[float] = None
    category: Optional[str] = None
    month_year: Optional[str] = None
    week_key: Optional[str] = None
    period_type: Optional[str] = "monthly"

class SavingsGoalCreateRequest(BaseModel):
    name: str
    target_amount: float
    current_amount: Optional[float] = 0.0
    target_date: Optional[str] = None
    note: Optional[str] = ""

class SavingsDepositRequest(BaseModel):
    goal_name: str
    amount: float

class RecurringBillCreateRequest(BaseModel):
    name: str
    amount: float
    category: Optional[str] = "บิล/สาธารณูปโภค"
    due_day: Optional[int] = 1
    note: Optional[str] = ""

# ========================================================
# Budgets API
# ========================================================

@app.get("/api/budgets")
async def get_budget_api(
    month_year: Optional[str] = Query(None),
    week_key: Optional[str] = Query(None),
    period_type: Optional[str] = Query("all"),
    user_id: Optional[str] = Query(None),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    my = month_year or now.strftime("%Y-%m")
    uid = _resolve_module_user_id(auth_ctx, user_id)

    monthly_status = await expense_service.get_budget_status(session, uid, my)
    weekly_status = await expense_service.get_weekly_budget_status(session, uid, week_key, current_time=now)

    if period_type == "weekly":
        return weekly_status
    elif period_type == "monthly":
        return monthly_status
    return {
        "monthly": monthly_status,
        "weekly": weekly_status
    }

@app.post("/api/budgets")
async def set_budget_api(
    req: BudgetUpdateRequest,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    my = req.month_year or now.strftime("%Y-%m")
    uid = _resolve_module_user_id(auth_ctx)

    if req.monthly_limit is not None and req.monthly_limit >= 0:
        await expense_service.set_monthly_budget(session, uid, my, req.monthly_limit, req.category)

    if req.weekly_limit is not None and req.weekly_limit >= 0:
        wk = req.week_key
        if not wk:
            wk, _, _ = expense_service.get_current_week_range(now, tz)
        await expense_service.set_weekly_budget(session, uid, wk, req.weekly_limit, req.category)

    monthly_status = await expense_service.get_budget_status(session, uid, my)
    weekly_status = await expense_service.get_weekly_budget_status(session, uid, req.week_key, current_time=now)
    invalidate_dashboard_cache()
    return {
        "success": True,
        "budget": monthly_status,
        "weekly_budget": weekly_status
    }

# ========================================================
# Thai Tax Planning API
# ========================================================

@app.get("/api/tax/download-plan")
async def download_tax_plan(
    auth_ctx: Dict[str, Any] = Depends(require_auth_user)
):
    """ดาวน์โหลดไฟล์ Excel แผนการพัฒนาระบบคำนวณภาษีและแบบจำลองภาษีเงินได้บุคคลธรรมดา (ภ.ง.ด. 90/91)"""
    file_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "downloads", "thai_tax_planning_money_tracker.xlsx")
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Tax planning excel file not found")
    return FileResponse(
        path=file_path,
        filename="thai_tax_planning_money_tracker.xlsx",
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )

# ========================================================
# Savings Goals API
# ========================================================

@app.get("/api/savings-goals")
async def get_savings_goals_api(
    user_id: Optional[str] = Query(None),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    uid = _resolve_module_user_id(auth_ctx, user_id)
    goals = await expense_service.get_savings_goals(session, uid)
    return {"goals": goals}

@app.post("/api/savings-goals")
async def create_savings_goal_api(
    req: SavingsGoalCreateRequest,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    uid = _resolve_module_user_id(auth_ctx)
    goal = await expense_service.create_savings_goal(
        session, uid, req.name, req.target_amount, req.current_amount or 0.0, req.target_date, req.note
    )
    invalidate_dashboard_cache()
    return {"success": True, "goal": goal.to_dict()}

@app.post("/api/savings-goals/deposit")
async def deposit_savings_goal_api(
    req: SavingsDepositRequest,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    uid = _resolve_module_user_id(auth_ctx)
    goal = await expense_service.deposit_to_savings_goal(
        session, uid, req.goal_name, req.amount
    )
    if not goal:
        raise HTTPException(status_code=404, detail="ไม่พบเป้าหมายการออมเงินที่ระบุ")
    invalidate_dashboard_cache()
    return {"success": True, "goal": goal.to_dict()}

# ========================================================
# Wallets & Fund Transfer API (กระเป๋าเงินสด & บัญชีธนาคาร)
# ========================================================

class WalletTransferRequest(BaseModel):
    amount: float
    from_wallet: str = "bank"  # 'bank' หรือ 'cash'
    to_wallet: str = "cash"    # 'cash' หรือ 'bank'
    note: Optional[str] = None
    transaction_datetime: Optional[str] = None

@app.get("/api/wallets/balance")
async def get_wallets_balance_api(
    user_id: Optional[str] = Query(None),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """ดึงยอดเงินคงเหลือแยกกระเป๋า (เงินสด & ในบัญชีธนาคาร)"""
    uid = _resolve_module_user_id(auth_ctx, user_id)

    wallets = await expense_service.get_wallet_balances(session, user_id=uid)
    return {"success": True, "wallets": wallets}

@app.post("/api/wallets/transfer")
async def transfer_wallets_api(
    req: WalletTransferRequest,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """โอนย้ายเงินระหว่างกระเป๋า (เช่น ถอนเงินสดจากบัญชี หรือ ฝากเงินสดเข้าบัญชี)"""
    if req.amount <= 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="จำนวนเงินต้องมากกว่า 0")

    target_user_id = _resolve_module_user_id(auth_ctx)
    tz = ZoneInfo(settings.TIMEZONE)
    dt = datetime.now(tz)
    if req.transaction_datetime:
        try:
            dt = datetime.fromisoformat(req.transaction_datetime)
        except Exception:
            pass

    tx_out, tx_in = await expense_service.transfer_between_wallets(
        session=session,
        user_id=target_user_id,
        amount=req.amount,
        from_wallet=req.from_wallet,
        to_wallet=req.to_wallet,
        note=req.note,
        dt=dt
    )
    invalidate_dashboard_cache()
    wallets = await expense_service.get_wallet_balances(session, user_id=target_user_id)
    return {
        "success": True,
        "transfer_out": tx_out.to_dict(),
        "transfer_in": tx_in.to_dict(),
        "wallets": wallets
    }

# ========================================================
# Recurring Bills API
# ========================================================

@app.get("/api/recurring-bills")
async def get_recurring_bills_api(
    user_id: Optional[str] = Query(None),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    uid = _resolve_module_user_id(auth_ctx, user_id)
    bills = await expense_service.get_recurring_bills(session, uid)
    return {"bills": bills}

@app.post("/api/recurring-bills")
async def create_recurring_bill_api(
    req: RecurringBillCreateRequest,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    uid = _resolve_module_user_id(auth_ctx)
    bill = await expense_service.create_recurring_bill(
        session, uid, req.name, req.amount, req.category or "บิล/สาธารณูปโภค", req.due_day or 1, req.note
    )
    invalidate_dashboard_cache()
    return {"success": True, "bill": bill.to_dict()}

@app.delete("/api/recurring-bills/{bill_id}")
async def delete_recurring_bill_api(
    bill_id: int,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    scope_uid = _resolve_ownership_scope(auth_ctx)
    deleted = await expense_service.delete_recurring_bill(session, bill_id, user_id=scope_uid)
    if not deleted:
        raise HTTPException(status_code=404, detail="Recurring bill not found")
    invalidate_dashboard_cache()
    return {"success": True, "id": bill_id}

# ========================================================
# LINE Rich Menu Setup Endpoint
# ========================================================

@app.post("/api/setup-rich-menu")
async def setup_rich_menu_endpoint(
    request: Request,
    auth_ctx: Dict[str, Any] = Depends(require_admin_user)
):
    """สั่งสร้างและตั้งค่า LINE Rich Menu 6 ปุ่มสำหรับผู้ใช้ทุกคน"""
    base_url = _resolve_base_url(request)
    result = await line_service.setup_default_rich_menu(base_url)
    return result

@app.get("/api/rich-menu-image")
async def get_rich_menu_image_endpoint():
    """ส่งคืนภาพ LINE Rich Menu ล่าสุดสำหรับพรีวิวบนแดชบอร์ด"""
    image_bytes = line_service.generate_rich_menu_image()
    return Response(
        content=image_bytes,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"}
    )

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
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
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

    target_user_id = _resolve_module_user_id(auth_ctx)
    tx_data = {
        "user_id": target_user_id,
        "type": req.type,
        "category": req.category,
        "amount": req.amount,
        "note": req.note,
        "payment_method": req.payment_method,
        "transaction_datetime": dt,
        "source": "manual"
    }
    tx = await expense_service.create_transaction(session, tx_data)
    invalidate_dashboard_cache()
    return {"success": True, "transaction": tx.to_dict()}

@app.post("/api/transactions/upload-slips")
@limiter.limit("30/minute")
async def upload_slips_batch_api(
    request: Request,
    files: List[UploadFile] = File(...),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """
    Endpoint สำหรับอัปโหลดรูปภาพสลิป/ใบเสร็จหลายไฟล์พร้อมกันจากหน้า Dashboard (Batch OCR)
    รองรับได้สูงสุด 20 รูปต่อการอัปโหลดครั้งเดียว โดยประมวลผล OCR แบบขนาน (Parallel)
    """
    if not files or len(files) == 0:
        raise HTTPException(status_code=400, detail="กรุณาเลือกไฟล์สลิปอย่างน้อย 1 ไฟล์")
    if len(files) > 20:
        raise HTTPException(status_code=400, detail="สามารถอัปโหลดได้สูงสุดไม่เกิน 20 ไฟล์ต่อครั้งครับ")

    target_user_id = _resolve_module_user_id(auth_ctx)
    base_url = _resolve_base_url(request)

    tz = ZoneInfo(settings.TIMEZONE)
    current_time = datetime.now(tz)

    # 1. อ่านไฟล์และทำ OCR แบบขนาน (Parallel) ด้วย Semaphore(5)
    sem = asyncio.Semaphore(5)

    async def _process_single_upload(up_file: UploadFile):
        async with sem:
            try:
                content = await up_file.read()
                if not content or len(content) == 0:
                    return {"success": False, "filename": up_file.filename, "status": "error", "message": "ไฟล์ว่างเปล่า"}
                if len(content) > 10 * 1024 * 1024:
                    return {"success": False, "filename": up_file.filename, "status": "error", "message": "ขนาดไฟล์เกิน 10MB"}

                # ตรวจสอบ Content Type
                allowed_types = ["image/jpeg", "image/png", "image/webp", "image/jpg", "application/octet-stream"]
                c_type = getattr(up_file, "content_type", "") or ""
                if c_type and c_type.lower() not in allowed_types:
                    return {"success": False, "filename": up_file.filename, "status": "error", "message": f"ประเภทไฟล์ไม่รองรับ ({c_type})"}

                clean_name = re.sub(r'[^a-zA-Z0-9_\-\.]', '_', up_file.filename or "slip")
                file_id = f"web_{int(time_pkg.time()*1000)}_{clean_name}"

                ocr_res = await line_service.process_financial_image_bytes(
                    image_bytes=content,
                    identifier=file_id,
                    base_url=base_url,
                    current_time=current_time
                )
                return {"success": True, "filename": up_file.filename, "ocr_res": ocr_res}
            except Exception as e:
                logger.error(f"Error OCR for uploaded file {up_file.filename}: {e}", exc_info=True)
                return {"success": False, "filename": up_file.filename, "status": "error", "message": str(e)}

    ocr_results = await asyncio.gather(*[_process_single_upload(f) for f in files])

    # 2. บันทึกลงฐานข้อมูลทีละรายการ
    saved_results = []
    total_amount = 0.0
    saved_count = 0
    duplicate_count = 0
    invalid_count = 0
    error_count = 0

    for item in ocr_results:
        fname = item.get("filename", "unknown")
        if not item.get("success"):
            error_count += 1
            saved_results.append({
                "filename": fname,
                "status": "error",
                "message": item.get("message", "เกิดข้อผิดพลาดในการประมวลผล")
            })
            continue

        save_res = await line_service.save_parsed_document_transaction(
            doc_result=item["ocr_res"],
            user_id=target_user_id,
            session=session,
            base_url=base_url
        )
        st = save_res.get("status")
        if st == "success":
            tx = save_res["tx"]
            saved_count += 1
            total_amount += tx.amount
            saved_results.append({
                "filename": fname,
                "status": "success",
                "transaction_id": tx.id,
                "amount": tx.amount,
                "category": tx.category,
                "note": tx.note,
                "slip_ref": tx.slip_ref,
                "slip_url": tx.slip_url,
                "bank_name": tx.bank_name,
                "transaction_datetime": tx.transaction_datetime.isoformat() if tx.transaction_datetime else None
            })
        elif st == "duplicate":
            duplicate_count += 1
            saved_results.append({
                "filename": fname,
                "status": "duplicate",
                "slip_ref": save_res.get("slip_ref"),
                "message": "สลิปนี้ถูกบันทึกไปแล้ว (ตรวจพบรหัสอ้างอิงซ้ำ)"
            })
        elif st == "invalid":
            invalid_count += 1
            saved_results.append({
                "filename": fname,
                "status": "invalid",
                "message": "ไม่ใช่สลิปโอนเงินหรือใบเสร็จรับเงินที่ชัดเจน"
            })
        else:
            error_count += 1
            saved_results.append({
                "filename": fname,
                "status": "error",
                "message": "เกิดข้อผิดพลาดในการบันทึกข้อมูล"
            })

    invalidate_dashboard_cache()

    if saved_count > 0:
        await broadcaster.broadcast_event(
            event_type="batch_upload",
            data={
                "count": saved_count,
                "total_amount": total_amount,
                "user_id": target_user_id
            }
        )

    return {
        "success": True,
        "total_uploaded": len(files),
        "saved_count": saved_count,
        "duplicate_count": duplicate_count,
        "invalid_count": invalid_count,
        "error_count": error_count,
        "total_amount": round(total_amount, 2),
        "results": saved_results
    }

class UpdateTransactionRequest(BaseModel):
    category: Optional[str] = None
    note: Optional[str] = None
    amount: Optional[float] = None
    type: Optional[str] = None
    payment_method: Optional[str] = None
    transaction_datetime: Optional[str] = None
    slip_url: Optional[str] = None

# Backward compatibility alias
UpdateCategoryRequest = UpdateTransactionRequest

@app.get("/api/transactions/{tx_id}")
async def get_transaction_by_id_api(
    tx_id: int,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """ดึงข้อมูลรายการธุรกรรมเดี่ยวตาม ID สำหรับเปิดดูหรือแก้ไขใน Modal"""
    scope_uid = _resolve_ownership_scope(auth_ctx)
    conditions = [Transaction.id == tx_id]
    if scope_uid is not None:
        conditions.append(Transaction.user_id == scope_uid)
    stmt = select(Transaction).where(and_(*conditions)).limit(1)
    res = await session.execute(stmt)
    tx = res.scalar_one_or_none()
    if not tx:
        raise HTTPException(status_code=404, detail="Transaction not found")
    return {"success": True, "transaction": tx.to_dict()}

@app.patch("/api/transactions/{tx_id}/category")
@app.patch("/api/transactions/{tx_id}")
@app.put("/api/transactions/{tx_id}")
async def update_category_api(
    tx_id: int,
    req: UpdateTransactionRequest,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """แก้ไขข้อมูลรายการธุรกรรมแบบครบวงจร (หมวดหมู่, หมายเหตุ, ยอดเงิน, ประเภท, วันที่, ช่องทาง, รูปสลิป)"""
    new_dt = None
    if req.transaction_datetime:
        try:
            new_dt = datetime.fromisoformat(req.transaction_datetime)
            tz = ZoneInfo(settings.TIMEZONE)
            if not new_dt.tzinfo:
                new_dt = new_dt.replace(tzinfo=tz)
            else:
                new_dt = new_dt.astimezone(tz)
        except Exception:
            pass

    scope_uid = _resolve_ownership_scope(auth_ctx)
    updated = await expense_service.update_transaction_details(
        session=session,
        transaction_id=tx_id,
        new_category=req.category,
        new_note=req.note,
        new_amount=req.amount,
        new_type=req.type,
        new_payment_method=req.payment_method,
        new_datetime=new_dt,
        new_slip_url=req.slip_url,
        user_id=scope_uid
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Transaction not found")
    invalidate_dashboard_cache()
    return {"success": True, "transaction": updated.to_dict()}

@app.post("/api/transactions/{tx_id}/slip")
async def upload_transaction_slip_api(
    tx_id: int,
    request: Request,
    file: UploadFile = File(...),
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """อัปโหลดรูปภาพสลิปเพื่อแนบหรือเปลี่ยนสลิปให้กับธุรกรรมที่มีอยู่แล้ว"""
    scope_uid = _resolve_ownership_scope(auth_ctx)
    owner_conds = [Transaction.id == tx_id]
    if scope_uid is not None:
        owner_conds.append(Transaction.user_id == scope_uid)
    existing_tx = (await session.execute(select(Transaction.id).where(and_(*owner_conds)).limit(1))).scalar_one_or_none()
    if existing_tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found")

    content = await file.read()
    if not content or len(content) == 0:
        raise HTTPException(status_code=400, detail="ไฟล์รูปภาพว่างเปล่า")
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="ขนาดไฟล์เกิน 10MB")

    base_url = _resolve_base_url(request)

    tz = ZoneInfo(settings.TIMEZONE)
    current_time = datetime.now(tz)
    file_name = f"slip_tx_{tx_id}_{int(current_time.timestamp())}.jpg"

    file_path = os.path.join(settings.SLIP_STORAGE_DIR, file_name)
    os.makedirs(settings.SLIP_STORAGE_DIR, exist_ok=True)
    with open(file_path, "wb") as f:
        f.write(content)

    alt_dir = os.path.join("app", "static", "slips")
    os.makedirs(alt_dir, exist_ok=True)
    with open(os.path.join(alt_dir, file_name), "wb") as f:
        f.write(content)

    slip_web_url = f"{base_url}/static/slips/{file_name}"
    updated = await expense_service.update_transaction_details(
        session, tx_id, new_slip_url=slip_web_url, user_id=scope_uid
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Transaction not found")
    invalidate_dashboard_cache()
    return {"success": True, "transaction": updated.to_dict(), "slip_url": slip_web_url}

@app.delete("/api/transactions/{tx_id}")
async def delete_transaction_api(
    tx_id: int,
    auth_ctx: Dict[str, Any] = Depends(require_auth_user),
    session: AsyncSession = Depends(get_db)
):
    """ลบรายการธุรกรรม"""
    scope_uid = _resolve_ownership_scope(auth_ctx)
    deleted = await expense_service.delete_transaction(session, tx_id, user_id=scope_uid)
    if not deleted:
        raise HTTPException(status_code=404, detail="Transaction not found")
    invalidate_dashboard_cache()
    return {"success": True, "id": tx_id}

@app.post("/api/test-weekly-push")
async def trigger_test_weekly_push(
    request: Request,
    auth_ctx: Dict[str, Any] = Depends(require_admin_user)
):
    """ทดสอบยิง Push Message สรุปการใช้จ่ายเข้า LINE Admin ทันที"""
    admin_id = settings.LINE_ADMIN_USER_ID
    if not admin_id:
        raise HTTPException(status_code=400, detail="LINE_ADMIN_USER_ID is not set in .env")

    base_url = _resolve_base_url(request)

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
            return {"success": True, "message": f"Pushed weekly digest to {admin_id}", "user_id": admin_id}
    except Exception as e:
        logger.error(f"Error testing push: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"success": False, "error": str(e)}
        )

# ========================================================
# Android Bank Notification Auto-Sync API (MacroDroid)
# ========================================================

class BankNotificationRequest(BaseModel):
    title: Optional[str] = ""
    text: str
    package_name: Optional[str] = ""
    user_id: Optional[str] = None

@app.post("/api/v1/bank-notification")
@limiter.limit("60/minute")
async def receive_bank_notification_api(
    request: Request,
    req: BankNotificationRequest,
    x_api_key: Optional[str] = Header(None, alias="X-Api-Key"),
    session: AsyncSession = Depends(get_db)
):
    """รับ Notification จากแอปธนาคารบน Android (MacroDroid) เพื่อบันทึกรายรับ-รายจ่ายอัตโนมัติ"""
    configured_key = (settings.NOTIFICATION_API_KEY or "").strip()
    if not configured_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="NOTIFICATION_API_KEY is not configured",
        )
    if not x_api_key or not hmac.compare_digest(x_api_key.strip().encode("utf-8"), configured_key.encode("utf-8")):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid X-Api-Key")

    parsed = await notification_service.parse_bank_notification(
        text=req.text, title=req.title, package_name=req.package_name
    )
    if not parsed.get("is_transaction") or float(parsed.get("amount") or 0) <= 0:
        return {"success": True, "saved": False, "reason": parsed.get("reason", "ignored")}

    target_uid = req.user_id or settings.LINE_ADMIN_USER_ID or "default_user"
    amt = float(parsed["amount"])
    tx_type = parsed.get("type", "expense")

    dup = await expense_service.check_recent_duplicate_transaction(
        session, target_uid, amt, tx_type, window_seconds=90
    )
    if dup:
        return {"success": True, "saved": False, "duplicate": True, "transaction_id": dup.id}

    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    tx_data = {
        "user_id": target_uid,
        "type": tx_type,
        "category": parsed.get("category", "อื่นๆ"),
        "amount": amt,
        "note": parsed.get("note") or req.text[:100],
        "payment_method": parsed.get("bank_name") or parsed.get("payment_method", "โอนเงิน"),
        "bank_name": parsed.get("bank_name"),
        "transaction_datetime": now,
        "source": "bank_notification",
    }
    tx = await expense_service.create_transaction(session, tx_data)
    invalidate_dashboard_cache()

    if settings.LINE_CHANNEL_ACCESS_TOKEN and target_uid != "default_user":
        try:
            from linebot.v3.messaging import FlexMessage
            base_url = _resolve_base_url(request)
            fin_status = await expense_service.get_quick_financial_status(session, target_uid, current_time=now)
            flex = line_service.create_transaction_success_flex(tx, f"{base_url}/dashboard", financial_status=fin_status)
            await line_service.push_message(
                to_user_id=target_uid,
                messages=[FlexMessage(alt_text=f"🔔 บันทึกอัตโนมัติ {tx.category} ฿{tx.amount:,.2f}", contents=flex)],
            )
        except Exception as push_err:
            logger.warning(f"Bank notification LINE push skipped: {push_err}")

    return {"success": True, "saved": True, "transaction": tx.to_dict()}

# ========================================================
# Authentication & PC Login Endpoints
# ========================================================

class VerifyPinRequest(BaseModel):
    pin: str

class VerifyPasscodeRequest(BaseModel):
    passcode: str

@app.post("/api/auth/verify-pin")
@limiter.limit("10/minute")
async def verify_login_pin_api(
    request: Request,
    req: VerifyPinRequest,
    session: AsyncSession = Depends(get_db)
):
    """ตรวจสอบรหัส PIN 6 หลักที่ขอมาจาก LINE เพื่อเข้าสู่ระบบบน PC"""
    user = await user_service.verify_pc_login_pin(session, req.pin)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="รหัส PIN 6 หลักไม่ถูกต้อง หรือหมดอายุแล้ว กรุณาพิมพ์ 'รหัส pc' ใน LINE เพื่อขอรหัสใหม่"
        )
    resp = JSONResponse(content={
        "success": True,
        "token": user.auth_token,
        "user": user.to_dict()
    })
    _set_auth_cookie(resp, user.auth_token, request)
    return resp

@app.post("/api/auth/verify-passcode")
@limiter.limit("10/minute")
async def verify_admin_passcode_api(
    request: Request,
    req: VerifyPasscodeRequest
):
    """ตรวจสอบ Admin Master Passcode สำหรับผู้ดูแลระบบ"""
    if not user_service.verify_passcode_constant_time(req.passcode):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Admin Passcode ไม่ถูกต้อง"
        )
    signed_token = user_service.create_admin_session_token()
    resp = JSONResponse(content={
        "success": True,
        "token": signed_token,
        "user": {
            "id": settings.LINE_ADMIN_USER_ID or "admin",
            "display_name": "ผู้ดูแลระบบ (Admin)",
            "role": "admin"
        }
    })
    _set_auth_cookie(resp, signed_token, request)
    return resp

@app.get("/api/auth/me")
async def get_current_user_me_api(
    request: Request,
    auth_ctx: Optional[Dict[str, Any]] = Depends(get_current_user_context)
):
    """ส่งคืนข้อมูลโปรไฟล์ของผู้ใช้ที่เข้าสู่ระบบอยู่ในปัจจุบัน"""
    if not auth_ctx:
        return {"authenticated": False, "user": None}
    resp = JSONResponse(content={"authenticated": True, "user": auth_ctx})
    req_token = _extract_request_token(request)
    if req_token and not request.cookies.get("dashboard_token"):
        _set_auth_cookie(resp, req_token, request)
    return resp

@app.post("/api/auth/logout")
async def logout_api():
    """ออกจากระบบ"""
    response = JSONResponse(content={"success": True, "message": "Logged out successfully"})
    response.delete_cookie("dashboard_token", path="/")
    response.delete_cookie("dashboard_passcode", path="/")
    return response

@app.get("/health")
async def root_health_check():
    """Health check endpoint alias"""
    return {"status": "ok"}


@app.get("/api/health")
async def health_check(session: AsyncSession = Depends(get_db)):
    t0 = time_pkg.monotonic()
    db_name = "Supabase" if "postgresql" in settings.DATABASE_URL else "Local SQLite"
    try:
        await session.execute(text("SELECT 1"))
        db_latency_ms = round((time_pkg.monotonic() - t0) * 1000, 2)
        return {
            "status": "healthy",
            "app": "Money Tracker PRO",
            "database": db_name,
            "database_connected": True,
            "database_latency_ms": db_latency_ms,
            "scheduler_running": bool(scheduler_service.scheduler.running),
            "admin_configured": bool(settings.LINE_ADMIN_USER_ID),
        }
    except Exception as e:
        logger.error(f"Health check DB failure: {e}", exc_info=True)
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "app": "Money Tracker PRO",
                "database": db_name,
                "database_connected": False,
                "error": "database_unreachable",
                "admin_configured": bool(settings.LINE_ADMIN_USER_ID),
            },
        )


@app.post("/api/bot/check-alerts")
async def trigger_alert_checks_endpoint(
    auth_ctx: Dict[str, Any] = Depends(require_admin_user),
    session: AsyncSession = Depends(get_db),
):
    """ตรวจสอบเกณฑ์แจ้งเตือน LINE Push Quota และส่งแจ้งเตือนเข้า LINE Admin หากเกินเกณฑ์"""
    res = await alert_service.check_and_notify_line_quota(session, force=True)
    return {"success": True, "quota_alert": res}

@app.get("/api/bot-health")
async def get_bot_health_endpoint(
    refresh: bool = Query(False, description="บังคับรีเฟรชข้อมูลสุขภาพบอทสดโดยไม่ใช้แคช"),
    auth_ctx: Dict[str, Any] = Depends(require_admin_user),
    session: AsyncSession = Depends(get_db)
):
    """ส่งคืนข้อมูลสถานะสุขภาพบอท โควตา Push Message และระบบที่เกี่ยวข้องทั้งหมด"""
    try:
        metrics = await bot_health_service.get_bot_health_metrics(session, force_refresh=refresh)
        return metrics
    except Exception as e:
        logger.error(f"Error in /api/bot-health: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"status": "error", "message": f"ไม่สามารถดึงข้อมูลสุขภาพบอทได้: {str(e)}"}
        )

@app.post("/api/bot/test-ping")
async def test_bot_line_ping_endpoint(
    auth_ctx: Dict[str, Any] = Depends(require_admin_user)
):
    """ทดสอบเชื่อมต่อและวัดความเร็ว Response Latency กับ LINE Messaging API"""
    res = await bot_health_service.test_line_ping_direct()
    return res

@app.post("/api/bot/test-ai")
async def test_bot_ai_ping_endpoint(
    auth_ctx: Dict[str, Any] = Depends(require_admin_user)
):
    """ทดสอบความพร้อมของ Gemini AI Engine และประเมินสถานะ Quota"""
    res = await bot_health_service.check_ai_engine_metrics()
    return res

