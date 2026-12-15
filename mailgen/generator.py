"""Generate random English names and matching email addresses."""
import re
import secrets
import unicodedata

_FIRST = ("James John Robert Michael William David Richard Joseph Thomas Daniel Matthew Anthony Mark Steven Paul "
          "Andrew Joshua Kevin Brian George Edward Ryan Jacob Nathan Henry Oliver Jack Liam Noah Ethan "
          "Mary Patricia Jennifer Linda Elizabeth Barbara Susan Jessica Sarah Karen Nancy Emily Emma Olivia "
          "Sophia Isabella Charlotte Amelia Grace Hannah Chloe Lily Natalie Rachel Laura Megan Anna Ella").split()
_LAST = ("Smith Johnson Williams Brown Jones Garcia Miller Davis Wilson Anderson Taylor Thomas Moore Jackson "
         "Martin Lee Thompson White Harris Clark Lewis Robinson Walker Young Allen King Wright Scott Green "
         "Baker Adams Nelson Hill Campbell Mitchell Roberts Carter Phillips Evans Turner Parker Collins "
         "Edwards Stewart Morris Murphy Cook Rogers Morgan Cooper Reed Bailey Bell Kelly Howard Ward").split()


def ascii_slug(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", text.lower())


def random_identity(domain: str) -> tuple[str, str]:
    """Return (full name, email address)."""
    first, last = secrets.choice(_FIRST), secrets.choice(_LAST)
    local = f"{ascii_slug(first)}.{ascii_slug(last)}{secrets.randbelow(10**6):06d}"
    return f"{first} {last}", f"{local}@{domain}"
