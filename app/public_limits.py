"""Coarse single-process public demo request budgets, not user authentication."""
from collections import defaultdict, deque
from threading import Lock
from time import monotonic

_windows=defaultdict(deque)
_lock=Lock()
_WINDOW=3600

def allow_public_request(method,path):
    if not path.startswith("/api/"):
        return True
    if path=="/api/voice/extract":
        bucket,limit="voice",30
    elif path.startswith("/api/directory/") or path.endswith("/optimise") or path.startswith("/api/simulation/") or path.startswith("/api/analytics/") or path.endswith("/reject") or path.endswith("/readiness") or path.endswith("/status"):
        bucket,limit="compute",180
    elif method not in ("GET","HEAD","OPTIONS"):
        bucket,limit="mutation",600
    else:
        return True
    with _lock:
        now=monotonic()
        q=_windows[bucket]
        while q and q[0]<=now-_WINDOW:
            q.popleft()
        if len(q)>=limit:
            return False
        q.append(now)
        return True
