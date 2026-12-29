"""Cloudflare Python Workers entry point."""

from workers import asgi

from api.app import app

Default = asgi.entrypoint(app)
