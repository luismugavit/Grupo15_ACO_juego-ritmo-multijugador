import multiprocessing as mp
import unittest
from queue import Queue
from threading import Event, Thread
from time import monotonic

from hardware.botones import enviar_pulsacion
from hardware.fake_gpio import procesar_tecla
from hardware.leds import atender_leds
from main import iniciar_proceso, supervisar


class LedPrueba:
    def __init__(self):
        self.encendido = Event()
        self.apagado = Event()

    def on(self):
        self.encendido.set()

    def off(self):
        if self.encendido.is_set():
            self.apagado.set()


def producir_resultados(resultados, salir):
    for numero in range(3):
        resultados.put({"partida": numero})
    salir.set()


def guardar_resultados(resultados, confirmaciones):
    for resultado in iter(resultados.get, None):
        confirmaciones.put(resultado)


def terminar_inesperadamente():
    return


class MandosTest(unittest.TestCase):
    def test_teclas_generan_eventos_con_reloj_monotonico(self):
        eventos = Queue()
        salir = Event()
        saturada = Event()
        comienzo = monotonic()

        def publicar(jugador):
            enviar_pulsacion(eventos, saturada, jugador)

        for tecla in ("1", "x", "2", "q"):
            procesar_tecla(tecla, publicar, salir)

        primero = eventos.get_nowait()
        segundo = eventos.get_nowait()
        self.assertEqual((primero[0], segundo[0]), (1, 2))
        self.assertLessEqual(comienzo, primero[1])
        self.assertLessEqual(primero[1], segundo[1])
        self.assertTrue(eventos.empty())
        self.assertTrue(salir.is_set())

    def test_callback_no_se_bloquea_si_la_cola_esta_llena(self):
        eventos = Queue(maxsize=1)
        saturada = Event()
        enviar_pulsacion(eventos, saturada, 1)
        enviar_pulsacion(eventos, saturada, 2)
        self.assertTrue(saturada.is_set())
        self.assertEqual(eventos.get_nowait()[0], 1)

    def test_parpadeo_vence_y_el_otro_led_recibe_sus_ordenes(self):
        ordenes = Queue()
        salir = Event()
        led1, led2 = LedPrueba(), LedPrueba()
        hilo = Thread(target=atender_leds, args=(ordenes, {1: led1, 2: led2}, salir))
        hilo.start()
        try:
            ordenes.put((1, "parpadeo"))
            ordenes.put((2, "on"))
            self.assertTrue(led1.encendido.wait(1))
            self.assertTrue(led2.encendido.wait(1))
            self.assertTrue(led1.apagado.wait(1))
            self.assertFalse(led2.apagado.is_set())
        finally:
            ordenes.put(None)
            hilo.join(timeout=2)
        self.assertFalse(hilo.is_alive())
        self.assertTrue(led2.apagado.is_set())


class SupervisorTest(unittest.TestCase):
    def test_el_escritor_recibe_los_resultados_antes_del_centinela(self):
        contexto = mp.get_context("spawn")
        salir = contexto.Event()
        eventos, leds, resultados = [contexto.Queue(4) for _ in range(3)]
        confirmaciones = contexto.Queue()
        juego = iniciar_proceso(contexto, "juego", producir_resultados, (resultados, salir))
        escritor = iniciar_proceso(
            contexto, "escritor", guardar_resultados, (resultados, confirmaciones),
        )
        self.addCleanup(confirmaciones.close)

        codigo = supervisar([escritor, juego], escritor, salir, eventos, leds, resultados)

        self.assertEqual(codigo, 0)
        self.assertEqual(
            [confirmaciones.get(timeout=1) for _ in range(3)],
            [{"partida": 0}, {"partida": 1}, {"partida": 2}],
        )
        self.assertFalse(juego.is_alive())
        self.assertFalse(escritor.is_alive())

    def test_una_salida_inesperada_se_notifica(self):
        contexto = mp.get_context("spawn")
        salir = contexto.Event()
        eventos, leds, resultados = [contexto.Queue(4) for _ in range(3)]
        proceso = iniciar_proceso(contexto, "mandos", terminar_inesperadamente, ())

        codigo = supervisar([proceso], None, salir, eventos, leds, resultados)

        self.assertEqual(codigo, 1)
        self.assertTrue(salir.is_set())
        self.assertFalse(proceso.is_alive())


if __name__ == "__main__":
    unittest.main()
