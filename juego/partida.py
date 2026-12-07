"""Motor del juego (proceso 2). Cumple app/contrato_motor.py.

Hilos:
  - hilo-evaluador: lee las pulsaciones de cola_eventos y las puntúa.
  - hilo-reloj: marca como fallo las notas que nadie pulsa y cierra la partida.
El estado de la partida lo comparten estos hilos y los de Flask: lo protege un Lock.
"""

import copy
from datetime import datetime
from queue import Empty, Full
from threading import Event, Lock, Thread
from time import monotonic

from config import MANDOS
from juego import puntuacion
from juego.mapas import cargar_mapas

ESPERA_COLA_S = 0.2  # cada cuánto mira el evaluador si hay que parar


# IA: la clase Motor y sus métodos siguen app/contrato_motor.py de Pablo, no salen de ALUD.
class Motor:
    # evento_salir lo vigila la web, que llama a detener() al cerrar.
    def __init__(self, cola_eventos, cola_leds, cola_resultados, evento_salir, publicar, mapas=None):
        self._eventos = cola_eventos
        self._leds = cola_leds
        self._resultados = cola_resultados
        self._publicar = publicar
        self._mapas = cargar_mapas(set(MANDOS)) if mapas is None else mapas

        self._lock = Lock()      # protege _estado, _mapa y _resueltas
        self._cambio = Event()   # despierta al hilo reloj (empieza, se cancela o se para)
        self._parar = Event()
        self._estado = self._estado_inicial()
        self._mapa = None        # mapa de la partida en curso
        self._resueltas = set()  # notas ya acertadas o falladas

        self._hilos = [
            Thread(target=self._evaluar, name="hilo-evaluador"),
            Thread(target=self._reloj, name="hilo-reloj"),
        ]

    # --- Contrato con la web ----------------------------------------------

    def iniciar(self):
        for hilo in self._hilos:
            hilo.start()

    def detener(self):
        self._parar.set()
        self._cambio.set()
        for hilo in self._hilos:
            if hilo.is_alive():
                hilo.join()
        with self._lock:
            resultado = self._cerrar_partida() if self._estado["en_curso"] else None
        if resultado:
            self._entregar(resultado)  # la partida a medias también se guarda

    def canciones(self):
        return [
            {"id": cancion_id, "titulo": mapa["titulo"], "bpm": mapa["bpm"],
             "duracion_ms": mapa["duracion_ms"], "audio": mapa["audio"],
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
        with self._lock:  # comprobar y empezar de forma atómica
            if self._estado["en_curso"]:
                raise ValueError("Ya hay una partida en curso.")
            self._estado = self._estado_inicial()
            self._estado.update(en_curso=True, cancion_id=cancion_id, inicio=inicio,
                                offset_ms=offset_ms, nombres=dict(nombres))
            self._mapa = mapa
            self._resueltas = set()
        self._cambio.set()

    def cancelar_partida(self):
        with self._lock:
            if not self._estado["en_curso"]:
                return
            self._estado["en_curso"] = False
            self._mapa = None
        self._publicar("partida_cancelada", {"motivo": "Partida cancelada."})
        self._cambio.set()

    def estado(self):
        with self._lock:
            return copy.deepcopy(self._estado)

    # --- Hilo evaluador ---------------------------------------------------

    def _evaluar(self):
        while not self._parar.is_set():
            try:
                evento = self._eventos.get(timeout=ESPERA_COLA_S)
            except Empty:
                continue
            if evento is None:  # centinela de cierre de main.py
                break
            jugador, instante = evento
            self._puntuar(str(jugador), instante)

    def _puntuar(self, jugador, instante):
        recibido = monotonic()
        with self._lock:
            if not self._estado["en_curso"] or jugador not in self._estado["jugadores"]:
                return
            posicion = self._posicion_ms(instante)
            if posicion < -puntuacion.VENTANA_BIEN_MS:
                return  # pulsación durante la cuenta atrás: no cuenta
            marcador = self._estado["jugadores"][jugador]
            nota = puntuacion.buscar_nota(self._mapa["notas"], self._resueltas, int(jugador), posicion)
            if nota is None:
                puntuacion.registrar_fallo(marcador)
                mensaje = ("fallo", {"jugador": jugador, "nota": None, "motivo": "fuera_de_tiempo",
                                     "puntos": marcador["puntos"], "racha": 0})
            else:
                indice, desvio = nota
                calificacion = puntuacion.calificar(desvio)
                puntuacion.registrar_acierto(marcador, calificacion)
                self._resueltas.add(indice)
                self._estado["notas_acertadas"].append(indice)
                mensaje = ("acierto", {
                    "jugador": jugador, "nota": indice, "calificacion": calificacion,
                    "desvio_ms": round(desvio), "puntos": marcador["puntos"],
                    "racha": marcador["racha"], "latencia_ms": round((recibido - instante) * 1000, 1),
                })
            estado = self._copia_estado(posicion)
        # Fuera del lock: publicar y mandar órdenes al LED.
        self._publicar(*mensaje)
        self._publicar("estado", estado)
        if mensaje[0] == "acierto":
            self._orden_led(int(jugador), "parpadeo")

    # --- Hilo reloj -------------------------------------------------------

    def _reloj(self):
        while not self._parar.is_set():
            self._cambio.clear()
            mensajes, resultado, espera = self._revisar_tiempo()
            for evento, datos in mensajes:
                self._publicar(evento, datos)
            if resultado:
                self._entregar(resultado)
            self._cambio.wait(espera)  # hasta la siguiente nota o hasta un cambio

    def _revisar_tiempo(self):
        """Devuelve (mensajes, resultado, segundos hasta la próxima revisión)."""
        with self._lock:
            if not self._estado["en_curso"]:
                return [], None, None
            ahora = self._posicion_ms(monotonic())
            mensajes = []
            proxima = self._mapa["duracion_ms"]
            for indice, nota in enumerate(self._mapa["notas"]):
                if indice in self._resueltas:
                    continue
                limite = nota["t_ms"] + puntuacion.VENTANA_BIEN_MS
                if limite >= ahora:
                    proxima = min(proxima, limite)
                    break
                jugador = str(nota["jugador"])
                marcador = self._estado["jugadores"][jugador]
                puntuacion.registrar_fallo(marcador)
                self._resueltas.add(indice)
                mensajes.append(("fallo", {"jugador": jugador, "nota": indice, "motivo": "nota_perdida",
                                           "puntos": marcador["puntos"], "racha": 0}))
            if mensajes:
                mensajes.append(("estado", self._copia_estado(ahora)))
            if ahora >= self._mapa["duracion_ms"]:
                return mensajes, self._cerrar_partida(), None
            return mensajes, None, max(0.0, (proxima - ahora) / 1000) + 0.001

    # --- Auxiliares ---------------------------------------------------------

    def _estado_inicial(self):
        return {"en_curso": False, "cancion_id": None, "inicio": None, "offset_ms": 0,
                "nombres": {}, "notas_acertadas": [],
                "jugadores": {str(j): puntuacion.marcador_vacio() for j in MANDOS}}

    def _posicion_ms(self, instante):
        """Con el lock cogido: ms de canción en ese instante, con el offset aplicado."""
        return (instante - self._estado["inicio"]) * 1000 - self._estado["offset_ms"]

    def _copia_estado(self, posicion):
        return {"posicion_ms": round(posicion),
                "jugadores": copy.deepcopy(self._estado["jugadores"])}

    def _cerrar_partida(self):
        """Con el lock cogido: termina la partida y devuelve su resultado."""
        resultado = {
            "cancion_id": self._estado["cancion_id"],
            "titulo": self._mapa["titulo"],
            "fecha": datetime.now().isoformat(timespec="seconds"),
            "nombres": dict(self._estado["nombres"]),
            "jugadores": {j: puntuacion.resultado_final(m) for j, m in self._estado["jugadores"].items()},
        }
        self._estado["en_curso"] = False
        self._mapa = None
        return resultado

    def _entregar(self, resultado):
        """Sin el lock: avisa a la web y manda el resultado a persistencia."""
        self._publicar("fin_partida", resultado)
        try:
            self._resultados.put(resultado, timeout=1)
        except Full:
            print("Aviso: cola_resultados llena, no se guardó la partida.", flush=True)

    def _orden_led(self, jugador, accion):
        try:
            self._leds.put_nowait((jugador, accion))
        except Full:
            pass  # el LED es solo feedback: no bloquea el juego
