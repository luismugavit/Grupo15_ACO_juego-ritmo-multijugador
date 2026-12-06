import argparse
import multiprocessing as mp
import signal
import sys
from multiprocessing.connection import wait
from queue import Empty, Full
from time import monotonic

from config import CAPACIDAD_EVENTOS, CAPACIDAD_LEDS, CAPACIDAD_RESULTADOS

PLAZO_SALIDA_S = 5


def ejecutar_hijo(tarea, argumentos):
    # Ctrl+C lo gestiona el supervisor. Los hijos reciben el evento o el centinela.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    tarea(*argumentos)


def iniciar_proceso(contexto, nombre, tarea, argumentos):
    return contexto.Process(
        name=nombre, target=ejecutar_hijo, args=(tarea, argumentos),
    )


def despertar(cola):
    try:
        cola.put_nowait(None)
    except Full:
        # El consumidor también comprueba evento_salir si la cola está llena.
        pass


def recoger_procesos(procesos):
    limite = monotonic() + PLAZO_SALIDA_S
    for proceso in procesos:
        proceso.join(timeout=max(0, limite - monotonic()))
    for proceso in procesos:
        if proceso.is_alive():
            print(f"{proceso.name} no respondió al cierre; se termina.", file=sys.stderr)
            proceso.terminate()
            proceso.join(timeout=1)
            if proceso.is_alive():
                proceso.kill()
                proceso.join()
    return all(proceso.exitcode == 0 for proceso in procesos)


def supervisar(procesos, escritor, evento_salir, cola_eventos, cola_leds, cola_resultados):
    iniciados = []
    correcto = True
    try:
        for proceso in procesos:
            proceso.start()
            iniciados.append(proceso)
        while not evento_salir.is_set():
            activos = wait([proceso.sentinel for proceso in iniciados], timeout=0.2)
            if activos and not evento_salir.is_set():
                cerrados = [p.name for p in iniciados if p.sentinel in activos]
                print(f"Proceso finalizado antes de tiempo: {', '.join(cerrados)}", file=sys.stderr)
                correcto = False
                break
    except KeyboardInterrupt:
        print("\nCerrando los procesos...", flush=True)
    finally:
        evento_salir.set()
        despertar(cola_eventos)
        despertar(cola_leds)

        # Persiste todos los resultados encolados por el juego antes del centinela.
        productores = [proceso for proceso in iniciados if proceso is not escritor]
        correcto = recoger_procesos(productores) and correcto
        if escritor in iniciados:
            if escritor.exitcode is None:
                try:
                    cola_resultados.put(None, timeout=1)
                except Full:
                    correcto = False
                    print("No se pudo enviar el cierre a persistencia.", file=sys.stderr)
            else:
                correcto = False
                print("Persistencia salió antes de recibir el centinela.", file=sys.stderr)
            correcto = recoger_procesos([escritor]) and correcto

        for cola in (cola_eventos, cola_leds, cola_resultados):
            cola.cancel_join_thread()
            cola.close()
    return 0 if correcto else 1


def probar_mandos(cola_eventos, cola_leds, evento_salir):
    print("Prueba de mandos: cada pulsación enciende su LED un instante.", flush=True)
    while not evento_salir.is_set():
        try:
            evento = cola_eventos.get(timeout=0.1)
        except Empty:
            continue
        if evento is None:
            break

        jugador, instante = evento
        demora_ms = (monotonic() - instante) * 1000
        print(f"J{jugador} | recepción desde el callback: {demora_ms:.1f} ms", flush=True)
        try:
            cola_leds.put_nowait((jugador, "parpadeo"))
        except Full:
            print("Cola de LED llena durante la prueba.", file=sys.stderr)


def ejecutar(juego=None, persistencia=None, *, simular=False):
    if (juego is None) != (persistencia is None):
        raise ValueError("El juego y la persistencia se conectan juntos.")

    if simular:
        from hardware.fake_gpio import ejecutar as iniciar_mandos
    else:
        from hardware.gpio_proc import ejecutar as iniciar_mandos

    contexto = mp.get_context("spawn")
    evento_salir = contexto.Event()
    cola_eventos = contexto.Queue(CAPACIDAD_EVENTOS)
    cola_leds = contexto.Queue(CAPACIDAD_LEDS)
    cola_resultados = contexto.Queue(CAPACIDAD_RESULTADOS)
    argumentos_mandos = (cola_eventos, cola_leds, evento_salir)
    mandos = iniciar_proceso(contexto, "mandos", iniciar_mandos, argumentos_mandos)

    escritor = None
    if juego is None:
        prueba = iniciar_proceso(contexto, "prueba-mandos", probar_mandos, argumentos_mandos)
        procesos = [prueba, mandos]
    else:
        escritor = iniciar_proceso(contexto, "persistencia", persistencia, (cola_resultados,))
        motor = iniciar_proceso(
            contexto, "juego-web", juego,
            (cola_eventos, cola_leds, cola_resultados, evento_salir),
        )
        procesos = [escritor, mandos, motor]

    return supervisar(procesos, escritor, evento_salir, cola_eventos, cola_leds, cola_resultados)


def main():
    parser = argparse.ArgumentParser(description="Juego de ritmo multijugador")
    parser.add_argument("--simular", action="store_true", help="usar las teclas 1 y 2")
    parser.add_argument("--probar-mandos", action="store_true", help="probar pulsadores y LED")
    opciones = parser.parse_args()
    if opciones.probar_mandos:
        return ejecutar(simular=opciones.simular)

    try:
        from app.web import ejecutar as juego
        from persistence.store_proc import ejecutar as persistencia
    except ModuleNotFoundError as error:
        if error.name not in {"persistence", "persistence.store_proc"}:
            raise
        parser.error("Falta integrar persistencia. Para probar los mandos usa --probar-mandos.")
    except ImportError as error:
        if error.name not in {"app.web", "persistence.store_proc"}:
            raise
        parser.error("Falta conectar el juego web o la persistencia. Usa --probar-mandos para el diagnóstico.")
    return ejecutar(juego, persistencia, simular=opciones.simular)


if __name__ == "__main__":
    mp.freeze_support()
    sys.exit(main())
