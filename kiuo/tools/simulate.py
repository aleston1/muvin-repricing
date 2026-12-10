"""Simulador: manda mensajes falsos de una moto, una batería y un gabinete a la app (modo prueba).

Uso:
  python tools/simulate.py --url http://localhost:8000 --password admin
  python tools/simulate.py --url ... --password ... --replay mqtt_dump.jsonl   (reinyecta mensajes reales)
"""
import argparse
import json
import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import samples  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--url", default="http://localhost:8000")
ap.add_argument("--password", default=os.environ.get("ADMIN_PASSWORD", "admin"))
ap.add_argument("--every", type=float, default=3, help="segundos entre mensajes")
ap.add_argument("--replay", help="archivo .jsonl generado por mqtt_probe.py")
a = ap.parse_args()

s = requests.Session()
r = s.post(a.url + "/api/admin/login", json={"password": a.password, "name": "simulador"})
if r.status_code != 200:
    sys.exit(f"No pude entrar al panel: {r.text}")


def send(topic, payload):
    r = s.post(a.url + "/api/admin/ingest", json={"topic": topic, "payload": payload})
    print(r.status_code, topic, "" if r.ok else r.text)


if a.replay:
    for line in open(a.replay, encoding="utf-8"):
        m = json.loads(line)
        send(m["topic"], m["payload"])
        time.sleep(a.every)
    sys.exit()

send(*samples.box())
send(*samples.box("VM7206202401100007", lat=-34.6158, lon=-58.4333))
lat, lon, soc, step = samples.BASE_LAT, samples.BASE_LON, 85.0, 0
while True:
    step += 1
    lat += 0.0004
    lon -= 0.0006
    soc = max(5, soc - 0.4)
    send(*samples.car(lat=round(lat, 6), lon=round(lon, 6), soc=round(soc), speed=32,
                      km=1234 + step // 5))
    if step % 5 == 0:
        send(*samples.bms(soc=int(soc * 10)))
    time.sleep(a.every)
