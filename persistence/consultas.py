from contextlib import closing

from persistence.bd import conectar

SQL_RANKING = """
    SELECT coalesce(r.nombre, 'Jugador ' || r.jugador) AS nombre,
           r.puntuacion, r.precision, r.racha_max,
           p.titulo AS cancion, p.fecha
    FROM resultados AS r
    JOIN partidas AS p ON p.id = r.partida_id
    ORDER BY r.puntuacion DESC, r.precision DESC, p.fecha ASC
    LIMIT ?
"""

# La precisión media no cuenta a quien no tuvo ninguna nota (precisión 0 por defecto).
SQL_ESTADISTICAS = """
    SELECT (SELECT count(*) FROM partidas) AS partidas,
           coalesce(max(puntuacion), 0) AS mejor_puntuacion,
           avg(CASE WHEN aciertos + fallos > 0 THEN precision END) AS precision_media
    FROM resultados
"""


def ranking(limite=10, ruta=None):
    if isinstance(limite, bool) or not isinstance(limite, int) or limite < 1:
        raise ValueError("limite debe ser un entero positivo")
    with closing(conectar(ruta, solo_lectura=True)) as conexion:
        filas = conexion.execute(SQL_RANKING, (limite,)).fetchall()
    return [dict(fila) for fila in filas]


def estadisticas(ruta=None):
    with closing(conectar(ruta, solo_lectura=True)) as conexion:
        fila = conexion.execute(SQL_ESTADISTICAS).fetchone()
    media = fila["precision_media"]
    return {
        "partidas": fila["partidas"],
        "mejor_puntuacion": fila["mejor_puntuacion"],
        "precision_media": round(media, 3) if media is not None else 0.0,
    }