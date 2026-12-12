import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

from kiuo.vmoto_api import VmotoClient, VmotoError  # noqa: E402

# Lista con la forma que devuelve /iot/selectButtonVehicleControl/1
BUTTONS = [
    {"id": 1, "type": 1, "typeName": "寻车", "typeNameEn": "Find Vehicle"},
    {"id": 4, "type": 4, "typeName": "禁止骑行", "typeNameEn": "Forbidation"},
    {"id": 20, "type": 4, "typeName": "恢复", "typeNameEn": "Recover"},
    {"id": 5, "type": 5, "typeName": "限速", "typeNameEn": "Speed Limit"},
    {"id": 21, "type": 13, "typeName": "解防", "typeNameEn": "Unfreeze"},
    {"id": 30, "type": 16, "typeName": "指令", "typeNameEn": "Command"},
]


@pytest.fixture
def client(monkeypatch):
    c = VmotoClient("https://x", "u", "p")
    sent = []
    monkeypatch.setattr(c, "vehicle_buttons", lambda force=False: BUTTONS)
    monkeypatch.setattr(c, "post", lambda path, body: sent.append((path, body)) or {"isSuccess": True, "code": 200})
    c.sent = sent
    return c


def test_recover_like_platform(client):
    _, b, body = client.vehicle_command(10964, "desbloquear")
    assert body == {"vehicleId": 10964, "code": 4, "vehicleCodeId": 20, "typeName": "Recover", "speedLimit": 0}


def test_forbid_like_platform(client):
    _, _, body = client.vehicle_command(10964, "bloquear")
    assert body["code"] == 4 and body["vehicleCodeId"] == 4 and body["speedLimit"] == 1


def test_resolves_by_type_when_id_differs(client):
    _, _, body = client.vehicle_command(1, "desarmar_alarma")
    assert body["code"] == 13 and body["vehicleCodeId"] == 21 and body["typeName"] == "Unfreeze"


def test_speed_limit_requires_value(client):
    with pytest.raises(VmotoError):
        client.vehicle_command(1, "limitar_velocidad")
    _, _, body = client.vehicle_command(1, "limitar_velocidad", speed_limit=25)
    assert body["speedLimit"] == 25 and body["code"] == 5


def test_free_command_blocked(client):
    with pytest.raises(VmotoError):
        client.vehicle_command(1, button_id=30)


def test_fallback_without_button_list(monkeypatch):
    c = VmotoClient("https://x", "u", "p")
    def boom(force=False):
        raise VmotoError("sin red")
    monkeypatch.setattr(c, "vehicle_buttons", boom)
    monkeypatch.setattr(c, "post", lambda path, body: {"isSuccess": True})
    _, _, body = c.vehicle_command(1, "desbloquear")
    assert body == {"vehicleId": 1, "code": 4, "vehicleCodeId": 20, "speedLimit": 0}
