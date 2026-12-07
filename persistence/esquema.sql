-- Base de datos del juego de ritmo. Se ejecuta en cada arranque: IF NOT EXISTS no borra nada.

CREATE TABLE IF NOT EXISTS partidas (
    id         INTEGER PRIMARY KEY,
    fecha      TEXT    NOT NULL,            -- ISO 8601 en hora local: 2026-12-07T13:45:00
    cancion_id TEXT    NOT NULL,
    titulo     TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS resultados (
    partida_id INTEGER NOT NULL REFERENCES partidas (id) ON DELETE CASCADE,
    jugador    INTEGER NOT NULL CHECK (jugador >= 1),
    nombre     TEXT,
    puntuacion INTEGER NOT NULL CHECK (puntuacion >= 0),
    precision  REAL    NOT NULL CHECK (precision BETWEEN 0 AND 1),
    racha_max  INTEGER NOT NULL CHECK (racha_max >= 0),
    aciertos   INTEGER NOT NULL CHECK (aciertos >= 0),
    fallos     INTEGER NOT NULL CHECK (fallos >= 0),
    PRIMARY KEY (partida_id, jugador)
);

-- El ranking ordena por puntuación: el índice evita recorrer la tabla entera.
CREATE INDEX IF NOT EXISTS idx_resultados_puntuacion ON resultados (puntuacion DESC);