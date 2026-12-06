// Código compartido por todas las páginas: conexión Socket.IO y reloj común con la Pi.
"use strict";

const Ritmo = (() => {
  // WebSocket primero: las peticiones HTTP normales tienen demasiada latencia para un juego de ritmo.
  const socket = io({ transports: ["websocket", "polling"] });

  // El servidor usa time.monotonic() de la Pi y el navegador performance.now(): son relojes
  // distintos. desfase convierte uno en otro:  hora_servidor = hora_local + desfase  (en segundos).
  let desfase = 0;
  let rttMinimo = Infinity;

  const ahoraLocal = () => performance.now() / 1000;

  function emitir(evento, datos = {}, plazoMs = 3000) {
    return new Promise((resolver, rechazar) => {
      socket.timeout(plazoMs).emit(evento, datos, (error, respuesta) =>
        error ? rechazar(error) : resolver(respuesta));
    });
  }

  // Como NTP: se pide la hora varias veces y nos quedamos con la muestra de menor ida y vuelta,
  // suponiendo que la respuesta tardó la mitad del viaje en volver.
  async function sincronizarReloj(muestras = 8) {
    let mejor = null;
    for (let i = 0; i < muestras; i++) {
      const t0 = ahoraLocal();
      const { t_servidor } = await emitir("sincronizar");
      const t1 = ahoraLocal();
      const rtt = t1 - t0;
      if (!mejor || rtt < mejor.rtt) mejor = { rtt, desfase: t_servidor - (t0 + t1) / 2 };
    }
    desfase = mejor.desfase;
    rttMinimo = mejor.rtt;
    return { desfase, rttMs: rttMinimo * 1000 };
  }

  const ahoraServidor = () => ahoraLocal() + desfase;
  const aHoraLocal = (tServidor) => tServidor - desfase;

  // Indicador de conexión de la cabecera.
  const indicador = document.getElementById("conexion");
  function marcarConexion(estado, texto) {
    if (!indicador) return;
    indicador.dataset.estado = estado;
    indicador.textContent = texto;
  }
  socket.on("connect", () => marcarConexion("ok", "Conectado"));
  socket.on("disconnect", () => marcarConexion("caido", "Reconectando…"));
  socket.on("servidor_cerrando", () => marcarConexion("caido", "Servidor apagado"));

  function guardar(clave, valor) {
    try { localStorage.setItem(clave, JSON.stringify(valor)); } catch (_) { /* modo privado */ }
  }
  function leer(clave, porDefecto) {
    try {
      const valor = localStorage.getItem(clave);
      return valor === null ? porDefecto : JSON.parse(valor);
    } catch (_) {
      return porDefecto;
    }
  }

  return { socket, emitir, sincronizarReloj, ahoraLocal, ahoraServidor, aHoraLocal,
           rtt: () => rttMinimo, guardar, leer };
})();
