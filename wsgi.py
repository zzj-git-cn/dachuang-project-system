"""Vercel / WSGI 部署入口（本地开发与 pytest 仍使用 app:create_app）。"""

from __future__ import annotations

import os
import shutil

from app import create_app


def _build_app():
    if os.environ.get("VERCEL"):
        vercel_db = "/tmp/dachuang.db"
        vercel_uploads = "/tmp/uploads"
        seed_db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "dachuang.db")
        if os.path.exists(seed_db) and not os.path.exists(vercel_db):
            shutil.copyfile(seed_db, vercel_db)
        os.makedirs(vercel_uploads, exist_ok=True)
        application = create_app(vercel_db)
        application.config["UPLOAD_DIR"] = vercel_uploads
        return application
    return create_app()


app = _build_app()
