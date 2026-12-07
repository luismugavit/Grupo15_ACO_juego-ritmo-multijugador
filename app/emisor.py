"""Hilo emisor: separa a los hilos del motor de la red.

Enviar por WebSocket es E/S: un navegador lento o que se está desconectando puede
hacer esperar al que envía. Si el hilo evaluador llamara a socketio.emit()
directamente, una pulsación podría quedarse esperando a la red. Por eso publicar()
solo deja el mensaje en una cola y vuelve al instante, y es este hilo el único que
habla con los navegadores (patrón productor-consumidor de la Práctica 3).
"""

import logging
from queue import Full, Queue
from threading import Event, Thread

log = logging.getLogger(__name__)


class PublicadorWeb:
    def __init__(self, emitir, capacidad):
        self._emitir = emitir
        self._cola = Queue(capacidad)
        self.saturada = Event()
        self._hilo = Thread(target=self._enviar, name="hilo-emisor-web")

    def iniciar(self):
        self._hilo.start()

    def publicar(self, evento, datos):
        """Lo llaman el motor y los manejadores de Flask. Nunca bloquea."""
        try:
            self._cola.put_nowait((evento, datos))
        except Full:
            # Igual que el callback de los mandos: se descarta y se avisa al cerrar.
            self.saturada.set()

    def detener(self, plazo_s=2.0):
        if not self._hilo.is_alive():
            return
        try:
            # El centinela va detrás de los mensajes pendientes, así que se envían todos.
            self._cola.put(None, timeout=plazo_s)
        except Full:
            log.warning("No se pudo encolar el cierre del emisor web.")
        self._hilo.join(plazo_s)

    def _enviar(self):
        # get() bloquea sin consumir CPU hasta que llega un mensaje o el centinela None.
        for evento, datos in iter(self._cola.get, None):
            try:
                self._emitir(evento, datos)
            except Exception:
                # Un fallo enviando a un navegador no debe tirar el hilo.
                log.exception("Error enviando %r al navegador", evento)
