import hmac
import json
import math
import re
import secrets
import time
from datetime import timedelta
from functools import wraps

from flask import Blueprint, current_app, jsonify, request, session
from sqlalchemy import select
from werkzeug.security import check_password_hash, generate_password_hash

from .db import Alarm, CommandLog, Device, Message, Position, Rider, Session, Swap, utcnow
from .ingest import ingest
from .vmoto_api import BLOCKED_TYPES, CABINET_COMMANDS, VEHICLE_COMMANDS, VmotoError
from .workers import STATUS, sync_api

admin = Blueprint("admin_api", __name__, url_prefix="/api/admin")
rider = Blueprint("rider_api", __name__, url_prefix="/api/rider")


# ------------------------------------------------------------------ helpers

def cfg():
    return current_app.config["KIUO"]


def api_client():
    return current_app.config["VMOTO"]


def iso(dt):
    return dt.isoformat() + "Z" if dt else None


def is_online(dev):
    return bool(dev.last_seen) and utcnow() - dev.last_seen < timedelta(minutes=cfg().ONLINE_MINUTES)


def err(msg, code=400):
    return jsonify({"ok": False, "error": msg}), code


def km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)), 2)


def norm_phone(p):
    return re.sub(r"\D", "", p or "")


def summary(dev, db):
    st = dev.state or {}
    out = {
        "name": dev.name, "kind": dev.kind, "sn": dev.sn, "alias": dev.alias, "vmoto_id": dev.vmoto_id,
        "online": is_online(dev), "last_seen": iso(dev.last_seen), "lat": dev.lat, "lon": dev.lon,
        "soc": dev.soc, "messages": dev.messages, "info": dev.info or {},
        "alarms": db.query(Alarm).filter(Alarm.device_name == dev.name, Alarm.active.is_(True)).count(),
    }
    if dev.kind == "CAR":
        out.update({k: st.get(k) for k in ("autonomia_km", "velocidad", "km_total", "encendida",
                                           "alarma_armada", "estado_velocidad", "gps", "senal_gsm")})
        r = db.scalar(select(Rider).where(Rider.vehicle == dev.name, Rider.active.is_(True)))
        out["rider"] = {"id": r.id, "name": r.name} if r else None
    elif dev.kind == "BOX":
        out.update({k: st.get(k) for k in ("baterias_listas", "baterias_total", "puertas_vacias",
                                           "habilitado", "temp")})
    elif dev.kind == "BMS":
        out.update({k: st.get(k) for k in ("estado", "soh", "ciclos", "temp_max")})
    return out


def alarm_dict(a):
    return {"id": a.id, "device": a.device_name, "code": a.code, "severity": a.severity, "label": a.label,
            "first_seen": iso(a.first_seen), "last_seen": iso(a.last_seen), "active": a.active,
            "acknowledged": a.acknowledged}


def log_command(db, who, target, action, params, ok, response):
    db.add(CommandLog(who=who, target=target, action=action, params=params, ok=ok,
                      response=json.dumps(response, ensure_ascii=False)[:4000] if not isinstance(response, str)
                      else response[:4000]))
    db.commit()


def action_label(action):
    return VEHICLE_COMMANDS[action][2] if action in VEHICLE_COMMANDS else action


def run_vehicle_command(db, dev, who, action=None, button_id=None, speed_limit=None):
    if button_id is None and action not in VEHICLE_COMMANDS:
        return err("Comando desconocido")
    if not api_client().configured:
        return err("Falta configurar el usuario de la API de VMOTO (VMOTO_USER / VMOTO_PASSWORD)")
    if not dev.vmoto_id:
        return err("Todavía no tengo el id de VMOTO de esta moto. Tocá 'Sincronizar con VMOTO' en el panel.")
    name = action or f"boton:{button_id}"
    try:
        resp, button, body = api_client().vehicle_command(dev.vmoto_id, action, button_id, speed_limit)
    except (VmotoError, Exception) as e:
        log_command(db, who, dev.name, name, {"button_id": button_id, "speed_limit": speed_limit}, False, str(e))
        return err(f"VMOTO rechazó el comando: {e}", 502)
    log_command(db, who, dev.name, name, body, True, resp)
    # "Pull position" devuelve la posición en el momento: la aplicamos al estado.
    data = resp.get("data") if isinstance(resp, dict) else None
    if isinstance(data, dict) and data.get("gps_latitude"):
        payload = {"GPS_" + k[4:]: v for k, v in data.items() if k.startswith("gps_")}
        ingest(db, f"message/vmoto/telemetry/{dev.name}", json.dumps(payload), cfg().FULL_SOC)
    label = action_label(action) if action else (button.get("typeNameEn") or button.get("typeName") or name)
    return jsonify({"ok": True, "label": label, "response": resp})


