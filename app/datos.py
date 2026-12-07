"""Lectura del ranking y las estadísticas que guarda persistencia (Luis).

La web solo lee la base de datos SQLite; escribir lo hace el proceso de
persistencia. Funciones que esperamos en persistence/consultas.py:

    ranking(limite) -> [{"nombre", "puntuacion", "precision", "racha_max", "cancion", "fecha"}]
    estadisticas()  -> {"partidas", "mejor_puntuacion", "precision_media"}

Mientras no existan, la web muestra "ranking no disponible" en lugar de fallar.
"""

import logging
import sqlite3

log = logging.getLogger(__name__)

NO_DISPONIBLE = None


def _consulta(nombre):
    try:
        from persistence import consultas
    except ImportError as error:
        if error.name not in ("persistence", "persistence.consultas"):
            raise
        return None
    return getattr(consultas, nombre, None)


def ranking(limite=10):
    consultar = _consulta("ranking")
    if consultar is None:
        return NO_DISPONIBLE
    try:
        return consultar(limite)
    except sqlite3.Error:
        log.exception("No se pudo leer el ranking")
        return NO_DISPONIBLE


def estadisticas():
    consultar = _consulta("estadisticas")
    if consultar is None:
        return NO_DISPONIBLE
    try:
        return consultar()
    except sqlite3.Error:
        log.exception("No se pudieron leer las estadísticas")
        return NO_DISPONIBLE
