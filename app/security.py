from fastapi import Header, HTTPException
from app.config import settings
from secrets import compare_digest


ALLOWED_ROLES = {"witness", "responder", "ambulance", "hospital", "dispatcher", "admin"}


def valid_demo_token(token: str) -> bool:
    return settings.public_judging_demo or not settings.demo_access_token or compare_digest(token.encode(),settings.demo_access_token.encode())

def require_role(*allowed: str):
    def dependency(x_user_role: str = Header(default="witness"), x_demo_token: str = Header(default="")):
        if not valid_demo_token(x_demo_token): raise HTTPException(401,"Enter the private demo access code")
        role = x_user_role.strip().lower()
        if role not in ALLOWED_ROLES:
            raise HTTPException(status_code=401, detail="Unknown user role")
        if allowed and role not in allowed and role != "admin":
            raise HTTPException(status_code=403, detail="Insufficient role")
        return role
    return dependency
