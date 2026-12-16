import hashlib
import os
import time
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import ANONYMOUS, ROOT, SESSION_PREFIX, Principal, hash_key, same
from .auth_api import build_auth_router
from .config import TTL_MAX_DAYS, TTL_MIN_DAYS, Settings
from .domains_api import build_domains_router, domain_check_lifespan
from .paging import PageParams, envelope, page_params
from .service import MailService, NoDomainAvailable, ProviderUnavailable
from .users_api import build_users_router

MAX_MAIL_BYTES = 2_000_000

# Dev only (DEV_RELOAD=1): reload the page when a static file or the server code changes.
DEV_SNIPPET = """<script>
(() => { let last; setInterval(async () => {
  try { const s = (await (await fetch('/__dev/stamp', {cache: 'no-store'})).json()).stamp;
    if (last && s !== last) location.reload(); last = s; } catch (e) {}
}, 700); })();
</script>"""


class CreateRequest(BaseModel):
    count: int = Field(1, ge=1, le=100)
    label: str = Field("", max_length=60)
    domain: str | None = Field(None, max_length=253)   # None = any healthy domain (automatic failover)
    ttl_days: int | None = Field(None, ge=TTL_MIN_DAYS, le=TTL_MAX_DAYS)   # None = ADDRESS_TTL_DAYS


class BulkDeleteRequest(BaseModel):
    addresses: list[str] = Field(min_length=1, max_length=500)


class CleanupRequest(BaseModel):
    days: int = Field(7, ge=0, le=3650)


def versioned_html(static: Path, name: str) -> str:
    """The page with `/static/x.js` turned into `/static/x.js?v=<content hash>`: browsers and the
    CDN may then keep each file for a year, and any edit changes its URL so nothing goes stale."""
    html = (static / name).read_text(encoding="utf-8")
    for f in static.iterdir():
        if f.is_file() and f.suffix in (".js", ".css"):
            digest = hashlib.sha256(f.read_bytes()).hexdigest()[:10]
            html = html.replace(f'"/static/{f.name}"', f'"/static/{f.name}?v={digest}"')
    return html


def _add_pages(app: FastAPI, static: Path) -> None:
    """Separate UIs: `/` users, `/admin` admins, `/login` and `/register` (the API enforces the role)."""
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.middleware("http")
    async def static_caching(request: Request, call_next):
        """`?v=<hash>` URLs never change content: cache them for a year (browser and Vercel's CDN,
        so they stop reaching the function). Anything else is re-checked on every load (ETag/304)."""
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            fixed = "v" in request.query_params and response.status_code == 200
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, s-maxage=31536000, immutable" if fixed else "no-cache")
        return response

    dev = os.environ.get("DEV_RELOAD") == "1"
    boot = str(time.time_ns())

    def page(name: str):
        if not dev:
            html = versioned_html(static, name)   # built once: the files cannot change while running
            return lambda: HTMLResponse(html, headers={"Cache-Control": "no-cache"})

        def serve():
            html = (static / name).read_text(encoding="utf-8")
            return HTMLResponse(html.replace("</body>", DEV_SNIPPET + "</body>"),
                                headers={"Cache-Control": "no-store"})
        return serve

    app.get("/", include_in_schema=False)(page("index.html"))
    app.get("/admin", include_in_schema=False)(page("admin.html"))
    app.get("/login", include_in_schema=False)(page("login.html"))
    app.get("/register", include_in_schema=False)(page("register.html"))

    if dev:
        @app.get("/__dev/stamp", include_in_schema=False)
        def dev_stamp():
            newest = max(f.stat().st_mtime_ns for f in static.iterdir() if f.is_file())
            return {"stamp": f"{boot}-{newest}"}