def vehicle_buttons_for_panel():
    """Acciones de la app + cualquier otro botón que VMOTO tenga y no esté mapeado."""
    out = [{"action": a, "label": v[2], "speed": v[0] == 5, "danger": a in ("apagar", "bloquear", "reiniciar")}
           for a, v in VEHICLE_COMMANDS.items()]
    if api_client().configured:
        try:
            buttons = api_client().vehicle_buttons()
        except Exception:
            buttons = []
        known = {(v[0], v[1]) for v in VEHICLE_COMMANDS.values()}
        known_types = {}
        for b in buttons:
            known_types.setdefault(b.get("type"), []).append(b)
        for b in buttons:
            if b.get("type") in BLOCKED_TYPES or (b.get("type"), b.get("id")) in known:
                continue
            # tipo con un solo botón: ya lo cubre la acción de ese tipo
            if len(known_types.get(b.get("type"), [])) == 1 and any(v[0] == b.get("type") for v in VEHICLE_COMMANDS.values()):
                continue
            out.append({"button_id": b.get("id"), "label": f"{b.get('typeNameEn') or b.get('typeName')} (VMOTO)",
                        "speed": b.get("type") == 5, "danger": False})
    return out


# ------------------------------------------------------------------ auth

_fails = {}


def throttled(key):
    n, until = _fails.get(key, (0, 0))
    return n >= 5 and time.time() < until


def fail(key):
    n, _ = _fails.get(key, (0, 0))
    _fails[key] = (n + 1, time.time() + 15 * 60)


def admin_required(f):
    @wraps(f)
    def wrap(*a, **kw):
        if not session.get("admin"):
            return err("No autorizado", 401)
        return f(*a, **kw)
    return wrap


def rider_required(f):
    @wraps(f)
    def wrap(*a, **kw):
        rid = session.get("rider_id")
        r = Session().get(Rider, rid) if rid else None
        if not r or not r.active:
            session.pop("rider_id", None)
            return err("No autorizado", 401)
        return f(r, *a, **kw)
    return wrap


@admin.post("/login")
def admin_login():
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "")
    if throttled("admin:" + ip):
        return err("Demasiados intentos. Probá en 15 minutos.", 429)
    pw = (request.json or {}).get("password", "")
    if not hmac.compare_digest(pw.encode(), cfg().ADMIN_PASSWORD.encode()):
        fail("admin:" + ip)
        return err("Contraseña incorrecta", 401)
    session.permanent = True
    session["admin"] = (request.json or {}).get("name") or "admin"
    return jsonify({"ok": True})


@admin.post("/logout")
def admin_logout():
    session.pop("admin", None)
    return jsonify({"ok": True})


# ------------------------------------------------------------------ panel de flota

@admin.get("/overview")
@admin_required
def overview():
    db = Session()
    devs = db.scalars(select(Device).order_by(Device.kind, Device.name)).all()
    alarms = db.scalars(select(Alarm).where(Alarm.active.is_(True)).order_by(Alarm.last_seen.desc())).all()
    return jsonify({
        "status": STATUS, "now": iso(utcnow()), "admin": session.get("admin"),
        "devices": [summary(d, db) for d in devs],
        "alarms": [alarm_dict(a) for a in alarms],
        "riders": db.query(Rider).filter(Rider.active.is_(True)).count(),
        "config": {"low_soc": cfg().LOW_SOC, "full_soc": cfg().FULL_SOC, "online_minutes": cfg().ONLINE_MINUTES},
    })


