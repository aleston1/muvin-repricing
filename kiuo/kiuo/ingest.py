"""Procesa un mensaje MQTT: lo guarda crudo, actualiza el estado del equipo y las alarmas."""
import json
import logging
from datetime import timedelta

from sqlalchemy import select, delete

from .db import Alarm, Device, Message, Position, utcnow
from .parsers import load_payload, parse, parse_topic

log = logging.getLogger("kiuo.ingest")

# Para no llenar la base: una posición cada X segundos como máximo, salvo que se mueva.
POSITION_MIN_SECONDS = 15


def ingest(session, topic, raw, full_soc=90):
    now = utcnow()
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else \
        (raw if isinstance(raw, str) else json.dumps(raw))
    kind, sn, name = parse_topic(topic)
    session.add(Message(topic=topic, device_name=name if kind else None, payload=text[:20000]))

    if not kind:
        session.commit()
        return None
    try:
        payload = load_payload(text)
    except ValueError:
        log.warning("Payload no es JSON en %s: %.200s", topic, text)
        session.commit()
        return None

    dev = session.scalar(select(Device).where(Device.name == name))
    if dev is None:
        dev = Device(name=name, kind=kind, sn=sn, raw={}, state={}, info={}, messages=0)
        session.add(dev)

    merged = dict(dev.raw or {})
    merged.update(payload)
    state, alarms = parse(kind, merged, full_soc)

    moved = state.get("lat") is not None and (dev.lat, dev.lon) != (state["lat"], state["lon"])
    dev.raw = merged
    dev.state = state
    dev.last_seen = now
    dev.messages = (dev.messages or 0) + 1
    if state.get("lat") is not None:
        dev.lat, dev.lon = state["lat"], state["lon"]
    if state.get("soc") is not None:
        dev.soc = state["soc"]

    if kind == "CAR" and state.get("lat") is not None and any(k.startswith("GPS_") for k in payload):
        last = session.scalar(select(Position).where(Position.device_name == name)
                              .order_by(Position.at.desc()).limit(1))
        if last is None or moved or (now - last.at).total_seconds() >= POSITION_MIN_SECONDS:
            session.add(Position(device_name=name, at=now, lat=state["lat"], lon=state["lon"],
                                 speed=state.get("velocidad"), soc=state.get("soc")))

    sync_alarms(session, name, alarms, now)
    session.commit()
    return dev


def sync_alarms(session, device_name, alarms, now):
    current = {a["code"]: a for a in alarms}
    open_ = {a.code: a for a in session.scalars(
        select(Alarm).where(Alarm.device_name == device_name, Alarm.active.is_(True)))}
    for code, a in current.items():
        if code in open_:
            open_[code].last_seen = now
        else:
            session.add(Alarm(device_name=device_name, code=code, severity=a["severity"],
                              label=a["label"], first_seen=now, last_seen=now, active=True))
    for code, a in open_.items():
        if code not in current:
            a.active = False


def purge_old_messages(session, days):
    session.execute(delete(Message).where(Message.received_at < utcnow() - timedelta(days=days)))
    session.commit()
