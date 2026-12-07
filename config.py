from os import getenv
from pathlib import Path

# Numeración BCM. Cada pareja es (pulsador SIG2, LED SIG1).
MANDOS = {1: (17, 27), 2: (22, 23)}
ANTIRREBOTE_S = 0.025
PARPADEO_S = 0.10
CAPACIDAD_EVENTOS = 256
CAPACIDAD_LEDS = 128
CAPACIDAD_RESULTADOS = 64

# Persistencia. RITMO_BD permite usar otro fichero (por ejemplo, en pruebas).
RUTA_BD = Path(getenv("RITMO_BD") or Path(__file__).resolve().parent / "datos" / "ritmo.db")

# MQTT (opcional). Con RITMO_MQTT_BROKER vacío no se intenta conectar.
MQTT_BROKER = getenv("RITMO_MQTT_BROKER", "localhost")
MQTT_PUERTO = int(getenv("RITMO_MQTT_PUERTO", "1883"))
MQTT_TEMA = "ritmo/partida/estado"
CAPACIDAD_MQTT = 16