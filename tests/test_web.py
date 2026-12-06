import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from queue import Queue
from time import monotonic
from unittest import mock

import socketio as cliente_socketio

try:
    import websocket  # websocket-client: el cliente de pruebas lo necesita para hablar por WebSocket
except ImportError:
    websocket = None
from flask_socketio import SocketIO

from app import ajustes, motor_simulado, web as web_app
from app.emisor import PublicadorWeb
from app.servidor import ServidorWeb


class MotorFalso:
    """Cumple app/contrato_motor.py y apunta lo que le pide la web."""

    def __init__(self):
        self.lock = threading.Lock()
        self.partidas = []
        self.en_curso = False
        self.cancelada = False

    def iniciar(self):
        pass

    def detener(self):
        pass

    def canciones(self):
        return [{"id": "prueba", "titulo": "Prueba", "bpm": 120, "duracion_ms": 2000,
                 "audio": None, "notas": 1}]

    def mapa(self, cancion_id):
        if cancion_id != "prueba":
            return None
        return {"titulo": "Prueba", "bpm": 120, "audio": None, "duracion_ms": 2000,
                "notas": [{"t_ms": 500, "jugador": 1}]}

    def empezar_partida(self, cancion_id, inicio, offset_ms, nombres):
        with self.lock:
            if self.en_curso:
                raise ValueError("Ya hay una partida en curso.")
            if self.mapa(cancion_id) is None:
                raise ValueError("Esa canción no existe.")
            self.en_curso = True
            self.partidas.append((cancion_id, inicio, offset_ms, nombres))

    def cancelar_partida(self):
        self.cancelada = True

    def estado(self):
        if not self.en_curso:
            return {"en_curso": False, "jugadores": {}, "notas_acertadas": []}
        cancion_id, inicio, offset_ms, nombres = self.partidas[-1]
        return {"en_curso": True, "cancion_id": cancion_id, "inicio": inicio, "offset_ms": offset_ms,
                "nombres": nombres, "jugadores": {}, "notas_acertadas": []}


def puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class AppTest(unittest.TestCase):
    def setUp(self):
        self.motor = MotorFalso()
        self.publicados = []
        self.socketio = SocketIO(async_mode="threading")
        publicador = mock.Mock()
        publicador.publicar.side_effect = lambda evento, datos: self.publicados.append((evento, datos))
        self.app = web_app.crear_app(self.motor, self.socketio, publicador)
        self.http = self.app.test_client()
        self.ws = self.socketio.test_client(self.app)

    def test_paginas_y_api(self):
        for ruta in ("/", "/dashboard", "/ranking"):
            self.assertEqual(self.http.get(ruta).status_code, 200, ruta)
        self.assertIn("Prueba", self.http.get("/").get_data(as_text=True))
        self.assertEqual(self.http.get("/api/canciones").get_json()[0]["id"], "prueba")
        self.assertEqual(self.http.get("/api/canciones/prueba").get_json()["bpm"], 120)
        self.assertEqual(self.http.get("/api/canciones/no-existe").status_code, 404)

    def test_sincronizar_devuelve_el_reloj_monotonico(self):
        antes = monotonic()
        respuesta = self.ws.emit("sincronizar", {}, callback=True)
        self.assertLessEqual(antes, respuesta["t_servidor"])
        self.assertLessEqual(respuesta["t_servidor"], monotonic())

    def test_empezar_programa_la_partida_y_avisa_a_todos(self):
        antes = monotonic()
        respuesta = self.ws.emit("empezar", {"cancion_id": "prueba", "offset_ms": 9999,
                                             "nombres": {"1": "  Ana  ", "2": ""}}, callback=True)
        self.assertEqual(respuesta, {"ok": True})
        cancion_id, inicio, offset_ms, nombres = self.motor.partidas[0]
        self.assertEqual(cancion_id, "prueba")
        self.assertGreaterEqual(inicio, antes + ajustes.CUENTA_ATRAS_S)
        self.assertEqual(offset_ms, ajustes.OFFSET_MAX_MS)
        self.assertEqual(nombres, {"1": "Ana", "2": "Jugador 2"})
        evento, datos = self.publicados[-1]
        self.assertEqual(evento, "partida_preparada")
        self.assertEqual(datos["inicio_servidor"], inicio)
        self.assertEqual(datos["titulo"], "Prueba")

    def test_no_se_puede_empezar_dos_veces(self):
        self.ws.emit("empezar", {"cancion_id": "prueba"}, callback=True)
        respuesta = self.ws.emit("empezar", {"cancion_id": "prueba"}, callback=True)
        self.assertFalse(respuesta["ok"])
        self.assertIn("en curso", respuesta["error"])
        self.assertEqual(len(self.motor.partidas), 1)

    def test_peticiones_no_validas(self):
        for peticion in (None, "hola", {"cancion_id": 3}, {"cancion_id": "prueba", "offset_ms": "x"}):
            respuesta = self.ws.emit("empezar", peticion, callback=True)
            self.assertFalse(respuesta["ok"], peticion)
        self.assertEqual(self.motor.partidas, [])

    def test_pedir_estado_para_reconectar(self):
        self.assertIsNone(self.ws.emit("pedir_estado", {}, callback=True)["partida"])
        self.ws.emit("empezar", {"cancion_id": "prueba"}, callback=True)
        estado = self.ws.emit("pedir_estado", {}, callback=True)
        self.assertEqual(estado["partida"]["cancion_id"], "prueba")

    def test_cancelar(self):
        self.ws.emit("cancelar", {}, callback=True)
        self.assertTrue(self.motor.cancelada)

    def test_ranking_no_disponible_sin_persistencia(self):
        self.assertEqual(self.http.get("/api/ranking").status_code, 503)
        self.assertIn("no está disponible", self.http.get("/ranking").get_data(as_text=True))


