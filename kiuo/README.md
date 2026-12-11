# Kiuo: app de riders + gestión de flota

Se integra con la plataforma VMOTO (motos, baterías y gabinetes de intercambio).

- **`/rider`**: app para el celular del rider (se instala como app desde el navegador). Muestra la batería y la autonomía de su moto, el mapa, las estaciones más cercanas con baterías cargadas (con botón "Ir"), sus cambios de batería y botones para buscar la moto y abrir el asiento.
- **`/flota`**: panel interno. Incluye mapa, motos, gabinetes, baterías, alarmas, riders, intercambios, comandos y la vista "Mensajes en vivo" para las pruebas.

## Cómo funciona

| Fuente | Qué trae | Cómo |
|---|---|---|
| MQTT de VMOTO | Datos en tiempo real de motos (`CAR-`), baterías (`BMS-`) y gabinetes (`BOX-`) | La app se suscribe a `message/vmoto/#` |
| API REST de VMOTO | Ids para comandos, comandos a moto y gabinete, registros de intercambio | Login con usuario y clave; el token va en el header `Authorization` |

Los mensajes pueden llegar parciales: se guarda el último valor de cada campo por equipo. Cada mensaje crudo también queda guardado 14 días, en "Mensajes en vivo" y en el detalle de cada equipo.

## Variables de entorno

| Variable | Para qué |
|---|---|
| `SECRET_KEY` | Clave larga al azar (firma las sesiones) |
| `ADMIN_PASSWORD` | Contraseña del panel `/flota` |
| `DATABASE_URL` | Postgres en producción (sin ella usa SQLite local) |
| `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASSWORD` | Datos MQTT que da VMOTO |
| `MQTT_TLS` | `1` si el broker usa TLS (puerto 8883) |
| `VMOTO_USER`, `VMOTO_PASSWORD` | Usuario de la API REST de VMOTO |
| `RIDER_COMMANDS` | Comandos que puede usar el rider. Por defecto `buscar,abrir_asiento` |
| `COOKIE_SECURE` | `1` en producción (https) |
| `FULL_SOC` / `LOW_SOC` / `ONLINE_MINUTES` | % para considerar una batería "lista" (90), aviso de batería baja (20), minutos sin datos para "offline" (10) |

**Importante:** el servicio tiene que estar siempre prendido, porque escucha el MQTT. No sirve un plan gratis que se duerma. Corre con 1 worker de gunicorn (`gunicorn.conf.py`) para que cada mensaje se procese una sola vez.

## Correr local

```bash
pip install -r requirements.txt
ADMIN_PASSWORD=admin python -m flask --app app run -p 8000
python tools/simulate.py --url http://localhost:8000 --password admin   # moto simulada andando
python -m pytest -q tests
```

## Herramientas para la prueba con la moto real

- `tools/mqtt_probe.py --host ... --port ... --user ... --password ... --only CAR-`: se conecta al MQTT de VMOTO, muestra cada mensaje y lo guarda en `mqtt_dump.jsonl`.
- `tools/simulate.py --replay mqtt_dump.jsonl`: reinyecta en la app los mensajes reales grabados.
- Panel → "Prueba / Config": muestra el estado de MQTT y de la API, permite pegar un mensaje a mano y forzar la sincronización con VMOTO.

## Comandos

Moto (`/iot/vehicleControl`): buscar (1), encender (2), apagar (3), bloquear (4), limitar velocidad (5), abrir asiento (6), abrir baúl (7), reiniciar (8), diagnóstico (9), pedir posición (10), recuperar / quitar bloqueo (11, no documentado: a confirmar), activar alarma (12), desactivar alarma (13).

Gabinete (`/iot/cabinetControl`): deshabilitar (1) y habilitar (2) el gabinete, abrir puerta (3), deshabilitar (4) y habilitar (5) puerta.

Todo comando queda registrado con quién lo mandó y la respuesta de VMOTO.

## Pendiente de confirmar con VMOTO / en la primera prueba

1. Datos del MQTT: host, puerto, usuario, clave y si usa TLS. En la documentación vienen vacíos.
2. Cómo se desbloquea una moto después de "Bloquear" (código 4). En la plataforma existe el botón "Recover"; suponemos que es el código 11.
3. Qué valor de `orderStatus` significa "intercambio exitoso" (asumido: 1).
4. El formato exacto de los items de `410_alarmList` (la documentación los muestra recortados).
5. El formato real de los mensajes de la moto (en la captura del proveedor llegan claves distintas a las documentadas).
