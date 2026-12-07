"""Carga de los mapas de canciones (canciones/*.json).

IA: el formato es el que ya usa la web de Pablo y propone el resumen de Luis, no sale de ALUD.
Formato: {"titulo", "bpm", "audio", "duracion_ms", "notas": [{"t_ms", "jugador"}]}
Con "audio": null la web genera un metrónomo.
"""

import json
from pathlib import Path

CARPETA_CANCIONES = Path(__file__).resolve().parent.parent / "canciones"


def validar_mapa(mapa, jugadores):
    """Comprueba el mapa y devuelve una copia con las notas ordenadas por tiempo."""
    for campo in ("titulo", "bpm", "duracion_ms", "notas"):
        if campo not in mapa:
            raise ValueError(f"Falta el campo {campo!r}.")
    notas = sorted(mapa["notas"], key=lambda nota: nota["t_ms"])
    for nota in notas:
        if nota["jugador"] not in jugadores:
            raise ValueError(f"Jugador no válido: {nota['jugador']}.")
        if not 0 <= nota["t_ms"] <= mapa["duracion_ms"]:
            raise ValueError(f"Nota fuera de la canción: {nota['t_ms']} ms.")
    return {"titulo": mapa["titulo"], "bpm": mapa["bpm"], "audio": mapa.get("audio"),
            "duracion_ms": mapa["duracion_ms"], "notas": notas}


def cargar_mapas(jugadores, carpeta=CARPETA_CANCIONES):
    mapas = {}
    for ruta in sorted(Path(carpeta).glob("*.json")):
        try:
            mapa = json.loads(ruta.read_text(encoding="utf-8"))
            mapas[ruta.stem] = validar_mapa(mapa, jugadores)
        except (ValueError, KeyError, TypeError) as error:
            print(f"Mapa {ruta.name} ignorado: {error}", flush=True)  # no tira el juego
    return mapas
