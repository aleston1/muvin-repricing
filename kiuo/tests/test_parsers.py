import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from kiuo.parsers import parse_topic, load_payload, parse_car, parse_bms, parse_box  # noqa: E402
from tools import samples  # noqa: E402


def test_topic():
    assert parse_topic("message/vmoto/telemetry/CAR-524072700300001") == ("CAR", "524072700300001", "CAR-524072700300001")
    assert parse_topic("message/vmoto/telemetry/BMS-TS72402408140003")[0] == "BMS"
    assert parse_topic("message/vmoto/otra/cosa")[0] is None


def test_payload_keys_with_spaces():
    p = load_payload(json.dumps({" BMSINFO_battery_voltage_1 ": 74}))
    assert "BMSINFO_battery_voltage_1" in p


def test_car():
    _, p = samples.car(soc=55, speed=30)
    s, alarms = parse_car(load_payload(json.dumps(p)))
    assert s["soc"] == 55 and s["velocidad"] == 30 and s["lat"] == samples.BASE_LAT
    assert s["corriente_a"] == 12.5
    assert s["estado_velocidad"] == "Normal"
    assert s["baterias"][0]["sn"] == "AT6045230613Q678" and s["baterias"][0]["soc"] == 55
    assert alarms == []


def test_car_alarms_and_lock():
    _, p = samples.car(ALARM_against_theft_alarm=1, BMS_power_supply_short_circuit_condition=1,
                       STATUS_vehicle_deceleration_condition=1)
    s, alarms = parse_car(p)
    labels = {a["label"] for a in alarms}
    assert "Alarma antirrobo" in labels and "Batería: cortocircuito" in labels
    assert s["estado_velocidad"].startswith("Bloqueada")
    _, p = samples.car(STATUS_vehicle_deceleration_condition=25)
    assert parse_car(p)[0]["estado_velocidad"] == "Limitada a 25 km/h"


def test_car_zero_gps_ignored():
    _, p = samples.car(lat=0, lon=0)
    s, _ = parse_car(p)
    assert s["lat"] is None


def test_bms():
    _, p = samples.bms(soc=805)
    p["0300230001"] = 4
    s, alarms = parse_bms(p)
    assert s["soc"] == 80.5 and s["voltaje_v"] == 74.2 and s["estado"] == "Descargando"
    assert alarms[0]["severity"] == "alta" and "bajo voltaje" in alarms[0]["label"]


def test_box():
    _, p = samples.box()
    p["410_alarmList"].append({"id": "02003002"})
    s, alarms = parse_box(p, full_soc=90)
    assert len(s["puertas"]) == 6
    assert s["baterias_total"] == 3 and s["baterias_listas"] == 2 and s["puertas_vacias"] == 3
    d4 = [d for d in s["puertas"] if d["puerta"] == "4"][0]
    assert d4["soc"] == 60 and d4["min_para_carga_completa"] == 95 and not d4["lista"]
    assert len(alarms) == 1 and "puerta 2" in alarms[0]["label"]


def test_box_door_disabled_not_counted():
    _, p = samples.box()
    p["02118001-1"] = 0
    s, _ = parse_box(p)
    assert s["baterias_listas"] == 1
