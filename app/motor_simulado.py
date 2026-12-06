"""Motor de demostración: cumple app/contrato_motor.py con dos "bots".

Sirve para desarrollar y enseñar la web sin juego/partida.py. No lee los pulsadores:
cada nota la "toca" un bot con un pequeño error aleatorio. Aun así usa las mismas
colas que el motor real, así que el LED del mando parpadea en cada acierto y el
resultado llega a persistencia. Cuando el motor de Kazi esté listo, app.web lo
usará automáticamente y este fichero se puede borrar.
"""

import copy
import json
import random
from datetime import datetime
from pathlib import Path
from queue import Full
from threading import Event, Lock, Thread
from time import monotonic

CARPETA_APP = Path(__file__).resolve().parent
CARPETAS_MAPAS = (CARPETA_APP / "static" / "canciones", CARPETA_APP / "demo")

PROB_ACIERTO = 0.88
VENTANA_PERFECTO_MS = 40
VENTANA_BIEN_MS = 100
PUNTOS = {"perfecto": 300, "bien": 100}


def cargar_mapas():
    mapas = {}
    for carpeta in CARPETAS_MAPAS:
        for ruta in sorted(carpeta.glob("*.json")):
            mapa = json.loads(ruta.read_text(encoding="utf-8"))
            mapa["notas"] = sorted(mapa["notas"], key=lambda nota: nota["t_ms"])
            mapas.setdefault(ruta.stem, mapa)
    return mapas


def marcador_vacio():
    return {"puntos": 0, "racha": 0, "racha_max": 0, "aciertos": 0, "fallos": 0}


class MotorSimulado:
    def __init__(self, cola_eventos, cola_leds, cola_resultados, evento_salir, publicar, semilla=None):
        self._leds = cola_leds
        self._resultados = cola_resultados
        self._publicar = publicar
        self._mapas = cargar_mapas()
        self._azar = random.Random(semilla)
        self._parar = Event()
        self._lock = Lock()  # protege _estado y _hilo
        self._hilo = None
        self._estado = self._estado_inicial()

    # --- Contrato con la web -------------------------------------------------

    def iniciar(self):
        """No tiene hilos permanentes: crea uno por partida."""

    def detener(self):
        self._parar.set()
        with self._lock:
            hilo = self._hilo
        if hilo is not None:
            hilo.join()

    def canciones(self):
        return [
            {"id": cancion_id, "titulo": mapa["titulo"], "bpm": mapa["bpm"],
             "duracion_ms": mapa["duracion_ms"], "audio": mapa.get("audio"),
             "notas": len(mapa["notas"])}
            for cancion_id, mapa in self._mapas.items()
        ]

    def mapa(self, cancion_id):
        mapa = self._mapas.get(cancion_id)
        return copy.deepcopy(mapa) if mapa is not None else None

    def empezar_partida(self, cancion_id, inicio, offset_ms, nombres):
        mapa = self._mapas.get(cancion_id)
        if mapa is None:
            raise ValueError("Esa canción no existe.")
        with self._lock:
            if self._estado["en_curso"]:
                raise ValueError("Ya hay una partida en curso.")
            self._estado = self._estado_inicial()
            self._estado.update(en_curso=True, cancion_id=cancion_id, inicio=inicio,
                                offset_ms=offset_ms, nombres=dict(nombres))
            self._parar.clear()
            self._hilo = Thread(target=self._jugar, args=(cancion_id, mapa, inicio),
                                name="hilo-bots-demo")
            self._hilo.start()

    def cancelar_partida(self):
        self._parar.set()

    def estado(self):
        with self._lock:
            return copy.deepcopy(self._estado)

    # --- Partida simulada ------------------------------------------------------

    def _estado_inicial(self):
        return {"en_curso": False, "cancion_id": None, "inicio": None, "offset_ms": 0,
                "nombres": {}, "jugadores": {"1": marcador_vacio(), "2": marcador_vacio()},
                "notas_acertadas": []}

    def _esperar_hasta(self, instante):
        """Espera hasta 'instante' o hasta que se cancele. Devuelve True si se canceló."""
        return self._parar.wait(max(0.0, instante - monotonic()))

    def _jugar(self, cancion_id, mapa, inicio):
        for indice, nota in enumerate(mapa["notas"]):
            if self._esperar_hasta(inicio + nota["t_ms"] / 1000):
                self._terminar_cancelada()
                return
            self._tocar_nota(indice, str(nota["jugador"]), inicio)
        if self._esperar_hasta(inicio + mapa["duracion_ms"] / 1000):
            self._terminar_cancelada()
            return
        self._terminar(cancion_id, mapa)

    def _tocar_nota(self, indice, jugador, inicio):
        desvio = round(self._azar.gauss(0, 35))
        acierta = self._azar.random() < PROB_ACIERTO and abs(desvio) <= VENTANA_BIEN_MS
        calificacion = "perfecto" if abs(desvio) <= VENTANA_PERFECTO_MS else "bien"
        with self._lock:
            marcador = self._estado["jugadores"][jugador]
            if acierta:
                marcador["racha"] += 1
                marcador["racha_max"] = max(marcador["racha_max"], marcador["racha"])
                marcador["aciertos"] += 1
                marcador["puntos"] += PUNTOS[calificacion] * (1 + marcador["racha"] // 10)
                self._estado["notas_acertadas"].append(indice)
            else:
                marcador["racha"] = 0
                marcador["fallos"] += 1
            copia = dict(marcador)
            jugadores = copy.deepcopy(self._estado["jugadores"])
        # Fuera del lock: publicar y mandar órdenes nunca se hace con el lock cogido.
        if acierta:
            self._publicar("acierto", {
                "jugador": jugador, "nota": indice, "calificacion": calificacion,
                "desvio_ms": desvio, "puntos": copia["puntos"], "racha": copia["racha"],
                "latencia_ms": round(self._azar.uniform(0.5, 3.0), 1),
            })
            try:
                self._leds.put_nowait((int(jugador), "parpadeo"))
            except Full:
                pass
        else:
            self._publicar("fallo", {"jugador": jugador, "nota": indice, "motivo": "nota_perdida",
                                     "puntos": copia["puntos"], "racha": 0})
        self._publicar("estado", {"posicion_ms": round((monotonic() - inicio) * 1000),
                                  "jugadores": jugadores})

    def _terminar(self, cancion_id, mapa):
        with self._lock:
            estado = copy.deepcopy(self._estado)
            self._estado["en_curso"] = False
        jugadores = {}
        for jugador, marcador in estado["jugadores"].items():
            intentos = marcador["aciertos"] + marcador["fallos"]
            jugadores[jugador] = {
                "puntuacion": marcador["puntos"], "racha_max": marcador["racha_max"],
                "aciertos": marcador["aciertos"], "fallos": marcador["fallos"],
                "precision": round(marcador["aciertos"] / intentos, 3) if intentos else 0.0,
            }
        resultado = {"cancion_id": cancion_id, "titulo": mapa["titulo"],
                     "fecha": datetime.now().isoformat(timespec="seconds"),
                     "nombres": estado["nombres"], "jugadores": jugadores}
        self._publicar("fin_partida", resultado)
        try:
            self._resultados.put(resultado, timeout=1)
        except Full:
            pass

    def _terminar_cancelada(self):
        with self._lock:
            self._estado["en_curso"] = False
        self._publicar("partida_cancelada", {"motivo": "Partida cancelada."})
