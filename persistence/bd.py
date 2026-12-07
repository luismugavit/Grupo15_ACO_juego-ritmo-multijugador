"""Conexión y esquema de la base de datos. Lo usan el escritor y las consultas.

IA: código generado con ayuda de Claude a partir de las especificaciones de Luis.
"""

import sqlite3
from pathlib import Path

import config

ESQUEMA = Path(__file__).with_name("esquema.sql")
ESPERA_BLOQUEO_S = 5  # si la base de datos está ocupada, esperar en vez de fallar al momento


def conectar(ruta=None, solo_lectura=False):
    # config.RUTA_BD se lee al llamar (no al importar) para que las pruebas puedan cambiarla.
    ruta = Path(config.RUTA_BD if ruta is None else ruta)
    if solo_lectura:
        # mode=ro: la web no puede escribir aunque lo intente, y no crea el fichero si no existe.
        conexion = sqlite3.connect(f"{ruta.resolve().as_uri()}?mode=ro", uri=True,
                                   timeout=ESPERA_BLOQUEO_S)
    else:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        conexion = sqlite3.connect(ruta, timeout=ESPERA_BLOQUEO_S)
    conexion.row_factory = sqlite3.Row
    conexion.execute("PRAGMA foreign_keys = ON")
    return conexion


def crear_esquema(conexion):
    # WAL: la web puede leer el ranking mientras el escritor guarda una partida.
    conexion.execute("PRAGMA journal_mode = WAL")
    conexion.executescript(ESQUEMA.read_text(encoding="utf-8"))