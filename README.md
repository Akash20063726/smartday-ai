# SmartDay AI — AI-Based Personal Assistant Using Intelligent Agents

Personal productivity assistant with **7 rule-based intelligent agents**, JWT authentication, persistent **Web Push notifications** (Windows 11 & Android PWA, even when the webpage is closed), real-time in-app notifications, and PostgreSQL/Render production deployment readiness.

---

## Architecture Highlights

1. **7 Cooperative Intelligent Agents** (`backend/app/agents/`):
   - **Task Agent** (`task_agent.py`): sanitizes inputs and flags missing deadlines or start/deadline mismatches.
   - **Deadline Agent** (`deadline_agent.py`): classifies tasks (`overdue`, `due_today`, `upcoming`, `no_deadline`).
   - **Priority Agent** (`priority_agent.py`): `Score = Priority Weight × 10 + Urgency Bonus` with deterministic tie-breakers.
   - **Conflict Agent** (`conflict_agent.py`): detects overlapping fixed-time tasks.
   - **Scheduler Agent** (`scheduler_agent.py`): schedules fixed events first, then packs flexible ranked tasks into free work hours.
   - **Reminder Agent** (`reminder_agent.py`): generates schedule alerts and powers deadline/start-time reminder tracking.
   - **Coordinator Agent** (`coordinator_agent.py`): orchestrates all six agents in the user's configured timezone (`Asia/Kolkata` default) while keeping database timestamps in UTC.

2. **System-Level Web Push & Persistent Worker**:
   - **Service Worker** (`/sw.js`) & **PWA Manifest** (`/manifest.webmanifest`) with 192×192 / 512×512 icons for Windows 11 & Android Chrome installation.
   - **VAPID Authentication & `pywebpush`**: private keys remain strictly on the backend; public key served via `/api/push/vapid-public-key`.
   - **Persistent Background Worker** (`backend/worker.py`): independent process that polls the shared database, atomically claims due reminders, recovers overdue reminders after restarts, cancels reminders on task completion/deletion, recalculates reminders when deadlines change, handles bounded retries, and removes expired (`404`/`410`) subscriptions.

3. **Production Database & Deployment Ready**:
   - SQLite for local development (`backend/smartday.db`), PostgreSQL for Render production (`DATABASE_URL`).
   - Alembic migrations (`backend/alembic.ini`) + idempotent startup migration (`migrate_db()`).
   - Health check endpoint at `/health`.

---

## Local Setup & Run

```bash
# 1. Create and activate virtual environment
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate

# 2. Install dependencies
pip install -r backend/requirements.txt

# 3. Copy environment template and generate VAPID keys
cp .env.example .env
python backend/scripts/generate_vapid.py
# Paste VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY into .env

# 4. Run database migrations
alembic -c backend/alembic.ini upgrade head

# 5. Start the FastAPI web server (Terminal 1)
python run.py

# 6. Start the persistent background reminder worker (Terminal 2)
python backend/worker.py
```

Open **[http://127.0.0.1:8000/](http://127.0.0.1:8000/)** in your browser.

---

## Running Tests

```bash
$env:PYTHONPATH="backend"   # Linux/macOS: export PYTHONPATH=backend
pytest backend/tests -v
```

For full GitHub upload, Render Web Service + Background Worker + PostgreSQL setup, and Windows/Android push testing steps, see **[DEPLOYMENT.md](DEPLOYMENT.md)**.
