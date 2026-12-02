import logging
import calendar
from datetime import datetime, timedelta, time, date
from zoneinfo import ZoneInfo
from typing import Optional, List, Dict, Any, Tuple, Union
from sqlalchemy import select, func, and_, desc, delete
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import Transaction, Budget, SavingsGoal, RecurringBill
from app.config import settings
from app.services import broadcaster

logger = logging.getLogger("money_tracker.expense")

# หมวดหมู่โอนย้ายเงินระหว่างกระเป๋าภายในบัญชีผู้ใช้ (ไม่นับรวมเป็นรายรับ/รายจ่ายจริง)
TRANSFER_CATEGORIES = ("โอนย้าย/ถอนเงิน", "โอนย้าย/ฝากเงิน")

# ========================================================
# Billing / Salary Cycle Functions (ระบบรอบบัญชี / เงินเดือน)
# ========================================================

def get_last_business_day(year: int, month: int) -> int:
    """
    หาวันทำการสุดท้ายของเดือน (จันทร์-ศุกร์)
    หากวันสิ้นเดือนตรงกับวันเสาร์หรือวันอาทิตย์ จะเลื่อนขึ้นมาเป็นวันศุกร์ (วันจ่ายเงินเดือนจริงของธนาคาร/บริษัท)
    เช่น ต.ค. 2569 สิ้นเดือนเป็นวันเสาร์ที่ 31 -> วันเงินเดือนออกจริงคือวันศุกร์ที่ 30 ต.ค.
    """
    _, last_day = calendar.monthrange(year, month)
    last_date = date(year, month, last_day)
    # weekday(): 0=Mon, 1=Tue, 2=Wed, 3=Thu, 4=Fri, 5=Sat, 6=Sun
    if last_date.weekday() == 5:  # เสาร์ -> เลื่อนเป็นศุกร์ (ลด 1 วัน)
        return last_day - 1
    elif last_date.weekday() == 6:  # อาทิตย์ -> เลื่อนเป็นศุกร์ (ลด 2 วัน)
        return last_day - 2
    return last_day

def get_cycle_range(
    year: int,
    month: int,
    cycle_day: Optional[Union[int, str]] = None,
    tz: Optional[ZoneInfo] = None
) -> Tuple[datetime, datetime]:
    """
    คำนวณช่วงวันที่เริ่มต้นและสิ้นสุดของรอบบัญชีสำหรับเดือนและปีที่ระบุ
    - cycle_day:
      * 'last_day' (ค่าเริ่มต้น): เริ่มวันทำการสุดท้ายของเดือนก่อนหน้า ถึง ก่อนวันทำการสุดท้ายของเดือนนี้ 1 วัน
        (เช่น รอบเดือน พ.ย. 2569 เริ่มตั้งแต่ศุกร์ 30 ต.ค. - อาทิตย์ 29 พ.ย. เนื่องจาก 30 พ.ย. เป็นวันเงินเดือนใหม่เข้าสำหรับเดือน ธ.ค.)
      * 1: เริ่มวันที่ 1 ถึง สิ้นเดือนตามปฏิทิน
      * 2-31: เริ่มวันที่ N ของเดือนก่อนหน้า ถึง วันที่ N-1 ของเดือนนี้
    """
    if tz is None:
        tz = ZoneInfo(settings.TIMEZONE)
    if cycle_day is None:
        cycle_day = getattr(settings, "BILLING_CYCLE_DAY", "last_day")

    str_cycle = str(cycle_day).strip().lower()

    if str_cycle in ["last_day", "last", "end", "last_working_day", "last_business_day"]:
        # รอบเดือน (year, month):
        # เริ่มต้น: วันทำการสุดท้ายของเดือนก่อนหน้า (เวลา 00:00:00) ซึ่งเป็นวันเงินเดือนเข้าจริง
        if month == 1:
            prev_y, prev_m = year - 1, 12
        else:
            prev_y, prev_m = year, month - 1
        payday_prev = get_last_business_day(prev_y, prev_m)
        start_dt = datetime(prev_y, prev_m, payday_prev, 0, 0, 0, tzinfo=tz)

        # สิ้นสุด: วันก่อนวันทำการสุดท้ายของเดือนนี้ (เวลา 23:59:59)
        # เพราะวันทำการสุดท้ายของเดือนนี้จะเป็นวันเริ่มรอบของเดือนถัดไป (เงินเดือนงวดใหม่เข้า)
        payday_curr = get_last_business_day(year, month)
        end_day = payday_curr - 1
        end_dt = datetime(year, month, end_day, 23, 59, 59, tzinfo=tz)
        return start_dt, end_dt

    try:
        day_num = int(str_cycle)
    except ValueError:
        day_num = 1

    if day_num <= 1:
        # เดือนปฏิทินปกติ 1 ถึง สิ้นเดือน
        _, last_day = calendar.monthrange(year, month)
        return (
            datetime(year, month, 1, 0, 0, 0, tzinfo=tz),
            datetime(year, month, last_day, 23, 59, 59, tzinfo=tz)
        )

    # กำหนดวันตัดรอบแบบระบุวันที่ เช่น วันที่ 25
    if month == 1:
        prev_y, prev_m = year - 1, 12
    else:
        prev_y, prev_m = year, month - 1

    _, max_prev = calendar.monthrange(prev_y, prev_m)
    actual_start_day = min(day_num, max_prev)
    start_dt = datetime(prev_y, prev_m, actual_start_day, 0, 0, 0, tzinfo=tz)

    _, max_curr = calendar.monthrange(year, month)
    actual_end_day = min(day_num, max_curr) - 1
    if actual_end_day < 1:
        end_dt = start_dt + timedelta(days=30)
    else:
        end_dt = datetime(year, month, actual_end_day, 23, 59, 59, tzinfo=tz)

    return start_dt, end_dt

def get_cycle_for_date(
    target_dt: datetime,
    cycle_day: Optional[Union[int, str]] = None
) -> Tuple[str, int, int]:
    """
    ตรวจสอบว่าวันที่ target_dt จัดอยู่ในรอบบัญชีของเดือนไหน
    ส่งกลับ: (month_year: 'YYYY-MM', year: int, month: int)
    """
    if cycle_day is None:
        cycle_day = getattr(settings, "BILLING_CYCLE_DAY", "last_day")

    str_cycle = str(cycle_day).strip().lower()
    year = target_dt.year
    month = target_dt.month
    day = target_dt.day

    if str_cycle in ["last_day", "last", "end", "last_working_day", "last_business_day"]:
        payday_curr = get_last_business_day(year, month)
        if day >= payday_curr:
            # เป็นวันทำการสุดท้ายของเดือนนี้หรือหลังจากนั้น -> นับเป็นรอบของเดือนถัดไป (เงินเดือนใหม่เข้าแล้ว)
            if month == 12:
                return f"{year + 1:04d}-01", year + 1, 1
            else:
                return f"{year:04d}-{month + 1:02d}", year, month + 1
        else:
            return f"{year:04d}-{month:02d}", year, month

    try:
        day_num = int(str_cycle)
    except ValueError:
        day_num = 1

    if day_num <= 1:
        return f"{year:04d}-{month:02d}", year, month

    if day >= day_num:
        if month == 12:
            return f"{year + 1:04d}-01", year + 1, 1
        else:
            return f"{year:04d}-{month + 1:02d}", year, month + 1
    else:
        return f"{year:04d}-{month:02d}", year, month

