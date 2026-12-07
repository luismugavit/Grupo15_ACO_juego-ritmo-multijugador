"""Ajustes de la parte web.

Se pueden mover a config.py cuando lo cerremos con Ander. Mientras tanto, HOST y
PUERTO se pueden cambiar con variables de entorno sin tocar el código.
"""

import os

HOST = os.getenv("RITMO_HOST", "0.0.0.0")
PUERTO = int(os.getenv("RITMO_PUERTO", "5000"))

# Margen entre "Empezar" y la primera nota: da tiempo a que todos los navegadores
# descarguen el mapa, programen el audio y muestren la cuenta atrás.
CUENTA_ATRAS_S = 3.0

# Mensajes pendientes de enviar al navegador. Si se llena, se descartan y se avisa.
CAPACIDAD_COLA_WEB = 1024

# Rango aceptado para el offset de calibración música-pulsación.
OFFSET_MIN_MS = -300
OFFSET_MAX_MS = 300

LONGITUD_MAX_NOMBRE = 16
