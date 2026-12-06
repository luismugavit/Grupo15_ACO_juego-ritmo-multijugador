from queue import Empty
from time import monotonic

from config import MANDOS, PARPADEO_S


def abrir_leds(recursos, fabrica):
    from gpiozero import LED

    return {
        jugador: recursos.enter_context(LED(pin_led, pin_factory=fabrica))
        for jugador, (_, pin_led) in MANDOS.items()
    }


def atender_leds(cola_leds, leds, evento_salir):
    apagados = {}
    try:
        while not evento_salir.is_set():
            ahora = monotonic()
            for jugador, limite in list(apagados.items()):
                if limite <= ahora:
                    leds[jugador].off()
                    del apagados[jugador]

            espera = min(0.1, min(apagados.values(), default=ahora + 0.1) - ahora)
            try:
                orden = cola_leds.get(timeout=espera)
            except Empty:
                continue
            if orden is None or evento_salir.is_set():
                break

            jugador, accion = orden
            led = leds[jugador]
            apagados.pop(jugador, None)
            if accion == "off":
                led.off()
            elif accion == "on":
                led.on()
            elif accion == "parpadeo":
                led.on()
                apagados[jugador] = monotonic() + PARPADEO_S
            else:
                raise ValueError(f"Acción de LED desconocida: {accion!r}")
    finally:
        for led in leds.values():
            led.off()
