import json
import multiprocessing as mp
import os
import queue
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Thread
from unittest import mock

import config
from persistence import consultas
from persistence.bd import conectar, crear_esquema
from persistence.publicador_mqtt import publicar_resultados
from persistence.store_proc import avisar_publicador, ejecutar, guardar_partida


def resultado(titulo="Prueba", fecha="2026-12-07T13:45:00", puntos=(1200, 900), nombres=None):
    """Mismo formato que juego/partida.py (_cerrar_partida)."""
    return {
        "cancion_id": titulo.lower(),
        "titulo": titulo,
        "fecha": fecha,
        "nombres": {"1": "Ana", "2": "Bea"} if nombres is None else nombres,
        "jugadores": {
            "1": {"puntuacion": puntos[0], "precision": 0.8, "racha_max": 22, "aciertos": 40, "fallos": 10},
            "2": {"puntuacion": puntos[1], "precision": 0.6, "racha_max": 9, "aciertos": 30, "fallos": 20},
        },
    }


class MensajeFalso:
    def wait_for_publish(self, timeout=None):
        pass

    def is_published(self):
        return True


class ClienteMQTTFalso:
    """Sustituye a paho: guarda lo publicado."""

    def __init__(self, conectar_falla=False):
        self.conectar_falla = conectar_falla
        self.publicados = []
        self.desconectado = False

    def connect(self, broker, puerto, keepalive):
        if self.conectar_falla:
            raise ConnectionRefusedError("conexión rechazada")

    def loop_start(self):
        pass

    def loop_stop(self):
        pass

    def publish(self, tema, mensaje, qos, retain):
        self.publicados.append((tema, json.loads(mensaje), qos, retain))
        return MensajeFalso()

    def disconnect(self):
        self.desconectado = True


