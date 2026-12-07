import queue
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from threading import Thread

from config import CAPACIDAD_MQTT, MANDOS
from persistence.bd import conectar, crear_esquema
from persistence.publicador_mqtt import publicar_resultados

CONTADORES = ("puntuacion", "racha_max", "aciertos", "fallos")


def ejecutar(cola_resultados, ruta=None, crear_cliente_mqtt=None):
    cola_mqtt = queue.Queue(CAPACIDAD_MQTT)
    fallo = []  # el escritor deja aquí el error que le impide seguir
    escritor = Thread(target=escribir, args=(cola_resultados, ruta, cola_mqtt, fallo),
                      name="hilo-escritor")
    publicador = Thread(target=publicar_resultados, args=(cola_mqtt, crear_cliente_mqtt),
                        name="hilo-mqtt")
    publicador.start()
    escritor.start()

    escritor.join()
    cola_mqtt.put(None)  # centinela: el publicador acaba después de enviar lo pendiente
    publicador.join()
    if fallo:
        sys.exit(1)  # main.py ve un código de salida distinto de 0


# --- Hilo escritor -----------------------------------------------------------------

def escribir(cola_resultados, ruta, cola_mqtt, fallo):
    guardadas = descartadas = 0
    try:
        # La conexión se crea dentro del hilo que la usa: sqlite3 no la comparte entre hilos.
        with closing(conectar(ruta)) as conexion:
            crear_esquema(conexion)
            print("Persistencia lista.", flush=True)
            for resultado in iter(cola_resultados.get, None):
                try:
                    partida_id = guardar_partida(conexion, resultado)
                except (ValueError, sqlite3.Error) as error:
                    # Un resultado defectuoso no debe parar el proceso ni perder los siguientes.
                    descartadas += 1
                    print(f"Persistencia: partida descartada ({error}).", file=sys.stderr, flush=True)
                    continue
                guardadas += 1
                print(f"Persistencia: partida {partida_id} guardada.", flush=True)
                avisar_publicador(cola_mqtt, {"partida_id": partida_id, **resultado})
    except (OSError, sqlite3.Error) as error:
        fallo.append(error)
        print(f"Persistencia: no se puede usar la base de datos ({error}).", file=sys.stderr, flush=True)
    finally:
        print(f"Persistencia: {guardadas} partidas guardadas, {descartadas} descartadas.", flush=True)


def avisar_publicador(cola_mqtt, resultado):
    try:
        cola_mqtt.put_nowait(resultado)  # el escritor nunca espera a la red
    except queue.Full:
        print("Aviso: cola MQTT llena, esta partida no se publica.", file=sys.stderr, flush=True)


def guardar_partida(conexion, resultado):
    """Guarda la partida y sus resultados en una sola transacción. Devuelve el id."""
    partida, filas = validar(resultado)
    with conexion:  # si falla algún INSERT se deshace todo: no quedan partidas a medias
        cursor = conexion.execute(
            "INSERT INTO partidas (fecha, cancion_id, titulo) VALUES (?, ?, ?)", partida,
        )
        partida_id = cursor.lastrowid
        conexion.executemany(
            "INSERT INTO resultados (partida_id, jugador, nombre, puntuacion, precision,"
            " racha_max, aciertos, fallos) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(partida_id, *fila) for fila in filas],
        )
    return partida_id


# --- Validación del diccionario que envía juego/partida.py ---------------------------

def validar(resultado):
    if not isinstance(resultado, dict):
        raise ValueError(f"se esperaba un diccionario, llegó {type(resultado).__name__}")
    cancion_id = _texto(resultado, "cancion_id")
    titulo = _texto(resultado, "titulo")
    try:
        fecha = datetime.fromisoformat(resultado["fecha"]).isoformat(timespec="seconds")
    except (KeyError, TypeError, ValueError):
        raise ValueError("'fecha' debe ser una fecha ISO 8601") from None

    nombres = resultado.get("nombres") or {}
    jugadores = resultado.get("jugadores")
    if not isinstance(nombres, dict):
        raise ValueError("'nombres' debe ser un diccionario")
    if not isinstance(jugadores, dict) or not jugadores:
        raise ValueError("la partida no trae jugadores")

    filas = []
    for clave, marcador in jugadores.items():
        jugador = _jugador(clave)
        if not isinstance(marcador, dict):
            raise ValueError(f"el marcador del jugador {jugador} no es un diccionario")
        puntuacion, racha_max, aciertos, fallos = (_contador(marcador, campo) for campo in CONTADORES)
        filas.append((jugador, _nombre(nombres.get(str(jugador))), puntuacion,
                      _precision(marcador), racha_max, aciertos, fallos))
    return (fecha, cancion_id, titulo), filas


def _texto(datos, campo):
    valor = datos.get(campo)
    if not isinstance(valor, str) or not valor.strip():
        raise ValueError(f"falta '{campo}'")
    return valor.strip()


def _jugador(clave):
    try:
        jugador = int(clave)  # en el JSON las claves son "1", "2"
    except (TypeError, ValueError):
        raise ValueError(f"jugador no válido: {clave!r}") from None
    if jugador not in MANDOS:
        raise ValueError(f"el jugador {jugador} no está en MANDOS")
    return jugador


def _nombre(valor):
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ValueError("los nombres deben ser texto")
    return valor.strip() or None


def _contador(marcador, campo):
    valor = marcador.get(campo)
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        raise ValueError(f"'{campo}' debe ser un entero >= 0")
    return valor


def _precision(marcador):
    valor = marcador.get("precision")
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not 0 <= valor <= 1:
        raise ValueError("'precision' debe estar entre 0 y 1")
    return float(valor)