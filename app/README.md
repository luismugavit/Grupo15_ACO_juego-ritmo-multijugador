# Web y frontend (`app/`, proceso 2: hilo Flask)

Responsable: Pablo Hierro. El juego se ve y se oye en el navegador. La Raspberry sirve las páginas con Flask y, durante la partida, envía en tiempo real los aciertos, los fallos y el marcador por WebSocket (Flask-SocketIO).

## Probar en el PC (sin Raspberry ni el resto de módulos)

```bash
pip install -r requirements.txt
python -m app.web
```

Abre `http://localhost:5000`. Si `juego/partida.py` todavía no tiene la clase `Motor`, se usa `app/motor_simulado.py`: dos bots juegan solos para poder ver la web funcionando. Con `RITMO_MOTOR=demo` se fuerza el motor de demostración aunque exista el de Kazi. `RITMO_PUERTO` cambia el puerto.

Con todo el sistema: `python main.py --simular` (mandos con las teclas 1 y 2) o `python main.py` en la Pi. Desde otro equipo de la misma red se entra con `http://<ip-de-la-pi>:5000`.

## Pantallas y rutas

| Ruta | Qué hay |
| --- | --- |
| `/` | Lobby (canción, nombres y offset de calibración), juego en canvas y resultados |
| `/dashboard` | Estadísticas en tiempo real por jugador y gráfica del desvío de cada pulsación |
| `/ranking` | Ranking guardado por persistencia |
| `/api/canciones`, `/api/canciones/<id>` | Lista de canciones y mapa de notas (JSON) |
| `/api/ranking` | Top 10 en JSON (503 si persistencia aún no está) |

El dashboard se puede abrir en otro dispositivo (un móvil o el proyector) mientras se juega. Si un navegador entra o se reconecta a mitad de partida, se pone al día sin cortar la partida.

## Hilos de la parte web dentro del proceso 2

| Hilo | Qué hace | Por qué está separado |
| --- | --- | --- |
| Principal del proceso | Crea todo, espera en `evento_salir.wait()` y cierra en orden | No consume CPU mientras espera |
| `hilo-flask` | `serve_forever()` de Werkzeug: HTTP y WebSocket. Cada conexión la atiende un hilo propio | El servidor bloquea esperando peticiones |
| `hilo-emisor-web` | Único hilo que envía mensajes a los navegadores. Consume una `queue.Queue` | Enviar por red puede bloquear. El evaluador del motor solo encola y vuelve al instante |

Lo que se comparte y cómo:

- Motor → navegador: `publicar(evento, datos)` mete el mensaje en la cola del emisor con `put_nowait`. Si la cola se llena, se descarta y se avisa al cerrar (mismo criterio que los mandos de Ander).
- Navegador → motor: los manejadores de Socket.IO llaman a métodos del motor, que protege su estado con su `Lock` (ver `app/contrato_motor.py`). La web no guarda ningún estado compartido propio.
- Relojes: el servidor usa `time.monotonic()` (el mismo reloj que las pulsaciones) y el navegador `performance.now()`. El navegador calcula el desfase como NTP: pide la hora 8 veces y se queda con la muestra de menor ida y vuelta.
- Cierre: `servidor.detener()` (no entran más peticiones) → `motor.detener()` (deja el último resultado en `cola_resultados`) → `publicador.detener()` (envía lo pendiente con un centinela `None`).

## Sincronización música–notas

1. Al pulsar *Empezar*, el servidor fija `inicio = monotonic() + 3 s` y lo envía a todos los navegadores (`partida_preparada`).
2. Cada navegador pasa ese instante a su reloj de audio y programa la música con Web Audio en ese momento exacto (`source.start(t)`). Si la canción no trae audio, genera un metrónomo, que también suena durante la cuenta atrás.
3. La posición de las notas en pantalla sale del reloj del audio, restando la latencia de salida del altavoz. Si ese reloj se para o se desvía más de 250 ms, se usa el reloj común con la Pi.
4. El offset de calibración del lobby (−300 a 300 ms) se envía al motor, que lo suma al instante esperado de cada nota. Si el dashboard muestra un desvío medio de +40 ms, hay que subirlo 40 ms.

## Integración con main.py

`main.py` (Ander) lanza `app.web.ejecutar(cola_eventos, cola_leds, cola_resultados, evento_salir)` como proceso `juego-web`; no hace falta tocarlo. El motor de Kazi se carga desde `juego/partida.py` (clase `Motor`); si se llama de otra forma, se cambia la línea del import en `crear_motor()` de `app/web.py`.

## Interfaces con el resto

