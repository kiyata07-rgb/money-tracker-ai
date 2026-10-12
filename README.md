# 💰 Money Tracker PRO (LINE Bot + AI + Web Dashboard)

ระบบผู้ช่วยบันทึกรายรับ-รายจ่ายอัจฉริยะผ่าน LINE รองรับทั้งการพิมพ์ข้อความภาษาพูดธรรมชาติ และการส่งภาพสลิปโอนเงิน พร้อมเว็บ Dashboard กราฟสรุปสถิติ และระบบ Push แจ้งเตือนสรุปรายจ่ายทุกวันจันทร์ เวลา 08:00 น.

---

## ✨ ฟีเจอร์เด่น (Features)

1. **บันทึกด้วยข้อความธรรมชาติ (Text-to-Expense):**
   - พิมพ์ภาษาพูดได้ทันที เช่น `ข้าวเที่ยง 65`, `เติมน้ำมัน 800`, `ค่าไฟ 1,250 จ่ายแล้ว`, `เงินเดือนออก 35,000`
   - ใช้ **Google Gemini 2.5 Flash** สกัดยอดเงิน หมวดหมู่ วันเวลา และประเภท (รายรับ/รายจ่าย) อัตโนมัติ

2. **บันทึกด้วยภาพสลิปโอนเงิน (Slip OCR & Vision AI):**
   - ส่งภาพสลิปโอนเงินเข้ามาในห้องแชทได้ทันที
   - สกัดยอดเงิน ธนาคาร ร้านค้า/ผู้รับเงิน วันที่และเวลา พร้อมจำแนกหมวดหมู่อัตโนมัติ
   - **ระบบป้องกันสลิปซ้ำ (Anti-Duplicate):** ตรวจสอบรหัสอ้างอิงธุรกรรม (Transaction Ref) หากเคยบันทึกแล้วจะแจ้งเตือนทันที

3. **LINE Flex Message โต้ตอบอัจฉริยะ:**
   - การ์ดใบเสร็จสรุปรายการสวยงาม
   - มีปุ่ม Quick Actions: `[🔄 เปลี่ยนหมวด]`, `[🗑️ ลบรายการ]`, `[📊 เปิดดู Dashboard]`

4. **เว็บ Dashboard สรุปภาพรวมการเงิน (Web Dashboard):**
   - **KPI Cards:** สรุปรายจ่ายรวม, รายรับรวม, ยอดคงเหลือสุทธิ, เฉลี่ยต่อวัน
   - **Interactive Charts (Chart.js):**
     - กราฟโดนัท (Donut Chart) แสดงสัดส่วนรายจ่ายแยกตามหมวดหมู่
     - กราฟแท่ง/เส้น (Daily Spending Trend) แนวโน้มการใช้เงินในแต่ละวัน
   - **ตารางประวัติธุรกรรม:** ค้นหา กรองตามประเภท/วันที่ แก้ไขหมวดหมู่ และกดดูพรีวิวรูปสลิปขยายใหญ่ได้

5. **ระบบ Push แจ้งเตือนสรุปรายสัปดาห์ (Weekly Monday Digest):**
   - ตั้งเวลาอัตโนมัติด้วย **APScheduler** ยิงเข้า LINE ทุกวันจันทร์ เวลา 08:00 น. (เวลาไทย)
   - สรุปยอดใช้จ่ายสัปดาห์ที่แล้ว เทียบกับสัปดาห์ก่อนหน้า (🔻 ลดลงกี่ % หรือ 🔺 เพิ่มขึ้นกี่ %)
   - มีปุ่มทดสอบยิง Push ทันทีบน Dashboard

---

## 🛠️ โครงสร้างโปรเจกต์ (Project Structure)

```
├── app/
│   ├── config.py              # การตั้งค่า Environment & Settings
│   ├── database.py            # การเชื่อมต่อฐานข้อมูล (Supabase / SQLite Fallback)
│   ├── models.py              # Data Schema (Transaction, Categories)
│   ├── services/
│   │   ├── ai_service.py      # Gemini 2.5 Flash (Text Parsing & Slip OCR)
│   │   ├── expense_service.py # CRUD Operations & Financial Calculations
│   │   ├── line_service.py    # LINE Webhook Handlers & Flex Message Builders
│   │   └── scheduler_service.py # APScheduler (Monday 08:00 AM Cron)
│   ├── static/
│   │   ├── css/dashboard.css  # Modern Glassmorphism Vanilla CSS
│   │   └── js/dashboard.js    # Chart.js, Live Filters, Modals
│   ├── templates/
│   │   └── dashboard.html     # Semantic HTML5 Dashboard
│   └── main.py                # FastAPI Application & Webhook Endpoint
├── storage/
│   └── slips/                 # โฟลเดอร์เก็บภาพสลิปที่ดาวน์โหลดจาก LINE
├── .env                       # Environment Variables (LINE, Gemini, Supabase)
├── .env.example               # Template ตัวอย่าง
├── requirements.txt           # Python Dependencies
└── seed_demo.py               # สคริปต์จำลองข้อมูลทดสอบ
```

---

## 🌐 Production URLs (Deployed on Railway)

