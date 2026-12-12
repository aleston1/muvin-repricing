"""Cliente de la API REST de VMOTO (ems.vmotosoco-service.com).

Autenticación: POST /vmoto-authority-api/auth/account/login devuelve accessToken,
que se manda tal cual en el header "Authorization" (sin "Bearer").
"""
import logging
import threading
from datetime import datetime, timedelta

import requests

log = logging.getLogger("kiuo.vmoto")

# Comandos de moto (POST /iot/vehicleControl).
# La plataforma NO manda code == vehicleCodeId como dice la doc: pide la lista de botones a
# GET /iot/selectButtonVehicleControl/1 (cada botón trae id, type, typeName, typeNameEn) y manda
# code = type, vehicleCodeId = id, typeName = nombre. Acá: acción -> (type, id esperado, etiqueta).
# El id esperado se usa si no se puede leer la lista; si la lista existe, manda lo que diga VMOTO.
VEHICLE_COMMANDS = {
    "buscar": (1, 1, "Buscar moto (bocina/luces)"),
    "encender": (2, 2, "Encender"),
    "apagar": (3, 3, "Apagar"),
    "bloquear": (4, 4, "Bloquear (no se puede andar)"),
    "desbloquear": (4, 20, "Desbloquear (vuelve a andar)"),
    "limitar_velocidad": (5, 5, "Limitar velocidad"),
    "abrir_asiento": (6, 6, "Abrir asiento"),
    "abrir_baul": (7, 7, "Abrir baúl"),
    "reiniciar": (8, 8, "Reiniciar sistema"),
    "diagnostico": (9, 9, "Diagnóstico"),
    "ubicar": (10, 10, "Pedir posición GPS ahora"),
    "armar_alarma": (12, 12, "Activar alarma"),
    "desarmar_alarma": (13, 13, "Desactivar alarma"),
}
# Igual que la plataforma: Forbidation (id 4) manda speedLimit 1 y Recover (id 20) speedLimit 0.
FIXED_SPEED_LIMIT = {4: 1, 20: 0}
SPEED_LIMIT_TYPE = 5
BLOCKED_TYPES = {16}   # "Command": comando libre en texto, no se expone.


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

    def get(self, path):
        for attempt in (0, 1):
            r = requests.get(f"{self.base}{path}", timeout=self.timeout,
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
    def vehicle_buttons(self, force=False):
        """Botones de control remoto tal como los define VMOTO (se cachean 1 hora)."""
        now = datetime.utcnow()
        if force or not getattr(self, "_buttons", None) or now >= self._buttons_at + timedelta(hours=1):
            data = self.get("/vmoto-admin-api/iot/selectButtonVehicleControl/1").get("data") or []
            self._buttons = [b for b in data if isinstance(b, dict) and b.get("id") is not None]
            self._buttons_at = now
        return self._buttons

    def resolve_button(self, action=None, button_id=None):
        try:
            buttons = self.vehicle_buttons()
        except Exception as e:  # sin lista: usamos los valores conocidos
            log.warning("No pude leer los botones de VMOTO: %s", e)
            buttons = []
        if button_id is not None:
            b = next((b for b in buttons if str(b.get("id")) == str(button_id)), None)
            if not b:
                raise VmotoError("Ese botón no existe en VMOTO")
        else:
            if action not in VEHICLE_COMMANDS:
                raise VmotoError("Comando desconocido")
            type_, hint, _ = VEHICLE_COMMANDS[action]
            b = next((b for b in buttons if b.get("id") == hint and b.get("type") == type_), None)
            if not b:
                same = [b for b in buttons if b.get("type") == type_]
                b = same[0] if len(same) == 1 else {"id": hint, "type": type_}
        if b.get("type") in BLOCKED_TYPES:
            raise VmotoError("Comando no permitido")
        return b

    def vehicle_command(self, vehicle_id, action=None, button_id=None, speed_limit=None):
        b = self.resolve_button(action, button_id)
        body = {"vehicleId": vehicle_id, "code": b["type"], "vehicleCodeId": b["id"]}
        name = b.get("typeNameEn") or b.get("typeName")
        if name:
            body["typeName"] = name
        if b["id"] in FIXED_SPEED_LIMIT:
            body["speedLimit"] = FIXED_SPEED_LIMIT[b["id"]]
        elif b["type"] == SPEED_LIMIT_TYPE:
            if speed_limit in (None, ""):
                raise VmotoError("Falta la velocidad máxima (km/h)")
            body["speedLimit"] = int(speed_limit)
        return self.post("/vmoto-admin-api/iot/vehicleControl", body), b, body

    def cabinet_command(self, cabinet_id, action, door=None):
        code, _, needs_door = CABINET_COMMANDS[action]
        body = {"cabinetId": cabinet_id, "code": code}
        if needs_door:
            if not door:
                raise VmotoError("Falta el número de puerta")
            body["doorId"] = str(door)
        return self.post("/vmoto-admin-api/iot/cabinetControl", body)