class ConBaseDatos(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.ruta = Path(carpeta.name) / "datos" / "ritmo.db"

    def abrir(self):
        conexion = conectar(self.ruta)
        self.addCleanup(conexion.close)
        crear_esquema(conexion)
        return conexion


class EscrituraTest(ConBaseDatos):
    def test_esquema_idempotente_y_en_wal(self):
        conexion = self.abrir()
        crear_esquema(conexion)
        self.assertEqual(conexion.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_guarda_el_formato_del_motor(self):
        conexion = self.abrir()
        partida_id = guardar_partida(conexion, resultado(nombres={"1": " Ana "}))

        partida = conexion.execute("SELECT * FROM partidas WHERE id = ?", (partida_id,)).fetchone()
        self.assertEqual((partida["fecha"], partida["cancion_id"], partida["titulo"]),
                         ("2026-12-07T13:45:00", "prueba", "Prueba"))
        filas = conexion.execute(
            "SELECT jugador, nombre, puntuacion, precision, racha_max, aciertos, fallos"
            " FROM resultados WHERE partida_id = ? ORDER BY jugador", (partida_id,),
        ).fetchall()
        self.assertEqual([tuple(f) for f in filas],
                         [(1, "Ana", 1200, 0.8, 22, 40, 10), (2, None, 900, 0.6, 9, 30, 20)])

    def test_un_resultado_incorrecto_no_deja_nada_a_medias(self):
        conexion = self.abrir()
        malos = [
            "no es un diccionario",
            {**resultado(), "titulo": " "},
            {**resultado(), "fecha": "ayer"},
            {**resultado(), "jugadores": {}},
            {**resultado(), "jugadores": {"3": resultado()["jugadores"]["1"]}},
            {**resultado(), "nombres": ["Ana"]},
        ]
        for campo, valor in [("puntuacion", -1), ("precision", 1.5), ("aciertos", "40"), ("racha_max", True)]:
            datos = resultado()
            datos["jugadores"]["2"][campo] = valor
            malos.append(datos)
        for datos in malos:
            with self.subTest(datos=datos), self.assertRaises(ValueError):
                guardar_partida(conexion, datos)

        repetido = resultado()
        repetido["jugadores"][1] = repetido["jugadores"]["1"]  # "1" y 1 son el mismo jugador
        with self.assertRaises(sqlite3.IntegrityError):
            guardar_partida(conexion, repetido)
        self.assertEqual(conexion.execute("SELECT count(*) FROM partidas").fetchone()[0], 0)

    def test_el_escritor_no_espera_si_la_cola_mqtt_esta_llena(self):
        cola = queue.Queue(1)
        avisar_publicador(cola, {"partida_id": 1})
        avisar_publicador(cola, {"partida_id": 2})  # se descarta en vez de bloquear
        self.assertEqual(cola.get_nowait(), {"partida_id": 1})


class ConsultasTest(ConBaseDatos):
    def test_sin_base_de_datos_lanza_error_de_sqlite(self):
        with self.assertRaises(sqlite3.OperationalError):
            consultas.ranking(10, ruta=self.ruta)
        self.assertFalse(self.ruta.exists())  # la web no crea el fichero

    def test_base_de_datos_vacia(self):
        self.abrir()
        self.assertEqual(consultas.ranking(10, ruta=self.ruta), [])
        self.assertEqual(consultas.estadisticas(ruta=self.ruta),
                         {"partidas": 0, "mejor_puntuacion": 0, "precision_media": 0.0})

    def test_ranking_y_estadisticas(self):
        conexion = self.abrir()
        guardar_partida(conexion, resultado("Lenta", "2026-12-07T10:00:00", (500, 2000), nombres={"1": "Ana"}))
        guardar_partida(conexion, resultado("Rápida", "2026-12-07T11:00:00", (1500, 100)))

        filas = consultas.ranking(3, ruta=self.ruta)
        self.assertEqual([f["puntuacion"] for f in filas], [2000, 1500, 500])
        self.assertEqual(filas[0], {"nombre": "Jugador 2", "puntuacion": 2000, "precision": 0.6,
                                    "racha_max": 9, "cancion": "Lenta", "fecha": "2026-12-07T10:00:00"})
        self.assertEqual(consultas.estadisticas(ruta=self.ruta),
                         {"partidas": 2, "mejor_puntuacion": 2000, "precision_media": 0.7})

    def test_la_precision_media_ignora_a_quien_no_jugo(self):
        conexion = self.abrir()
        datos = resultado()
        datos["jugadores"]["2"] = {"puntuacion": 0, "precision": 0.0, "racha_max": 0, "aciertos": 0, "fallos": 0}
        guardar_partida(conexion, datos)
        self.assertEqual(consultas.estadisticas(ruta=self.ruta)["precision_media"], 0.8)

    def test_la_web_lee_durante_una_escritura_y_no_puede_escribir(self):
        conexion = self.abrir()
        guardar_partida(conexion, resultado())
        conexion.execute("BEGIN IMMEDIATE")
        conexion.execute("DELETE FROM resultados")  # transacción sin confirmar
        self.assertEqual(len(consultas.ranking(10, ruta=self.ruta)), 2)
        conexion.rollback()
        with closing(conectar(self.ruta, solo_lectura=True)) as lectura:
            with self.assertRaises(sqlite3.OperationalError):
                lectura.execute("DELETE FROM partidas")

    def test_varios_hilos_consultan_a_la_vez(self):
        guardar_partida(self.abrir(), resultado())
        errores = []

        def consultar():
            try:
                for _ in range(20):
                    consultas.ranking(5, ruta=self.ruta)
                    consultas.estadisticas(ruta=self.ruta)
            except Exception as error:  # noqa: BLE001 - se comprueba abajo
                errores.append(error)

        hilos = [Thread(target=consultar) for _ in range(4)]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join()
        self.assertEqual(errores, [])


class MQTTTest(unittest.TestCase):
    def test_publica_cada_partida_en_json_y_desconecta(self):
        cliente = ClienteMQTTFalso()
        cola = queue.Queue()
        cola.put({"partida_id": 1, "titulo": "Canción"})
        cola.put(None)
        publicar_resultados(cola, lambda: cliente)
        self.assertEqual(cliente.publicados,
                         [("ritmo/partida/estado", {"partida_id": 1, "titulo": "Canción"}, 1, True)])
        self.assertTrue(cliente.desconectado)

    def test_sin_broker_avisa_y_sigue_vaciando_la_cola(self):
        cliente = ClienteMQTTFalso(conectar_falla=True)
        cola = queue.Queue()
        for numero in range(3):
            cola.put({"partida_id": numero})
        cola.put(None)
        publicar_resultados(cola, lambda: cliente)  # no se bloquea ni lanza excepción
        self.assertTrue(cola.empty())
        self.assertEqual(cliente.publicados, [])


class ProcesoTest(ConBaseDatos):
    def test_escritor_y_publicador_hasta_el_centinela(self):
        cliente = ClienteMQTTFalso()
        cola = queue.Queue()
        for datos in (resultado("Primera"), "basura", resultado("Segunda")):
            cola.put(datos)
        cola.put(None)
        ejecutar(cola, self.ruta, lambda: cliente)

        self.assertEqual([f["cancion"] for f in consultas.ranking(10, ruta=self.ruta)],
                         ["Primera", "Segunda", "Primera", "Segunda"])
        self.assertEqual([(m[1]["partida_id"], m[1]["titulo"]) for m in cliente.publicados],
                         [(1, "Primera"), (2, "Segunda")])

    def test_sale_con_error_si_no_puede_abrir_la_base_de_datos(self):
        self.ruta.mkdir(parents=True)  # un directorio no es una base de datos
        with mock.patch.object(config, "MQTT_BROKER", ""), self.assertRaises(SystemExit) as salida:
            ejecutar(queue.Queue(), self.ruta)
        self.assertEqual(salida.exception.code, 1)

    def test_como_proceso_igual_que_en_main(self):
        contexto = mp.get_context("spawn")
        cola = contexto.Queue()
        with mock.patch.dict(os.environ, {"RITMO_MQTT_BROKER": ""}):
            proceso = contexto.Process(target=ejecutar, args=(cola, self.ruta), name="persistencia")
            proceso.start()
        cola.put(resultado())
        cola.put(None)
        proceso.join(timeout=10)
        cola.close()
        self.assertEqual(proceso.exitcode, 0)
        self.assertEqual(consultas.estadisticas(ruta=self.ruta)["partidas"], 1)


if __name__ == "__main__":
    unittest.main()