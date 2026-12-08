import json
import sys

import config

ESPERA_CONFIRMACION_S = 2


def crear_cliente_paho():
    import paho.mqtt.client as mqtt  # aquí dentro: sin paho-mqtt el resto funciona igual

    if hasattr(mqtt, "CallbackAPIVersion"):  # paho-mqtt 2.x
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="ritmo-persistencia")
    return mqtt.Client(client_id="ritmo-persistencia")  # paho-mqtt 1.x (apt de Bookworm)

def publicar_resultados(cola_mqtt, crear_cliente=None):
    cliente = conectar(crear_cliente or crear_cliente_paho, config.MQTT_BROKER, config.MQTT_PUERTO)
    try:
        for resultado in iter(cola_mqtt.get, None):
            if cliente is not None:
                publicar(cliente, config.MQTT_TEMA, resultado)
    finally:
        if cliente is not None:
            cliente.disconnect()
            cliente.loop_stop()


def conectar(crear_cliente, broker, puerto):
    if not broker:
        print("MQTT desactivado (RITMO_MQTT_BROKER vacío).", flush=True)
        return None
    try:
        cliente = crear_cliente()
        cliente.connect(broker, puerto, keepalive=60)
    except ImportError:
        print("Aviso: falta paho-mqtt; se sigue sin MQTT.", file=sys.stderr, flush=True)
        return None
    except OSError as error:
        print(f"Aviso: no hay broker MQTT en {broker}:{puerto} ({error}); se sigue sin MQTT.",
              file=sys.stderr, flush=True)
        return None
    cliente.loop_start()  # paho atiende la red en su propio hilo (y reconecta si se cae)
    print(f"MQTT conectado a {broker}:{puerto}.", flush=True)
    return cliente


def publicar(cliente, tema, resultado):
    mensaje = json.dumps(resultado, ensure_ascii=False)
    # qos=1: el broker confirma la recepción. retain=True: quien se suscriba después recibe
    # la última partida al momento.
    info = cliente.publish(tema, mensaje, qos=1, retain=True)
    try:
        info.wait_for_publish(timeout=ESPERA_CONFIRMACION_S)
    except (RuntimeError, ValueError) as error:
        print(f"Aviso: no se pudo publicar la partida por MQTT ({error}).", file=sys.stderr, flush=True)
        return
    if not info.is_published():
        print("Aviso: el broker MQTT no confirmó la partida a tiempo.", file=sys.stderr, flush=True)