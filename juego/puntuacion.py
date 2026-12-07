"""Reglas de puntuación. Funciones puras: sin hilos, sin hardware y sin Flask."""

# IA: ventanas y puntos copiados del motor de prueba de Pablo (app/motor_simulado.py), no salen de ALUD.
VENTANA_PERFECTO_MS = 40
VENTANA_BIEN_MS = 100
PUNTOS = {"perfecto": 300, "bien": 100}
ACIERTOS_POR_MULTIPLICADOR = 10  # cada 10 aciertos seguidos el multiplicador sube 1


def marcador_vacio():
    return {"puntos": 0, "racha": 0, "racha_max": 0, "aciertos": 0, "fallos": 0}


def calificar(desvio_ms):
    """Devuelve "perfecto", "bien" o None si está fuera de la ventana."""
    distancia = abs(desvio_ms)
    if distancia <= VENTANA_PERFECTO_MS:
        return "perfecto"
    if distancia <= VENTANA_BIEN_MS:
        return "bien"
    return None


def buscar_nota(notas, resueltas, jugador, posicion_ms):
    """Nota pendiente del jugador más cercana a posicion_ms: (índice, desvío_ms) o None.

    Desvío = pulsación - nota (negativo = antes de tiempo).
    """
    mejor = None
    for indice, nota in enumerate(notas):
        if nota["t_ms"] > posicion_ms + VENTANA_BIEN_MS:
            break  # notas ordenadas: las siguientes están más lejos
        if indice in resueltas or nota["jugador"] != jugador:
            continue
        desvio = posicion_ms - nota["t_ms"]
        if abs(desvio) <= VENTANA_BIEN_MS and (mejor is None or abs(desvio) < abs(mejor[1])):
            mejor = (indice, desvio)
    return mejor


def registrar_acierto(marcador, calificacion):
    """Actualiza el marcador y devuelve los puntos ganados."""
    marcador["racha"] += 1
    marcador["racha_max"] = max(marcador["racha_max"], marcador["racha"])
    marcador["aciertos"] += 1
    multiplicador = 1 + marcador["racha"] // ACIERTOS_POR_MULTIPLICADOR
    ganados = PUNTOS[calificacion] * multiplicador
    marcador["puntos"] += ganados
    return ganados


def registrar_fallo(marcador):
    """Un fallo no resta puntos, pero rompe la racha."""
    marcador["racha"] = 0
    marcador["fallos"] += 1


def resultado_final(marcador):
    intentos = marcador["aciertos"] + marcador["fallos"]
    return {
        "puntuacion": marcador["puntos"],
        "precision": round(marcador["aciertos"] / intentos, 3) if intentos else 0.0,
        "racha_max": marcador["racha_max"],
        "aciertos": marcador["aciertos"],
        "fallos": marcador["fallos"],
    }
