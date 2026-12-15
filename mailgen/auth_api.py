"""Password login, registration and logout (/api/login, /api/register, /api/logout)."""
import sqlite3
import time
from collections import defaultdict, deque
from datetime import timedelta

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from .auth import DUMMY_HASH, hash_key, hash_password, new_session_token, verify_password
from .service import MailService
from .users_api import PASSWORD_MIN, NewUser

SESSION_TTL = timedelta(days=7)
MAX_FAILURES, FAILURE_WINDOW = 5, 300.0   # failed logins allowed per username per window (seconds)


class Login(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=200)


class Register(NewUser):
    password: str = Field(min_length=PASSWORD_MIN, max_length=200)


def build_auth_router(service: MailService) -> APIRouter:
    db, router = service.db, APIRouter(prefix="/api")
    failures: dict[str, deque] = defaultdict(deque)

    def start_session(user_id: int) -> str:
        token = new_session_token()
        db.create_session(user_id, hash_key(token), SESSION_TTL)
        return token

    def throttled(username: str) -> bool:
        recent = failures[username]
        while recent and time.monotonic() - recent[0] > FAILURE_WINDOW:
            recent.popleft()
        return len(recent) >= MAX_FAILURES

    @router.post("/login")
    def login(req: Login):
        username = req.username.strip().lower()
        if throttled(username):
            raise HTTPException(429, "Too many attempts, try again later")
        row = db.find_login(username)
        ok = verify_password(req.password, row["password_hash"] if row else DUMMY_HASH)
        if not (row and ok and row["active"]):
            failures[username].append(time.monotonic())
            raise HTTPException(401, "Wrong username or password")
        failures.pop(username, None)
        user = db.get_user(row["id"])
        return {"token": start_session(user["id"]), "role": user["role"], "user": user}

    @router.post("/register", status_code=201)
    def register(req: Register):
        if not service.settings.api_key and not db.has_users():
            raise HTTPException(403, "Create the first admin before opening registration")
        try:   # role is always "user": admins are made by admins only
            user = db.create_user(req.username, req.display_name.strip(), req.email, "user",
                                  hash_password(req.password))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Username already exists") from None
        return {"token": start_session(user["id"]), "role": "user", "user": user}

    @router.post("/logout", status_code=204)
    def logout(x_api_key: str = Header("")):
        db.delete_session(hash_key(x_api_key))   # no-op for API keys and unknown tokens

    return router
