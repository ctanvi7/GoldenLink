"""Start the synthetic demonstration service."""
import os
import subprocess
import sys

if __name__ == "__main__":
    subprocess.run([sys.executable,"seed_demo.py"],check=True)
    os.execv(sys.executable,[sys.executable,"-m","uvicorn","app.main:app","--host","0.0.0.0","--port",os.getenv("PORT","8000"),"--timeout-graceful-shutdown","5"])
