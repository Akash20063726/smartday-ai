import os
import sys
from pathlib import Path
import uvicorn

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
sys.path.insert(0, str(BACKEND_DIR))

if __name__ == "__main__":
    reload_flag = os.environ.get("SMARTDAY_RELOAD", "0") == "1"
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, app_dir=str(BACKEND_DIR), reload=reload_flag)
