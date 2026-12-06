# Mandos e integración

## Probar en el PC

Desde la raíz, ejecuta `python main.py --probar-mandos --simular` en una terminal. Pulsa **1** y **2** para simular los mandos y **Q** para salir. Intenta pulsar las dos teclas seguidas y comprueba que cada orden enciende su LED. El terminal puede repetir una tecla al mantenerla pulsada.

## Probar en la Raspberry Pi 5

Con la Pi apagada, comprueba los nombres de las señales en el módulo Grove LED Button. Usa 3,3 V para VCC y masa común. Esta tabla corresponde a un montaje directo por cable Grove a Dupont. Si tenéis el Base HAT, comprobad qué GPIO corresponden a SIG1 y SIG2 en sus puertos antes de conectarlo.

| Jugador | SIG2 del pulsador | SIG1 del LED |
| --- | --- | --- |
| 1 | GPIO17 (pin físico 11) | GPIO27 (pin físico 13) |
| 2 | GPIO22 (pin físico 15) | GPIO23 (pin físico 16) |

SIG2 está a nivel alto en reposo y pasa a bajo al pulsar. SIG1 se pone a nivel alto para encender el LED. Referencia del fabricante [Seeed Studio, Grove LED Button](https://wiki.seeedstudio.com/Grove-LED_Button/).

```bash
sudo apt install python3-venv python3-gpiozero python3-lgpio
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
python3 main.py --probar-mandos
```

Para el diagnóstico en la Pi bastan gpiozero y lgpio. Las dependencias web y MQTT están en `requirements.txt`. Si la fábrica abre el chip equivocado en vuestra imagen de Raspberry Pi OS, usa `gpiodetect` (paquete `gpiod`) para ver qué `gpiochipN` corresponde a `pinctrl-rp1`. Repite entonces el diagnóstico con `RITMO_GPIOCHIP=N` delante del comando, con el número detectado.

| Prueba en la Pi | Resultado esperado |
| --- | --- |
| Pulsar y soltar J1 y J2 por separado | Una línea por pulsación y solo se enciende el LED del mando correspondiente |
| Mantener pulsado J1 | Solo una pulsación hasta soltar y volver a pulsar |
| Pulsar ambos a la vez varias veces | Se reciben los dos jugadores y cada LED se apaga por separado |
| Dos golpes rápidos en el mismo mando | Se registran ambos si el antirrebote elegido permite distinguirlos |
| Ctrl+C mientras hay un LED encendido, y reiniciar | Se apagan los LED, se liberan los pines y arranca otra vez |

El valor inicial de antirrebote es **25 ms**. Ajustarlo tras las pruebas. La cifra que imprime el diagnóstico mide desde la ejecución del callback hasta que otro proceso recibe el evento. Para medir el recorrido físico completo, tomar el flanco de SIG2 y el de SIG1 con un analizador lógico, o grabar pulsador y LED a cámara lenta y anotar la resolución de la medida.

## Contrato entre procesos

| Canal | Quién escribe → quién lee | Dato |
| --- | --- | --- |
| `cola_eventos` | Mandos → evaluador | `(jugador, instante_monotonic)`. Jugadores 1 y 2, instante en segundos |
| `cola_leds` | Motor → mandos | `(jugador, accion)`. Acciones `on`, `off` y `parpadeo` (destello de 100 ms) |
| `cola_resultados` | Motor → persistencia | Diccionario de resultados que concreten Luis y Kazi |
| `evento_salir` | Supervisor → mandos y juego web | Cierre cooperativo. Persistencia termina cuando recibe `None` en su cola |

`main.py` conecta `app.web.ejecutar(cola_eventos, cola_leds, cola_resultados, evento_salir)` y `persistence.store_proc.ejecutar(cola_resultados)` cuando se añadan esas funciones. Son propuestas de firma para coordinar con Kazi, Pablo y Luis. El bloque que arranca Flask debe poder terminar cuando se active `evento_salir`. Los consumidores de eventos deben admitir `None` y comprobar el evento de salida si la cola estaba llena al cerrarse. Persistencia sigue leyendo hasta su centinela. El supervisor se lo envía una vez que el proceso del juego ha salido y ha vaciado su cola.

## Párrafo para el documento del grupo

El proceso de mandos recibe las pulsaciones mediante callbacks de gpiozero. Cada callback toma el tiempo con `time.monotonic()` y deposita el jugador y el instante en una cola entre procesos. El evaluador puede usar ese instante aunque lea la cola algo más tarde. El hilo principal del proceso de mandos consume las órdenes del motor y es el único que escribe en los dos LED. Una fecha límite por LED permite apagar los destellos sin bloquear el otro mando. El supervisor crea las colas y señala el cierre. Primero espera a que terminen los productores y después avisa a persistencia para que guarde los resultados que queden en cola.

La Práctica 2 aporta la detección del pulsador por flanco. La Práctica 3 aporta el patrón de eventos con marca de tiempo, la comunicación por cola y el proceso escritor que se cierra con un centinela. En el juego de ritmo hay un proceso de mandos separado del navegador y del evaluador.

## Preguntas para la defensa

- **¿Dónde cambiarías el antirrebote?** En `ANTIRREBOTE_S` de `config.py`. Probaría que una pulsación mantenida cuenta una vez y que los golpes rápidos válidos siguen entrando.
- **¿Por qué guardar el tiempo antes de enviar el evento?** Porque lo que cuenta para puntuar es cuándo se detectó la pulsación. El tiempo que pasa esperando en la cola solo retrasa el momento en que aparece el feedback.
- **¿Por qué el callback no toca la puntuación?** El GPIO vive en otro proceso. El motor lee los mensajes de la cola y aplica las reglas. Por el mismo motivo el motor manda una orden al proceso de mandos para encender un LED.
- **¿Qué pasa cuando se llena la cola de pulsaciones?** El callback descarta esa entrada y marca un aviso de saturación para el cierre. El callback sigue atendiendo eventos y el diagnóstico permite comprobar si sucede durante una partida normal.
- **¿Por qué el centinela de persistencia va al final?** Si se enviara antes de que terminase el motor, la última partida podría quedar detrás del centinela sin guardarse.

Pruebas automáticas de la parte de mandos e integración

```bash
python -m unittest discover -s tests -v
```
