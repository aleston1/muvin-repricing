"""Prueba rápida de conexión al MQTT de VMOTO: muestra y guarda todo lo que llega.

Uso:
  python tools/mqtt_probe.py --host HOST --port 1883 --user USUARIO --password CLAVE
  (o con las variables MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASSWORD)

Guarda cada mensaje en mqtt_dump.jsonl para poder revisarlo/reinyectarlo después.
"""
import argparse
import json
import os
import ssl
import sys
from datetime import datetime

import paho.mqtt.client as mqtt

ap = argparse.ArgumentParser()
ap.add_argument("--host", default=os.environ.get("MQTT_HOST"))
ap.add_argument("--port", type=int, default=int(os.environ.get("MQTT_PORT", "1883")))
ap.add_argument("--user", default=os.environ.get("MQTT_USER"))
ap.add_argument("--password", default=os.environ.get("MQTT_PASSWORD"))
ap.add_argument("--topic", default=os.environ.get("MQTT_TOPIC", "message/vmoto/#"))
ap.add_argument("--tls", action="store_true")
ap.add_argument("--only", help="Filtrar por texto en el topic (ej. CAR- o el SN de la moto)")
ap.add_argument("--out", default="mqtt_dump.jsonl")
a = ap.parse_args()
if not a.host:
    sys.exit("Falta --host (o MQTT_HOST)")

out = open(a.out, "a", encoding="utf-8")
count = 0


def on_connect(c, u, flags, rc, props):
    if rc.is_failure:
        print(f"✗ Conexión rechazada: {rc}  (revisar usuario/clave/puerto)")
        return
    print(f"✓ Conectado a {a.host}:{a.port}. Suscripto a {a.topic}. Esperando mensajes... (Ctrl+C para salir)")
    c.subscribe(a.topic)


def on_message(c, u, m):
    global count
    if a.only and a.only not in m.topic:
        return
    count += 1
    txt = m.payload.decode("utf-8", "replace")
    try:
        body = json.loads(txt)
    except ValueError:
        body = txt
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"\n[{ts}] #{count} {m.topic}")
    print(json.dumps(body, ensure_ascii=False, indent=1)[:3000])
    out.write(json.dumps({"at": datetime.now().isoformat(), "topic": m.topic, "payload": body},
                         ensure_ascii=False) + "\n")
    out.flush()


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"kiuo-probe-{os.getpid()}")
if a.user:
    c.username_pw_set(a.user, a.password)
if a.tls:
    c.tls_set(cert_reqs=ssl.CERT_REQUIRED)
c.on_connect, c.on_message = on_connect, on_message
c.on_disconnect = lambda c, u, f, rc, p: print(f"! Desconectado: {rc}")
c.connect(a.host, a.port, 60)
try:
    c.loop_forever()
except KeyboardInterrupt:
    print(f"\n{count} mensajes guardados en {a.out}")
