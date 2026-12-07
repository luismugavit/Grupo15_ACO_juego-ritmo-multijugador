import json
import tempfile
import unittest
from pathlib import Path
from queue import Empty, Queue
from threading import Lock
from time import monotonic

from juego import puntuacion
from juego.mapas import cargar_mapas
from juego.partida import Motor

MAPA_PRUEBA = {
    "titulo": "Prueba", "bpm": 120, "audio": None, "duracion_ms": 600,
    "notas": [{"t_ms": 100, "jugador": 1}, {"t_ms": 200, "jugador": 2}, {"t_ms": 300, "jugador": 1}],
}


class Publicados:
    """Guarda lo que el motor publica para la web."""

    def __init__(self):
        self.lock = Lock()
        self.mensajes = []

    def __call__(self, evento, datos):
        with self.lock:
            self.mensajes.append((evento, datos))

    def de_tipo(self, evento):
        with self.lock:
            return [datos for nombre, datos in self.mensajes if nombre == evento]


class PuntuacionTest(unittest.TestCase):
    def test_ventanas(self):
        self.assertEqual(puntuacion.calificar(-40), "perfecto")
        self.assertEqual(puntuacion.calificar(41), "bien")
        self.assertEqual(puntuacion.calificar(-100), "bien")
        self.assertIsNone(puntuacion.calificar(101))

    def test_busca_la_nota_mas_cercana_del_jugador(self):
        notas = [{"t_ms": 1000, "jugador": 1}, {"t_ms": 1050, "jugador": 2}, {"t_ms": 1080, "jugador": 1}]
        self.assertEqual(puntuacion.buscar_nota(notas, set(), 1, 1070), (2, -10))
        self.assertEqual(puntuacion.buscar_nota(notas, {2}, 1, 1070), (0, 70))
        self.assertIsNone(puntuacion.buscar_nota(notas, set(), 2, 1200))

    def test_racha_y_multiplicador(self):
        marcador = puntuacion.marcador_vacio()
        for _ in range(9):
            puntuacion.registrar_acierto(marcador, "bien")
        self.assertEqual(puntuacion.registrar_acierto(marcador, "perfecto"), 600)  # décimo: x2
        puntuacion.registrar_fallo(marcador)
        self.assertEqual((marcador["racha"], marcador["racha_max"]), (0, 10))
        resultado = puntuacion.resultado_final(marcador)
        self.assertEqual(resultado["puntuacion"], 1500)
        self.assertAlmostEqual(resultado["precision"], 0.909)


class MapasTest(unittest.TestCase):
    def test_canciones_del_repositorio(self):
        mapas = cargar_mapas({1, 2})
        self.assertGreaterEqual(len(mapas), 2)
        for mapa in mapas.values():
            tiempos = [nota["t_ms"] for nota in mapa["notas"]]
            self.assertEqual(tiempos, sorted(tiempos))

    def test_mapa_incorrecto_se_ignora(self):
        with tempfile.TemporaryDirectory() as carpeta:
            Path(carpeta, "bueno.json").write_text(json.dumps(MAPA_PRUEBA), encoding="utf-8")
            malo = dict(MAPA_PRUEBA, notas=[{"t_ms": 100, "jugador": 3}])
            Path(carpeta, "malo.json").write_text(json.dumps(malo), encoding="utf-8")
            self.assertEqual(list(cargar_mapas({1, 2}, carpeta)), ["bueno"])


class MotorTest(unittest.TestCase):
    def setUp(self):
        self.eventos, self.leds, self.resultados = Queue(), Queue(), Queue()
        self.publicados = Publicados()
        self.motor = Motor(self.eventos, self.leds, self.resultados, None, self.publicados,
                           mapas={"prueba": MAPA_PRUEBA})
        self.motor.iniciar()
        self.addCleanup(self.motor.detener)

    def empezar(self, offset_ms=0):
        inicio = monotonic() + 0.05
        self.motor.empezar_partida("prueba", inicio, offset_ms, {"1": "Ana", "2": "Bea"})
        return inicio

    def test_partida_completa(self):
        inicio = self.empezar()
        self.eventos.put((1, inicio + 0.110))  # nota 0: +10 ms -> perfecto
        self.eventos.put((2, inicio + 0.270))  # nota 1: +70 ms -> bien
        # la nota 2 no se pulsa -> nota_perdida
        resultado = self.resultados.get(timeout=3)

        self.assertEqual(resultado["nombres"], {"1": "Ana", "2": "Bea"})
        self.assertEqual(resultado["jugadores"]["1"],
                         {"puntuacion": 300, "precision": 0.5, "racha_max": 1, "aciertos": 1, "fallos": 1})
        self.assertEqual(resultado["jugadores"]["2"]["puntuacion"], 100)
        aciertos = self.publicados.de_tipo("acierto")
        self.assertEqual([(a["nota"], a["calificacion"], a["desvio_ms"]) for a in aciertos],
                         [(0, "perfecto", 10), (1, "bien", 70)])
        fallo = self.publicados.de_tipo("fallo")[0]
        self.assertEqual((fallo["nota"], fallo["motivo"]), (2, "nota_perdida"))
        self.assertEqual(self.publicados.de_tipo("fin_partida"), [resultado])
        self.assertEqual([self.leds.get_nowait(), self.leds.get_nowait()], [(1, "parpadeo"), (2, "parpadeo")])
        self.assertFalse(self.motor.estado()["en_curso"])

    def test_pulsacion_sin_nota_es_fallo(self):
        inicio = self.empezar()
        self.eventos.put((2, inicio + 0.450))
        resultado = self.resultados.get(timeout=3)
        motivos = [f["motivo"] for f in self.publicados.de_tipo("fallo") if f["jugador"] == "2"]
        self.assertIn("fuera_de_tiempo", motivos)
        self.assertEqual(resultado["jugadores"]["2"]["fallos"], 2)
        self.assertTrue(self.leds.empty())

    def test_offset_de_calibracion(self):
        inicio = self.empezar(offset_ms=50)
        self.eventos.put((1, inicio + 0.150))  # nota de 100 ms + 50 ms de offset
        self.resultados.get(timeout=3)
        self.assertEqual(self.publicados.de_tipo("acierto")[0]["desvio_ms"], 0)

    def test_no_se_puede_empezar_dos_veces(self):
        self.empezar()
        with self.assertRaises(ValueError):
            self.empezar()
        with self.assertRaises(ValueError):
            self.motor.empezar_partida("no-existe", monotonic(), 0, {})

    def test_cancelar_no_guarda_resultado(self):
        self.motor.empezar_partida("prueba", monotonic() + 5, 0, {})
        self.motor.cancelar_partida()
        self.assertFalse(self.motor.estado()["en_curso"])
        self.assertEqual(len(self.publicados.de_tipo("partida_cancelada")), 1)
        with self.assertRaises(Empty):
            self.resultados.get(timeout=0.3)

    def test_detener_guarda_la_partida_a_medias(self):
        self.motor.empezar_partida("prueba", monotonic() + 5, 0, {})
        self.motor.detener()
        self.assertEqual(self.resultados.get(timeout=1)["cancion_id"], "prueba")
        self.assertEqual(self.motor.canciones()[0]["notas"], 3)


if __name__ == "__main__":
    unittest.main()
