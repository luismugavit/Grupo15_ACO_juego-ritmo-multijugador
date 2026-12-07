# Persistencia (`persistence/`, proceso 3)

Responsable: Luis Muga. Guarda en SQLite el resultado de cada partida y, si hay broker, lo publica por MQTT. La web solo lee la base de datos para el ranking.

## Ficheros

| Fichero | Qué hace |
| --- | --- |
| `store_proc.py` | `ejecutar(cola_resultados)`, que lanza `main.py` como proceso `persistencia`. Hilo escritor y validación de los resultados |
| `publicador_mqtt.py` | Hilo que publica cada partida guardada en `ritmo/partida/estado` |
| `consultas.py` | `ranking(limite)` y `estadisticas()`, solo lectura, para `app/datos.py` |
| `bd.py` | Conexión (normal o de solo lectura) y creación del esquema |
| `esquema.sql` | Tablas `partidas` y `resultados` |

La base de datos se crea sola en `datos/ritmo.db` (`RUTA_BD` en `config.py`, o la variable `RITMO_BD`). La carpeta `datos/` no se sube a GitHub.

## Esquema

| Tabla | Columnas |
| --- | --- |
| `partidas` | `id`, `fecha` (ISO 8601, hora local), `cancion_id`, `titulo` |
| `resultados` | `partida_id`, `jugador`, `nombre`, `puntuacion`, `precision` (0 a 1), `racha_max`, `aciertos`, `fallos`. Clave primaria `(partida_id, jugador)` |

Las restricciones `CHECK` rechazan valores imposibles (puntos negativos, precisión mayor que 1). Un jugador sin nombre se guarda con `nombre` nulo y el ranking lo muestra como "Jugador N".

## Hilos del proceso

| Hilo | Qué hace | Cómo espera |
| --- | --- | --- |
| Principal | Arranca los dos hilos, espera al escritor y después manda el centinela al publicador | `join()` |
| `hilo-escritor` | Lee `cola_resultados`, valida y guarda cada partida en una transacción, y la pasa al publicador | `cola_resultados.get()` hasta recibir `None` |
| `hilo-mqtt` | Publica cada partida en JSON. Si no hay broker, avisa y sigue vaciando su cola sin publicar | `queue.Queue.get()` hasta recibir `None` |

- **Escritor → publicador:** una `queue.Queue` con `put_nowait`. Si se llena (broker muy lento), se descarta la publicación y se avisa, pero la partida ya está guardada.
- **Conexiones:** la del escritor se crea dentro de su hilo, y cada consulta de la web abre la suya, porque una conexión `sqlite3` no se comparte entre hilos.
- **Errores:** un resultado mal formado se descarta con un aviso y el escritor sigue. Si no se puede abrir la base de datos, el proceso sale con código 1 y `main.py` lo detecta.
- **Cierre:** `main.py` envía `None` cuando el proceso del juego ya ha salido. El escritor guarda lo que quede antes del centinela y después se cierra el publicador.

## MQTT

Por defecto se conecta a `localhost:1883`. En la Pi se instala un broker con `sudo apt install mosquitto`. Para usar el broker público de la Práctica 2: `RITMO_MQTT_BROKER=test.mosquitto.org python3 main.py`. Con `RITMO_MQTT_BROKER=` (vacío) no se intenta conectar.

Para ver las partidas desde otro equipo:

```bash
mosquitto_sub -h <ip-de-la-pi> -t ritmo/partida/estado -v
```

El mensaje es el resultado del motor más el `partida_id` con que se guardó. Se publica con `qos=1` (el broker confirma la recepción) y `retain=True` (quien se suscribe después recibe al momento la última partida).

## Pruebas

```bash
python -m unittest tests.test_persistencia -v
```

Usan una base de datos temporal y un cliente MQTT falso: no hacen falta ni la Pi ni un broker.

## Párrafo para el documento del grupo

La persistencia es un proceso aparte (proceso 3), porque escribir en la tarjeta SD es E/S lenta e impredecible y no debe retrasar la evaluación de las pulsaciones. Dentro de él, el hilo escritor se bloquea en `cola_resultados.get()` y guarda cada partida en SQLite con una sola transacción, de modo que nunca queda una partida a medias. La base de datos trabaja en modo WAL, para que los hilos de Flask puedan leer el ranking mientras el escritor guarda. Cada consulta de la web abre su propia conexión de solo lectura. Después de guardar, el escritor pasa la partida por una `queue.Queue` a un segundo hilo que la publica por MQTT. Así una red lenta o la falta de broker nunca bloquean la escritura. El cierre sigue el orden de la Práctica 3: `main.py` envía el centinela `None` cuando el juego ya ha terminado, el escritor guarda lo pendiente y después avisa al publicador con otro centinela.

Relación con las prácticas: de la Práctica 3 viene el proceso escritor que aísla la E/S de disco y se cierra con un centinela (`guardar_log`, ahora con SQLite en lugar de `resultados.log`). De la Práctica 2 viene el cliente MQTT con `paho-mqtt` que publica en un *topic*.

## Preguntas para la defensa

- **¿Por qué un proceso y no un hilo en el proceso del juego?** Para que la E/S de disco no compita con los hilos del motor y de Flask, y para que un fallo de la base de datos no tumbe el juego.
- **¿Por qué el publicador MQTT es otro hilo y no lo hace el escritor?** Publicar es E/S de red y puede tardar o fallar. Con la cola, el escritor guarda y vuelve a la cola de resultados sin esperar al broker.
- **¿Qué pasa si no hay broker?** El publicador avisa una vez y sigue vaciando su cola sin publicar. El juego, el guardado y el ranking funcionan igual.
- **¿Por qué una transacción por partida?** Si falla un jugador (un dato imposible o repetido), se deshace también la partida y no quedan datos a medias.
- **¿Por qué WAL?** En el modo por defecto, mientras se escribe nadie puede leer. En WAL, la web lee la última versión confirmada mientras el escritor guarda.
- **¿Por qué la web abre una conexión en cada llamada?** Flask atiende cada petición en un hilo distinto y una conexión `sqlite3` no se comparte entre hilos. Abrir un fichero local es muy rápido.
- **¿Qué pasa si se envía el centinela antes de que el juego guarde su última partida?** Esa partida quedaría detrás de `None` y no se guardaría. Por eso `main.py` espera a que salga el proceso del juego.
- **¿Dónde añadirías un dato nuevo, como la dificultad?** En `esquema.sql` (columna nueva), en `validar()` y en el `INSERT` de `guardar_partida()`, y en `SQL_RANKING` si se quiere ver en la web.