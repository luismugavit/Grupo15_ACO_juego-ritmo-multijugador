from functools import partial
from queue import Full
from time import monotonic

from config import ANTIRREBOTE_S, MANDOS


def enviar_pulsacion(cola_eventos, desbordada, jugador):
    instante = monotonic()
    try:
        cola_eventos.put_nowait((jugador, instante))
    except Full:
        desbordada.set()


def abrir_botones(recursos, publicar, fabrica):
    from gpiozero import Button

    for jugador, (pin_boton, _) in MANDOS.items():
        boton = recursos.enter_context(Button(
            pin_boton, pull_up=True, bounce_time=ANTIRREBOTE_S, pin_factory=fabrica,
        ))
        boton.when_pressed = partial(publicar, jugador)
