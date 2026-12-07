// Dashboard en tiempo real: escucha los mismos mensajes que la pantalla de juego y calcula
// estadísticas por jugador. Se puede abrir en otro dispositivo (móvil, proyector...).
"use strict";

(() => {
  const JUGADORES = ["1", "2"];
  const COLORES = { "1": "#ff4f7b", "2": "#3ec5ff" };
  const VENTANA_PERFECTO_MS = 40;
  const MAX_DESVIO_GRAFICA = 150;
  const $ = (id) => document.getElementById(id);

  let partida = null;
  let stats = {};

  function statsVacias() {
    return { puntos: 0, aciertos: 0, fallos: 0, racha: 0, perfectos: 0,
             sumaDesvio: 0, sumaLatencia: 0, muestrasLatencia: 0, puntosGrafica: [] };
  }

  function reiniciar(info, extra = {}) {
    partida = info;
    stats = {};
    for (const j of JUGADORES) {
      stats[j] = { ...statsVacias(), ...((extra.jugadores || {})[j] || {}) };
      const nombre = (info && info.nombres && info.nombres[j]) || `Jugador ${j}`;
      $(`d-nombre-${j}`).textContent = nombre;
      $(`leyenda-${j}`).textContent = nombre;
    }
    $("dash-partida").textContent = info ? `En juego: ${info.titulo}` : "Esperando una partida…";
    pintar();
  }

  function fmtMs(valor) {
    return Number.isFinite(valor) ? `${valor > 0 ? "+" : ""}${valor.toFixed(1)} ms` : "–";
  }

  function pintar() {
    for (const j of JUGADORES) {
      const s = stats[j] || statsVacias();
      const intentos = s.aciertos + s.fallos;
      $(`d-puntos-${j}`).textContent = s.puntos;
      $(`d-aciertos-${j}`).textContent = s.aciertos;
      $(`d-fallos-${j}`).textContent = s.fallos;
      $(`d-racha-${j}`).textContent = s.racha;
      $(`d-perfectos-${j}`).textContent = s.perfectos;
      $(`d-precision-${j}`).textContent = intentos ? `${((s.aciertos / intentos) * 100).toFixed(1)} %` : "–";
      const conDesvio = s.puntosGrafica.length;
      $(`d-desvio-${j}`).textContent = conDesvio ? fmtMs(s.sumaDesvio / conDesvio) : "–";
      $(`d-latencia-${j}`).textContent = s.muestrasLatencia
        ? `${(s.sumaLatencia / s.muestrasLatencia).toFixed(1)} ms` : "–";
    }
    dibujarGrafica();
  }

  // Gráfica de desvíos: eje x = momento de la partida, eje y = desvío de la pulsación.
  const lienzo = $("grafica-desvios");
  const g = lienzo.getContext("2d");

  function dibujarGrafica() {
    const caja = lienzo.getBoundingClientRect();
    const escala = window.devicePixelRatio || 1;
    lienzo.width = Math.round(caja.width * escala);
    lienzo.height = Math.round(caja.height * escala);
    g.setTransform(escala, 0, 0, escala, 0, 0);
    const ancho = caja.width;
    const alto = caja.height;
    const yCentro = alto / 2;
    const escalaY = (alto / 2 - 8) / MAX_DESVIO_GRAFICA;
    g.clearRect(0, 0, ancho, alto);

    g.fillStyle = "rgba(255,224,102,0.10)";
    g.fillRect(0, yCentro - VENTANA_PERFECTO_MS * escalaY, ancho, 2 * VENTANA_PERFECTO_MS * escalaY);
    g.fillStyle = "rgba(255,255,255,0.35)";
    g.fillRect(0, yCentro, ancho, 1);

    const duracion = (partida && partida.duracion_ms) || 1;
    for (const j of JUGADORES) {
      g.fillStyle = COLORES[j];
      for (const p of (stats[j] || statsVacias()).puntosGrafica) {
        const x = Math.min(1, p.t / duracion) * (ancho - 10) + 5;
        const desvio = Math.max(-MAX_DESVIO_GRAFICA, Math.min(MAX_DESVIO_GRAFICA, p.desvio));
        g.beginPath();
        g.arc(x, yCentro - desvio * escalaY, 4, 0, Math.PI * 2);  // tarde = arriba
        g.fill();
      }
    }
  }
  window.addEventListener("resize", dibujarGrafica);

  async function cargarRanking() {
    const lista = $("mini-ranking");
    try {
      const respuesta = await fetch("/api/ranking");
      const filas = await respuesta.json();
      lista.replaceChildren();
      if (!respuesta.ok || !filas.length) {
        const vacio = document.createElement("li");
        vacio.className = "ayuda";
        vacio.textContent = respuesta.ok ? "Aún no hay partidas guardadas." : filas.error;
        lista.append(vacio);
        return;
      }
      for (const fila of filas.slice(0, 5)) {
        const item = document.createElement("li");
        item.textContent = `${fila.nombre} — ${fila.puntuacion} pts`;
        lista.append(item);
      }
    } catch (_) {
      lista.textContent = "No se pudo cargar el ranking.";
    }
  }

  const { socket } = Ritmo;

  socket.on("partida_preparada", (info) => { if (info) reiniciar(info); });

  socket.on("acierto", (d) => {
    const s = stats[d.jugador];
    if (!s) return;
    Object.assign(s, { puntos: d.puntos, racha: d.racha });
    s.aciertos += 1;
    if (d.calificacion === "perfecto") s.perfectos += 1;
    s.sumaDesvio += d.desvio_ms;
    const instante = partida ? (Ritmo.ahoraServidor() - partida.inicio_servidor) * 1000 : 0;
    s.puntosGrafica.push({ t: instante, desvio: d.desvio_ms });
    if (Number.isFinite(d.latencia_ms)) {
      s.sumaLatencia += d.latencia_ms;
      s.muestrasLatencia += 1;
    }
    pintar();
  });

  socket.on("fallo", (d) => {
    const s = stats[d.jugador];
    if (!s) return;
    Object.assign(s, { puntos: d.puntos, racha: d.racha });
    s.fallos += 1;
    pintar();
  });

  // El estado del motor es la fuente de verdad: corrige los contadores si se perdió algún mensaje.
  socket.on("estado", (d) => {
    for (const j of JUGADORES) {
      const m = (d.jugadores || {})[j];
      if (m && stats[j]) {
        Object.assign(stats[j], { puntos: m.puntos, racha: m.racha, aciertos: m.aciertos, fallos: m.fallos });
      }
    }
    pintar();
  });

  socket.on("fin_partida", (resultado) => {
    $("dash-partida").textContent = `Terminada: ${resultado.titulo}`;
    // Persistencia guarda el resultado en su propio proceso; se da un margen antes de releer.
    setTimeout(cargarRanking, 1000);
  });

  socket.on("partida_cancelada", () => { $("dash-partida").textContent = "Partida cancelada."; });

  socket.on("connect", async () => {
    try {
      await Ritmo.sincronizarReloj();
      const estado = await Ritmo.emitir("pedir_estado");
      if (estado.partida && (!partida || partida.inicio_servidor !== estado.partida.inicio_servidor)) {
        reiniciar(estado.partida, estado);
      }
    } catch (_) { /* el indicador de conexión ya avisa */ }
  });

  reiniciar(null);
  cargarRanking();
})();