@admin.get("/device/<name>")
@admin_required
def device_detail(name):
    db = Session()
    dev = db.scalar(select(Device).where(Device.name == name))
    if not dev:
        return err("No existe", 404)
    hours = min(int(request.args.get("hours", 24)), 24 * 14)
    pos = db.scalars(select(Position).where(Position.device_name == name,
                                            Position.at >= utcnow() - timedelta(hours=hours))
                     .order_by(Position.at)).all()
    msgs = db.scalars(select(Message).where(Message.device_name == name)
                      .order_by(Message.id.desc()).limit(30)).all()
    alarms = db.scalars(select(Alarm).where(Alarm.device_name == name)
                        .order_by(Alarm.last_seen.desc()).limit(50)).all()
    cmds = db.scalars(select(CommandLog).where(CommandLog.target == name)
                      .order_by(CommandLog.id.desc()).limit(30)).all()
    swaps = []
    if dev.kind == "BOX":
        swaps = db.scalars(select(Swap).where(Swap.cabinet_sn == dev.sn).order_by(Swap.id.desc()).limit(50)).all()
    return jsonify({
        "device": summary(dev, db), "state": dev.state, "raw": dev.raw,
        "track": [{"at": iso(p.at), "lat": p.lat, "lon": p.lon, "speed": p.speed, "soc": p.soc} for p in pos],
        "messages": [{"at": iso(m.received_at), "topic": m.topic, "payload": m.payload} for m in msgs],
        "alarms": [alarm_dict(a) for a in alarms],
        "commands": [{"at": iso(c.at), "who": c.who, "action": c.action, "params": c.params, "ok": c.ok,
                      "response": c.response} for c in cmds],
        "swaps": [swap_dict(s) for s in swaps],
        "vehicle_commands": vehicle_buttons_for_panel() if dev.kind == "CAR" else [],
        "cabinet_commands": {k: {"label": v[1], "door": v[2]} for k, v in CABINET_COMMANDS.items()},
    })


@admin.post("/device/<name>")
@admin_required
def device_update(name):
    db = Session()
    dev = db.scalar(select(Device).where(Device.name == name))
    if not dev:
        return err("No existe", 404)
    body = request.json or {}
    if "alias" in body:
        dev.alias = (body["alias"] or "").strip() or None
    if "vmoto_id" in body:
        dev.vmoto_id = int(body["vmoto_id"]) if str(body["vmoto_id"]).strip() else None
    db.commit()
    return jsonify({"ok": True})


@admin.post("/vehicle/<name>/command")
@admin_required
def vehicle_command(name):
    db = Session()
    dev = db.scalar(select(Device).where(Device.name == name, Device.kind == "CAR"))
    if not dev:
        return err("No existe la moto", 404)
    body = request.json or {}
    return run_vehicle_command(db, dev, "panel:" + session["admin"], body.get("action"), body.get("button_id"), body.get("speed_limit"))


@admin.post("/cabinet/<name>/command")
@admin_required
def cabinet_command(name):
    db = Session()
    dev = db.scalar(select(Device).where(Device.name == name, Device.kind == "BOX"))
    if not dev:
        return err("No existe el gabinete", 404)
    body = request.json or {}
    action, door = body.get("action"), body.get("door")
    if action not in CABINET_COMMANDS:
        return err("Comando desconocido")
    if not api_client().configured:
        return err("Falta configurar el usuario de la API de VMOTO (VMOTO_USER / VMOTO_PASSWORD)")
    if not dev.vmoto_id:
        return err("Todavía no tengo el id de VMOTO de este gabinete. Tocá 'Sincronizar con VMOTO'.")
    try:
        resp = api_client().cabinet_command(dev.vmoto_id, action, door)
    except (VmotoError, Exception) as e:
        log_command(db, "panel:" + session["admin"], name, action, {"door": door}, False, str(e))
        return err(f"VMOTO rechazó el comando: {e}", 502)
    log_command(db, "panel:" + session["admin"], name, action, {"door": door}, True, resp)
    return jsonify({"ok": True, "label": CABINET_COMMANDS[action][1], "response": resp})


@admin.get("/messages")
@admin_required
def messages():
    db = Session()
    q = select(Message).order_by(Message.id.desc())
    if request.args.get("device"):
        q = q.where(Message.device_name == request.args["device"])
    if request.args.get("after"):
        q = q.where(Message.id > int(request.args["after"]))
    rows = db.scalars(q.limit(min(int(request.args.get("limit", 100)), 500))).all()
    return jsonify([{"id": m.id, "at": iso(m.received_at), "topic": m.topic, "device": m.device_name,
                     "payload": m.payload} for m in rows])


@admin.get("/alarms")
@admin_required
def alarms_list():
    db = Session()
    q = select(Alarm).order_by(Alarm.last_seen.desc()).limit(300)
    if request.args.get("active") == "1":
        q = q.where(Alarm.active.is_(True))
    return jsonify([alarm_dict(a) for a in db.scalars(q).all()])


