from pathlib import Path
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import config
from .database import get_db, migrate_db
from .routes import auth, settings, tasks, dashboard, notifications, assistant, push
from .services import push_service

# Run safe database migration on startup
migrate_db()

app = FastAPI(
    title="SmartDay AI — AI-Based Personal Assistant Using Intelligent Agents",
    description="Multi-agent personal productivity assistant with system-level Web Push notifications.",
    version="5.0.0",
)

# Production-aware CORS configuration
allow_creds = config.ALLOWED_ORIGINS != ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=allow_creds,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register API routers
app.include_router(auth.router)
app.include_router(settings.router)
app.include_router(tasks.router)
app.include_router(dashboard.router)
app.include_router(notifications.router)
app.include_router(assistant.router)
app.include_router(push.router)


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    """Health check endpoint for Render web service monitoring."""
    try:
        db.execute(text("SELECT 1"))
        db_status = "connected"
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={"status": "unhealthy", "database": str(exc)},
        )

    diag = push_service.validate_vapid_configuration()
    return {
        "status": "ok",
        "database": db_status,
        "environment": config.ENVIRONMENT,
        "vapid_configured": diag["valid"],
        "vapid_error": diag["error"],
        "default_timezone": config.DEFAULT_TIMEZONE,
    }


# Frontend directory and PWA / SPA routes
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


@app.get("/sw.js")
async def serve_service_worker():
    """Serves the Service Worker from root scope with no-cache headers."""
    return FileResponse(
        FRONTEND / "sw.js",
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache, no-store, must-revalidate",
        },
    )


@app.get("/manifest.webmanifest")
@app.get("/manifest.json")
async def serve_manifest():
    """Serves the PWA Web App Manifest."""
    return FileResponse(
        FRONTEND / "manifest.webmanifest",
        media_type="application/manifest+json",
    )


@app.get("/login")
@app.get("/login.html")
@app.get("/register")
@app.get("/register.html")
@app.get("/dashboard")
@app.get("/dashboard.html")
async def serve_spa_pages():
    """Serves the SPA entry page for direct navigation to login, register, and dashboard URLs."""
    return FileResponse(FRONTEND / "index.html")


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