def get_current_cycle(
    target_dt: Optional[datetime] = None,
    cycle_day: Optional[Union[int, str]] = None,
    tz: Optional[ZoneInfo] = None
) -> Tuple[str, datetime, datetime]:
    """
    ส่งกลับข้อมูลรอบบัญชีปัจจุบัน: (month_year, start_dt, end_dt)
    """
    if tz is None:
        tz = ZoneInfo(settings.TIMEZONE)
    if target_dt is None:
        target_dt = datetime.now(tz)
    elif target_dt.tzinfo is None:
        target_dt = target_dt.replace(tzinfo=tz)

    month_year, y, m = get_cycle_for_date(target_dt, cycle_day)
    start_dt, end_dt = get_cycle_range(y, m, cycle_day, tz)
    return month_year, start_dt, end_dt

def format_cycle_period(start_dt: datetime, end_dt: datetime, format_type: str = "short") -> str:
    """
    แปลงช่วงรอบบัญชีเป็นข้อความภาษาไทยที่อ่านง่าย
    - short: '31 ต.ค. - 29 พ.ย.'
    - full: '31 ต.ค. 2569 - 29 พ.ย. 2569'
    """
    thai_month_abbr = [
        "", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
        "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."
    ]
    s_day = start_dt.day
    s_m = thai_month_abbr[start_dt.month]
    e_day = end_dt.day
    e_m = thai_month_abbr[end_dt.month]

    if format_type == "full":
        s_y = start_dt.year + 543
        e_y = end_dt.year + 543
        if s_y == e_y:
            return f"{s_day} {s_m} - {e_day} {e_m} {e_y}"
        return f"{s_day} {s_m} {s_y} - {e_day} {e_m} {e_y}"
    return f"{s_day} {s_m} - {e_day} {e_m}"


async def check_duplicate_slip(session: AsyncSession, slip_ref: str) -> Optional[Transaction]:
    """ตรวจสอบว่ารหัสสลิปนี้เคยบันทึกไปแล้วหรือไม่"""
    if not slip_ref or not slip_ref.strip():
        return None
    stmt = select(Transaction).where(Transaction.slip_ref == slip_ref.strip()).limit(1)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()

async def check_recent_duplicate_transaction(
    session: AsyncSession,
    user_id: str,
    amount: float,
    tx_type: str = "expense",
    window_seconds: int = 90
) -> Optional[Transaction]:
    """ตรวจสอบว่ามีรายการที่มีจำนวนเงินและประเภทเดียวกันถูกบันทึกไปในช่วงเวลาสั้นๆ (ป้องกัน notification ซ้ำ)"""
    if not user_id or amount <= 0:
        return None
    tz = ZoneInfo(settings.TIMEZONE)
    cutoff = datetime.now(tz) - timedelta(seconds=window_seconds)
    stmt = (
        select(Transaction)
        .where(
            and_(
                Transaction.user_id == user_id,
                Transaction.type == tx_type,
                Transaction.amount == amount,
                Transaction.transaction_datetime >= cutoff
            )
        )
        .order_by(desc(Transaction.transaction_datetime))
        .limit(1)
    )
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
    try:
        await broadcaster.broadcast_event("transaction_created", transaction.to_dict())
    except Exception as e:
        logger.warning(f"Failed to broadcast transaction_created: {e}")
    return transaction

# ========================================================
# Wallets / Accounts Functions (กระเป๋าเงินสด & บัญชีธนาคาร)
# ========================================================

def normalize_wallet_type(payment_method: Optional[str]) -> str:
    """
    แปลง payment_method เป็น 'cash' (เงินสด) หรือ 'bank' (เงินในบัญชี)
    - cash: เงินสด, cash, สด, จ่ายสด, กระเป๋าเงินสด
    - bank: โอนเงิน, promptpay, บัญชี, หรือชื่อธนาคารต่างๆ
    """
    if not payment_method:
        return "bank"
    pm = str(payment_method).strip().lower()
    if pm in ["เงินสด", "cash", "สด", "จ่ายสด", "กระเป๋าเงินสด", "เงินสดติดตัว"]:
        return "cash"
    return "bank"