@admin.post("/alarms/<int:aid>/ack")
@admin_required
def alarm_ack(aid):
    db = Session()
    a = db.get(Alarm, aid)
    if not a:
        return err("No existe", 404)
    a.acknowledged = True
    db.commit()
    return jsonify({"ok": True})


def swap_dict(s):
    return {"id": s.id, "cabinet": s.cabinet_sn, "nfc": s.nfc_code, "in": s.in_battery, "out": s.out_battery,
            "ok": s.ok, "status": s.status, "result": s.result, "at": s.at}


@admin.get("/swaps")
@admin_required
def swaps():
    db = Session()
    return jsonify([swap_dict(s) for s in db.scalars(select(Swap).order_by(Swap.id.desc()).limit(300)).all()])


@admin.post("/sync")
@admin_required
def force_sync():
    if not api_client().configured:
        return err("Falta configurar VMOTO_USER / VMOTO_PASSWORD")
    sync_api(api_client(), cfg())
    if STATUS["api"]["last_error"]:
        return err(STATUS["api"]["last_error"], 502)
    return jsonify({"ok": True})


@admin.post("/ingest")
@admin_required
def test_ingest():
    """Modo prueba: inyectar un mensaje como si llegara por MQTT."""
    body = request.json or {}
    topic = body.get("topic") or ""
    payload = body.get("payload")
    if not topic:
        return err("Falta topic (ej. message/vmoto/telemetry/CAR-123)")
    text = payload if isinstance(payload, str) else json.dumps(payload or {})
    try:
        json.loads(text)
    except ValueError:
        return err("El payload no es JSON válido")
    db = Session()
    dev = ingest(db, topic, text, cfg().FULL_SOC)
    return jsonify({"ok": True, "device": dev.name if dev else None, "state": dev.state if dev else None})


# ---- riders

def rider_dict(r):
    return {"id": r.id, "name": r.name, "phone": r.phone, "nfc_code": r.nfc_code, "vehicle": r.vehicle,
            "active": r.active, "notes": r.notes, "created_at": iso(r.created_at)}


def new_pin():
    return f"{secrets.randbelow(10**6):06d}"


@admin.get("/riders")
@admin_required
def riders_list():
    db = Session()
    return jsonify([rider_dict(r) for r in db.scalars(select(Rider).order_by(Rider.active.desc(), Rider.name)).all()])


def _apply_rider(db, r, body):
    if "name" in body:
        r.name = (body["name"] or "").strip()
    if "phone" in body:
        r.phone = norm_phone(body["phone"])
    if "nfc_code" in body:
        r.nfc_code = (body["nfc_code"] or "").strip() or None
    if "notes" in body:
        r.notes = body["notes"]
    if "active" in body:
        r.active = bool(body["active"])
    if "vehicle" in body:
        v = body["vehicle"] or None
        if v:
            other = db.scalar(select(Rider).where(Rider.vehicle == v, Rider.active.is_(True), Rider.id != (r.id or 0)))
            if other:
                return f"Esa moto ya está asignada a {other.name}"
        r.vehicle = v
    if not r.name or len(r.phone or "") < 8:
        return "Falta el nombre o el teléfono (mínimo 8 dígitos)"
    dup = db.scalar(select(Rider).where(Rider.phone == r.phone, Rider.id != (r.id or 0)))
    if dup:
        return "Ya hay un rider con ese teléfono"
    return None


@admin.post("/riders")
@admin_required
def riders_create():
    db = Session()
    pin = new_pin()
    r = Rider(pin_hash=generate_password_hash(pin), active=True, name="", phone="")
    problem = _apply_rider(db, r, request.json or {})
    if problem:
        return err(problem)
    db.add(r)
    db.commit()
    return jsonify({"ok": True, "rider": rider_dict(r), "pin": pin})


@admin.put("/riders/<int:rid>")
@admin_required
def riders_update(rid):
    db = Session()
    r = db.get(Rider, rid)
    if not r:
        return err("No existe", 404)
    problem = _apply_rider(db, r, request.json or {})
    if problem:
        db.rollback()
        return err(problem)
    db.commit()
    return jsonify({"ok": True, "rider": rider_dict(r)})


@admin.post("/riders/<int:rid>/pin")
@admin_required
def riders_reset_pin(rid):
    db = Session()
    r = db.get(Rider, rid)
    if not r:
        return err("No existe", 404)
    pin = new_pin()
    r.pin_hash = generate_password_hash(pin)
    db.commit()
    return jsonify({"ok": True, "pin": pin})


