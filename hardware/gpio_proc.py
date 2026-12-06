from contextlib import ExitStack
from functools import partial
from os import getenv
from threading import Event

from hardware.botones import abrir_botones, enviar_pulsacion
from hardware.leds import abrir_leds, atender_leds


def ejecutar(cola_eventos, cola_leds, evento_salir):
    from gpiozero.pins.lgpio import LGPIOFactory

    desbordada = Event()
    publicar = partial(enviar_pulsacion, cola_eventos, desbordada)
    try:
        with ExitStack() as recursos:
            chip = getenv("RITMO_GPIOCHIP")
            fabrica = LGPIOFactory() if chip is None else LGPIOFactory(chip=int(chip))
            recursos.callback(fabrica.close)
            leds = abrir_leds(recursos, fabrica)
            abrir_botones(recursos, publicar, fabrica)
            print("GPIO listos para los dos mandos.", flush=True)
            atender_leds(cola_leds, leds, evento_salir)
    finally:
        if desbordada.is_set():
            print("Aviso: se descartaron pulsaciones al llenarse cola_eventos.", flush=True)
