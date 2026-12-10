"""Mensajes de ejemplo con el formato de la documentación de VMOTO (para pruebas y simulador)."""
import random
from datetime import datetime

# Punto de partida: Obelisco, CABA
BASE_LAT, BASE_LON = -34.6037, -58.3816


def now_str():
    return datetime.now().strftime("%Y-%m-%d-%H-%M-%S")


def car(sn="524072700300001", lat=BASE_LAT, lon=BASE_LON, soc=80, speed=0, on=1, km=1234, **alarms):
    p = {
        "LOGIN_sw_ver": "V1.0.3", "LOGIN_iccid": "8954000000000000000",
        "GPS_dayTime": now_str(), "GPS_satellites_Number": 11, "GPS_latitude": lat, "GPS_longitude": lon,
        "GPS_speed": speed, "GPS_heading": 90, "GPS_upload_state": 0,
        "STATUS_dayTime": now_str(), "STATUS_mileage_of_this_ride": 12, "STATUS_total_mileage": km,
        "STATUS_battery_capacity": soc, "STATUS_cruising_power": round(soc * 0.7), "STATUS_fortification": 0,
        "STATUS_vehicle_started_and_closed": on, "STATUS_gsm_signal_strength": 3, "STATUS_gps_signal": 11,
        "STATUS_ecu_battery_capacity": 100, "STATUS_ecu_and_gps_normal": 2, "STATUS_speed": speed,
        "STATUS_gear_mode": 2 if speed else 0, "STATUS_controller_temperature": 41, "STATUS_motor_temperature": 48,
        "STATUS_running_current": 125, "STATUS_running_voltage": 72, "STATUS_vehicle_deceleration_condition": 0,
        "ALARM_battery_temperature_alarm": 0, "ALARM_power_failure_alarm": 0, "ALARM_against_theft_alarm": 0,
        "ALARM_controller_temperature_alarm": 0, "ALARM_displacement_alarm": 0, "ALARM_battery_voltage_alarm": 0,
        "BMSINFO_bms_count": 1, "BMSINFO_sn_number_1": "AT6045230613Q678", "BMSINFO_cycle_count_1": 87,
        "BMSINFO_battery_temperature_1": 29, " BMSINFO_percentage_of_battery_capacity_1 ": soc,
        " BMSINFO_battery_voltage_1 ": 74, " BMSINFO_battery_health_status_1 ": 97,
    }
    p.update(alarms)
    return f"message/vmoto/telemetry/CAR-{sn}", p


def bms(sn="AT6045230613Q678", soc=800):
    return f"message/vmoto/telemetry/BMS-{sn}", {
        "110_softVersion": 2, "0300010001": 3, "0310020001": 742, "0310030001": -150,
        "0310050001": soc, "0310060001": 2100, "0310070001": 97, "0310080001": 87,
        "0310090001": 3712, "0310100001": 3690, "0310110001": 301, "0310120001": 288,
        "0310130001": 330, "0300210001": 1, "0300230001": 0, "0300230002": 0,
        "0311310001": BASE_LON, "0311320001": BASE_LAT,
    }


def box(sn="VM7206202309080001", lat=-34.5997, lon=-58.3731):
    return f"message/vmoto/telemetry/BOX-{sn}", {
        "110_hardVersion": 1, "110_softVersion": 2, "110_version": 3,
        "02106001": {"1": {"value": "AT6045230613Q701"}, "2": {"value": ""}, "3": {"value": ""},
                     "4": {"value": "AT6045230613Q470"}, "5": {"value": "AT6045230613Q655"}, "6": {"value": ""}},
        "02111001": lon, "02112001": lat, "02120001": 123456, "02113001": 27,
        "02107001": 220, "02108001": 8, "02119001": 1,
        "02109001": {"1": {"value": "980"}, "2": {"value": "0"}, "3": {"value": "0"},
                     "4": {"value": "600"}, "5": {"value": "1000"}, "6": {"value": "0"}},
        "02110001": {"1": {"value": "100"}, "2": {"value": "0"}, "3": {"value": "0"},
                     "4": {"value": "100"}, "5": {"value": "98"}, "6": {"value": "0"}},
        "02125001": {"1": {"value": "0"}, "2": {"value": "0"}, "3": {"value": "0"},
                     "4": {"value": "95"}, "5": {"value": "0"}, "6": {"value": "0"}},
        "410_alarmList": [{"id": "02047001", "value": 0}],
    }


def jitter(lat, lon, m=150):
    d = m / 111_000
    return lat + random.uniform(-d, d), lon + random.uniform(-d, d)