# ------------------------------------------------------------------ app del rider

RIDER_SAFE_ALARMS = ("alta",)


@rider.post("/login")
def rider_login():
    body = request.json or {}
    phone = norm_phone(body.get("phone"))
    if throttled("rider:" + phone):
        return err("Demasiados intentos. Probá en 15 minutos.", 429)
    db = Session()
    r = db.scalar(select(Rider).where(Rider.phone == phone, Rider.active.is_(True)))
    if not r or not check_password_hash(r.pin_hash, str(body.get("pin", ""))):
        fail("rider:" + phone)
        return err("Teléfono o PIN incorrecto", 401)
    _fails.pop("rider:" + phone, None)
    session.permanent = True
    session["rider_id"] = r.id
    return jsonify({"ok": True})


@rider.post("/logout")
def rider_logout():
    session.pop("rider_id", None)
    return jsonify({"ok": True})


def rider_commands():
    allowed = [a.strip() for a in (current_app.config["RIDER_COMMANDS"] or "").split(",") if a.strip()]
    return {a: VEHICLE_COMMANDS[a][2] for a in allowed if a in VEHICLE_COMMANDS}


@rider.get("/me")
@rider_required
def rider_me(r):
    db = Session()
    moto = db.scalar(select(Device).where(Device.name == r.vehicle)) if r.vehicle else None
    out = {"rider": {"name": r.name.split(" ")[0], "full_name": r.name}, "moto": None, "cabinets": [],
           "swaps": [], "low_soc": cfg().LOW_SOC, "commands": rider_commands()}
    ref = None
    if moto:
        st = moto.state or {}
        out["moto"] = {
            "name": moto.alias or moto.name, "online": is_online(moto), "last_seen": iso(moto.last_seen),
            "lat": moto.lat, "lon": moto.lon, "soc": moto.soc, "autonomia_km": st.get("autonomia_km"),
            "km_viaje": st.get("km_viaje"), "km_total": st.get("km_total"), "encendida": st.get("encendida"),
            "alarma_armada": st.get("alarma_armada"), "estado_velocidad": st.get("estado_velocidad"),
            "baterias": [{"sn": b.get("sn"), "soc": b.get("soc")} for b in st.get("baterias") or []],
            "avisos": [a.label for a in db.scalars(select(Alarm).where(
                Alarm.device_name == moto.name, Alarm.active.is_(True),
                Alarm.severity.in_(RIDER_SAFE_ALARMS))).all()],
        }
        if moto.lat is not None:
            ref = (moto.lat, moto.lon)
    try:
        if request.args.get("lat") and request.args.get("lon"):
            ref = (float(request.args["lat"]), float(request.args["lon"]))
    except ValueError:
        pass

    cabs = []
    for c in db.scalars(select(Device).where(Device.kind == "BOX")).all():
        st = c.state or {}
        item = {"name": c.alias or c.info.get("powerStationName") or f"Estación {c.sn[-4:]}", "lat": c.lat, "lon": c.lon,
                "online": is_online(c), "listas": st.get("baterias_listas") or 0,
                "habilitado": st.get("habilitado") is not False,
                "distancia_km": km(ref[0], ref[1], c.lat, c.lon) if ref and c.lat is not None else None}
        cabs.append(item)
    cabs.sort(key=lambda x: (not (x["online"] and x["habilitado"] and x["listas"] > 0),
                             x["distancia_km"] if x["distancia_km"] is not None else 1e9))
    out["cabinets"] = cabs[:10]

    if r.nfc_code:
        out["swaps"] = [{"at": s.at, "ok": s.ok, "cabinet": s.cabinet_sn, "out": s.out_battery}
                        for s in db.scalars(select(Swap).where(Swap.nfc_code == r.nfc_code)
                                            .order_by(Swap.id.desc()).limit(20)).all()]
    return jsonify(out)


@rider.post("/command")
@rider_required
def rider_command(r):
    action = (request.json or {}).get("action")
    if action not in rider_commands():
        return err("Comando no permitido", 403)
    if not r.vehicle:
        return err("No tenés una moto asignada")
    db = Session()
    dev = db.scalar(select(Device).where(Device.name == r.vehicle))
    if not dev:
        return err("No encuentro tu moto")
    return run_vehicle_command(db, dev, f"rider:{r.id}:{r.name}", action)
