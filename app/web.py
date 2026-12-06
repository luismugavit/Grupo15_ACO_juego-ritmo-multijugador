"""Proceso 2 (juego + web): servidor Flask-SocketIO y comunicación con el navegador.

Responsable: Pablo Hierro. main.py lanza ejecutar() como proceso "juego-web".
Dentro de este proceso viven:

  - los hilos del motor (juego/partida.py, Kazi): evaluador y reloj de partida;
  - el hilo Flask (app/servidor.py), que atiende HTTP y WebSocket; cada conexión
    la sirve un hilo de Werkzeug;
  - el hilo emisor (app/emisor.py), el único que envía mensajes a los navegadores;
  - el hilo principal, que solo espera a evento_salir y cierra todo en orden.

Para probar la web sola, sin main.py ni la Raspberry:  python -m app.web
"""

import logging
import os
from time import monotonic

from flask import Flask, abort, jsonify, render_template
from flask_socketio import SocketIO

from app import ajustes, datos
from app.emisor import PublicadorWeb
from app.servidor import ServidorWeb

log = logging.getLogger(__name__)


# --- Punto de entrada del proceso -------------------------------------------------

def ejecutar(cola_eventos, cola_leds, cola_resultados, evento_salir):
    """Firma acordada con Ander en main.py."""
    logging.basicConfig(level=logging.INFO, format="%(threadName)s | %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    socketio = SocketIO(async_mode="threading")
    publicador = PublicadorWeb(socketio.emit, ajustes.CAPACIDAD_COLA_WEB)
    motor = crear_motor(cola_eventos, cola_leds, cola_resultados, evento_salir, publicador.publicar)
    app = crear_app(motor, socketio, publicador)
    servidor = ServidorWeb(app, ajustes.HOST, ajustes.PUERTO, al_fallar=evento_salir.set)

    publicador.iniciar()
    try:
        motor.iniciar()
        servidor.iniciar()
        print(f"Juego en http://<ip-de-la-pi>:{servidor.puerto}  (local: http://localhost:{servidor.puerto})",
              flush=True)
        # El hilo principal se bloquea aquí sin consumir CPU hasta que el supervisor pide salir.
        evento_salir.wait()
    finally:
        publicador.publicar("servidor_cerrando", {})
        servidor.detener()      # 1) no entran más peticiones
        motor.detener()         # 2) el motor termina y deja su resultado en cola_resultados
        publicador.detener()    # 3) se envían los últimos mensajes y acaba el emisor
        if publicador.saturada.is_set():
            print("Aviso: se descartaron mensajes al navegador por llenarse la cola web.", flush=True)


def crear_motor(*argumentos):
    """Usa el motor de Kazi si existe; si no, el de demostración (RITMO_MOTOR=demo lo fuerza)."""
    if os.getenv("RITMO_MOTOR") != "demo":
        try:
            from juego.partida import Motor
            return Motor(*argumentos)
        except ImportError as error:
            if error.name not in ("juego", "juego.partida"):
                raise
    from app.motor_simulado import MotorSimulado
    print("Aviso: se usa el motor de demostración (bots), no juego.partida.Motor.", flush=True)
    return MotorSimulado(*argumentos)


# --- Aplicación Flask ---------------------------------------------------------------

def crear_app(motor, socketio, publicador):
    app = Flask(__name__)
    app.json.ensure_ascii = False
    socketio.init_app(app)
    registrar_rutas(app, motor)
    registrar_eventos(socketio, motor, publicador)
    return app


def describir_partida(motor, estado):
    """Lo que un navegador necesita para dibujar la partida en curso."""
    if not estado.get("en_curso"):
        return None
    mapa = motor.mapa(estado["cancion_id"]) or {}
    return {
        "cancion_id": estado["cancion_id"],
        "titulo": mapa.get("titulo", estado["cancion_id"]),
        "duracion_ms": mapa.get("duracion_ms", 0),
        "inicio_servidor": estado["inicio"],
        "offset_ms": estado.get("offset_ms", 0),
        "nombres": estado.get("nombres", {}),
    }


def registrar_rutas(app, motor):
    @app.get("/")
    def inicio():
        return render_template("index.html", canciones=motor.canciones())

    @app.get("/dashboard")
    def dashboard():
        return render_template("dashboard.html")

    @app.get("/ranking")
    def ranking():
        return render_template("ranking.html", filas=datos.ranking(20), resumen=datos.estadisticas())

    @app.get("/api/canciones")
    def api_canciones():
        return jsonify(motor.canciones())

    @app.get("/api/canciones/<cancion_id>")
    def api_mapa(cancion_id):
        mapa = motor.mapa(cancion_id)
        if mapa is None:
            abort(404)
        return jsonify(mapa)

    @app.get("/api/ranking")
    def api_ranking():
        filas = datos.ranking(10)
        if filas is None:
            return jsonify({"error": "Ranking no disponible todavía."}), 503
        return jsonify(filas)


def leer_peticion(peticion):
    """Valida lo que manda el navegador al pulsar Empezar. Nunca se confía en el cliente."""
    if not isinstance(peticion, dict) or not isinstance(peticion.get("cancion_id"), str):
        raise ValueError("Petición no válida.")
    try:
        offset_ms = int(peticion.get("offset_ms", 0))
    except (TypeError, ValueError):
        raise ValueError("El offset tiene que ser un número.") from None
    offset_ms = min(max(offset_ms, ajustes.OFFSET_MIN_MS), ajustes.OFFSET_MAX_MS)
    recibidos = peticion.get("nombres") if isinstance(peticion.get("nombres"), dict) else {}
    nombres = {}
    for jugador in ("1", "2"):
        nombre = str(recibidos.get(jugador) or "").strip()[:ajustes.LONGITUD_MAX_NOMBRE]
        nombres[jugador] = nombre or f"Jugador {jugador}"
    return peticion["cancion_id"], offset_ms, nombres


def registrar_eventos(socketio, motor, publicador):
    @socketio.on("sincronizar")
    def sincronizar(_datos=None):
        # Lo más rápido posible: el navegador mide el tiempo de ida y vuelta de esta respuesta.
        return {"t_servidor": monotonic()}

    @socketio.on("empezar")
    def empezar(peticion=None):
        try:
            cancion_id, offset_ms, nombres = leer_peticion(peticion)
            inicio = monotonic() + ajustes.CUENTA_ATRAS_S
            motor.empezar_partida(cancion_id, inicio, offset_ms, nombres)
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        # Por el emisor, para que llegue antes que cualquier acierto de esta partida.
        publicador.publicar("partida_preparada", describir_partida(motor, motor.estado()))
        return {"ok": True}

    @socketio.on("cancelar")
    def cancelar(_datos=None):
        motor.cancelar_partida()
        return {"ok": True}

    @socketio.on("pedir_estado")
    def pedir_estado(_datos=None):
        estado = motor.estado()
        return {"partida": describir_partida(motor, estado),
                "jugadores": estado.get("jugadores", {}),
                "notas_acertadas": estado.get("notas_acertadas", [])}


# --- Prueba de la web sola ---------------------------------------------------------

def _probar_sin_main():
    """Lanza solo este proceso, con colas locales y el motor que haya disponible."""
    from queue import Queue
    from threading import Event, Thread

    salir = Event()
    hilo = Thread(target=ejecutar, args=(Queue(), Queue(), Queue(), salir), name="juego-web")
    hilo.start()
    try:
        while hilo.is_alive():
            hilo.join(0.5)  # join con plazo para que Ctrl+C funcione también en Windows
    except KeyboardInterrupt:
        print("\nCerrando la web...", flush=True)
    finally:
        salir.set()
        hilo.join()


if __name__ == "__main__":
    _probar_sin_main()
