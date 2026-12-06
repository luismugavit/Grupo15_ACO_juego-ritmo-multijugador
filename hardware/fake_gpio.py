import os
from functools import partial
from threading import Event, Thread

from config import MANDOS
from hardware.botones import enviar_pulsacion
from hardware.leds import atender_leds


class LedSimulado:
    def __init__(self, jugador):
        self.jugador = jugador
        self.encendido = False

    def on(self):
        if not self.encendido:
            self.encendido = True
            print(f"LED J{self.jugador}: encendido", flush=True)

    def off(self):
        if self.encendido:
            self.encendido = False
            print(f"LED J{self.jugador}: apagado", flush=True)


def leer_teclado(publicar, evento_salir):
    if os.name == "nt":
        import msvcrt

        while not evento_salir.wait(0.02):
            if msvcrt.kbhit():
                tecla = msvcrt.getwch()
                if tecla in ("\x00", "\xe0"):
                    msvcrt.getwch()
                else:
                    procesar_tecla(tecla, publicar, evento_salir)
        return

    # multiprocessing sustituye stdin en el hijo. Abrimos su terminal de control.
    import select
    import termios
    import tty

    with open("/dev/tty", "rb", buffering=0) as terminal:
        atributos = termios.tcgetattr(terminal)
        try:
            tty.setcbreak(terminal)
            while not evento_salir.is_set():
                if select.select([terminal], [], [], 0.1)[0]:
                    tecla = terminal.read(1)
                    if not tecla:
                        break
                    procesar_tecla(tecla.decode("ascii", errors="ignore"), publicar, evento_salir)
        finally:
            termios.tcsetattr(terminal, termios.TCSADRAIN, atributos)


def procesar_tecla(tecla, publicar, evento_salir):
    if tecla.lower() == "q":
        evento_salir.set()
    elif tecla in ("1", "2"):
        publicar(int(tecla))


def ejecutar(cola_eventos, cola_leds, evento_salir):
    desbordada = Event()
    publicar = partial(enviar_pulsacion, cola_eventos, desbordada)
    leds = {jugador: LedSimulado(jugador) for jugador in MANDOS}
    errores = []

    def entrada():
        try:
            leer_teclado(publicar, evento_salir)
        except Exception as error:
            errores.append(error)
            evento_salir.set()

    teclado = Thread(target=entrada, name="teclado")
    print("Mandos simulados. Pulsa 1 o 2 para jugar y Q para salir.", flush=True)
    teclado.start()
    try:
        atender_leds(cola_leds, leds, evento_salir)
    finally:
        evento_salir.set()
        teclado.join()
        if desbordada.is_set():
            print("Aviso: se descartaron pulsaciones al llenarse cola_eventos.", flush=True)
    if errores:
        raise RuntimeError("El simulador necesita una terminal interactiva.") from errores[0]
