from datetime import datetime
from zoneinfo import ZoneInfo
from sqlalchemy import Column, Integer, String, Float, Text, DateTime, func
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
    "อื่นๆ"
]

DEFAULT_INCOME_CATEGORIES = [
    "ยอดยกมา/เงินตั้งต้น",
    "เงินเดือน",
    "โบนัส/คอมมิชชั่น",
    "ธุรกิจ/ขายของ",
    "เงินปันผล/ลงทุน",
    "ได้รับโอน/เงินคืน",
    "รายรับอื่นๆ"
]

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
    
    source = Column(String(20), default="text")  # 'text' | 'slip' | 'manual'
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "type": self.type,
            "category": self.category,
            "amount": self.amount,
            "note": self.note or "",
            "payment_method": self.payment_method or "โอนเงิน",
            "transaction_datetime": self.transaction_datetime.isoformat() if self.transaction_datetime else None,
            "slip_url": self.slip_url,
            "slip_ref": self.slip_ref,
            "bank_name": self.bank_name,
            "source": self.source,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }
