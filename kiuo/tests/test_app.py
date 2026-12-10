import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from kiuo import create_app  # noqa: E402
from kiuo.config import Config  # noqa: E402
from tools import samples  # noqa: E402


@pytest.fixture
def client(tmp_path):
    class C(Config):
        DATABASE_URL = f"sqlite:///{tmp_path}/t.db"
        ADMIN_PASSWORD = "secreta"
    app = create_app(start_workers=False, config=C)
    return app.test_client()


def login_admin(c):
    assert c.post("/api/admin/login", json={"password": "secreta"}).status_code == 200


def test_admin_requires_login(client):
    assert client.get("/api/admin/overview").status_code == 401
    assert client.post("/api/admin/login", json={"password": "mal"}).status_code == 401


def test_flow(client):
    login_admin(client)
    for topic, p in (samples.car(), samples.box(), samples.bms()):
        r = client.post("/api/admin/ingest", json={"topic": topic, "payload": p})
        assert r.status_code == 200, r.json
    # mensaje parcial: no borra lo anterior
    client.post("/api/admin/ingest", json={"topic": "message/vmoto/telemetry/CAR-524072700300001",
                                           "payload": {"STATUS_battery_capacity": 15}})
    ov = client.get("/api/admin/overview").json
    car = [d for d in ov["devices"] if d["kind"] == "CAR"][0]
    assert car["soc"] == 15 and car["lat"] == samples.BASE_LAT and car["online"]

    # alarma se abre y se cierra
    t, p = samples.car(ALARM_against_theft_alarm=1)
    client.post("/api/admin/ingest", json={"topic": t, "payload": p})
    assert any(a["label"] == "Alarma antirrobo" for a in client.get("/api/admin/overview").json["alarms"])
    t, p = samples.car()
    client.post("/api/admin/ingest", json={"topic": t, "payload": p})
    assert not client.get("/api/admin/overview").json["alarms"]

    det = client.get("/api/admin/device/CAR-524072700300001").json
    assert det["track"] and det["messages"]

    # rider
    r = client.post("/api/admin/riders", json={"name": "Juan Pérez", "phone": "11 5555-1234",
                                                "vehicle": "CAR-524072700300001", "nfc_code": "71408221"})
    pin = r.json["pin"]
    assert len(pin) == 6
    assert client.post("/api/admin/riders", json={"name": "Otro", "phone": "1155559999",
                                                   "vehicle": "CAR-524072700300001"}).status_code == 400
    client.post("/api/admin/logout")
    assert client.post("/api/rider/login", json={"phone": "1155551234", "pin": "000000" if pin != "000000" else "1"}).status_code == 401
    assert client.post("/api/rider/login", json={"phone": "+54 11 5555 1234".replace("+54 ", ""), "pin": pin}).status_code == 200
    me = client.get("/api/rider/me").json
    assert me["moto"]["soc"] == 80 and me["cabinets"][0]["listas"] == 2
    assert me["cabinets"][0]["distancia_km"] < 2
    # el rider no puede usar el panel
    assert client.get("/api/admin/overview").status_code == 401
    # comando sin API configurada => error claro
    r = client.post("/api/rider/command", json={"action": "buscar"})
    assert r.status_code == 400 and "VMOTO" in r.json["error"]
    assert client.post("/api/rider/command", json={"action": "apagar"}).status_code == 403
