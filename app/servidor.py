"""Hilo Flask: el servidor HTTP/WebSocket corre en su propio hilo.

Se usa make_server de Werkzeug en lugar de socketio.run() porque así el servidor se
puede parar desde fuera con shutdown() cuando llega evento_salir, y el proceso
termina de forma ordenada (sin hilos colgados ni puertos ocupados).
Cada conexión la atiende un hilo de Werkzeug (threaded=True).
"""

import logging
from threading import Thread

from werkzeug.serving import make_server

log = logging.getLogger(__name__)


class ServidorWeb:
    def __init__(self, app, host, puerto, al_fallar):
        # Si el puerto está ocupado falla aquí, en el hilo principal, antes de arrancar nada.
        self._servidor = make_server(host, puerto, app, threaded=True)
        self._al_fallar = al_fallar
        self._hilo = Thread(target=self._servir, name="hilo-flask")

    @property
    def puerto(self):
        return self._servidor.server_port

    def iniciar(self):
        self._hilo.start()

    def detener(self):
        if self._hilo.ident is not None:
            # shutdown() espera a que serve_forever() salga de su bucle.
            self._servidor.shutdown()
            self._hilo.join()
        self._servidor.server_close()

    def _servir(self):
        try:
            self._servidor.serve_forever()
        except Exception:
            log.exception("El servidor web se ha caído")
            self._al_fallar()
