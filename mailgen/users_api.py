"""User accounts and API-key management endpoints (/api/users, /api/me)."""
import re
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field, field_validator

from .auth import Principal, hash_key, hash_password, new_key, verify_password
from .config import TTL_MAX_DAYS, TTL_MIN_DAYS
from .paging import PageParams, envelope, page_params
from .service import MailService

USERNAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{2,31}")
Role = Literal["admin", "user"]
PASSWORD_MIN = 8


def _check_email(v: str | None) -> str | None:
    v = v.strip() if v else v
    if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
        raise ValueError("invalid email")
    return v


class NewUser(BaseModel):
    username: str
    display_name: str = Field("", max_length=80)
    email: str = Field("", max_length=120)
    role: Role = "user"
    password: str | None = Field(None, min_length=PASSWORD_MIN, max_length=200)

    @field_validator("username")
    @classmethod
    def _username(cls, v: str) -> str:
        v = v.strip().lower()
        if not USERNAME_RE.fullmatch(v):
            raise ValueError("3-32 chars: a-z, 0-9, dot, dash, underscore")
        return v

    _email = field_validator("email")(_check_email)


class UserPatch(BaseModel):
    display_name: str | None = Field(None, max_length=80)
    email: str | None = Field(None, max_length=120)
    role: Role | None = None
    active: bool | None = None

    _email = field_validator("email")(_check_email)


class PasswordChange(BaseModel):
    current_password: str = Field("", max_length=200)
    new_password: str = Field(min_length=PASSWORD_MIN, max_length=200)


class NewKey(BaseModel):
    name: str = Field("", max_length=60)


def build_users_router(service: MailService, current, admin_only) -> APIRouter:
    db, router = service.db, APIRouter(prefix="/api", dependencies=[Depends(current)])

    def user_or_404(user_id: int) -> dict:
        user = db.get_user(user_id)
        if not user:
            raise HTTPException(404, "User not found")
        return user

    def self_or_admin(user_id: int, p: Principal = Depends(current)) -> int:
        if not p.is_admin and p.user_id != user_id:
            raise HTTPException(403, "Not allowed")
        user_or_404(user_id)
        return user_id

    def issue_key(user_id: int, name: str) -> dict:
        secret, prefix, digest = new_key()
        return {**db.create_key(user_id, name, prefix, digest), "key": secret}

    def guard_last_admin(user: dict, *, demoting: bool) -> None:
        """Without the env API_KEY, at least one active admin user must remain."""
        if demoting and user["role"] == "admin" and user["active"] \
                and not service.settings.api_key and db.count_active_admins(excluding=user["id"]) == 0:
            raise HTTPException(400, "Cannot remove the last active admin")

    @router.get("/me")
    def me(p: Principal = Depends(current)):
        profile = db.get_user(p.user_id) if p.user_id else None
        return {"username": p.username, "role": p.role, "user": profile,
                "auth_required": bool(service.settings.api_key) or db.has_users(),
                "ttl": {"default": service.settings.address_ttl_days, "min": TTL_MIN_DAYS, "max": TTL_MAX_DAYS}}

    @router.get("/users", dependencies=[Depends(admin_only)])
    def list_users(pg: PageParams = Depends(page_params)):
        return envelope(db.page_users(*pg), pg)

    @router.get("/users/{user_id}", dependencies=[Depends(admin_only)])
    def get_user(user_id: int):
        """One user (the admin detail pane may show a user that is not on the current page)."""
        return user_or_404(user_id)

    @router.post("/users", status_code=201, dependencies=[Depends(admin_only)])
    def create_user(req: NewUser):
        bootstrap = not service.settings.api_key and not db.has_users()
        try:
            user = db.create_user(req.username, req.display_name.strip(), req.email,
                                  "admin" if bootstrap else req.role,
                                  hash_password(req.password) if req.password else "")
        except db.IntegrityError:
            raise HTTPException(409, "Username already exists") from None
        return {"user": user, "key": issue_key(user["id"], "default")}

    @router.patch("/users/{user_id}")
    def update_user(user_id: int, patch: UserPatch, p: Principal = Depends(current)):
        user = user_or_404(user_id)
        privileged = patch.role is not None or patch.active is not None
        if privileged and not p.is_admin:
            raise HTTPException(403, "Only admins can change role or status")
        if not p.is_admin and p.user_id != user_id:
            raise HTTPException(403, "Not allowed")
        guard_last_admin(user, demoting=patch.role == "user" or patch.active is False)
        return db.update_user(user_id, **patch.model_dump())

    @router.delete("/users/{user_id}", status_code=204, dependencies=[Depends(admin_only)])
    def delete_user(user_id: int):
        guard_last_admin(user_or_404(user_id), demoting=True)
        db.delete_user(user_id)
        return Response(status_code=204)

    @router.post("/users/{user_id}/password", status_code=204)
    def change_password(req: PasswordChange, user_id: int = Depends(self_or_admin),
                        p: Principal = Depends(current), x_api_key: str = Header("")):
        """Your own password needs the current one; an admin resets someone else's without it.
        Every other session of that user is signed out."""
        if p.user_id == user_id:
            stored = db.find_login(db.get_user(user_id)["username"])["password_hash"]
            if stored and not verify_password(req.current_password, stored):
                raise HTTPException(400, "Current password is wrong")
        db.set_password(user_id, hash_password(req.new_password))
        db.delete_sessions(user_id, keep=hash_key(x_api_key) if p.user_id == user_id else None)
        return Response(status_code=204)

    @router.get("/users/{user_id}/keys")
    def list_keys(user_id: int = Depends(self_or_admin), pg: PageParams = Depends(page_params)):
        return envelope(db.page_keys(user_id, *pg), pg)

    @router.post("/users/{user_id}/keys", status_code=201)
    def create_key(req: NewKey, user_id: int = Depends(self_or_admin)):
        return issue_key(user_id, req.name.strip())

    @router.delete("/users/{user_id}/keys/{key_id}", status_code=204)
    def revoke_key(key_id: int, user_id: int = Depends(self_or_admin)):
        if not db.revoke_key(user_id, key_id):
            raise HTTPException(404, "Key not found or already revoked")
        return Response(status_code=204)

    return router