- **Web Dashboard:** [https://money-tracker-production-b502.up.railway.app/dashboard](https://money-tracker-production-b502.up.railway.app/dashboard)
- **LINE Webhook URL:** `https://money-tracker-production-b502.up.railway.app/callback`
- **Database:** Supabase PostgreSQL (`vowbfesxavlcjfhjzpaj`) - Schema `money_tracker`
- **Healthcheck:** [https://money-tracker-production-b502.up.railway.app/api/health](https://money-tracker-production-b502.up.railway.app/api/health)

---

## 🚀 วิธีเปิดใช้งาน (Getting Started)

### 1. การเชื่อมต่อกับ LINE Official Account
นำ Webhook URL ไปใส่ใน LINE Developers Console:
1. ไปที่ [LINE Developers Console](https://developers.line.biz/)
2. เลือก Messaging API Channel ของคุณ
3. ในแท็บ **Messaging API** ให้ตั้งค่า **Webhook URL** เป็น:  
   `https://money-tracker-production-b502.up.railway.app/callback`
4. เปิดสวิตช์ **Use Webhook** เป็น **Enabled**
5. กดปุ่ม **Verify** เพื่อทดสอบเชื่อมต่อ (จะขึ้น Success ทันที!)

### 3. การเชื่อมต่อ Supabase PostgreSQL
ระบบถูกตั้งค่าให้รองรับ Supabase (Project: `vowbfesxavlcjfhjzpaj`):
- เปิดไฟล์ `.env`
- นำ PostgreSQL Connection String จาก Supabase Dashboard (`Project Settings` ➜ `Database` ➜ `Connection string`) มาใส่ใน `DATABASE_URL`:
```env
DATABASE_URL=postgresql+asyncpg://postgres:[YOUR-PASSWORD]@db.vowbfesxavlcjfhjzpaj.supabase.co:5432/postgres
```
*(หากยังไม่ได้ใส่รหัสผ่าน ระบบจะสลับไปใช้ Local SQLite `money_tracker.db` ให้อัตโนมัติโดยไม่สะดุด)*

---

## 💬 คำสั่งที่รองรับใน LINE Bot

| ข้อความที่พิมพ์ | ผลลัพธ์ |
| :--- | :--- |
| `ข้าวเที่ยง 65` / `ค่าน้ำมัน 500` | บันทึกรายจ่ายลงระบบ พร้อม Flex Message ใบเสร็จ |
| `เงินเดือนออก 35,000` | บันทึกรายรับลงระบบ |
| `[ส่งรูปสลิปโอนเงิน]` | อ่านยอดเงิน ร้านค้า วันเวลา ป้องกันสลิปซ้ำ และบันทึกอัตโนมัติ |
| `ยกเลิก` / `ลบล่าสุด` / `undo` | 🗑️ ยกเลิกและลบรายการล่าสุดที่เพิ่งบันทึกทันที |
| `แก้เป็น 120` / `แก้เงิน 150` | ✏️ แก้ไขจำนวนเงินของรายการล่าสุดทันที |
| `เปลี่ยนหมวดเป็น เดินทาง` | 🔄 เปลี่ยนหมวดหมู่ของรายการล่าสุดทันที |
| `สรุปปิดเดือน` / `wrapup` | 🏆 แสดงการ์ดสรุปปิดงบประจำเดือน พร้อมตัดเกรดวินัยการเงิน (A/B/C) |
| `เดือนนี้กินกาแฟไปกี่บาท` / `ค่าน้ำมันเท่าไหร่` | 🧠 ถามประวัติย้อนหลังด้วย AI ค้นหาและแจกแจงรายการจริง |
| `ดูยอดคงเหลือ` / `งบประมาณ` | เช็กยอดคงเหลือเดือนนี้ & งบประมาณที่เหลือใช้ |
| `สรุปวันนี้` / `วันนี้` | แสดง Flex Message สรุปยอด รายรับ-รายจ่าย-คงเหลือ ของวันนี้ |
| `สรุปสัปดาห์นี้` | แสดงสรุปยอดของสัปดาห์นี้ |
| `สรุปเดือนนี้` | แสดงสรุปยอดของเดือนนี้ |
| `dashboard` / `แดชบอร์ด` | ส่งลิงก์สำหรับกดเปิดเว็บ Dashboard |
| `ช่วยเหลือ` / `help` | แสดงคำแนะนำวิธีใช้งาน |


---

## 📱 ระบบดักแจ้งเตือนธนาคารอัตโนมัติ 100% (Android Notification Auto-Sync)

รองรับการบันทึกรายการอัตโนมัติโดยที่ผู้ใช้ไม่ต้องพิมพ์หรือส่งสลิปเอง เมื่อเงินเข้าหรือเงินออกผ่านแอปธนาคาร:
- **ธนาคารที่รองรับ:** K PLUS, SCB EASY, Krungthai NEXT, MAKE by KBank, ttb touch, Bualuang mBanking, Krungsri KMA, TrueMoney Wallet ฯลฯ
- **Endpoint:** `POST /api/v1/bank-notification`
- **Header:** `X-Api-Key: [NOTIFICATION_API_KEY]`
- **Body:**
  ```json
  {
    "title": "[not_title]",
    "text": "[not_text]",
    "package_name": "[not_app_package]"
  }
  ```
- **ความปลอดภัย & ป้องกันซ้ำ:** 
  - มีระบบตรวจจับและป้องกันบันทึกซ้ำภายใน 90 วินาที (หากมีการแจ้งเตือนทั้งจากแอปธนาคารและ LINE)
  - กรองข้อความ OTP / ข่าวสารโปรโมชั่นออกให้อัตโนมัติ
  - ส่ง LINE Push Flex Message ยืนยันรายการทันทีที่มือถือ
- **วิธีตั้งค่า:** เปิดหน้าเว็บ Dashboard แล้วกดปุ่ม **"📱 ดักเตือนธนาคาร Auto"** เพื่อดูคู่มือและคัดลอกค่าสำหรับแอป MacroDroid ใน 3 ขั้นตอน

