"""Trích mã xác nhận (OTP) và link từ nội dung thư."""
import re
from html.parser import HTMLParser

_KEYWORD = r"(?:otp|code|mã|passcode|pin|verification|xác\s*(?:nhận|minh|thực))"
_DIGITS = r"(?<![\w.,/-])(\d{4,8})(?![\w/-]|[.,]\d)"
_URL = r"https?://[^\s<>\"')\]]+"


class _Html(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text, self.links, self._skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self._skip += 1
        href = dict(attrs).get("href")
        if tag == "a" and href and href.startswith(("http://", "https://")):
            self.links.append(href)

    def handle_endtag(self, tag):
        if tag in ("style", "script") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.text.append(data)


def _parse(html: str) -> _Html:
    p = _Html()
    p.feed(html or "")
    p.close()
    return p


def extract(subject: str, text: str, html: str) -> dict:
    parsed = _parse(html)
    body = text or " ".join(parsed.text)
    content = re.sub(_URL, " ", f"{subject}\n{body}")
    # Ưu tiên số đứng gần từ khoá; không có thì lấy mọi dãy 4-8 chữ số.
    near = re.findall(rf"{_KEYWORD}[^\d]{{0,60}}?{_DIGITS}", content, re.I)
    codes = near or re.findall(_DIGITS, content)
    links = parsed.links + [u.rstrip(".,;") for u in re.findall(_URL, text or "")]
    return {"codes": list(dict.fromkeys(codes)), "links": list(dict.fromkeys(links))}
