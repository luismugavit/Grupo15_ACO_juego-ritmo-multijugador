# Motor del juego (`juego/`, proceso 2)

Responsable: Kazi Haque. Recibe las pulsaciones, las compara con el mapa de la canción y lleva la puntuación de cada jugador. No toca el hardware ni Flask.

## Ficheros

| Fichero | Qué hace |
| --- | --- |
| `partida.py` | Clase `Motor` con los hilos evaluador y reloj. Cumple `app/contrato_motor.py` |
| `puntuacion.py` | Reglas: ventanas de acierto, puntos, rachas y resultado final |
| `mapas.py` | Carga y valida los mapas de `canciones/` |
| `../canciones/*.json` | Mapas de notas: `{"titulo", "bpm", "audio", "duracion_ms", "notas": [{"t_ms", "jugador"}]}` |

## Reglas

| Desvío respecto a la nota | Resultado | Puntos |
| --- | --- | --- |
| hasta ±40 ms | perfecto | 300 |
| hasta ±100 ms | bien | 100 |
| más lejos o sin nota | fallo | 0 y la racha vuelve a 0 |

Cada 10 aciertos seguidos el multiplicador sube 1. Una nota que nadie pulsa a tiempo es un fallo (`nota_perdida`). Las pulsaciones de la cuenta atrás no cuentan. La partida acaba en `duracion_ms`.

## Hilos y datos compartidos

| Hilo | Qué hace | Cómo espera |
| --- | --- | --- |
| `hilo-evaluador` | Lee `(jugador, instante)` de `cola_eventos`, puntúa y publica `acierto` o `fallo` | `cola_eventos.get()` |
| `hilo-reloj` | Marca las notas perdidas y cierra la partida al terminar la canción | `Event.wait()` hasta la siguiente nota |

- **Estado de la partida** (marcadores, notas resueltas): lo usan los dos hilos y los de Flask. Lo protege un único `Lock`, así que no puede haber deadlock.
- **Mensajes a la web:** se copia el estado dentro del lock y se llama a `publicar()` fuera.
- **LED:** en cada acierto se manda `(jugador, "parpadeo")` por `cola_leds`.
- **Resultado:** al acabar va a la web (`fin_partida`) y a persistencia (`cola_resultados`).
- **Cierre:** `detener()` activa un `Event` y hace `join()` de los dos hilos. Si había una partida, guarda su resultado.

## Pruebas

```bash
python -m unittest tests.test_juego -v
```

Prueban la puntuación, los mapas y partidas completas con pulsaciones simuladas, sin la Pi ni la web.

## Párrafo para el documento del grupo

El motor vive en el proceso 2 junto a la web. Tiene dos hilos. El evaluador se bloquea en `cola_eventos.get()` y, por cada pulsación, usa la marca de `time.monotonic()` que puso el proceso de mandos para calcular el desvío respecto a la nota más cercana del jugador. El hilo reloj espera con `Event.wait()` hasta que vence la siguiente nota, marca como fallo las que nadie ha pulsado y cierra la partida al acabar la canción. Los dos hilos y los de Flask comparten el estado de la partida, protegido por un único `Lock`. Dentro de la sección crítica solo se actualiza y se copia el estado; publicar en la web, encender el LED y mandar el resultado a persistencia se hace fuera.

## Preguntas para la defensa

- **¿Por qué la marca de tiempo viene de la cola y no se toma al leerla?** Porque lo que cuenta es cuándo se pulsó. El tiempo en la cola no afecta a la puntuación.
- **¿Qué pasa si se quita el Lock?** El evaluador y el reloj podrían puntuar la misma nota a la vez (acierto y fallo) o perder sumas en el marcador.
- **¿Por qué un solo Lock?** Con un único lock no hay espera circular, así que no hay deadlock.
- **¿Por qué el reloj no usa `sleep()`?** Con `Event.wait(timeout)` se despierta al instante si empieza, se cancela o se para la partida.
- **¿Dónde cambiarías las ventanas o los puntos?** En las constantes de `puntuacion.py`.
- **¿Cómo se añade una canción?** Con un JSON nuevo en `canciones/`. No hay que tocar código.
- **¿Y un tercer jugador?** Se añade en `MANDOS` de `config.py`. El motor crea un marcador por cada jugador que haya ahí.