class PublicadorTest(unittest.TestCase):
    def test_publicar_no_bloquea_aunque_la_cola_este_llena(self):
        publicador = PublicadorWeb(lambda *_: None, capacidad=1)  # sin iniciar: nadie vacía la cola
        publicador.publicar("a", {})
        comienzo = monotonic()
        publicador.publicar("b", {})
        self.assertLess(monotonic() - comienzo, 0.05)
        self.assertTrue(publicador.saturada.is_set())

    def test_al_detener_se_envian_los_pendientes_en_orden(self):
        enviados = []
        bloqueo = threading.Event()

        def emitir(evento, datos):
            bloqueo.wait(1)
            enviados.append(evento)

        publicador = PublicadorWeb(emitir, capacidad=10)
        publicador.iniciar()
        for evento in ("uno", "dos", "tres"):
            publicador.publicar(evento, {})
        bloqueo.set()
        publicador.detener()
        self.assertEqual(enviados, ["uno", "dos", "tres"])
        self.assertFalse(publicador._hilo.is_alive())

    def test_un_error_al_enviar_no_mata_el_hilo(self):
        enviados = []

        def emitir(evento, datos):
            if evento == "malo":
                raise RuntimeError("navegador caído")
            enviados.append(evento)

        publicador = PublicadorWeb(emitir, capacidad=10)
        publicador.iniciar()
        with self.assertLogs("app.emisor", level="ERROR"):
            publicador.publicar("malo", {})
            publicador.publicar("bueno", {})
            publicador.detener()
        self.assertEqual(enviados, ["bueno"])


MAPA_CORTO = {"titulo": "Corta", "bpm": 120, "audio": None, "duracion_ms": 700,
              "notas": [{"t_ms": 100, "jugador": 1}, {"t_ms": 200, "jugador": 2},
                        {"t_ms": 300, "jugador": 1}, {"t_ms": 400, "jugador": 2}]}


@unittest.skipUnless(websocket, "Falta websocket-client: py -m pip install websocket-client")
class ProcesoWebTest(unittest.TestCase):
    """ejecutar() completo: servidor real, WebSocket real y motor de demostración."""

    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        Path(carpeta.name, "corta.json").write_text(json.dumps(MAPA_CORTO), encoding="utf-8")
        self.puerto = puerto_libre()
        for parche in (
            mock.patch.object(motor_simulado, "CARPETAS_MAPAS", (Path(carpeta.name),)),
            mock.patch.object(ajustes, "PUERTO", self.puerto),
            mock.patch.object(ajustes, "HOST", "127.0.0.1"),
            mock.patch.object(ajustes, "CUENTA_ATRAS_S", 0.3),
            mock.patch.dict("os.environ", {"RITMO_MOTOR": "demo"}),
        ):
            parche.start()
            self.addCleanup(parche.stop)

    def test_partida_completa_y_cierre_ordenado(self):
        cola_eventos, cola_leds, cola_resultados = Queue(), Queue(), Queue()
        salir = threading.Event()
        proceso = threading.Thread(target=web_app.ejecutar,
                                   args=(cola_eventos, cola_leds, cola_resultados, salir))
        with mock.patch("builtins.print"):
            proceso.start()
            try:
                recibidos = []
                terminado = threading.Event()
                cliente = cliente_socketio.Client()
                cliente.on("*", lambda evento, datos: recibidos.append(evento))
                cliente.on("fin_partida", lambda datos: terminado.set())
                for _ in range(50):  # el servidor tarda un instante en escuchar
                    try:
                        cliente.connect(f"http://127.0.0.1:{self.puerto}", transports=["websocket"])
                        break
                    except cliente_socketio.exceptions.ConnectionError:
                        salir.wait(0.1)
                self.assertEqual(cliente.transport(), "websocket")
                respuesta = cliente.call("empezar", {"cancion_id": "corta"})
                self.assertTrue(respuesta["ok"])
                self.assertTrue(terminado.wait(5), "no llegó fin_partida")
                cliente.disconnect()
            finally:
                salir.set()
                proceso.join(10)

        self.assertFalse(proceso.is_alive(), "el proceso web no se cerró")
        self.assertEqual(recibidos[0], "partida_preparada")
        self.assertEqual(sum(e in ("acierto", "fallo") for e in recibidos), 4)
        resultado = cola_resultados.get_nowait()
        self.assertEqual(resultado["cancion_id"], "corta")
        self.assertEqual(set(resultado["jugadores"]), {"1", "2"})


class ServidorTest(unittest.TestCase):
    def test_detener_sin_haber_arrancado_no_se_cuelga(self):
        servidor = ServidorWeb(lambda *_: [], "127.0.0.1", 0, al_fallar=lambda: None)
        servidor.detener()


if __name__ == "__main__":
    unittest.main()
