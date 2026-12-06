# SmartDay AI — Production Deployment & Web Push Guide

**"AI-Based Personal Assistant Using Intelligent Agents"**

This guide covers generating VAPID keys, uploading safely to GitHub, deploying the FastAPI Web Service, Background Reminder Worker, and PostgreSQL database to Render over HTTPS, and testing real system-level push notifications on Windows 11 and Android.

---

## 1. Prerequisites & VAPID Key Generation

Web Push requires an ECDSA P-256 VAPID keypair. Generate yours locally (do **not** commit the private key):

```bash
python backend/scripts/generate_vapid.py
```

Copy the printed `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, and `VAPID_CLAIMS_EMAIL` values.
Generate a production `SECRET_KEY` as well:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

---

## 2. Create GitHub Repository & Upload Safely

Verify `.gitignore` excludes `.env`, `*.db`, `*.pem`, `*.key`, `.venv/`, and `__pycache__/`.

```bash
git init
git add .
git status   # Confirm .env and *.db are NOT listed!
git commit -m "Initial SmartDay AI production push notifications release"
git branch -M main
git remote add origin https://github.com/<YOUR_USERNAME>/smartday-ai.git
git push -u origin main
```

---

## 3. Deploy on Render (3 Services)

You can deploy via **Render Blueprint** (`render.yaml`) or create the three services manually in the Render Dashboard:

### Service A: Render PostgreSQL Database (`smartday-db`)
- Create a PostgreSQL instance in Render.
- Copy its **Internal Database URL** (`DATABASE_URL`) for both the Web Service and Background Worker.

### Service B: Render Web Service (`smartday-web`)
- **Runtime:** Python 3
- **Build Command:** `pip install -r backend/requirements.txt`
- **Start Command:** `alembic -c backend/alembic.ini upgrade head && uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`
- **Environment Variables:**
  - `DATABASE_URL` = *(PostgreSQL Internal URL)*
  - `SECRET_KEY` = *(generated 64-char hex secret)*
  - `VAPID_PUBLIC_KEY` = *(generated public key)*
  - `VAPID_PRIVATE_KEY` = *(generated private key)*
  - `VAPID_CLAIMS_EMAIL` = `mailto:your-email@example.com`
  - `ENVIRONMENT` = `production`
  - `APP_BASE_URL` = `https://<your-web-service>.onrender.com`
  - `ALLOWED_ORIGINS` = `https://<your-web-service>.onrender.com`
  - `DEFAULT_TIMEZONE` = `Asia/Kolkata`

### Service C: Render Background Worker (`smartday-worker`)
- **Type:** Background Worker (runs continuously, independent of web requests & closed browser tabs)
- **Runtime:** Python 3
- **Build Command:** `pip install -r backend/requirements.txt`
- **Start Command:** `python backend/worker.py`
- **Environment Variables:** *(must use the exact same database and VAPID keys as `smartday-web`)*
  - `DATABASE_URL` = *(same PostgreSQL Internal URL)*
  - `SECRET_KEY` = *(same secret)*
  - `VAPID_PUBLIC_KEY` = *(same public key)*
  - `VAPID_PRIVATE_KEY` = *(same private key)*
  - `VAPID_CLAIMS_EMAIL` = `mailto:your-email@example.com`
  - `ENVIRONMENT` = `production`
  - `DEFAULT_TIMEZONE` = `Asia/Kolkata`
  - `WORKER_POLL_INTERVAL_SECONDS` = `10`
  - `MAX_PUSH_RETRIES` = `3`

> **Note on Render Free vs Paid Tiers:** Render's Background Worker type requires a worker plan (`starter` or higher) so the reminder process stays running 24/7 even when no HTTP traffic arrives.

---

## 4. Database Migrations

Migrations are managed with Alembic (`backend/alembic.ini`) plus an idempotent startup migration (`migrate_db()`).
To run migrations manually against any database pointed to by `DATABASE_URL`:

```bash
alembic -c backend/alembic.ini upgrade head
```

---

## 5. Testing Deployed Push Notifications (Windows 11 & Android)

1. Verify `/health` returns `{"status": "ok", "database": "connected", "vapid_configured": true}` over `https://<your-domain>`.
2. **Windows 11 (Chrome or Edge):**
   - Sign in at `https://<your-domain>/login.html`.
   - Go to **Settings → System-Level Push Notifications**, click **Enable Notifications**, and click **Allow**.
   - Click **Send Test Notification** and confirm the Windows 11 notification appears.
3. **Android (Chrome PWA):**
   - Open `https://<your-domain>` in Chrome on Android and sign into the same account.
   - Tap **⋮ → Install app** (or **Add to Home screen**).
   - Open the installed PWA, go to **Settings → Enable Notifications**, and click **Allow**.
   - Click **Send Test Notification** to confirm Android OS notification delivery.
4. **Closed-Tab Reminder Test:**
   - Schedule a task with a deadline or start time 12 minutes from now (10-minute reminder lead time).
   - **Completely close** all browser tabs/windows on Windows and Android.
   - At the scheduled reminder time (in `Asia/Kolkata`), `smartday-worker` processes the reminder and delivers the Web Push to both Windows 11 and Android simultaneously.
   - Clicking the OS notification opens SmartDay AI directly to the task/dashboard.

> **Important:** Operating systems control system notification sounds, Focus Assist / Do Not Disturb modes, and aggressive OEM battery savers; web applications cannot override device DND settings.
