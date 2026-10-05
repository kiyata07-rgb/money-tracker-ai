import logging
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
from typing import Optional, List, Dict, Any
from sqlalchemy import select, func, and_, desc, delete
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import Transaction
from app.config import settings

logger = logging.getLogger("money_tracker.expense")

async def check_duplicate_slip(session: AsyncSession, slip_ref: str) -> Optional[Transaction]:
    """ตรวจสอบว่ารหัสสลิปนี้เคยบันทึกไปแล้วหรือไม่"""
    if not slip_ref or not slip_ref.strip():
        return None
    stmt = select(Transaction).where(Transaction.slip_ref == slip_ref.strip()).limit(1)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()

async def create_transaction(session: AsyncSession, data: Dict[str, Any]) -> Transaction:
    """สร้างรายการบันทึกรายรับหรือรายจ่ายใหม่"""
    dt = data.get("transaction_datetime")
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except Exception:
            dt = datetime.now(ZoneInfo(settings.TIMEZONE))
    elif not isinstance(dt, datetime):
        dt = datetime.now(ZoneInfo(settings.TIMEZONE))

    # ถ้าไม่มี timezone ให้ใส่ timezone ตาม config
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(settings.TIMEZONE))

    transaction = Transaction(
        user_id=data.get("user_id", "default_user"),
        type=data.get("type", "expense"),
        category=data.get("category", "อื่นๆ"),
        amount=float(data.get("amount", 0.0)),
        note=data.get("note", ""),
        payment_method=data.get("payment_method", "โอนเงิน"),
        transaction_datetime=dt,
        slip_url=data.get("slip_url"),
        slip_ref=data.get("slip_ref"),
        bank_name=data.get("bank_name"),
        source=data.get("source", "text")
    )
    session.add(transaction)
    await session.commit()
    await session.refresh(transaction)
    return transaction

async def get_summary(
    session: AsyncSession,
    user_id: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None
) -> Dict[str, Any]:
    """คำนวณยอดสรุป รายรับ รายจ่าย คงเหลือ และแยกตามหมวดหมู่"""
    conditions = []
    if user_id:
        conditions.append(Transaction.user_id == user_id)
    if start_date:
        conditions.append(Transaction.transaction_datetime >= start_date)
    if end_date:
        conditions.append(Transaction.transaction_datetime <= end_date)

    where_clause = and_(*conditions) if conditions else True

    # 1. ยอดรวมรายรับ / รายจ่าย
    stmt = (
        select(
            Transaction.type,
            func.coalesce(func.sum(Transaction.amount), 0.0).label("total_amount"),
            func.count(Transaction.id).label("count")
        )
        .where(where_clause)
        .group_by(Transaction.type)
    )
    res = await session.execute(stmt)
    rows = res.all()

    total_income = 0.0
    total_expense = 0.0
    total_transactions = 0

    for r in rows:
        t_type, amount, count = r
        total_transactions += count
        if t_type == "income":
            total_income = float(amount)
        elif t_type == "expense":
            total_expense = float(amount)

    balance = total_income - total_expense

    # 2. แยกตามหมวดหมู่ (สำหรับรายจ่าย)
    cat_stmt = (
        select(
            Transaction.category,
            func.coalesce(func.sum(Transaction.amount), 0.0).label("cat_total"),
            func.count(Transaction.id).label("cat_count")
        )
        .where(and_(where_clause, Transaction.type == "expense"))
        .group_by(Transaction.category)
        .order_by(desc("cat_total"))
    )
    cat_res = await session.execute(cat_stmt)
    cat_rows = cat_res.all()

    category_breakdown = []
    for cat_name, cat_total, cat_count in cat_rows:
        amount = float(cat_total)
        percentage = round((amount / total_expense * 100), 1) if total_expense > 0 else 0.0
        category_breakdown.append({
            "category": cat_name,
            "amount": amount,
            "percentage": percentage,
            "count": cat_count
        })

    # คำนวณค่าเฉลี่ยต่อวัน
    days = 1
    if start_date and end_date:
        delta = (end_date - start_date).days + 1
        days = max(1, delta)
    avg_daily_expense = round(total_expense / days, 2)

    return {
        "total_income": total_income,
        "total_expense": total_expense,
        "balance": balance,
        "category_breakdown": category_breakdown,
        "transaction_count": total_transactions,
        "average_daily_expense": avg_daily_expense,
        "days": days
    }

