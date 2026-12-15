"""ASGI entrypoint for hosts that look for a module-level FastAPI `app` (e.g. Vercel).

Locally you can still run: uvicorn app:app  (or python dev.py for auto-reload).
"""
from mailgen.api import create_app

app = create_app()
