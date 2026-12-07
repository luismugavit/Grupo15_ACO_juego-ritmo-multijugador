"""Lo que la web necesita del motor del juego (juego/partida.py, Kazi).

La web no conoce las reglas de puntuación ni toca el hardware: solo pide cosas al
motor y reenvía al navegador lo que el motor publica. Este fichero es la interfaz
acordada entre los dos módulos; app/motor_simulado.py la cumple para poder
desarrollar la web antes de tener el motor real.

Construcción (la hace app.web.ejecutar dentro del proceso 2):

    Motor(cola_eventos, cola_leds, cola_resultados, evento_salir, publicar)

publicar(evento, datos) lo pone la web. No bloquea nunca (solo encola) y se puede
llamar desde cualquier hilo, pero hay que llamarlo SIN tener cogido el Lock del
motor y pasando un diccionario que el motor ya no vaya a modificar (una copia).

Mensajes que el motor publica (los reenvía el hilo emisor al navegador):

    acierto  {"jugador": "1", "nota": 7, "calificacion": "perfecto" | "bien",
              "desvio_ms": -12, "puntos": 900, "racha": 4, "latencia_ms": 1.8}
    fallo    {"jugador": "2", "nota": 8 | None, "motivo": "nota_perdida" | "fuera_de_tiempo",
              "puntos": 400, "racha": 0}
    estado   {"posicion_ms": 5230, "jugadores": {"1": MARCADOR, "2": MARCADOR}}
    fin_partida        {"cancion_id", "titulo", "fecha", "nombres", "jugadores": {"1": RESULTADO, ...}}
    partida_cancelada  {"motivo": "..."}

    MARCADOR  = {"puntos", "racha", "aciertos", "fallos"}
    RESULTADO = {"puntuacion", "precision", "racha_max", "aciertos", "fallos"}

Los jugadores van como texto ("1", "2") porque JSON solo admite claves de texto.
desvio_ms es pulsación menos nota (negativo = antes de tiempo) ya corregido con el
offset; latencia_ms es lo que tardó la pulsación desde el callback de gpiozero
hasta que el evaluador la procesó.
"""

from typing import Callable, Protocol

Publicar = Callable[[str, dict], None]


class MotorJuego(Protocol):
    """Todos los métodos se llaman desde hilos de Flask: deben ser seguros entre hilos."""

    def iniciar(self) -> None:
        """Arranca los hilos permanentes del motor (evaluador, reloj...)."""

    def detener(self) -> None:
        """Para los hilos y hace join(). Si había una partida, deja su resultado en cola_resultados."""

    def canciones(self) -> list[dict]:
        """Resumen de cada canción: {"id", "titulo", "bpm", "duracion_ms", "audio", "notas"}."""

    def mapa(self, cancion_id: str) -> dict | None:
        """Mapa completo: {"titulo", "bpm", "audio", "duracion_ms", "notas": [{"t_ms", "jugador"}]}.

        "audio" es un fichero de app/static/canciones/ o None (la web genera un metrónomo).
        Las notas van ordenadas por t_ms y su índice en la lista es el "nota" de los mensajes.
        """

    def empezar_partida(self, cancion_id: str, inicio: float, offset_ms: int,
                        nombres: dict[str, str]) -> None:
        """Programa una partida.

        inicio es un instante de time.monotonic() (el mismo reloj que las pulsaciones de
        cola_eventos) en el que empieza la canción. Una nota en t_ms debe pulsarse en
        inicio + (t_ms + offset_ms) / 1000. Lanza ValueError con un mensaje para el
        usuario si ya hay una partida en curso o la canción no existe. La comprobación
        y el cambio de estado tienen que ser atómicos (dentro del Lock).
        """

    def cancelar_partida(self) -> None:
        """Aborta la partida en curso, si la hay, y publica partida_cancelada."""

    def estado(self) -> dict:
        """Copia del estado actual, para los navegadores que se conectan a mitad de partida.

        {"en_curso": bool, "cancion_id", "inicio", "offset_ms", "nombres",
         "jugadores": {"1": MARCADOR, "2": MARCADOR}, "notas_acertadas": [índices]}
        """
