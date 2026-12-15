"""Client for the free mail.tm temporary-mail API (https://docs.mail.tm).

Terms of use (checked 2026-12-15): free, no API key; no illegal use, no reselling, no proxying or
mirroring the API, and a visible link back to mail.tm is required (the web UI shows one).
Rate limit: 8 requests per second per IP, so calls are spaced out here.
"""
import threading
import time

import httpx

BASE_URL = "https://api.mail.tm"
PROVIDER = "mailtm"
MIN_INTERVAL = 0.15   # seconds between requests: stays under 8 per second


class MailTmError(Exception):
    """mail.tm refused the request (`status` is the HTTP code) or could not be reached (`status` 0)."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class MailTm:
    def __init__(self, http: httpx.Client, base_url: str = BASE_URL, min_interval: float = MIN_INTERVAL):
        self.http, self.base, self.min_interval = http, base_url.rstrip("/"), min_interval
        self._lock, self._last = threading.Lock(), 0.0

    def _call(self, method: str, path: str, token: str | None = None, **kw) -> httpx.Response:
        with self._lock:   # space requests out across threads
            wait = self._last + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
        headers = {"accept": "application/json", **({"authorization": f"Bearer {token}"} if token else {})}
        try:
            r = self.http.request(method, self.base + path, headers=headers, **kw)
        except httpx.HTTPError as exc:
            raise MailTmError(f"mail.tm unreachable: {exc}") from exc
        if r.status_code >= 400:
            raise MailTmError(f"mail.tm {method} {path} -> {r.status_code}", r.status_code)
        return r

    def domains(self) -> list[dict]:
        """[{'domain': str, 'isActive': bool}, ...] currently offered to the public."""
        return [d for d in self._call("GET", "/domains").json() if not d.get("isPrivate")]

    def create_account(self, address: str, password: str) -> tuple[str, str]:
        """(account id, address as mail.tm stored it). mail.tm drops dots from the local part and
        answers 422 for a taken or refused username."""
        data = self._call("POST", "/accounts", json={"address": address, "password": password}).json()
        return data["id"], data["address"].lower()

    def token(self, address: str, password: str) -> str:
        return self._call("POST", "/token", json={"address": address, "password": password}).json()["token"]

    def messages(self, token: str) -> list[dict]:
        return self._call("GET", "/messages", token).json()

    def message(self, token: str, message_id: str) -> dict:
        return self._call("GET", f"/messages/{message_id}", token).json()
