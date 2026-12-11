"""Cliente de la API REST de VMOTO (ems.vmotosoco-service.com).

Autenticación: POST /vmoto-authority-api/auth/account/login devuelve accessToken,
que se manda tal cual en el header "Authorization" (sin "Bearer").
"""
import logging
import threading
from datetime import datetime, timedelta

import requests

log = logging.getLogger("kiuo.vmoto")

# Comandos de moto (POST /iot/vehicleControl). code y vehicleCodeId llevan el mismo valor.
VEHICLE_COMMANDS = {
    "buscar": (1, "Buscar moto (bocina/luces)"),
    "encender": (2, "Encender"),
    "apagar": (3, "Apagar"),
    "bloquear": (4, "Bloquear (no se puede andar)"),
    "limitar_velocidad": (5, "Limitar velocidad"),
    "abrir_asiento": (6, "Abrir asiento"),
    "abrir_baul": (7, "Abrir baúl"),
    "reiniciar": (8, "Reiniciar sistema"),
    "diagnostico": (9, "Diagnóstico"),
    "ubicar": (10, "Pedir posición GPS ahora"),
    # 11 no figura en la doc; en la plataforma el botón "Recover" está justo después de
    # "Forbidation" (4). Suponemos que es el que vuelve a habilitar la moto: A CONFIRMAR.
    "recuperar": (11, "Recuperar (quitar bloqueo) – a confirmar"),
    "armar_alarma": (12, "Activar alarma"),
    "desarmar_alarma": (13, "Desactivar alarma"),
}

# Comandos de gabinete (POST /iot/cabinetControl)
CABINET_COMMANDS = {
    "gabinete_deshabilitar": (1, "Deshabilitar gabinete", False),
    "gabinete_habilitar": (2, "Habilitar gabinete", False),
    "abrir_puerta": (3, "Abrir puerta", True),
    "puerta_deshabilitar": (4, "Deshabilitar puerta", True),
    "puerta_habilitar": (5, "Habilitar puerta", True),
}


class VmotoError(Exception):
    pass


class VmotoClient:
    def __init__(self, base, user, password, timeout=20):
        self.base = base.rstrip("/")
        self.user, self.password, self.timeout = user, password, timeout
        self._token, self._expires = None, datetime.min
        self._lock = threading.Lock()

    @property
    def configured(self):
        return bool(self.user and self.password)

    def _login(self):
        if not self.configured:
            raise VmotoError("Faltan VMOTO_USER / VMOTO_PASSWORD")
        r = requests.post(f"{self.base}/vmoto-authority-api/auth/account/login",
                          json={"userAccount": self.user, "userPassword": self.password,
                                "isRememberMe": True}, timeout=self.timeout)
        body = self._json(r)
        token = (body.get("data") or {}).get("accessToken")
        if not body.get("isSuccess") or not token:
            raise VmotoError(f"Login rechazado: {body.get('message') or r.text[:200]}")
        self._token = token
        # expireDate viene en hora de China; por las dudas renovamos cada 6 h.
        self._expires = datetime.utcnow() + timedelta(hours=6)

    def token(self, force=False):
        with self._lock:
            if force or not self._token or datetime.utcnow() >= self._expires:
                self._login()
            return self._token

    @staticmethod
    def _json(r):
        try:
            return r.json()
        except ValueError:
            raise VmotoError(f"HTTP {r.status_code}: {r.text[:200]}")

    def post(self, path, body):
        for attempt in (0, 1):
            r = requests.post(f"{self.base}{path}", json=body, timeout=self.timeout,
                              headers={"Authorization": self.token(force=attempt == 1)})
            if r.status_code in (401, 403) and attempt == 0:
                continue
            data = self._json(r)
            if data.get("code") in (401, 403) and attempt == 0:
                continue
            if not data.get("isSuccess", False) or data.get("code") not in (200, None):
                raise VmotoError(data.get("message") or f"HTTP {r.status_code}")
            return data
        raise VmotoError("No autorizado")

    def _all_pages(self, path, extra=None, page_size=100, max_pages=50):
        out = []
        for page in range(1, max_pages + 1):
            data = self.post(path, {"pageSize": page_size, "currentPage": page, **(extra or {})})["data"] or {}
            out += data.get("list") or []
            pag = data.get("pagination") or {}
            if page >= (pag.get("pageTotal") or 1):
                break
        return out

    # --- listados
    def vehicles(self):
        return self._all_pages("/vmoto-admin-api/vehicleInfo/list")

    def cabinets(self):
        return self._all_pages("/vmoto-admin-api/cabinetInfo/list")

    def swaps(self, cabinet_sn, pages=2, page_size=50):
        out = []
        for page in range(1, pages + 1):
            data = self.post("/vmoto-admin-api/batteryExchange/list",
                             {"currentPage": page, "pageSize": page_size, "cabinetSn": cabinet_sn})["data"] or {}
            out += data.get("list") or []
            if page >= ((data.get("pagination") or {}).get("pageTotal") or 1):
                break
        return out

    # --- comandos
    def vehicle_command(self, vehicle_id, action, speed_limit=None):
        code, _ = VEHICLE_COMMANDS[action]
        body = {"vehicleId": vehicle_id, "code": code, "vehicleCodeId": str(code)}
        if action == "limitar_velocidad":
            body["speedLimit"] = int(speed_limit or 0)
        return self.post("/vmoto-admin-api/iot/vehicleControl", body)

    def cabinet_command(self, cabinet_id, action, door=None):
        code, _, needs_door = CABINET_COMMANDS[action]
        body = {"cabinetId": cabinet_id, "code": code}
        if needs_door:
            if not door:
                raise VmotoError("Falta el número de puerta")
            body["doorId"] = str(door)
        return self.post("/vmoto-admin-api/iot/cabinetControl", body)