async def get_wallet_balances(
    session: AsyncSession,
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    คำนวณยอดเงินคงเหลือแยกตามกระเป๋า (All-time Net Balances):
    1. 💵 กระเป๋าเงินสด (Cash Wallet): ยอดคงเหลือเงินสด
    2. 🏦 บัญชีธนาคาร (Bank Account): ยอดคงเหลือในบัญชี
    3. 💰 ยอดรวมสุทธิ (Total Balance): เงินสด + ในบัญชี
    """
    conditions = []
    if user_id:
        conditions.append(Transaction.user_id == user_id)

    stmt = (
        select(
            Transaction.payment_method,
            Transaction.type,
            func.coalesce(func.sum(Transaction.amount), 0.0).label("total_amt"),
            func.count(Transaction.id).label("count")
        )
        .where(and_(*conditions) if conditions else True)
        .group_by(Transaction.payment_method, Transaction.type)
    )
    res = await session.execute(stmt)
    rows = res.all()

    cash_income = 0.0
    cash_expense = 0.0
    bank_income = 0.0
    bank_expense = 0.0

    for pm, tx_type, amt, _ in rows:
        w_type = normalize_wallet_type(pm)
        amount = float(amt)
        if w_type == "cash":
            if tx_type == "income":
                cash_income += amount
            elif tx_type == "expense":
                cash_expense += amount
        else:
            if tx_type == "income":
                bank_income += amount
            elif tx_type == "expense":
                bank_expense += amount

    cash_balance = cash_income - cash_expense
    bank_balance = bank_income - bank_expense
    total_balance = cash_balance + bank_balance

    return {
        "cash_income": round(cash_income, 2),
        "cash_expense": round(cash_expense, 2),
        "cash_balance": round(cash_balance, 2),
        "bank_income": round(bank_income, 2),
        "bank_expense": round(bank_expense, 2),
        "bank_balance": round(bank_balance, 2),
        "total_balance": round(total_balance, 2)
    }

async def transfer_between_wallets(
    session: AsyncSession,
    user_id: str,
    amount: float,
    from_wallet: str,  # 'bank' หรือ 'cash'
    to_wallet: str,    # 'cash' หรือ 'bank'
    note: Optional[str] = None,
    dt: Optional[datetime] = None
) -> Tuple[Transaction, Transaction]:
    """
    โอนย้ายเงินระหว่างกระเป๋า เช่น ถอนเงินสดจากบัญชี หรือฝากเงินสดเข้าบัญชี
    สร้าง 2 รายการคู่กัน:
    1. รายจ่ายตัดจากกระเป๋าต้นทาง (category='โอนย้าย/ถอนเงิน')
    2. รายรับเข้ากระเป๋าปลายทาง (category='โอนย้าย/ฝากเงิน')
    """
    if dt is None:
        dt = datetime.now(ZoneInfo(settings.TIMEZONE))
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(settings.TIMEZONE))

    from_norm = normalize_wallet_type(from_wallet)
    to_norm = normalize_wallet_type(to_wallet)

    if from_norm == "bank" and to_norm == "cash":
        # ถอนเงินสดจากบัญชี
        out_payment = "โอนเงิน"
        in_payment = "เงินสด"
        out_note = note or "ถอนเงินสดเข้ากระเป๋า"
        in_note = note or "รับเงินสดจากการถอนเงิน"
    elif from_norm == "cash" and to_norm == "bank":
        # ฝากเงินสดเข้าบัญชี
        out_payment = "เงินสด"
        in_payment = "โอนเงิน"
        out_note = note or "ฝากเงินสดเข้าบัญชี"
        in_note = note or "รับโอนเงินฝากเข้าบัญชี"
    else:
        out_payment = "โอนเงิน" if from_norm == "bank" else "เงินสด"
        in_payment = "เงินสด" if to_norm == "cash" else "โอนเงิน"
        out_note = note or "โอนย้ายระหว่างกระเป๋า"
        in_note = note or "รับโอนย้ายระหว่างกระเป๋า"

    tx_out = Transaction(
        user_id=user_id,
        type="expense",
        category="โอนย้าย/ถอนเงิน",
        amount=amount,
        note=out_note,
        payment_method=out_payment,
        transaction_datetime=dt,
        source="transfer"
    )
    tx_in = Transaction(
        user_id=user_id,
        type="income",
        category="โอนย้าย/ฝากเงิน",
        amount=amount,
        note=in_note,
        payment_method=in_payment,
        transaction_datetime=dt,
        source="transfer"
    )

    session.add(tx_out)
    session.add(tx_in)
    await session.commit()
    await session.refresh(tx_out)
    await session.refresh(tx_in)

    try:
        await broadcaster.broadcast_event("transaction_created", tx_out.to_dict())
        await broadcaster.broadcast_event("transaction_created", tx_in.to_dict())
    except Exception as e:
        logger.warning(f"Failed to broadcast transfer events: {e}")

    return tx_out, tx_in

async def set_wallet_balance(
    session: AsyncSession,
    user_id: str,
    wallet_type: str,  # 'cash' หรือ 'bank'
    target_amount: float,
    note: Optional[str] = None,
    dt: Optional[datetime] = None
) -> Tuple[Optional[Transaction], Dict[str, Any]]:
    """
    ตั้งค่ายอดคงเหลือของกระเป๋า (Cash หรือ Bank) ให้มีค่าเท่ากับ target_amount โดยอัตโนมัติ
    - คำนวณผลต่างระหว่างยอดคงเหลือปัจจุบันกับ target_amount
    - ปรับปรุงยอดให้ยอดคงเหลือสุทธิของกระเป๋านั้นกลายเป็น target_amount พอดี
    - คืนค่า (Transaction ที่สร้าง หรือ None หากยอดตรงอยู่แล้ว, updated_wallets)
    """
    if dt is None:
        dt = datetime.now(ZoneInfo(settings.TIMEZONE))
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(settings.TIMEZONE))

    from_norm = normalize_wallet_type(wallet_type)
    current_wallets = await get_wallet_balances(session, user_id=user_id)
    current_bal = current_wallets["cash_balance"] if from_norm == "cash" else current_wallets["bank_balance"]
    diff = round(target_amount - current_bal, 2)

    if abs(diff) < 0.001:
        return None, current_wallets

    payment_method = "เงินสด" if from_norm == "cash" else "โอนเงิน"
    wallet_label = "เงินสด" if from_norm == "cash" else "ในบัญชี"

    if diff > 0:
        tx = Transaction(
            user_id=user_id,
            type="income",
            category="ยอดยกมา/เงินตั้งต้น",
            amount=round(diff, 2),
            payment_method=payment_method,
            note=note or f"ยอดเงินคงเหลือเริ่มต้น ({wallet_label})",
            source="text",
            transaction_datetime=dt
        )
    else:
        tx = Transaction(
            user_id=user_id,
            type="expense",
            category="อื่นๆ",
            amount=round(abs(diff), 2),
            payment_method=payment_method,
            note=note or f"หักกระทบยอด ({wallet_label} -> ฿{target_amount:,.2f})",
            source="text",
            transaction_datetime=dt
        )

    session.add(tx)
    await session.commit()
    await session.refresh(tx)

    try:
        await broadcaster.broadcast_event("transaction_created", tx.to_dict())
    except Exception as e:
        logger.warning(f"Failed to broadcast balance adjustment event: {e}")

    updated_wallets = await get_wallet_balances(session, user_id=user_id)
    return tx, updated_wallets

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
    summary_conditions = conditions + [Transaction.category.not_in(TRANSFER_CATEGORIES)]
    summary_where = and_(*summary_conditions)

    # 1. ยอดรวมรายรับ / รายจ่าย (ไม่นับรวมการโอนย้ายระหว่างกระเป๋าเงินสด-ธนาคาร)
    stmt = (
        select(
            Transaction.type,
            func.coalesce(func.sum(Transaction.amount), 0.0).label("total_amount"),
            func.count(Transaction.id).label("count")
        )
        .where(summary_where)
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

    # 2. แยกตามหมวดหมู่ (สำหรับรายจ่ายจริง)
    cat_stmt = (
        select(
            Transaction.category,
            func.coalesce(func.sum(Transaction.amount), 0.0).label("cat_total"),
            func.count(Transaction.id).label("cat_count")
        )
        .where(and_(summary_where, Transaction.type == "expense"))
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

    # 3. คำนวณยอดแยกตามกระเป๋าเงินสดและบัญชี (Wallets)
    wallet_stmt = (
        select(
            Transaction.payment_method,
            Transaction.type,
            func.coalesce(func.sum(Transaction.amount), 0.0).label("w_total")
        )
        .where(where_clause)
        .group_by(Transaction.payment_method, Transaction.type)
    )
    wallet_res = await session.execute(wallet_stmt)
    c_inc, c_exp, b_inc, b_exp = 0.0, 0.0, 0.0, 0.0
    for w_pm, w_type, w_amt in wallet_res.all():
        norm_type = normalize_wallet_type(w_pm)
        val = float(w_amt)
        if norm_type == "cash":
            if w_type == "income": c_inc += val
            elif w_type == "expense": c_exp += val
        else:
            if w_type == "income": b_inc += val
            elif w_type == "expense": b_exp += val

    wallets = {
        "cash_income": round(c_inc, 2),
        "cash_expense": round(c_exp, 2),
        "cash_balance": round(c_inc - c_exp, 2),
        "bank_income": round(b_inc, 2),
        "bank_expense": round(b_exp, 2),
        "bank_balance": round(b_inc - b_exp, 2),
        "total_balance": round((c_inc - c_exp) + (b_inc - b_exp), 2)
    }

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
        "days": days,
        "wallets": wallets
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

async def delete_transaction(session: AsyncSession, transaction_id: int, user_id: Optional[str] = None) -> bool:
    """ลบรายการธุรกรรม (รองรับตรวจสอบเจ้าของรายการเมื่อระบุ user_id)"""
    conditions = [Transaction.id == transaction_id]
    if user_id is not None:
        conditions.append(Transaction.user_id == user_id)

    tx_owner_res = await session.execute(select(Transaction.user_id).where(and_(*conditions)).limit(1))
    owner_id = tx_owner_res.scalar_one_or_none()
    if owner_id is None:
        return False

    stmt = delete(Transaction).where(and_(*conditions))
    res = await session.execute(stmt)
    await session.commit()
    success = res.rowcount > 0
    if success:
        try:
            await broadcaster.broadcast_event("transaction_deleted", {"id": transaction_id, "user_id": owner_id})
        except Exception as e:
            logger.warning(f"Failed to broadcast transaction_deleted: {e}")
    return success

async def update_transaction_details(
    session: AsyncSession,
    transaction_id: int,
    new_category: Optional[str] = None,
    new_note: Optional[str] = None,
    new_amount: Optional[float] = None,
    new_type: Optional[str] = None,
    new_payment_method: Optional[str] = None,
    new_datetime: Optional[datetime] = None,
    new_slip_url: Optional[str] = None,
    new_bank_name: Optional[str] = None,
    user_id: Optional[str] = None
) -> Optional[Transaction]:
    """แก้ไขข้อมูลของธุรกรรมแบบครบวงจร (รองรับตรวจสอบเจ้าของรายการเมื่อระบุ user_id)"""
    conditions = [Transaction.id == transaction_id]
    if user_id is not None:
        conditions.append(Transaction.user_id == user_id)

    stmt = select(Transaction).where(and_(*conditions)).limit(1)
    res = await session.execute(stmt)
    tx = res.scalar_one_or_none()
    if tx:
        if new_category is not None and new_category.strip():
            tx.category = new_category.strip()
        if new_note is not None:
            tx.note = new_note.strip()
        if new_amount is not None and float(new_amount) > 0:
            tx.amount = float(new_amount)
        if new_type is not None and new_type.strip() in ["expense", "income"]:
            tx.type = new_type.strip()
        if new_payment_method is not None and new_payment_method.strip():
            tx.payment_method = new_payment_method.strip()
        if new_datetime is not None:
            tz = ZoneInfo(settings.TIMEZONE)
            if new_datetime.tzinfo is None:
                new_datetime = new_datetime.replace(tzinfo=tz)
            else:
                new_datetime = new_datetime.astimezone(tz)
            tx.transaction_datetime = new_datetime
        if new_slip_url is not None:
            tx.slip_url = new_slip_url.strip() if new_slip_url.strip() else None
            if tx.slip_url:
                tx.source = "slip"
        if new_bank_name is not None:
            tx.bank_name = new_bank_name.strip()
        await session.commit()
        await session.refresh(tx)
        try:
            await broadcaster.broadcast_event("transaction_updated", tx.to_dict())
        except Exception as e:
            logger.warning(f"Failed to broadcast transaction_updated: {e}")
    return tx

async def update_transaction_payment_method(session: AsyncSession, transaction_id: int, payment_method: str, user_id: Optional[str] = None) -> Optional[Transaction]:
    """แก้ไขช่องทางชำระเงินของธุรกรรม"""
    return await update_transaction_details(session, transaction_id, new_payment_method=payment_method, user_id=user_id)

async def update_transaction_datetime(session: AsyncSession, transaction_id: int, new_dt: datetime, user_id: Optional[str] = None) -> Optional[Transaction]:
    """แก้ไขวันที่และเวลาของธุรกรรม"""
    return await update_transaction_details(session, transaction_id, new_datetime=new_dt, user_id=user_id)

async def update_transaction_slip(session: AsyncSession, transaction_id: int, slip_url: str, bank_name: Optional[str] = None, user_id: Optional[str] = None) -> Optional[Transaction]:
    """แนบรูปสลิปให้กับธุรกรรม"""
    return await update_transaction_details(session, transaction_id, new_slip_url=slip_url, new_bank_name=bank_name, user_id=user_id)

async def update_transaction_category(session: AsyncSession, transaction_id: int, new_category: str, user_id: Optional[str] = None) -> Optional[Transaction]:
    """แก้ไขหมวดหมู่ของธุรกรรม (Legacy wrapper)"""
    return await update_transaction_details(session, transaction_id, new_category=new_category, user_id=user_id)

async def get_latest_transaction(session: AsyncSession, user_id: str) -> Optional[Transaction]:
    """ดึงรายการธุรกรรมล่าสุดของผู้ใช้"""
    stmt = (
        select(Transaction)
        .where(Transaction.user_id == user_id)
        .order_by(desc(Transaction.transaction_datetime), desc(Transaction.id))
        .limit(1)
    )
    res = await session.execute(stmt)
    return res.scalar_one_or_none()

async def update_transaction_amount(session: AsyncSession, transaction_id: int, new_amount: float, user_id: Optional[str] = None) -> Optional[Transaction]:
    """แก้ไขจำนวนเงินของธุรกรรม"""
    return await update_transaction_details(session, transaction_id, new_amount=new_amount, user_id=user_id)

async def search_user_expenses(
    session: AsyncSession,
    user_id: str,
    keyword: str,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    limit: int = 25
) -> List[Transaction]:
    """ค้นหารายการธุรกรรมตามคำค้นหา (ค้นใน note หรือ category)"""
    conditions = [Transaction.user_id == user_id]
    if keyword and keyword.strip():
        kw = f"%{keyword.strip()}%"
        conditions.append(
            (Transaction.note.ilike(kw)) | (Transaction.category.ilike(kw))
        )
    if start_date:
        conditions.append(Transaction.transaction_datetime >= start_date)
    if end_date:
        conditions.append(Transaction.transaction_datetime <= end_date)

    stmt = (
        select(Transaction)
        .where(and_(*conditions))
        .order_by(desc(Transaction.transaction_datetime), desc(Transaction.id))
        .limit(limit)
    )
    res = await session.execute(stmt)
    return list(res.scalars().all())

async def get_monthly_wrapup(
    session: AsyncSession,
    user_id: str,
    year: int,
    month: int
) -> Dict[str, Any]:
    """
    สร้างข้อมูลสรุปปิดงบประจำเดือน/รอบบัญชี (Monthly Wrap-up / Financial Health Score)
    พร้อมการตัดเกรด, เปรียบเทียบกับรอบที่แล้ว, Top 3 หมวดหมู่, และรายการที่จ่ายหนักที่สุด
    """
    tz = ZoneInfo(settings.TIMEZONE)
    start_dt, end_dt = get_cycle_range(year, month, settings.BILLING_CYCLE_DAY, tz)

    # รอบก่อนหน้า
    if month == 1:
        prev_y, prev_m = year - 1, 12
    else:
        prev_y, prev_m = year, month - 1
    prev_start_dt, prev_end_dt = get_cycle_range(prev_y, prev_m, settings.BILLING_CYCLE_DAY, tz)

    summary = await get_summary(session, user_id, start_date=start_dt, end_date=end_dt)
    prev_summary = await get_summary(session, user_id, start_date=prev_start_dt, end_date=prev_end_dt)
    month_year = f"{year:04d}-{month:02d}"
    budget_status = await get_budget_status(session, user_id, month_year)

    total_income = summary.get("total_income", 0.0)
    total_expense = summary.get("total_expense", 0.0)
    net_balance = total_income - total_expense
    savings_rate = round((net_balance / total_income * 100), 1) if total_income > 0 else 0.0

    prev_expense = prev_summary.get("total_expense", 0.0)
    diff_expense = total_expense - prev_expense
    if prev_expense > 0:
        diff_expense_pct = round((diff_expense / prev_expense) * 100, 1)
    else:
        diff_expense_pct = 100.0 if total_expense > 0 else 0.0

    # ตัดเกรดวินัยการเงิน (Financial Discipline Grade)
    pct_used = budget_status.get("percentage_used", 0.0)
    if (savings_rate >= 30.0 or (pct_used <= 85.0 and net_balance >= 0)) and total_expense > 0:
        grade = "A"
        grade_badge = "🏆 เกรด A (ยอดเยี่ยม)"
        grade_desc = "วินัยการเงินยอดเยี่ยม ออมเงินได้สูงและคุมงบได้อยู่หมัด!"
        grade_color = "#10B981"
    elif (savings_rate >= 10.0 or (pct_used <= 100.0 and net_balance >= 0)) or total_expense == 0:
        grade = "B"
        grade_badge = "👍 เกรด B (ผ่านเกณฑ์ดี)"
        grade_desc = "บริหารเงินได้ดี รายรับครอบคลุมรายจ่ายตามแผน"
        grade_color = "#0284C7"
    else:
        grade = "C"
        grade_badge = "⚠️ เกรด C (ควรระวัง)"
        grade_desc = "เดือนนี้ใช้จ่ายค่อนข้างตึงมือ แนะนำทบทวนหมวดที่ใช้เยอะเป็นพิเศษ"
        grade_color = "#F59E0B" if net_balance >= 0 else "#EF4444"

    # รายการที่จ่ายหนักที่สุดของเดือน (Largest Expense) ไม่รวมรายการโอนย้ายกระเป๋า
    largest_stmt = (
        select(Transaction)
        .where(
            and_(
                Transaction.user_id == user_id,
                Transaction.type == "expense",
                Transaction.category.not_in(TRANSFER_CATEGORIES),
                Transaction.transaction_datetime >= start_dt,
                Transaction.transaction_datetime <= end_dt
            )
        )
        .order_by(desc(Transaction.amount))
        .limit(1)
    )
    largest_tx = (await session.execute(largest_stmt)).scalar_one_or_none()

    thai_months = [
        "", "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
        "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"
    ]
    period_str = format_cycle_period(start_dt, end_dt)
    month_title = f"{thai_months[month]} {year + 543} (รอบ {period_str})"

    return {
        "month_year": month_year,
        "month_title": month_title,
        "cycle_period": period_str,
        "cycle_start": start_dt.strftime("%Y-%m-%d"),
        "cycle_end": end_dt.strftime("%Y-%m-%d"),
        "total_income": total_income,
        "total_expense": total_expense,
        "net_balance": net_balance,
        "savings_rate": savings_rate,
        "transaction_count": summary.get("transaction_count", 0),
        "prev_expense": prev_expense,
        "diff_expense": diff_expense,
        "diff_expense_pct": diff_expense_pct,
        "budget": budget_status,
        "grade": grade,
        "grade_badge": grade_badge,
        "grade_desc": grade_desc,
        "grade_color": grade_color,
        "top_categories": summary.get("category_breakdown", [])[:3],
        "largest_expense": largest_tx.to_dict() if largest_tx else None
    }


# ========================================================
# Budget Management Functions
# ========================================================

async def set_monthly_budget(session: AsyncSession, user_id: str, month_year: str, amount: float, category: Optional[str] = None) -> Budget:
    """ตั้งงบประมาณรายเดือน (รวม หรือ แยกหมวด)"""
    stmt = select(Budget).where(
        and_(
            Budget.user_id == user_id,
            Budget.month_year == month_year,
            Budget.category == category
        )
    ).limit(1)
    res = await session.execute(stmt)
    budget = res.scalar_one_or_none()
    if budget:
        budget.amount = float(amount)
        budget.period_type = "monthly"
    else:
        budget = Budget(
            user_id=user_id,
            month_year=month_year,
            period_type="monthly",
            amount=float(amount),
            category=category
        )
        session.add(budget)
    await session.commit()
    await session.refresh(budget)
    try:
        await broadcaster.broadcast_event("budget_updated", {"amount": budget.amount, "month_year": month_year, "period_type": "monthly"})
    except Exception as e:
        logger.warning(f"Failed to broadcast budget_updated: {e}")
    return budget

def get_current_week_range(dt: Optional[datetime] = None, tz: Optional[ZoneInfo] = None) -> Tuple[str, datetime, datetime]:
    """
    คำนวณช่วงสัปดาห์ปัจจุบัน (วันจันทร์ 00:00:00 ถึง วันอาทิตย์ 23:59:59.999999)
    ส่งคืน (week_key เช่น '2026-W45', start_dt, end_dt)
    """
    if tz is None:
        tz = ZoneInfo(settings.TIMEZONE)
    now = dt or datetime.now(tz)
    if now.tzinfo is None:
        now = now.replace(tzinfo=tz)

    monday = now.date() - timedelta(days=now.weekday())
    sunday = monday + timedelta(days=6)

    start_dt = datetime.combine(monday, time.min, tzinfo=tz)
    end_dt = datetime.combine(sunday, time.max, tzinfo=tz)

    iso_year, iso_week, _ = now.isocalendar()
    week_key = f"{iso_year}-W{iso_week:02d}"

    return week_key, start_dt, end_dt

def format_week_period(start_dt: datetime, end_dt: datetime) -> str:
    """แปลงช่วงวันของสัปดาห์เป็นภาษาไทย เช่น '2 พ.ย. - 8 พ.ย. 2569'"""
    th_months = [
        "", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
        "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."
    ]
    y = start_dt.year + 543
    s_day = start_dt.day
    s_m = th_months[start_dt.month]
    e_day = end_dt.day
    e_m = th_months[end_dt.month]

    if start_dt.month == end_dt.month:
        return f"{s_day} - {e_day} {s_m} {y}"
    return f"{s_day} {s_m} - {e_day} {e_m} {y}"

async def set_weekly_budget(
    session: AsyncSession,
    user_id: str,
    week_key: str,
    amount: float,
    category: Optional[str] = None
) -> Budget:
    """ตั้งงบประมาณรายสัปดาห์ (รวม หรือ แยกหมวด)"""
    stmt = select(Budget).where(
        and_(
            Budget.user_id == user_id,
            Budget.month_year == week_key,
            Budget.category == category
        )
    ).limit(1)
    res = await session.execute(stmt)
    budget = res.scalar_one_or_none()
    if budget:
        budget.amount = float(amount)
        budget.period_type = "weekly"
    else:
        budget = Budget(
            user_id=user_id,
            month_year=week_key,
            period_type="weekly",
            amount=float(amount),
            category=category
        )
        session.add(budget)
    await session.commit()
    await session.refresh(budget)
    try:
        await broadcaster.broadcast_event("budget_updated", {"amount": budget.amount, "week_key": week_key, "period_type": "weekly"})
    except Exception as e:
        logger.warning(f"Failed to broadcast weekly budget_updated: {e}")
    return budget

async def get_weekly_budget_status(
    session: AsyncSession,
    user_id: str,
    week_key: Optional[str] = None,
    current_time: Optional[datetime] = None
) -> Dict[str, Any]:
    """ตรวจสอบสถานะงบประมาณรายสัปดาห์ เทียบกับรายจ่ายจริงในสัปดาห์นั้น"""
    tz = ZoneInfo(settings.TIMEZONE)
    now = current_time or datetime.now(tz)
    if now.tzinfo is None:
        now = now.replace(tzinfo=tz)

    cur_week_key, cur_start_dt, cur_end_dt = get_current_week_range(now, tz)
    target_week_key = week_key or cur_week_key

    if week_key and week_key != cur_week_key:
        try:
            parts = week_key.split("-W")
            w_year = int(parts[0])
            w_num = int(parts[1])
            monday = datetime.fromisocalendar(w_year, w_num, 1).date()
            start_dt = datetime.combine(monday, time.min, tzinfo=tz)
            end_dt = datetime.combine(monday + timedelta(days=6), time.max, tzinfo=tz)
        except Exception:
            start_dt, end_dt = cur_start_dt, cur_end_dt
    else:
        start_dt, end_dt = cur_start_dt, cur_end_dt

    # 1. ดึงงบประมาณรายสัปดาห์ที่ผู้ใช้ตั้งไว้
    stmt = select(Budget).where(
        and_(
            Budget.user_id == user_id,
            Budget.month_year == target_week_key,
            Budget.category == None
        )
    ).limit(1)
    res = await session.execute(stmt)
    b_row = res.scalar_one_or_none()

    if b_row:
        budget_amount = b_row.amount
        has_set_budget = True
    else:
        # Carry-over: หางบรายสัปดาห์ล่าสุดที่เคยตั้งไว้
        prev_stmt = (
            select(Budget)
            .where(
                and_(
                    Budget.user_id == user_id,
                    Budget.period_type == "weekly",
                    Budget.category == None
                )
            )
            .order_by(desc(Budget.month_year))
            .limit(1)
        )
        prev_row = (await session.execute(prev_stmt)).scalar_one_or_none()
        if prev_row:
            budget_amount = prev_row.amount
            has_set_budget = True
        else:
            # คำนวณอนุมานจากงบรายเดือนหาร 4 หรือค่าเริ่มต้น 7,500
            m_status = await get_budget_status(session, user_id, now.strftime("%Y-%m"))
            m_amt = m_status.get("budget_amount", 30000.0)
            budget_amount = round(m_amt / 4.0, 2)
            has_set_budget = False

    # 2. คำนวณรายจ่ายจริงในสัปดาห์นั้น
    exp_stmt = (
        select(func.coalesce(func.sum(Transaction.amount), 0.0))
        .where(
            and_(
                Transaction.user_id == user_id,
                Transaction.type == "expense",
                Transaction.category.not_in(["โอนย้าย/ถอนเงิน", "โอนย้าย/ฝากเงิน"]),
                Transaction.transaction_datetime >= start_dt,
                Transaction.transaction_datetime <= end_dt
            )
        )
    )
    actual_expense = float((await session.execute(exp_stmt)).scalar() or 0.0)
    remaining = max(0.0, budget_amount - actual_expense)
    pct = round((actual_expense / budget_amount * 100), 1) if budget_amount > 0 else 0.0

    days_left = max(1, (end_dt.date() - now.date()).days + 1)
    daily_allowance = round(remaining / days_left, 2) if remaining > 0 else 0.0

    return {
        "period_type": "weekly",
        "week_key": target_week_key,
        "period_str": format_week_period(start_dt, end_dt),
        "week_period_text": format_week_period(start_dt, end_dt),
        "cycle_start": start_dt.strftime("%Y-%m-%d"),
        "cycle_end": end_dt.strftime("%Y-%m-%d"),
        "budget_amount": budget_amount,
        "weekly_budget_amount": budget_amount,
        "actual_expense": actual_expense,
        "remaining_amount": remaining,
        "percentage_used": min(100.0, pct),
        "is_over_budget": actual_expense > budget_amount,
        "is_alert_80": pct >= 80.0,
        "is_alert_100": pct >= 100.0,
        "has_set_budget": has_set_budget,
        "days_left": days_left,
        "days_remaining_in_week": days_left,
        "daily_allowance": daily_allowance,
        "daily_allowance_remaining": daily_allowance
    }

async def get_budget_status(session: AsyncSession, user_id: str, month_year: str) -> Dict[str, Any]:
    """ตรวจสอบสถานะงบประมาณของรอบเดือนที่กำหนด เทียบกับรายจ่ายจริง"""
    tz = ZoneInfo(settings.TIMEZONE)
    # ดึงงบประมาณรวม
    stmt = select(Budget).where(
        and_(
            Budget.user_id == user_id,
            Budget.month_year == month_year,
            Budget.category == None
        )
    ).limit(1)
    res = await session.execute(stmt)
    budget_row = res.scalar_one_or_none()
    if budget_row:
        budget_amount = budget_row.amount
    else:
        # หากยังไม่ได้ตั้งงบสำหรับรอบเดือนนี้ ให้ดึงงบประมาณล่าสุดที่ผู้ใช้เคยตั้งไว้มาใช้ต่อเนื่อง (Budget Carry-over)
        prev_stmt = (
            select(Budget)
            .where(
                and_(
                    Budget.user_id == user_id,
                    Budget.month_year < month_year,
                    Budget.category == None
                )
            )
            .order_by(desc(Budget.month_year))
            .limit(1)
        )
        prev_res = await session.execute(prev_stmt)
        prev_row = prev_res.scalar_one_or_none()
        budget_amount = prev_row.amount if prev_row else 30000.0

    # คำนวณรายจ่ายจริงในรอบเดือนนั้น (ตาม Billing Cycle)
    y, m = map(int, month_year.split('-'))
    start_dt, end_dt = get_cycle_range(y, m, settings.BILLING_CYCLE_DAY, tz)

    exp_stmt = (
        select(func.coalesce(func.sum(Transaction.amount), 0.0))
        .where(
            and_(
                Transaction.user_id == user_id,
                Transaction.type == "expense",
                Transaction.category.not_in(["โอนย้าย/ถอนเงิน", "โอนย้าย/ฝากเงิน"]),
                Transaction.transaction_datetime >= start_dt,
                Transaction.transaction_datetime <= end_dt
            )
        )
    )
    actual_expense = float((await session.execute(exp_stmt)).scalar() or 0.0)
    remaining = max(0.0, budget_amount - actual_expense)
    pct = round((actual_expense / budget_amount * 100), 1) if budget_amount > 0 else 0.0
    period_str = format_cycle_period(start_dt, end_dt)

    return {
        "month_year": month_year,
        "cycle_period": period_str,
        "cycle_start": start_dt.strftime("%Y-%m-%d"),
        "cycle_end": end_dt.strftime("%Y-%m-%d"),
        "budget_amount": budget_amount,
        "actual_expense": actual_expense,
        "remaining_amount": remaining,
        "percentage_used": min(100.0, pct),
        "is_over_budget": actual_expense > budget_amount,
        "is_alert_80": pct >= 80.0,
        "is_alert_100": pct >= 100.0
    }

async def get_quick_financial_status(session: AsyncSession, user_id: str, current_time: Optional[datetime] = None) -> Dict[str, Any]:
    """
    คำนวณและสรุปสถานะการเงินอย่างรวดเร็ว (ยอดคงเหลือประจำรอบ, ยอดคงเหลือสะสมสุทธิ, และงบประมาณคงเหลือ)
    สำหรับนำไปแสดงบน LINE Flex Card และหน้าสรุปยอด
    """
    tz = ZoneInfo(settings.TIMEZONE)
    now = current_time or datetime.now(tz)
    if now.tzinfo is None:
        now = now.replace(tzinfo=tz)

    month_year, start_dt, end_dt = get_current_cycle(now, settings.BILLING_CYCLE_DAY, tz)

    # 1. สรุปรายรับ-รายจ่ายของรอบปัจจุบัน (ครอบคลุมทั้งรอบบัญชีให้สอดคล้องกับ Dashboard และ Budget)
    monthly_summary = await get_summary(session, user_id=user_id, start_date=start_dt, end_date=end_dt)
    # 2. สรุปภาพรวมสะสมทั้งหมด (All-time Net Balance & Wallets)
    total_summary = await get_summary(session, user_id=user_id)
    wallet_balances = await get_wallet_balances(session, user_id=user_id)
    # 3. สถานะงบประมาณประจำรอบ (รายเดือน & รายสัปดาห์)
    budget_status = await get_budget_status(session, user_id=user_id, month_year=month_year)
    weekly_status = await get_weekly_budget_status(session, user_id=user_id, current_time=now)
    period_str = format_cycle_period(start_dt, end_dt)

    return {
        "month_year": month_year,
        "cycle_period": period_str,
        "monthly_income": monthly_summary.get("total_income", 0.0),
        "monthly_expense": monthly_summary.get("total_expense", 0.0),
        "monthly_balance": monthly_summary.get("balance", 0.0),
        "total_balance": wallet_balances.get("total_balance", total_summary.get("balance", 0.0)),
        "cash_balance": wallet_balances.get("cash_balance", 0.0),
        "bank_balance": wallet_balances.get("bank_balance", 0.0),
        "wallets": wallet_balances,
        "budget_amount": budget_status.get("budget_amount", 30000.0),
        "actual_expense": budget_status.get("actual_expense", 0.0),
        "budget_remaining": budget_status.get("remaining_amount", 0.0),
        "percentage_used": budget_status.get("percentage_used", 0.0),
        "is_over_budget": budget_status.get("is_over_budget", False),
        "weekly_budget": weekly_status
    }

# ========================================================
# Savings Goals (กระปุกออมเงิน) Functions
# ========================================================

async def get_savings_goals(session: AsyncSession, user_id: str) -> List[Dict[str, Any]]:
    """ดึงรายการเป้าหมายการออมเงินทั้งหมด"""
    stmt = select(SavingsGoal).where(SavingsGoal.user_id == user_id).order_by(SavingsGoal.id)
    res = await session.execute(stmt)
    goals = res.scalars().all()
    return [g.to_dict() for g in goals]

async def create_savings_goal(
    session: AsyncSession,
    user_id: str,
    name: str,
    target_amount: float,
    current_amount: float = 0.0,
    target_date: Optional[str] = None,
    note: Optional[str] = None
) -> SavingsGoal:
    """สร้างเป้าหมายการออมเงินใหม่"""
    dt = None
    if target_date:
        try:
            d = datetime.strptime(target_date, "%Y-%m-%d").date()
            dt = datetime.combine(d, time.min, tzinfo=ZoneInfo(settings.TIMEZONE))
        except Exception:
            pass

    goal = SavingsGoal(
        user_id=user_id,
        name=name.strip(),
        target_amount=float(target_amount),
        current_amount=float(current_amount),
        target_date=dt,
        note=note.strip() if note else ""
    )
    session.add(goal)
    await session.commit()
    await session.refresh(goal)
    return goal

async def deposit_to_savings_goal(
    session: AsyncSession,
    user_id: str,
    goal_name: str,
    amount: float
) -> Optional[SavingsGoal]:
    """ฝากเงินสะสมเข้าเป้าหมายการออมเงิน"""
    stmt = select(SavingsGoal).where(
        and_(
            SavingsGoal.user_id == user_id,
            SavingsGoal.name.ilike(f"%{goal_name.strip()}%")
        )
    ).limit(1)
    res = await session.execute(stmt)
    goal = res.scalar_one_or_none()
    if goal:
        goal.current_amount += float(amount)
        if goal.current_amount >= goal.target_amount:
            goal.is_completed = 1
        await session.commit()
        await session.refresh(goal)
        try:
            await broadcaster.broadcast_event("savings_updated", {"goal_name": goal.name, "amount": goal.current_amount})
        except Exception as e:
            logger.warning(f"Failed to broadcast savings_updated: {e}")
    return goal

# ========================================================
# Recurring Bills (ค่าบริการรายเดือน / บิลประจำ) Functions
# ========================================================

async def get_recurring_bills(session: AsyncSession, user_id: str) -> List[Dict[str, Any]]:
    """ดึงรายการบิลประจำและคำนวณยอดรวมรายเดือน"""
    stmt = select(RecurringBill).where(RecurringBill.user_id == user_id).order_by(RecurringBill.due_day)
    res = await session.execute(stmt)
    bills = res.scalars().all()
    return [b.to_dict() for b in bills]

async def create_recurring_bill(
    session: AsyncSession,
    user_id: str,
    name: str,
    amount: float,
    category: str = "บิล/สาธารณูปโภค",
    due_day: int = 1,
    note: Optional[str] = None
) -> RecurringBill:
    """สร้างรายการบิลประจำใหม่"""
    bill = RecurringBill(
        user_id=user_id,
        name=name.strip(),
        amount=float(amount),
        category=category,
        due_day=due_day,
        note=note.strip() if note else ""
    )
    session.add(bill)
    await session.commit()
    await session.refresh(bill)
    return bill

async def delete_recurring_bill(session: AsyncSession, bill_id: int, user_id: Optional[str] = None) -> bool:
    """ลบรายการบิลประจำ (รองรับตรวจสอบเจ้าของเมื่อระบุ user_id)"""
    conditions = [RecurringBill.id == bill_id]
    if user_id is not None:
        conditions.append(RecurringBill.user_id == user_id)
    stmt = delete(RecurringBill).where(and_(*conditions))
    res = await session.execute(stmt)
    await session.commit()
    return res.rowcount > 0

# ========================================================
# No-Spend Days Streak Functions
# ========================================================

async def get_no_spend_stats(session: AsyncSession, user_id: str, month_year: str) -> Dict[str, Any]:
    """คำนวณวันที่ไม่ได้ใช้เงินเลย (No-Spend Days) และ Streak ปัจจุบันในรอบนี้"""
    tz = ZoneInfo(settings.TIMEZONE)
    y, m = map(int, month_year.split('-'))
    start_dt, end_dt = get_cycle_range(y, m, settings.BILLING_CYCLE_DAY, tz)
    now = datetime.now(tz)
    today = now.date()

    # ดึง timestamp แล้วแปลง timezone เป็น Asia/Bangkok ใน Python เพื่อให้ผลลัพธ์ตรงกันทั้ง SQLite และ PostgreSQL
    stmt = (
        select(Transaction.transaction_datetime)
        .where(
            and_(
                Transaction.user_id == user_id,
                Transaction.type == "expense",
                Transaction.category.not_in(TRANSFER_CATEGORIES),
                Transaction.transaction_datetime >= start_dt,
                Transaction.transaction_datetime <= now
            )
        )
    )
    spend_dates = set()
    for (raw_dt,) in (await session.execute(stmt)).all():
        if raw_dt is None:
            continue
        local_dt = raw_dt.astimezone(tz) if raw_dt.tzinfo else raw_dt.replace(tzinfo=tz)
        spend_dates.add(local_dt.strftime("%Y-%m-%d"))

    # คำนวณตั้งแต่วันเริ่มรอบถึงวันนี้ (หรือสิ้นสุดรอบ)
    effective_end_date = min(today, end_dt.date())
    days_elapsed = max(1, (effective_end_date - start_dt.date()).days + 1)
    no_spend_count = 0
    current_streak = 0
    streak_active = True

    # ตรวจสอบย้อนหลังนับ Streak
    for i in range(days_elapsed):
        day_date = effective_end_date - timedelta(days=i)
        day_str = day_date.strftime("%Y-%m-%d")
        if day_str not in spend_dates:
            no_spend_count += 1
            if streak_active:
                current_streak += 1
        else:
            if i > 0:  # ถ้าวันนี้ใช้เงิน แต่เมื่อวานไม่ใช้
                streak_active = False

    return {
        "month_year": month_year,
        "cycle_period": format_cycle_period(start_dt, end_dt),
        "no_spend_days": no_spend_count,
        "days_elapsed": days_elapsed,
        "current_streak": current_streak
    }

# ========================================================
# CSV Export Helper
# ========================================================

def generate_transactions_csv(transactions: List[Transaction]) -> str:
    """สร้างเนื้อหาไฟล์ CSV พร้อม BOM ภาษาไทยสำหรับเปิดใน Excel ได้ถูกต้อง 100%"""
    import io
    import csv

    output = io.StringIO()
    # Write UTF-8 BOM for Thai Excel compatibility
    output.write('\ufeff')
    writer = csv.writer(output)

    # Header
    writer.writerow([
        "รหัสรายการ",
        "วัน-เวลา",
        "ประเภท",
        "หมวดหมู่",
        "รายละเอียด/บันทึก",
        "จำนวนเงิน (บาท)",
        "ช่องทางชำระ",
        "แหล่งที่มา",
        "รหัสอ้างอิงสลิป",
        "ธนาคาร/ร้านค้า"
    ])

    for tx in transactions:
        t_type = "รายรับ" if tx.type == "income" else "รายจ่าย"
        dt_str = tx.transaction_datetime.strftime("%Y-%m-%d %H:%M:%S") if tx.transaction_datetime else ""
        writer.writerow([
            tx.id,
            dt_str,
            t_type,
            tx.category,
            tx.note or "",
            f"{tx.amount:.2f}",
            tx.payment_method or "โอนเงิน",
            tx.source or "text",
            tx.slip_ref or "",
            tx.bank_name or ""
        ])

    return output.getvalue()