def create_app(service: MailService | None = None) -> FastAPI:
    service = service or MailService(Settings.from_env())
    cfg = service.settings
    app = FastAPI(title="MailGen - email test trên domain riêng", lifespan=domain_check_lifespan(service))

    def current(x_api_key: str = Header("")) -> Principal:
        if cfg.api_key and same(x_api_key, cfg.api_key):
            return ROOT
        owner = None
        if x_api_key:   # one lookup: the prefix says which table holds the token (each costs a DB trip)
            digest = hash_key(x_api_key)
            owner = (service.db.find_session_owner(digest) if x_api_key.startswith(SESSION_PREFIX)
                     else service.db.find_key_owner(digest))
        if owner:
            return Principal(owner["user_id"], owner["username"], owner["role"])
        if cfg.api_key or service.db.has_users():
            raise HTTPException(401, "Sai hoặc thiếu X-API-Key")
        return ANONYMOUS  # open mode: no API_KEY and no accounts yet

    def admin_only(p: Principal = Depends(current)) -> Principal:
        if not p.is_admin:
            raise HTTPException(403, "Cần quyền quản trị")
        return p

    def scope(p: Principal) -> int | None:
        """Owner filter for queries: admins see everything, users only their own."""
        return None if p.is_admin else p.user_id

    def existing(address: str, p: Principal) -> str:
        address = address.lower()
        row = service.db.get_address(address)
        if not row or (scope(p) is not None and row["owner_id"] != p.user_id):
            raise HTTPException(404, "Không tìm thấy địa chỉ")
        return address

    def housekeeping():
        """Delete expired addresses now and then (throttled): serverless has no background job."""
        service.purge_expired()

    api = APIRouter(prefix="/api", dependencies=[Depends(current), Depends(housekeeping)])

    @api.post("/addresses", status_code=201)
    def create(req: CreateRequest, p: Principal = Depends(current)):
        try:
            return service.create(req.count, req.label, p.user_id, (req.domain or "").lower() or None,
                                  req.ttl_days, p.username)
        except NoDomainAvailable as exc:
            raise HTTPException(409, str(exc)) from None
        except ProviderUnavailable as exc:
            raise HTTPException(502, str(exc)) from None

    @api.get("/addresses")
    def list_addresses(label: str | None = None, p: Principal = Depends(current),
                       pg: PageParams = Depends(page_params)):
        return envelope(service.db.page_addresses(label, scope(p), *pg), pg)

    @api.post("/addresses/delete")
    def delete_many(req: BulkDeleteRequest, p: Principal = Depends(current)):
        unique = list(dict.fromkeys(a.lower() for a in req.addresses))
        return {"deleted": service.db.delete_addresses(unique, scope(p), p.username)}

    @api.delete("/addresses/{address}", status_code=204)
    def delete(address: str, p: Principal = Depends(current)):
        service.db.delete_address(existing(address, p), p.username)

    @api.get("/addresses/{address}/messages")
    def messages(address: str, p: Principal = Depends(current), pg: PageParams = Depends(page_params)):
        return envelope(service.page_messages(existing(address, p), *pg), pg)

    @api.get("/addresses/{address}/latest")
    def latest(address: str, wait: float = Query(0, ge=0, le=60), p: Principal = Depends(current)):
        message = service.latest(existing(address, p), wait)
        if not message:
            raise HTTPException(404, "Chưa có thư")
        return message

    @api.get("/export.csv")
    def export(p: Principal = Depends(current)):
        return Response(service.export_csv(scope(p)), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=addresses.csv"})

    @api.post("/cleanup")
    def cleanup(req: CleanupRequest, p: Principal = Depends(admin_only)):
        return {"deleted": service.db.cleanup(req.days, p.username)}

    @api.get("/stats", dependencies=[Depends(admin_only)])
    def stats():
        """Dashboard totals (users, active admins, live addresses, domains) in two small queries."""
        return {**service.db.user_stats(), "domains": service.db.domain_counts()}

    HistoryStatus = Literal["all", "active", "deleted"]

    @api.get("/history", dependencies=[Depends(admin_only)])
    def history(q: str = Query("", max_length=120), status: HistoryStatus = "all",
                pg: PageParams = Depends(page_params)):
        """Every address ever created, newest first, including deleted and expired ones."""
        return {**service.db.list_history(q, status, *pg), "limit": pg.limit, "offset": pg.offset}

    @api.get("/history.csv", dependencies=[Depends(admin_only)])
    def history_csv(q: str = Query("", max_length=120), status: HistoryStatus = "all"):
        return Response(service.history_csv(q, status), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=address-history.csv"})

    app.include_router(api)
    app.include_router(build_auth_router(service))
    app.include_router(build_users_router(service, current, admin_only))
    app.include_router(build_domains_router(service, current, admin_only))

    @app.post("/ingest")
    async def ingest(request: Request, x_ingest_token: str = Header(""),
                     x_rcpt_to: str = Header(...), x_mail_from: str = Header("")):
        if not cfg.ingest_token or not same(x_ingest_token, cfg.ingest_token):
            raise HTTPException(401, "Token không hợp lệ")
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_MAIL_BYTES:
                raise HTTPException(413, "Thư quá lớn")
        return {"stored": service.ingest_raw(x_rcpt_to, x_mail_from, bytes(raw))}

    _add_pages(app, Path(__file__).parent / "static")

    return app
