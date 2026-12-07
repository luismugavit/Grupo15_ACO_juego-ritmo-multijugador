// Pantallas de lobby, juego y resultados.
// JavaScript del navegador tiene un único hilo: este estado solo lo tocan los manejadores
// de eventos y el bucle de animación, que se turnan, así que no hace falta ningún lock aquí.
"use strict";

(() => {
  const VELOCIDAD = 0.4;               // px por ms: una nota se ve ~1,5 s antes de llegar a la línea
  const MARGEN_FALLO_VISUAL_MS = 150;  // a partir de aquí una nota no acertada se pinta en gris
  const COLORES = { "1": "#ff4f7b", "2": "#3ec5ff" };
  const JUGADORES = ["1", "2"];

  const $ = (id) => document.getElementById(id);
  const lienzo = $("lienzo");
  const g = lienzo.getContext("2d");
  let dims = { ancho: 0, alto: 0 };

  // ---------------------------------------------------------------- estado
  let partida = null;   // lo que manda el servidor en partida_preparada
  let mapa = null;      // notas de la canción
  let acertadas = new Set();
  let marcador = {};
  let efectos = [];
  let destellos = {};
  let animacion = null;

  // ---------------------------------------------------------------- pantallas
  const pantallas = { lobby: $("pantalla-lobby"), juego: $("pantalla-juego"),
                      resultados: $("pantalla-resultados") };

  function mostrar(nombre) {
    for (const [clave, elemento] of Object.entries(pantallas)) {
      elemento.classList.toggle("activa", clave === nombre);
    }
    if (nombre === "juego") ajustarLienzo();
  }

  let temporizadorAviso = null;
  function aviso(texto) {
    const caja = $("aviso-flotante");
    caja.textContent = texto;
    caja.hidden = false;
    clearTimeout(temporizadorAviso);
    temporizadorAviso = setTimeout(() => { caja.hidden = true; }, 4000);
  }

  // ---------------------------------------------------------------- audio
  // La música suena en el navegador con Web Audio, que permite programar el sonido en un
  // instante exacto de su propio reloj (ctx.currentTime) en lugar de "lo antes posible".
  let ctx = null;
  let ctxInicio = null;   // instante de ctx.currentTime en el que empieza la canción
  let nodosAudio = [];
  const buffers = new Map();

  function asegurarAudio() {
    if (!ctx) {
      const Contexto = window.AudioContext || window.webkitAudioContext;
      if (!Contexto) return null;
      ctx = new Contexto({ latencyHint: "interactive" });
    }
    if (ctx.state === "suspended") ctx.resume();
    const etiqueta = $("latencia-audio");
    if (etiqueta) etiqueta.textContent =
      `Latencia de salida del audio en este equipo: ~${Math.round(latenciaSalida() * 1000)} ms.`;
    return ctx;
  }

  const audioActivo = () => ctx !== null && ctx.state === "running";
  const latenciaSalida = () => (ctx ? (ctx.outputLatency || ctx.baseLatency || 0) : 0);

  async function cargarBuffer(nombre) {
    if (!buffers.has(nombre)) {
      const respuesta = await fetch(`/static/canciones/${encodeURIComponent(nombre)}`);
      if (!respuesta.ok) throw new Error(`No se encuentra el audio «${nombre}».`);
      buffers.set(nombre, await ctx.decodeAudioData(await respuesta.arrayBuffer()));
    }
    return buffers.get(nombre);
  }

  function pararAudio() {
    for (const nodo of nodosAudio) {
      try { nodo.stop(); } catch (_) { /* ya parado */ }
    }
    nodosAudio = [];
    ctxInicio = null;
  }

  // Convierte el inicio de la partida (reloj de la Pi) al reloj del audio de este navegador.
  function calcularCtxInicio() {
    const segundosHastaInicio = Ritmo.aHoraLocal(partida.inicio_servidor) - Ritmo.ahoraLocal();
    return ctx.currentTime + segundosHastaInicio;
  }

  async function programarAudio() {
    pararAudio();
    if (ctx && ctx.state === "suspended") {
      // resume() solo se cumple tras un gesto del usuario: no se espera más de 300 ms.
      await Promise.race([ctx.resume(), new Promise((listo) => setTimeout(listo, 300))]);
    }
    if (!audioActivo() || !partida || !mapa) {
      $("btn-sonido").hidden = false;
      return;
    }
    $("btn-sonido").hidden = true;
    if (mapa.audio) {
      const buffer = await cargarBuffer(mapa.audio);
      ctxInicio = calcularCtxInicio();
      const fuente = ctx.createBufferSource();
      fuente.buffer = buffer;
      fuente.connect(ctx.destination);
      const retraso = ctxInicio - ctx.currentTime;
      if (retraso >= 0) fuente.start(ctxInicio);
      else if (-retraso < buffer.duration) fuente.start(0, -retraso);  // reconexión a mitad de canción
      nodosAudio.push(fuente);
    } else {
      ctxInicio = calcularCtxInicio();
      programarMetronomo();
    }
  }

  // Si la canción no trae audio, se genera un metrónomo. Empieza ya en la cuenta atrás
  // para que los jugadores cojan el tempo antes de la primera nota.
  function programarMetronomo() {
    const pulso = 60 / mapa.bpm;
    const fin = ctxInicio + mapa.duracion_ms / 1000;
    const primero = -Math.floor((ctxInicio - ctx.currentTime) / pulso);
    for (let k = primero; ctxInicio + k * pulso < fin; k++) {
      const t = ctxInicio + k * pulso;
      if (t < ctx.currentTime) continue;
      const oscilador = ctx.createOscillator();
      const volumen = ctx.createGain();
      oscilador.frequency.value = ((k % 4) + 4) % 4 === 0 ? 1320 : 880;
      volumen.gain.setValueAtTime(0.0001, t);
      volumen.gain.exponentialRampToValueAtTime(0.3, t + 0.004);
      volumen.gain.exponentialRampToValueAtTime(0.0001, t + 0.07);
      oscilador.connect(volumen).connect(ctx.destination);
      oscilador.start(t);
      oscilador.stop(t + 0.08);
      nodosAudio.push(oscilador);
    }
  }

  async function programarAudioSeguro() {
    try {
      await programarAudio();
    } catch (error) {
      aviso(error.message);
    }
  }

  // Posición de la canción en ms. Con audio se usa su reloj, para que lo que se ve coincida
  // con lo que se oye (restando lo que tarda el sonido en salir por el altavoz). Si el reloj del
  // audio se para o se aleja del común (equipo sin altavoz, pestaña en segundo plano...),
  // manda el reloj sincronizado con la Pi, que es el que usa el motor para puntuar.
  const MAX_DIFERENCIA_RELOJES_MS = 250;
  function posicionMs() {
    const porReloj = (Ritmo.ahoraServidor() - partida.inicio_servidor) * 1000;
    if (audioActivo() && ctxInicio !== null) {
      const porAudio = (ctx.currentTime - ctxInicio - latenciaSalida()) * 1000;
      if (Math.abs(porAudio - porReloj) < MAX_DIFERENCIA_RELOJES_MS) return porAudio;
    }
    return porReloj;
  }

  // ---------------------------------------------------------------- partida
  function marcadorVacio() { return { puntos: 0, racha: 0, aciertos: 0, fallos: 0 }; }

  async function prepararPartida(info, extra = {}) {
    partida = info;
    mapa = null;
    acertadas = new Set(extra.notas_acertadas || []);
    marcador = {};
    for (const j of JUGADORES) marcador[j] = { ...marcadorVacio(), ...(extra.jugadores || {})[j] };
    efectos = [];
    destellos = {};
    for (const j of JUGADORES) {
      const nombre = (info.nombres || {})[j] || `Jugador ${j}`;
      $(`m-nombre-${j}`).textContent = nombre;
    }
    $("titulo-partida").textContent = info.titulo;
    pintarMarcadores();
    mostrar("juego");

    try {
      // Se vuelve a medir el desfase justo antes de cada partida.
      await Ritmo.sincronizarReloj(5);
      const respuesta = await fetch(`/api/canciones/${encodeURIComponent(info.cancion_id)}`);
      if (!respuesta.ok) throw new Error("No se pudo cargar el mapa de la canción.");
      const cargado = await respuesta.json();
      if (partida !== info) return;  // llegó otra partida mientras esperábamos
      mapa = cargado;
    } catch (error) {
      aviso(error.message || "Error preparando la partida.");
      return;
    }
    await programarAudioSeguro();
    arrancarAnimacion();
  }

  function terminarPartida() {
    pararAudio();
    if (animacion !== null) cancelAnimationFrame(animacion);
    animacion = null;
    partida = null;
    mapa = null;
  }

  function pintarMarcadores() {
    for (const j of JUGADORES) {
      const m = marcador[j] || marcadorVacio();
      $(`m-puntos-${j}`).textContent = m.puntos;
      $(`m-racha-${j}`).textContent = m.racha >= 3 ? `racha ×${m.racha}` : "";
    }
  }

  function nuevoEfecto(jugador, texto, color) {
    efectos.push({ jugador, texto, color, t: performance.now() });
  }

  function mostrarResultados(resultado) {
    const filas = $("tabla-resultados");
    filas.replaceChildren();
    const nombres = resultado.nombres || {};
    let mejor = null;
    let empate = false;
    for (const j of JUGADORES) {
      const r = resultado.jugadores[j];
      if (!r) continue;
      const fila = document.createElement("tr");
      const celdas = [nombres[j] || `Jugador ${j}`, r.puntuacion, `${(r.precision * 100).toFixed(1)} %`,
                      r.racha_max, r.aciertos, r.fallos];
      for (const valor of celdas) {
        const celda = document.createElement("td");
        celda.textContent = valor;   // textContent: los nombres no se interpretan como HTML
        fila.append(celda);
      }
      fila.classList.add(`j${j}`);
      filas.append(fila);
      if (mejor === null || r.puntuacion > resultado.jugadores[mejor].puntuacion) {
        mejor = j;
        empate = false;
      } else if (r.puntuacion === resultado.jugadores[mejor].puntuacion) {
        empate = true;
      }
    }
    $("ganador").textContent = empate ? "¡Empate!" : `¡Gana ${nombres[mejor] || `Jugador ${mejor}`}!`;
    mostrar("resultados");
  }

  // ---------------------------------------------------------------- dibujo
  function ajustarLienzo() {
    const caja = lienzo.getBoundingClientRect();
    const escala = window.devicePixelRatio || 1;
    lienzo.width = Math.round(caja.width * escala);
    lienzo.height = Math.round(caja.height * escala);
    g.setTransform(escala, 0, 0, escala, 0, 0);
    dims = { ancho: caja.width, alto: caja.height };
  }
  window.addEventListener("resize", () => {
    if (pantallas.juego.classList.contains("activa")) ajustarLienzo();
  });

  function rectRedondeado(x, y, ancho, alto, radio) {
    g.beginPath();
    if (g.roundRect) g.roundRect(x, y, ancho, alto, radio);
    else g.rect(x, y, ancho, alto);
    g.fill();
  }

  function arrancarAnimacion() {
    if (animacion === null) animacion = requestAnimationFrame(dibujar);
  }

  function dibujar() {
    animacion = requestAnimationFrame(dibujar);
    const { ancho, alto } = dims;
    g.clearRect(0, 0, ancho, alto);
    if (!partida || !mapa) return;

    const carril = ancho / 2;
    const yLinea = alto - 80;
    const ahora = performance.now();
    const pos = posicionMs();

    // Carriles
    JUGADORES.forEach((j, i) => {
      g.fillStyle = i === 0 ? "rgba(255,79,123,0.06)" : "rgba(62,197,255,0.06)";
      g.fillRect(i * carril, 0, carril, alto);
    });
    g.fillStyle = "rgba(255,255,255,0.08)";
    g.fillRect(carril - 1, 0, 2, alto);

    // Notas (ordenadas por tiempo: cuando una queda por encima de la pantalla, las demás también)
    const anchoNota = Math.min(carril * 0.55, 180);
    for (let i = 0; i < mapa.notas.length; i++) {
      const nota = mapa.notas[i];
      const y = yLinea - (nota.t_ms - pos) * VELOCIDAD;
      if (y < -30) break;
      if (y > alto + 30 || acertadas.has(i)) continue;
      const j = String(nota.jugador);
      const x = (Number(j) - 0.5) * carril - anchoNota / 2;
      const perdida = pos - nota.t_ms > MARGEN_FALLO_VISUAL_MS;
      g.fillStyle = perdida ? "rgba(150,150,170,0.35)" : COLORES[j];
      rectRedondeado(x, y - 11, anchoNota, 22, 11);
    }

    // Línea de golpeo y dianas (se iluminan al acertar)
    g.fillStyle = "rgba(255,255,255,0.5)";
    g.fillRect(0, yLinea - 1, ancho, 2);
    JUGADORES.forEach((j) => {
      const cx = (Number(j) - 0.5) * carril;
      const brillo = Math.max(0, 1 - (ahora - (destellos[j] || 0)) / 250);
      g.strokeStyle = COLORES[j];
      g.lineWidth = 3;
      g.globalAlpha = 0.5 + brillo * 0.5;
      g.beginPath();
      g.arc(cx, yLinea, 26 + brillo * 10, 0, Math.PI * 2);
      g.stroke();
      if (brillo > 0) {
        g.fillStyle = COLORES[j];
        g.globalAlpha = brillo * 0.35;
        g.fill();
      }
      g.globalAlpha = 1;
    });

    // Textos de feedback (suben y se desvanecen en 700 ms)
    efectos = efectos.filter((e) => ahora - e.t < 700);
    g.textAlign = "center";
    g.font = "700 22px system-ui, sans-serif";
    for (const e of efectos) {
      const avance = (ahora - e.t) / 700;
      g.globalAlpha = 1 - avance;
      g.fillStyle = e.color;
      g.fillText(e.texto, (Number(e.jugador) - 0.5) * carril, yLinea - 50 - avance * 40);
    }
    g.globalAlpha = 1;

    // Cuenta atrás
    if (pos < 600) {
      const texto = pos < 0 ? String(Math.ceil(-pos / 1000)) : "¡Ya!";
      g.font = "800 96px system-ui, sans-serif";
      g.fillStyle = "rgba(255,255,255,0.9)";
      g.fillText(texto, ancho / 2, alto / 2);
    }

    const progreso = Math.min(1, Math.max(0, pos / mapa.duracion_ms));
    $("barra-progreso").style.width = `${progreso * 100}%`;
  }

  // ---------------------------------------------------------------- mensajes del servidor
  const { socket } = Ritmo;

  socket.on("partida_preparada", (info) => { if (info) prepararPartida(info); });

  socket.on("acierto", (d) => {
    if (!partida) return;
    acertadas.add(d.nota);
    Object.assign(marcador[d.jugador], { puntos: d.puntos, racha: d.racha });
    destellos[d.jugador] = performance.now();
    nuevoEfecto(d.jugador, d.calificacion === "perfecto" ? "¡Perfecto!" : "Bien",
                d.calificacion === "perfecto" ? "#ffe066" : "#ffffff");
    pintarMarcadores();
  });

  socket.on("fallo", (d) => {
    if (!partida) return;
    Object.assign(marcador[d.jugador], { puntos: d.puntos, racha: d.racha });
    nuevoEfecto(d.jugador, d.motivo === "fuera_de_tiempo" ? "Fuera de tiempo" : "Fallo", "#9aa0b4");
    pintarMarcadores();
  });

  socket.on("estado", (d) => {
    if (!partida) return;
    for (const j of JUGADORES) {
      if (d.jugadores && d.jugadores[j]) Object.assign(marcador[j], d.jugadores[j]);
    }
    pintarMarcadores();
  });

  socket.on("fin_partida", (resultado) => {
    if (!partida || resultado.cancion_id !== partida.cancion_id) return;
    terminarPartida();
    mostrarResultados(resultado);
  });

  socket.on("partida_cancelada", (d) => {
    if (!partida) return;
    terminarPartida();
    mostrar("lobby");
    aviso(d.motivo || "Partida cancelada.");
  });

  // Al conectar (y al reconectar tras un corte) se pregunta qué está pasando. Si hay una partida
  // en curso, se retoma en el punto exacto: la posición sale del reloj, no de los mensajes perdidos.
  socket.on("connect", async () => {
    try {
      await Ritmo.sincronizarReloj();
      const estado = await Ritmo.emitir("pedir_estado");
      if (estado.partida) {
        if (!partida || partida.inicio_servidor !== estado.partida.inicio_servidor) {
          prepararPartida(estado.partida, estado);
        } else {
          for (const indice of estado.notas_acertadas || []) acertadas.add(indice);
          for (const j of JUGADORES) Object.assign(marcador[j], (estado.jugadores || {})[j]);
          pintarMarcadores();
        }
      } else if (partida) {
        // La partida acabó mientras estábamos desconectados.
        terminarPartida();
        mostrar("lobby");
        aviso("La partida terminó mientras estabas desconectado.");
      }
    } catch (_) {
      aviso("No se pudo sincronizar con la Raspberry.");
    }
  });

  // ---------------------------------------------------------------- controles
  const deslizador = $("offset");
  const valorOffset = $("offset-valor");
  deslizador.value = Ritmo.leer("offset_ms", 0);
  valorOffset.textContent = deslizador.value;
  deslizador.addEventListener("input", () => { valorOffset.textContent = deslizador.value; });
  for (const j of JUGADORES) $(`nombre-${j}`).value = Ritmo.leer(`nombre_${j}`, "");

  $("btn-empezar").addEventListener("click", async (evento) => {
    const boton = evento.currentTarget;
    asegurarAudio();  // el clic es el gesto del usuario que el navegador exige para sonar
    const elegida = document.querySelector('input[name="cancion"]:checked');
    if (!elegida) return;
    const nombres = {};
    for (const j of JUGADORES) {
      nombres[j] = $(`nombre-${j}`).value.trim();
      Ritmo.guardar(`nombre_${j}`, nombres[j]);
    }
    Ritmo.guardar("offset_ms", Number(deslizador.value));
    $("error-lobby").textContent = "";
    boton.disabled = true;
    try {
      const respuesta = await Ritmo.emitir("empezar", {
        cancion_id: elegida.value, offset_ms: Number(deslizador.value), nombres,
      });
      if (!respuesta.ok) $("error-lobby").textContent = respuesta.error;
    } catch (_) {
      $("error-lobby").textContent = "La Raspberry no responde.";
    } finally {
      boton.disabled = false;
    }
  });

  $("btn-sonido").addEventListener("click", async () => {
    asegurarAudio();
    if (ctx) await ctx.resume();
    await programarAudioSeguro();
  });

  $("btn-abandonar").addEventListener("click", () => {
    Ritmo.emitir("cancelar").catch(() => aviso("La Raspberry no responde."));
  });

  $("btn-otra").addEventListener("click", () => mostrar("lobby"));
})();
