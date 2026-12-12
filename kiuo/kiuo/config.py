import os


def env(name, default=None):
    v = (os.environ.get(name) or "").strip()
    # "-" o vacío = sin valor (Render puede pedir completar todas las variables)
    return v if v not in ("", "-") else default


class Config:
    SECRET_KEY = env("SECRET_KEY", "dev-cambiar-en-produccion")
    DATABASE_URL = env("DATABASE_URL", "sqlite:///kiuo.db")

    # Panel de flota
    ADMIN_PASSWORD = env("ADMIN_PASSWORD", "admin")

    # MQTT de VMOTO (datos en tiempo real de motos, baterías y gabinetes)
    MQTT_HOST = env("MQTT_HOST")
    MQTT_PORT = int(env("MQTT_PORT", "1883"))
    MQTT_USER = env("MQTT_USER")
    MQTT_PASSWORD = env("MQTT_PASSWORD")
    MQTT_TOPIC = env("MQTT_TOPIC", "message/vmoto/#")
    MQTT_TLS = env("MQTT_TLS", "0") == "1"
    MQTT_CLIENT_ID = env("MQTT_CLIENT_ID", "kiuo-fleet")

    # API REST de VMOTO (comandos, listados, registros de intercambio)
    VMOTO_API = env("VMOTO_API", "https://ems.vmotosoco-service.com")
    VMOTO_USER = env("VMOTO_USER")
    VMOTO_PASSWORD = env("VMOTO_PASSWORD")

    # Reglas de negocio
    ONLINE_MINUTES = int(env("ONLINE_MINUTES", "10"))     # sin datos en X min => offline
    FULL_SOC = int(env("FULL_SOC", "90"))                 # batería "lista" en gabinete desde este %
    LOW_SOC = int(env("LOW_SOC", "20"))                   # aviso de batería baja al rider
    TIMEZONE = env("TIMEZONE", "America/Argentina/Buenos_Aires")
    KEEP_RAW_DAYS = int(env("KEEP_RAW_DAYS", "14"))       # días que se guardan los mensajes crudos
