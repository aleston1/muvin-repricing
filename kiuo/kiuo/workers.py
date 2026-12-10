"""Procesos de fondo: suscripción MQTT y sincronización periódica con la API de VMOTO."""
import logging
import ssl
import threading
import time

import paho.mqtt.client as mqtt
from sqlalchemy import select

from .db import Device, Session, Swap, utcnow
from .ingest import ingest, purge_old_messages
from .vmoto_api import VmotoError

log = logging.getLogger("kiuo.workers")

STATUS = {
    "mqtt": {"configured": False, "connected": False, "since": None, "messages": 0,
             "last_message": None, "last_error": None, "topic": None, "host": None},
    "api": {"configured": False, "last_sync": None, "last_error": None},
}


def start_mqtt(cfg):
    st = STATUS["mqtt"]
    st["configured"] = bool(cfg.MQTT_HOST)
    st["topic"], st["host"] = cfg.MQTT_TOPIC, cfg.MQTT_HOST
    if not cfg.MQTT_HOST:
        log.info("MQTT sin configurar (MQTT_HOST vacío): solo modo prueba")
        return None

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cfg.MQTT_CLIENT_ID, clean_session=True)
    if cfg.MQTT_USER:
        client.username_pw_set(cfg.MQTT_USER, cfg.MQTT_PASSWORD)
    if cfg.MQTT_TLS:
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
    client.reconnect_delay_set(min_delay=2, max_delay=60)

    def on_connect(c, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            st["connected"], st["last_error"] = False, f"Conexión rechazada: {reason_code}"
            log.error(st["last_error"])
            return
        st["connected"], st["since"], st["last_error"] = True, utcnow().isoformat(), None
        c.subscribe(cfg.MQTT_TOPIC, qos=0)
        log.info("MQTT conectado a %s, suscripto a %s", cfg.MQTT_HOST, cfg.MQTT_TOPIC)

    def on_disconnect(c, userdata, flags, reason_code, properties):
        st["connected"] = False
        if reason_code and reason_code.is_failure:
            st["last_error"] = f"Desconectado: {reason_code}"
            log.warning(st["last_error"])

    def on_message(c, userdata, msg):
        st["messages"] += 1
        st["last_message"] = utcnow().isoformat()
        s = Session()
        try:
            ingest(s, msg.topic, msg.payload, cfg.FULL_SOC)
        except Exception as e:  # nunca tirar abajo el hilo MQTT por un mensaje raro
            s.rollback()
            st["last_error"] = f"Error procesando {msg.topic}: {e}"
            log.exception("Error procesando %s", msg.topic)
        finally:
            Session.remove()

    client.on_connect, client.on_disconnect, client.on_message = on_connect, on_disconnect, on_message
    try:
        client.connect_async(cfg.MQTT_HOST, cfg.MQTT_PORT, keepalive=60)
    except Exception as e:
        st["last_error"] = f"No se pudo conectar: {e}"
        log.error(st["last_error"])
    client.loop_start()
    return client


def sync_api(api, cfg):
    """Trae ids de motos/gabinetes (necesarios para mandar comandos) y los intercambios de batería."""
    st = STATUS["api"]
    s = Session()
    try:
        for kind, rows, sn_key in (("CAR", api.vehicles(), "vehicleCpu"), ("BOX", api.cabinets(), "hardwareCode")):
            for row in rows:
                name = row.get("deviceName") or f"{kind}-{row.get(sn_key)}"
                dev = s.scalar(select(Device).where(Device.name == name))
                if dev is None:
                    dev = Device(name=name, kind=kind, sn=str(row.get(sn_key) or name.split("-", 1)[-1]),
                                 raw={}, state={}, info={}, messages=0)
                    s.add(dev)
                dev.vmoto_id = row.get("id")
                dev.info = {k: row.get(k) for k in (
                    "vehicleCode", "vehicleModelName", "vehicleVin", "motorCode", "onlineStatusName",
                    "cabinetNumber", "modelName", "warehousesNumber", "stateName", "powerStationName",
                    "operateStatusName", "operationStateName", "colorTypeName") if row.get(k) not in (None, "")}
        s.commit()

        for cab in s.scalars(select(Device).where(Device.kind == "BOX")).all():
            for r in api.swaps(cab.sn):
                sw = s.get(Swap, r["id"]) or Swap(id=r["id"])
                sw.cabinet_sn = r.get("cabinetSn")
                sw.nfc_code = r.get("nfcCode")
                sw.in_battery, sw.out_battery = r.get("inBatterySn"), r.get("outBatterySn")
                sw.ok = r.get("orderStatus") == 1
                sw.status, sw.result = r.get("orderStatusName"), r.get("resultText")
                sw.at, sw.raw = r.get("exchangeDate"), r
                s.merge(sw)
        s.commit()
        st["last_sync"], st["last_error"] = utcnow().isoformat(), None
    except (VmotoError, Exception) as e:
        s.rollback()
        st["last_error"] = str(e)
        log.warning("Sync API VMOTO falló: %s", e)
    finally:
        Session.remove()


def start_background(api, cfg, every=600):
    STATUS["api"]["configured"] = api.configured

    def loop():
        while True:
            if api.configured:
                sync_api(api, cfg)
            s = Session()
            try:
                purge_old_messages(s, cfg.KEEP_RAW_DAYS)
            except Exception:
                s.rollback()
            finally:
                Session.remove()
            time.sleep(every)

    threading.Thread(target=loop, name="kiuo-sync", daemon=True).start()