- **Kazi (motor):** `app/contrato_motor.py` define los métodos que la web llama y los mensajes que el motor publica. Mapa de canción propuesto: `{"titulo", "bpm", "audio", "duracion_ms", "notas": [{"t_ms", "jugador"}]}`. El audio va en `app/static/canciones/`, y `"audio": null` genera un metrónomo.
- **Luis (persistencia):** la web solo lee. Espera `persistence/consultas.py` con `ranking(limite)` y `estadisticas()` (formato en `app/datos.py`). El resultado que llega a `cola_resultados` es el mismo diccionario que `fin_partida`.
- **Ander (mandos):** el motor de demostración manda `(jugador, "parpadeo")` por `cola_leds` en cada acierto, así que los LED se pueden probar con la web.

## Mensajes WebSocket

| Dirección | Evento | Datos |
| --- | --- | --- |
| Navegador → Pi | `sincronizar` | Responde `{"t_servidor"}` |
| Navegador → Pi | `empezar` | `{"cancion_id", "offset_ms", "nombres": {"1", "2"}}` → `{"ok", "error"?}` |
| Navegador → Pi | `cancelar`, `pedir_estado` | `pedir_estado` → `{"partida", "jugadores", "notas_acertadas"}` |
| Pi → navegadores | `partida_preparada` | `{"cancion_id", "titulo", "duracion_ms", "inicio_servidor", "offset_ms", "nombres"}` |
| Pi → navegadores | `acierto`, `fallo`, `estado`, `fin_partida`, `partida_cancelada` | Formato en `app/contrato_motor.py` |
| Pi → navegadores | `servidor_cerrando` | `{}` |

Todo lo que llega del navegador se valida en `leer_peticion()`: el offset se recorta al rango permitido y los nombres a 16 caracteres. En la página se escriben con `textContent`, nunca como HTML.

## Párrafo para el documento del grupo

La interfaz es una aplicación Flask-SocketIO dentro del proceso 2. El hilo Flask atiende las peticiones HTTP y las conexiones WebSocket, cada una en un hilo de Werkzeug. Los manejadores no tocan el estado de la partida: llaman a métodos del motor, que lo protege con su Lock. En sentido contrario, el motor no envía nada por la red. Llama a `publicar()`, que deja el mensaje en una `queue.Queue` y vuelve al instante, y un hilo emisor dedicado lo reenvía a todos los navegadores. Así, un navegador lento nunca retrasa la evaluación de una pulsación. Para sincronizar la música con las notas, el servidor fija el instante de inicio con `time.monotonic()` (el mismo reloj que marca las pulsaciones). Cada navegador calcula el desfase de su reloj con el de la Pi y programa el audio con Web Audio en ese instante. El hilo principal del proceso solo espera a `evento_salir` y después cierra en orden el servidor, el motor y el emisor.

Relación con las prácticas: de la Práctica 3 vienen el patrón productor-consumidor con cola (el emisor es al navegador lo que el árbitro es a los sensores), el cierre cooperativo con evento + centinela + `join()` y el uso de `time.monotonic()` para medir. De la Práctica 2 viene la idea publicador/suscriptor de MQTT: el motor publica eventos con nombre y JSON, y los navegadores conectados los reciben.

## Preguntas para la defensa

- **¿Por qué un hilo emisor y no `socketio.emit()` directamente desde el motor?** Enviar es E/S de red y puede bloquear si un cliente va lento. Con la cola, el evaluador nunca espera a la red. Es la misma idea que separar la escritura en disco en la Práctica 3.
- **¿Por qué WebSocket y no peticiones HTTP periódicas?** Un juego de ritmo necesita feedback en decenas de milisegundos. Con *polling* habría que preguntar continuamente y la latencia sería la del intervalo.
- **¿Cómo se sincronizan música y pulsaciones?** Con un instante de inicio común en el reloj monotónico de la Pi, el desfase de reloj medido con varias muestras y el offset de calibración que aplica el motor.
- **¿Qué pasa si se cierra el navegador a mitad de partida?** La partida sigue en la Pi. Al volver, `pedir_estado` devuelve el instante de inicio y el marcador, y el navegador continúa desde la posición correcta.
- **¿Y si dos navegadores pulsan Empezar a la vez?** El motor comprueba y marca "en curso" dentro de su Lock (operación atómica). El segundo recibe "Ya hay una partida en curso".
- **¿Dónde cambiarías la cuenta atrás o el puerto?** En `app/ajustes.py` (`CUENTA_ATRAS_S`, `PUERTO`). La velocidad de caída de las notas está en `VELOCIDAD`, en `app/static/js/juego.js`.
- **¿Por qué la web no escribe en la base de datos?** Escribir es E/S lenta y lo hace el proceso de persistencia. La web solo lee para el ranking.

## Pruebas automáticas

```bash
pip install websocket-client   # solo para las pruebas (cliente WebSocket)
python -m unittest tests.test_web -v
```

Incluyen una partida completa con servidor y WebSocket reales, la comprobación del cierre ordenado del proceso web y que `publicar()` no bloquea aunque la cola esté llena.
