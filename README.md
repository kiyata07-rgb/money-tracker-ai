# 💰 Money Tracker PRO (LINE Bot + Gemini AI + FastAPI Dashboard)

An AI-powered personal finance and expense tracking platform built with **FastAPI**, **Google Gemini Vision/NLP**, **LINE Messaging API**, and a modern **Glassmorphism Web Dashboard**. Users can log expenses via natural-language chat, bank transfer slip images (OCR), or automated Android bank notification sync, with real-time analytics and multi-wallet reconciliation.

---

## ✨ Key Features

- **Natural Language Expense Logging (Text-to-Expense)**
  - Parses conversational Thai/English messages (e.g., `"lunch 65"`, `"salary 35,000"`, `"gas 800"`) into structured transactions (amount, category, type, timestamp, wallet) using **Google Gemini Flash** with automatic model fallback.
- **Bank Slip OCR & Vision AI (Anti-Duplicate)**
  - Extracts amount, bank name, merchant/recipient, and transaction reference from uploaded payment slip images.
  - Prevents duplicate entries by validating transaction reference IDs against existing records.
- **Multi-Wallet & Smart Reconciliation**
  - Tracks **Cash** and **Bank Account** wallets separately, supports inter-wallet transfers, initial balances, and smart balance reconciliation.
- **Interactive LINE Flex Messages**
  - Replies with styled digital receipt cards featuring quick action buttons (`Change Category`, `Delete`, `Open Dashboard`), plus conversational undo, edit, and AI-powered spending Q&A.
- **FastAPI Web Dashboard (Chart.js)**
  - Real-time KPI cards (total income, expenses, net balance, daily average), category breakdown donut chart, daily spending trend chart, and searchable/filterable transaction history with slip image previews.
- **Automated Bank Notification Sync (`POST /api/v1/bank-notification`)**
  - API-key-protected webhook endpoint for Android notification listeners (e.g., MacroDroid) to auto-log bank transfers with 90-second deduplication and OTP/promo filtering.
- **Scheduled Weekly Digest & Bot Health Monitoring**
  - **APScheduler** pushes automated weekly spending comparisons every Monday at 08:00 AM (Asia/Bangkok) via LINE.
  - Built-in bot health telemetry, alert service, and admin diagnostics.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    LINE["LINE Messaging API\n(Text & Slip Images)"] -->|"Webhook"| API["FastAPI App\n(app/main.py)"]
    AND["Android Bank Sync\n(POST /api/v1/bank-notification)"] -->|"API Key"| API
    API <-->|"NLP & Vision OCR"| AI["Gemini AI Service\n(ai_service.py)"]
    API <-->|"CRUD & Wallets"| EXP["Expense Service\n(expense_service.py)"]
    EXP <-->|"SQLAlchemy Async"| DB["PostgreSQL (Supabase)\n/ SQLite Fallback"]
    SCHED["APScheduler\n(scheduler_service.py)"] -->|"Weekly Digest"| API
    WEB["Web Dashboard\n(HTML5 / CSS / Chart.js)"] <-->|"REST API"| API
```

---

## 🛠️ Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.12, FastAPI, Uvicorn, Pydantic v2 |
| **AI & Vision** | Google Gemini API (`google-genai`) for NLP & Slip OCR |
| **Messaging** | LINE Messaging API (`line-bot-sdk` v3, Flex Messages) |
| **Database** | PostgreSQL (`asyncpg` + SQLAlchemy Async) with automatic SQLite fallback (`aiosqlite`) |
| **Frontend** | Semantic HTML5, Vanilla CSS (Glassmorphism), JavaScript, Chart.js |
| **Scheduling & Ops** | APScheduler, Railway Deployment (`Dockerfile`, `railway.json`), Health & Alerting |
| **Testing** | `pytest`, `pytest-asyncio`, `httpx` / `TestClient` (80+ automated tests) |

---

## 📁 Project Structure

```text
├── app/
│   ├── main.py                      # FastAPI routes, LINE webhook & bank notification API
│   ├── config.py                    # Pydantic settings & environment configuration
│   ├── database.py                  # Async SQLAlchemy engine (PostgreSQL / SQLite)
│   ├── models.py                    # ORM models & schemas (Transactions, Wallets, Users)
│   ├── services/
│   │   ├── ai_service.py            # Gemini NLP & Vision Slip OCR
│   │   ├── expense_service.py       # Financial CRUD, wallet reconciliation & analytics
│   │   ├── line_service.py          # LINE webhook handlers & Flex Message builders
│   │   ├── scheduler_service.py     # APScheduler cron jobs (Monday weekly digest)
│   │   ├── bot_health_service.py    # Health checks & AI/LINE connectivity diagnostics
│   │   ├── alert_service.py         # Monitoring & alert notifications
│   │   ├── broadcaster.py           # Real-time dashboard SSE/broadcast updates
│   │   └── user_service.py          # Session & passcode authentication
│   ├── static/                      # Glassmorphism CSS & Chart.js dashboard scripts
│   └── templates/                   # Dashboard HTML templates
├── tests/                           # Comprehensive pytest suite (80+ test cases)
├── .env.example                     # Environment variable template
├── Dockerfile                       # Container configuration
├── railway.json                     # Railway deployment configuration
└── requirements.txt                 # Python dependencies
```

---

## 🚀 Getting Started

### 1. Clone & Install Dependencies

```bash
git clone <your-repo-url>
cd money-tracker
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure Environment

```bash
cp .env.example .env
```

Update `.env` with your credentials:
- `LINE_CHANNEL_SECRET` & `LINE_CHANNEL_ACCESS_TOKEN`
- `GEMINI_API_KEY`
- `DATABASE_URL` (optional; defaults to local SQLite `money_tracker.db` if omitted)
- `DASHBOARD_PASSCODE` & `SESSION_SECRET`

### 3. Run the Application

```bash
uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000/dashboard` in your browser.

---

## 🧪 Running Tests

All external integrations (Gemini AI, LINE Messaging API) are isolated/mocked in the test suite:

```bash
python -m pytest tests -v
```
