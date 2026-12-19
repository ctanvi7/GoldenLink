"""Container startup; require a private token unless public judging is explicitly enabled."""
import os
import re
import subprocess
import sys
from app.config import settings

if __name__ == "__main__":
    if not settings.public_judging_demo and not re.fullmatch(r"[A-Za-z0-9_-]{24,}", settings.demo_access_token):
        sys.exit("Container requires DEMO_ACCESS_TOKEN: at least 24 URL-safe letters, digits, underscore or hyphen.")
    subprocess.run([sys.executable,"seed_demo.py"],check=True)
    os.execv(sys.executable,[sys.executable,"-m","uvicorn","app.main:app","--host","0.0.0.0","--port",os.getenv("PORT","8000"),"--timeout-graceful-shutdown","5"])
