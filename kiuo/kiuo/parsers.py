"""Decodificación de los mensajes MQTT de la plataforma VMOTO (motos, baterías y gabinetes).

Topic: message/vmoto/telemetry/{TIPO}-{SN}
  TIPO: CAR = moto, BMS = batería, BOX = gabinete de intercambio.

Los payloads son JSON con claves "planas". Este módulo los convierte a un dict
normalizado (en unidades reales) y a una lista de alarmas legibles en castellano.
El payload crudo se guarda siempre aparte, así que si el proveedor manda claves
distintas a las documentadas no se pierde nada.
"""
import json
import re

DEVICE_TYPES = {"CAR": "moto", "BMS": "bateria", "BOX": "gabinete"}


def parse_topic(topic):
    """'message/vmoto/telemetry/CAR-524072700300001' -> ('CAR', '524072700300001', 'CAR-5240...')."""
    last = (topic or "").rstrip("/").split("/")[-1]
    if "-" in last:
        kind, sn = last.split("-", 1)
        kind = kind.upper()
        if kind in DEVICE_TYPES:
            return kind, sn, last
    return None, last, last


def load_payload(raw):
    """bytes/str/dict -> dict con las claves sin espacios (la doc trae claves con espacios)."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        raw = json.loads(raw) if raw.strip() else {}
    if not isinstance(raw, dict):
        return {"_value": raw}
    return {str(k).strip().replace(" ", ""): v for k, v in raw.items()}


def num(v, scale=1.0, nd=2):
    """Convierte a número aplicando escala (ej. 0.1 para valores en décimas). None si no se puede."""
    if v is None or v == "":
        return None
    try:
        x = float(v) * scale
    except (TypeError, ValueError):
        return None
    if x == int(x) and scale == 1.0:
        return int(x)
    return round(x, nd)


def valid_coord(lat, lon):
    return lat is not None and lon is not None and not (lat == 0 and lon == 0) \
        and -90 <= lat <= 90 and -180 <= lon <= 180


# ---------------------------------------------------------------- MOTO (CAR)

GEAR = {0: "P", 1: "1ra", 2: "2da", 3: "3ra"}
GPS_STATE = {0: "GPS apagado", 1: "Sin posición (interior)", 2: "Posición OK"}
GSM_LEVEL = {0: "Sin señal", 1: "Muy débil", 2: "Débil", 3: "Buena", 4: "Fuerte"}

# Bandera == 1 => problema. (clave, severidad, texto)
CAR_FLAGS = [
    ("ALARM_against_theft_alarm", "alta", "Alarma antirrobo"),
    ("ALARM_displacement_alarm", "alta", "Moto movida sin encender (desplazamiento)"),
    ("ALARM_power_failure_alarm", "alta", "Corte de alimentación (batería desconectada)"),
    ("ALARM_battery_temperature_alarm", "alta", "Temperatura de batería"),
    ("ALARM_controller_temperature_alarm", "media", "Temperatura del controlador"),
    ("ALARM_battery_voltage_alarm", "media", "Voltaje de batería"),
    ("CHECK_power_supply_check_traffic_status", "media", "Batería: falla de comunicación"),
    ("CHECK_power_supply_low_voltage_condition", "media", "Batería: bajo voltaje"),
    ("CHECK_power_supply_electrical_overvoltage_state", "media", "Batería: sobrevoltaje"),
    ("CHECK_power_supply_charging_current_state", "media", "Batería: sobrecorriente de carga"),
    ("CHECK_power_supply_charging_low_temperature_state", "baja", "Batería: carga a baja temperatura"),
    ("CHECK_power_supply_charging_high_temperature_state", "media", "Batería: carga a alta temperatura"),
    ("CHECK_power_supply_discharge_current_state", "media", "Batería: sobrecorriente de descarga"),
    ("CHECK_power_supply_discharge_temperature_state", "baja", "Batería: temperatura de descarga"),
    ("CHECK_power_supply_short_circuit_condition", "alta", "Batería: cortocircuito"),
    ("CHECK_control_traffic_status", "media", "Central (ECU): falla de comunicación"),
    ("CHECK_control_gps", "media", "Central (ECU): falla de GPS"),
    ("CHECK_dynamical_traffic_status", "media", "Motor/controlador: falla de comunicación"),
    ("CHECK_dynamical_power_tube_condition", "alta", "Motor/controlador: falla de transistor de potencia"),
    ("CHECK_dynamical_jet_on_overfeed_condition", "media", "Motor/controlador: sobrecorriente"),
    ("CHECK_dynamical_temperature_status", "media", "Motor/controlador: sobretemperatura"),
    ("CHECK_dynamical_hoyle_state", "alta", "Motor/controlador: falla de sensor Hall"),
    ("CHECK_dynamical_under_voltage_condition", "media", "Motor/controlador: bajo voltaje"),
    ("CHECK_dynamical_locked_rotor_condition", "alta", "Motor/controlador: motor trabado"),
    ("CHECK_dynamical_handle_state", "alta", "Motor/controlador: falla del acelerador"),
    ("CHECK_display_traffic_status", "baja", "Tablero: falla de comunicación"),
    ("CHECK_display_temperature_collection_status", "baja", "Tablero: falla sensor de temperatura"),
    ("CHECK_display_instrument_self_test_status", "baja", "Tablero: falla de autodiagnóstico"),
]
# Los grupos BMS_/METER_/ECU_/CTR_ repiten los mismos chequeos con otro prefijo.
_ALIAS = {"BMS_power_supply_": "CHECK_power_supply_", "METER_display_": "CHECK_display_",
          "ECU_control_": "CHECK_control_", "CTR_dynamical_": "CHECK_dynamical_"}


def _speed_state(v):
    v = num(v)
    if v is None:
        return None
    if v == 0:
        return "Normal"
    if v == 1:
        return "Bloqueada (no se puede andar)"
    return f"Limitada a {v} km/h"


def parse_car(p):
    lat, lon = num(p.get("GPS_latitude"), 1.0, 6), num(p.get("GPS_longitude"), 1.0, 6)
    if not valid_coord(lat, lon):
        lat, lon = num(p.get("ALARM_latitude"), 1.0, 6), num(p.get("ALARM_longitude"), 1.0, 6)
    if not valid_coord(lat, lon):
        lat = lon = None

    s = {
        "lat": lat, "lon": lon,
        "soc": num(p.get("STATUS_battery_capacity")),
        "autonomia_km": num(p.get("STATUS_cruising_power")),
        "velocidad": num(p.get("STATUS_speed", p.get("GPS_speed"))),
        "rumbo": num(p.get("GPS_heading")),
        "km_viaje": num(p.get("STATUS_mileage_of_this_ride")),
        "km_total": num(p.get("STATUS_total_mileage", p.get("STATUS_total_meter_mileage"))),
        "encendida": num(p.get("STATUS_vehicle_started_and_closed")),
        "alarma_armada": num(p.get("STATUS_fortification")),
        "marcha": GEAR.get(num(p.get("STATUS_gear_mode"))),
        "temp_controlador": num(p.get("STATUS_controller_temperature")),
        "temp_motor": num(p.get("STATUS_motor_temperature")),
        "corriente_a": num(p.get("STATUS_running_current"), 0.1),
        "voltaje_v": num(p.get("STATUS_running_voltage")),
        "bateria_ecu": num(p.get("STATUS_ecu_battery_capacity")),
        "gps": GPS_STATE.get(num(p.get("STATUS_ecu_and_gps_normal"))),
        "satelites": num(p.get("GPS_satellites_Number", p.get("STATUS_gps_signal"))),
        "senal_gsm": GSM_LEVEL.get(num(p.get("STATUS_gsm_signal_strength"))),
        "estado_velocidad": _speed_state(p.get("STATUS_vehicle_deceleration_condition")),
        "firmware": p.get("LOGIN_sw_ver") or p.get("softVersion") or p.get("110_softVersion"),
        "iccid": p.get("LOGIN_iccid"),
        "hora_equipo": p.get("STATUS_dayTime") or p.get("GPS_dayTime") or p.get("LOGIN_dayTime"),
    }
    # Baterías dentro de la moto: BMSINFO_<campo>_<n>
    bats = {}
    for k, v in p.items():
        m = re.match(r"BMSINFO_(.+)_(\d+)$", k)
        if m and m.group(1) != "bms":
            bats.setdefault(m.group(2), {})[m.group(1)] = v
    s["baterias"] = [{
        "posicion": i,
        "sn": b.get("sn_number"),
        "soc": num(b.get("percentage_of_battery_capacity", b.get("battery_capacity"))),
        "soh": num(b.get("battery_health_status")),
        "temp": num(b.get("battery_temperature")),
        "voltaje": num(b.get("battery_voltage")),
        "corriente_a": num(b.get("electricity"), 0.1),
        "ciclos": num(b.get("cycle_count")),
    } for i, b in sorted(bats.items())]
    if s["soc"] is None and s["baterias"]:
        s["soc"] = s["baterias"][0]["soc"]

    alarms, seen = [], set()
    for key, sev, label in CAR_FLAGS:
        keys = [key] + [a + key[len(c):] for a, c in _ALIAS.items() if key.startswith(c)]
        if any(num(p.get(k)) == 1 for k in keys) and label not in seen:
            seen.add(label)
            alarms.append({"code": key, "severity": sev, "label": label})
    return s, alarms


# ------------------------------------------------------------ BATERÍA (BMS)

BMS_STATUS = {1: "En reposo", 2: "Cargando", 3: "Descargando"}
BMS_CHARGE = {1: "No carga", 2: "Handshake", 3: "Configuración", 4: "Carga corriente constante",
              5: "Carga voltaje constante", 6: "Carga de goteo", 7: "Carga completa", 8: "Protección de carga"}
BMS_FAIL1 = {1: "Celda sobrevoltaje (alarma)", 2: "Celda sobrevoltaje (protección)", 3: "Celda bajo voltaje (alarma)",
             4: "Celda bajo voltaje (protección)", 5: "Voltaje total alto (alarma)", 6: "Voltaje total alto (protección)",
             7: "Voltaje total bajo (alarma)", 8: "Voltaje total bajo (protección)", 9: "0V deshabilitado (alarma)",
             10: "0V deshabilitado (protección)", 11: "Sobretemperatura de carga (alarma)",
             12: "Sobretemperatura de carga (protección)", 13: "Baja temperatura de carga (alarma)",
             14: "Baja temperatura de carga (protección)", 15: "Alta temperatura de descarga (alarma)",
             16: "Alta temperatura de descarga (protección)", 17: "Baja temperatura de descarga (alarma)",
             18: "Baja temperatura de descarga (protección)"}
BMS_FAIL2 = {1: "Falla sensor de temperatura (alarma)", 2: "Falla sensor de temperatura (protección)",
             3: "Falla comunicación interna (alarma)", 4: "Falla comunicación interna (protección)",
             5: "Falla MOS pre-descarga (alarma)", 6: "Falla MOS pre-descarga (protección)",
             7: "Falla MOS descarga (alarma)", 8: "Falla MOS descarga (protección)",
             9: "Falla MOS carga (alarma)", 10: "Falla MOS carga (protección)",
             11: "Fin de vida útil EOL (alarma)", 12: "Fin de vida útil EOL (protección)",
             13: "Sobrecorriente de descarga (alarma)", 14: "Sobrecorriente de descarga (protección)",
             15: "Sobrecorriente pre-descarga (alarma)", 16: "Sobrecorriente pre-descarga (protección)",
             17: "Cortocircuito (alarma)", 18: "Cortocircuito (protección)"}


def parse_bms(p):
    lat, lon = num(p.get("0311320001"), 1.0, 6), num(p.get("0311310001"), 1.0, 6)
    if not valid_coord(lat, lon):
        lat = lon = None
    s = {
        "lat": lat, "lon": lon,
        "estado": BMS_STATUS.get(num(p.get("0300010001"))),
        "soc": num(p.get("0310050001"), 0.1, 1),
        "soh": num(p.get("0310070001")),
        "energia_w": num(p.get("0310060001")),
        "voltaje_v": num(p.get("0310020001"), 0.1),
        "corriente_a": num(p.get("0310030001"), 0.1),
        "ciclos": num(p.get("0310080001")),
        "celda_max_mv": num(p.get("0310090001")),
        "celda_min_mv": num(p.get("0310100001")),
        "temp_max": num(p.get("0310110001"), 0.1, 1),
        "temp_min": num(p.get("0310120001"), 0.1, 1),
        "temp_mos": num(p.get("0310130001"), 0.1, 1),
        "temp_ambiente": num(p.get("0310290001"), 0.1, 1),
        "carga": BMS_CHARGE.get(num(p.get("0300210001"))),
        "min_para_carga_completa": num(p.get("0310200001")),
        "permite_carga": num(p.get("0310170001")),
        "permite_descarga": num(p.get("0310340001")),
    }
    alarms = []
    for key, table in (("0300230001", BMS_FAIL1), ("0300230002", BMS_FAIL2)):
        code = num(p.get(key))
        if code and code in table:
            sev = "alta" if "protección" in table[code] else "media"
            alarms.append({"code": f"{key}:{code}", "severity": sev, "label": "Batería: " + table[code]})
    return s, alarms


# ----------------------------------------------------------- GABINETE (BOX)

BOX_ALARMS = {
    "02000": ("alta", "Gabinete fuera de línea"),
    "02001": ("alta", "Falla de batería"),
    "02002": ("media", "Advertencia de batería"),
    "02003": ("alta", "Falla de fuente de carga"),
    "02004": ("alta", "Falla de puerta"),
    "02005": ("alta", "Alarma de matafuego"),
    "02006": ("media", "Alarma de acceso (otras causas)"),
    "02009": ("media", "Fuente de carga: alta temperatura"),
    "02010": ("media", "Fuente de carga: sobrevoltaje de entrada"),
    "02011": ("media", "Fuente de carga: bajo voltaje de entrada"),
    "02012": ("media", "Fuente de carga: sobrevoltaje de salida"),
    "02013": ("media", "Fuente de carga: bajo voltaje de salida"),
    "02014": ("media", "Fuente de carga: sobrecorriente"),
    "02015": ("media", "Fuente de carga: sobre-salida"),
    "02016": ("alta", "Fuente de carga: cortocircuito de salida"),
    "02017": ("alta", "Humo detectado"),
    "02018": ("alta", "Inundación (nivel de agua alto)"),
    "02036": ("media", "Acceso: batería con bajo voltaje"),
    "02037": ("media", "Acceso: batería con alto voltaje"),
    "02038": ("media", "Acceso: diferencia de voltaje entre celdas"),
    "02039": ("media", "Acceso: falla MOS de carga"),
    "02040": ("media", "Acceso: falla MOS de descarga"),
    "02041": ("media", "Acceso: falla de comunicación interna"),
    "02042": ("media", "Acceso: sobrecorriente de carga"),
    "02043": ("alta", "Robo de batería"),
    "02044": ("media", "Acceso: comunicación con batería interrumpida"),
    "02045": ("media", "Batería no reconocida"),
    "02046": ("media", "Módulo de carga detenido"),
    "02047": ("baja", "Gabinete lleno"),
    "02048": ("baja", "Puerta ocupada mucho tiempo"),
    "02049": ("alta", "Puerta trasera del gabinete abierta"),
}


def _per_door(p, key):
    """Lee un valor por puerta: o {"1":{"value":..}} en la clave base, o claves 'key-1', 'key-2'..."""
    out = {}
    base = p.get(key)
    if isinstance(base, str):
        try:
            base = json.loads(base)
        except ValueError:
            base = None
    if isinstance(base, dict):
        for door, v in base.items():
            out[str(door)] = v.get("value") if isinstance(v, dict) else v
    for k, v in p.items():
        if k.startswith(key + "-") and k[len(key) + 1:].isdigit():
            out.setdefault(k[len(key) + 1:], v.get("value") if isinstance(v, dict) else v)
    return out


def parse_box(p, full_soc=90):
    lat, lon = num(p.get("02112001"), 1.0, 6), num(p.get("02111001"), 1.0, 6)
    if not valid_coord(lat, lon):
        lat = lon = None
    sns, socs = _per_door(p, "02106001"), _per_door(p, "02109001")
    sohs, mins = _per_door(p, "02110001"), _per_door(p, "02125001")
    enabled, tmax = _per_door(p, "02118001"), _per_door(p, "01118001")
    doors = []
    for d in sorted(set(sns) | set(socs) | set(enabled), key=lambda x: int(x) if x.isdigit() else 0):
        sn = (sns.get(d) or "").strip() or None
        soc = num(socs.get(d), 0.1, 1)
        doors.append({
            "puerta": d, "bateria_sn": sn, "soc": soc if sn else None,
            "soh": num(sohs.get(d)) if sn else None,
            "min_para_carga_completa": num(mins.get(d)) if sn else None,
            "temp_max": num(tmax.get(d), 0.1, 1),
            "habilitada": None if enabled.get(d) is None else num(enabled.get(d)) == 1,
            "lista": bool(sn) and soc is not None and soc >= full_soc,
        })
    s = {
        "lat": lat, "lon": lon,
        "temp": num(p.get("02113001")),
        "voltaje_v": num(p.get("02107001")),
        "corriente_a": num(p.get("02108001")),
        "consumo_kwh": num(p.get("02120001"), 0.01),
        "habilitado": None if p.get("02119001") is None else num(p.get("02119001")) == 1,
        "puertas": doors,
        "baterias_listas": sum(1 for d in doors if d["lista"] and d["habilitada"] is not False),
        "baterias_total": sum(1 for d in doors if d["bateria_sn"]),
        "puertas_vacias": sum(1 for d in doors if not d["bateria_sn"]),
        "firmware": p.get("110_softVersion"),
    }
    alarms = []
    for a in p.get("410_alarmList") or []:
        aid = str(a.get("id", "")) if isinstance(a, dict) else str(a)
        if len(aid) < 6:
            continue
        # Si el item trae un valor y es 0 / vacío, no está activa.
        val = a.get("value", a.get("status", 1)) if isinstance(a, dict) else 1
        if val in (0, "0", "", "000", None):
            continue
        sev, label = BOX_ALARMS.get(aid[:5], ("media", f"Alarma {aid}"))
        door = aid[5:].lstrip("0")
        if door and aid[:5] not in ("02000", "02017", "02018", "02047", "02049", "02043", "02045"):
            label += f" (puerta {door})"
        alarms.append({"code": aid, "severity": sev, "label": "Gabinete: " + label, "detail": a})
    return s, alarms


def parse(kind, payload, full_soc=90):
    if kind == "CAR":
        return parse_car(payload)
    if kind == "BMS":
        return parse_bms(payload)
    if kind == "BOX":
        return parse_box(payload, full_soc)
    return {}, []