async def get_weekly_summary(session: AsyncSession, user_id: str) -> Dict[str, Any]:
    """
    สรุปยอดสัปดาห์ที่ผ่านมา (วันจันทร์ 00:00 ถึง วันอาทิตย์ 23:59)
    และเปรียบเทียบกับสัปดาห์ก่อนหน้านั้น
    """
    tz = ZoneInfo(settings.TIMEZONE)
    now = datetime.now(tz)
    
    # หาวันจันทร์ของสัปดาห์นี้
    current_monday = now.date() - timedelta(days=now.weekday())
    
    # สัปดาห์ก่อนหน้า (Last Week: Monday - Sunday)
    last_week_start_date = current_monday - timedelta(days=7)
    last_week_end_date = current_monday - timedelta(days=1)
    
    start_dt = datetime.combine(last_week_start_date, time.min, tzinfo=tz)
    end_dt = datetime.combine(last_week_end_date, time.max, tzinfo=tz)
    
    # สัปดาห์ก่อนหน้านั้นอีก 1 สัปดาห์ (Two weeks ago) เพื่อเปรียบเทียบ
    prev_week_start_dt = start_dt - timedelta(days=7)
    prev_week_end_dt = end_dt - timedelta(days=7)

    # ดึงข้อมูลของสัปดาห์ที่แล้ว
    last_week_summary = await get_summary(session, user_id=user_id, start_date=start_dt, end_date=end_dt)
    
    # ดึงข้อมูลของ 2 สัปดาห์ก่อน
    prev_week_summary = await get_summary(session, user_id=user_id, start_date=prev_week_start_dt, end_date=prev_week_end_dt)

    last_expense = last_week_summary["total_expense"]
    prev_expense = prev_week_summary["total_expense"]

    diff_amount = last_expense - prev_expense
    if prev_expense > 0:
        diff_pct = round(((last_expense - prev_expense) / prev_expense) * 100, 1)
    else:
        diff_pct = 100.0 if last_expense > 0 else 0.0

    return {
        "period_text": f"{last_week_start_date.strftime('%d/%m/%Y')} - {last_week_end_date.strftime('%d/%m/%Y')}",
        "summary": last_week_summary,
        "prev_expense": prev_expense,
        "diff_amount": diff_amount,
        "diff_pct": diff_pct,
        "top_categories": last_week_summary["category_breakdown"][:3]
    }

async def get_transactions(
    session: AsyncSession,
    user_id: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
    tx_type: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None
) -> List[Transaction]:
    """ดึงรายการธุรกรรม พร้อมตัวกรองและ pagination"""
    conditions = []
    if user_id:
        conditions.append(Transaction.user_id == user_id)
    if tx_type:
        conditions.append(Transaction.type == tx_type)
    if category:
        conditions.append(Transaction.category == category)
    if search:
        search_fmt = f"%{search.strip()}%"
        conditions.append(Transaction.note.ilike(search_fmt))
    if start_date:
        conditions.append(Transaction.transaction_datetime >= start_date)
    if end_date:
        conditions.append(Transaction.transaction_datetime <= end_date)

    where_clause = and_(*conditions) if conditions else True

    stmt = (
        select(Transaction)
        .where(where_clause)
        .order_by(desc(Transaction.transaction_datetime), desc(Transaction.id))
        .offset(offset)
        .limit(limit)
    )
    res = await session.execute(stmt)
    return list(res.scalars().all())

async def delete_transaction(session: AsyncSession, transaction_id: int) -> bool:
    """ลบรายการธุรกรรม"""
    stmt = delete(Transaction).where(Transaction.id == transaction_id)
    res = await session.execute(stmt)
    await session.commit()
    return res.rowcount > 0

async def update_transaction_category(session: AsyncSession, transaction_id: int, new_category: str) -> Optional[Transaction]:
    """แก้ไขหมวดหมู่ของธุรกรรม"""
    stmt = select(Transaction).where(Transaction.id == transaction_id).limit(1)
    res = await session.execute(stmt)
    tx = res.scalar_one_or_none()
    if tx:
        tx.category = new_category.strip()
        await session.commit()
        await session.refresh(tx)
    return tx
