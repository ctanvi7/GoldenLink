from fastapi import Header, HTTPException


ALLOWED_ROLES = {"witness", "responder", "ambulance", "hospital", "dispatcher", "admin"}


def require_role(*allowed: str):
    def dependency(x_user_role: str = Header(default="witness")):
        role = x_user_role.strip().lower()
        if role not in ALLOWED_ROLES:
            raise HTTPException(status_code=401, detail="Unknown user role")
        if allowed and role not in allowed and role != "admin":
            raise HTTPException(status_code=403, detail="Insufficient role")
        return role
    return dependency
