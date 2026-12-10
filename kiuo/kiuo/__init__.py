import logging
import os
from datetime import timedelta

from flask import Flask, send_from_directory

from .config import Config, env
from .db import Session, init_db
from .vmoto_api import VmotoClient
from .web import admin, rider
from .workers import start_background, start_mqtt

STATIC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")


def create_app(start_workers=True, config=Config):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    app = Flask(__name__, static_folder=STATIC, static_url_path="/static")
    app.secret_key = config.SECRET_KEY
    app.config.update(
        KIUO=config,
        VMOTO=VmotoClient(config.VMOTO_API, config.VMOTO_USER, config.VMOTO_PASSWORD),
        RIDER_COMMANDS=env("RIDER_COMMANDS", "buscar,abrir_asiento"),
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=env("COOKIE_SECURE", "0") == "1",
    )
    init_db(config.DATABASE_URL)
    app.register_blueprint(admin)
    app.register_blueprint(rider)

    @app.teardown_appcontext
    def _remove_session(exc=None):
        Session.remove()

    @app.get("/")
    @app.get("/rider")
    def rider_page():
        return send_from_directory(STATIC, "rider.html")

    @app.get("/flota")
    def admin_page():
        return send_from_directory(STATIC, "flota.html")

    @app.get("/manifest.webmanifest")
    def manifest():
        return send_from_directory(STATIC, "manifest.webmanifest", mimetype="application/manifest+json")

    @app.get("/sw.js")
    def sw():
        return send_from_directory(STATIC, "sw.js", mimetype="application/javascript")

    @app.get("/health")
    def health():
        return {"ok": True}

    if start_workers:
        start_mqtt(config)
        start_background(app.config["VMOTO"], config)
    return app
