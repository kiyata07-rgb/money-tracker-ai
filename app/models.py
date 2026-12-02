from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import Column, Integer, String, Float, Text, DateTime, LargeBinary, Index, func
from sqlalchemy.orm import declarative_base

Base = declarative_base()

DEFAULT_EXPENSE_CATEGORIES = [
    "อาหารและเครื่องดื่ม",
    "เดินทาง",
    "ช้อปปิ้ง",
    "บิล/สาธารณูปโภค",
    "ที่อยู่อาศัย",
    "สุขภาพ/รักษาพยาบาล",
    "ความบันเทิง/ท่องเที่ยว",
    "การศึกษา",
    "ครอบครัว/ให้คนอื่น",
    "โอนย้าย/ถอนเงิน",
    "อื่นๆ"
]

DEFAULT_INCOME_CATEGORIES = [
    "ยอดยกมา/เงินตั้งต้น",
    "เงินเดือน",
    "โบนัส/คอมมิชชั่น",
    "ธุรกิจ/ขายของ",
    "เงินปันผล/ลงทุน",
    "ได้รับโอน/เงินคืน",
    "โอนย้าย/ฝากเงิน",
    "รายรับอื่นๆ"
]

def _format_local_iso(dt: datetime | None) -> str | None:
    """Format a datetime consistently in the configured local timezone."""
    if dt is None:
        return None
    from app.config import settings
    tz = ZoneInfo(settings.TIMEZONE)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz).isoformat()
    return dt.astimezone(tz).isoformat()


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(String(100), index=True, nullable=False)
    type = Column(String(20), default="expense", nullable=False)  # 'expense' | 'income'
    category = Column(String(50), default="อื่นๆ", nullable=False)
    amount = Column(Float, nullable=False)
    note = Column(Text, nullable=True)
    payment_method = Column(String(50), default="โอนเงิน", nullable=True)
    
    # วันและเวลาที่ทำรายการ (ทั้งจากข้อความและเวลาในสลิป)
    transaction_datetime = Column(DateTime(timezone=True), index=True, nullable=False)
    
    # ข้อมูลสลิป (ถ้ามี)
    slip_url = Column(String(255), nullable=True)
    slip_ref = Column(String(100), index=True, nullable=True)  # รหัสอ้างอิงสลิป ป้องกันบันทึกซ้ำ
    bank_name = Column(String(50), nullable=True)
    
    source = Column(String(20), default="text")  # 'text' | 'slip' | 'receipt' | 'voice' | 'manual'
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        Index("ix_tx_user_datetime", "user_id", "transaction_datetime"),
        Index("ix_tx_datetime_type", "transaction_datetime", "type"),
    )

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "type": self.type,
            "category": self.category,
            "amount": self.amount,
            "note": self.note or "",
            "payment_method": self.payment_method or "โอนเงิน",
            "transaction_datetime": _format_local_iso(self.transaction_datetime),
            "slip_url": self.slip_url,
            "slip_ref": self.slip_ref,
            "bank_name": self.bank_name,
            "source": self.source,
            "created_at": _format_local_iso(self.created_at)
        }

class Budget(Base):
    __tablename__ = "budgets"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(String(100), index=True, nullable=False)
    month_year = Column(String(20), nullable=False, index=True)  # Format 'YYYY-MM' (monthly) or 'YYYY-Wxx' (weekly)
    period_type = Column(String(20), nullable=True, default="monthly")  # "monthly" or "weekly"
    amount = Column(Float, nullable=False, default=0.0)
    category = Column(String(50), nullable=True)  # None for overall, or specific category
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "month_year": self.month_year,
            "period_type": self.period_type or "monthly",
            "amount": self.amount,
            "category": self.category
        }

class SavingsGoal(Base):
    __tablename__ = "savings_goals"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(String(100), index=True, nullable=False)
    name = Column(String(100), nullable=False)
    target_amount = Column(Float, nullable=False)
    current_amount = Column(Float, nullable=False, default=0.0)
    target_date = Column(DateTime(timezone=True), nullable=True)
    note = Column(Text, nullable=True)
    is_completed = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def to_dict(self):
        pct = round((self.current_amount / self.target_amount * 100), 1) if self.target_amount > 0 else 0.0
        remaining = max(0.0, self.target_amount - self.current_amount)
        return {
            "id": self.id,
            "user_id": self.user_id,
            "name": self.name,
            "target_amount": self.target_amount,
            "current_amount": self.current_amount,
            "remaining_amount": remaining,
            "progress_percentage": min(100.0, pct),
            "target_date": self.target_date.strftime('%Y-%m-%d') if self.target_date else None,
            "note": self.note or "",
            "is_completed": bool(self.is_completed)
        }

class RecurringBill(Base):
    __tablename__ = "recurring_bills"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(String(100), index=True, nullable=False)
    name = Column(String(100), nullable=False)
    amount = Column(Float, nullable=False)
    category = Column(String(50), default="บิล/สาธารณูปโภค", nullable=False)
    due_day = Column(Integer, nullable=False, default=1)  # Day of month (1-31)
    is_active = Column(Integer, default=1)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "name": self.name,
            "amount": self.amount,
            "category": self.category,
            "due_day": self.due_day,
            "is_active": bool(self.is_active),
            "note": self.note or ""
        }

class SlipImage(Base):
    __tablename__ = "slip_images"

    filename = Column(String(255), primary_key=True)
    image_data = Column(LargeBinary, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class User(Base):
    __tablename__ = "money_tracker_users"

    id = Column(String(100), primary_key=True, index=True)  # LINE User ID (e.g. U50bdc...)
    display_name = Column(String(100), nullable=True)
    picture_url = Column(String(500), nullable=True)
    role = Column(String(20), default="user", nullable=False)  # 'admin' | 'user'
    auth_token = Column(String(128), unique=True, index=True, nullable=True)  # Persistent Magic Token
    otp_code = Column(String(10), nullable=True)  # 6-digit PIN for PC Login
    otp_expires_at = Column(DateTime(timezone=True), nullable=True)  # PIN expiration
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    last_active_at = Column(DateTime(timezone=True), nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "display_name": self.display_name or "ผู้ใช้งาน",
            "picture_url": self.picture_url or "",
            "role": self.role,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_active_at": self.last_active_at.isoformat() if self.last_active_at else None
        }


class SystemAlertState(Base):
    __tablename__ = "system_alert_states"

    alert_key = Column(String(120), primary_key=True, index=True)
    status = Column(String(50), default="ok", nullable=False)
    last_value = Column(String(255), nullable=True)
    fail_count = Column(Integer, default=0, nullable=False)
    last_alert_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())




