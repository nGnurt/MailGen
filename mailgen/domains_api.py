"""Mail-domain management (/api/domains) and the periodic MX health check."""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, field_validator

from .paging import PageParams, envelope, page_params
from .auth import Principal
from .config import check_domain_name
from .mailtm import MailTmError
from .service import MailService

log = logging.getLogger("mailgen")


class NewDomain(BaseModel):
    name: str = Field(max_length=253)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return check_domain_name(v)


class DomainPatch(BaseModel):
    active: bool


def build_domains_router(service: MailService, current, admin_only) -> APIRouter:
    db, router = service.db, APIRouter(prefix="/api/domains", dependencies=[Depends(current)])

    def domain_or_404(name: str) -> str:
        name = name.lower()
        if not db.get_domain(name):
            raise HTTPException(404, "Domain not found")
        return name

    @router.get("")
    def list_domains(p: Principal = Depends(current), pg: PageParams = Depends(page_params)):
        """Admins get every domain with its health (plus `usable`: how many can take new
        addresses, across all pages); users only the ones they can create on."""
        if p.is_admin:
            counts = db.domain_counts()
            return envelope(db.page_domains(None, *pg), pg, usable=counts["usable"], mailtm=counts["mailtm"])
        return envelope(db.page_usable_domains(*pg), pg)

    @router.post("", status_code=201, dependencies=[Depends(admin_only)])
    def add_domain(req: NewDomain):
        if not db.add_domain(req.name):
            raise HTTPException(409, "Domain already exists")
        service.check_domains([req.name])
        return db.get_domain(req.name)

    @router.patch("/{name}", dependencies=[Depends(admin_only)])
    def set_active(patch: DomainPatch, name: str = Depends(domain_or_404)):
        db.set_domain_active(name, patch.active)
        return db.get_domain(name)

    @router.delete("/{name}", status_code=204, dependencies=[Depends(admin_only)])
    def delete_domain(name: str = Depends(domain_or_404)):
        db.delete_domain(name)
        return Response(status_code=204)

    @router.post("/mailtm", dependencies=[Depends(admin_only)])
    def enable_mailtm():
        """Use mail.tm's free public domains (mailboxes are read through the mail.tm API)."""
        try:
            return service.enable_mailtm()
        except MailTmError as exc:
            raise HTTPException(502, "mail.tm is not responding") from exc

    @router.post("/check", dependencies=[Depends(admin_only)])
    def check_now():
        return service.check_domains()

    return router


def domain_check_lifespan(service: MailService):
    """Lifespan that re-checks every domain at start-up and then every DOMAIN_CHECK_HOURS."""
    hours = service.settings.domain_check_hours

    async def loop():
        while True:
            try:
                await asyncio.to_thread(service.check_domains)
            except Exception:   # never let one bad run stop future checks
                log.exception("Kiểm tra domain định kỳ thất bại")
            await asyncio.sleep(hours * 3600)

    @asynccontextmanager
    async def lifespan(_app):
        task = asyncio.create_task(loop()) if hours > 0 else None
        try:
            yield
        finally:
            if task:
                task.cancel()
    return lifespan
