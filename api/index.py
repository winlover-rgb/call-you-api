# -*- coding: utf-8 -*-
"""نقطة دخول Vercel: تستورد تطبيق FastAPI من main.py وتغلّفه بمحوّل
ASGI صغير يحذف بادئة المسار (مثل /api) التي قد يضيفها توجيه Vercel،
حتى تصل الطلبات إلى مسارات التطبيق كما هي — نفس نمط «كل دنديط»."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from main import app as _fastapi_app  # noqa: E402


class _PrefixStrip:
    """يحوّل /api/clips/poll إلى /clips/poll قبل وصوله لـ FastAPI."""

    def __init__(self, app, prefixes=("/api",)):
        self.app = app
        self.prefixes = prefixes

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            path = scope.get("path", "")
            for prefix in self.prefixes:
                if path == prefix or path.startswith(prefix + "/"):
                    scope = dict(scope)
                    scope["path"] = path[len(prefix):] or "/"
                    scope["raw_path"] = scope["path"].encode()
                    break
        await self.app(scope, receive, send)


app = _PrefixStrip(_fastapi_app)
