// Partido en tiempo real del modo carrera (templates/career/arcade.html).
// Vista cenital: campo de 105 x 68 m. Tu equipo ataca siempre hacia la derecha (DER). Llevas a un jugador de tu
// equipo; el resto (los tuyos y los rivales) los mueve una IA sencilla. Al acabar se mandan los goles
// al servidor (career_duels.desde_arcade), que los convierte en el resultado del partido.
(function () {
  'use strict';
  var DATOS = JSON.parse(document.getElementById('arcade-datos').textContent);
  var canvas = document.getElementById('arcade');
  var ctx = canvas.getContext('2d');
  var L = 105, W = 68, PORTERIA = 7.32, ESC = canvas.width / L;
  var DT = 1 / 60;
  var MIO = DATOS.mi_lado, DER = MIO;   // el equipo que ataca hacia la derecha
  var COLOR = { home: '#e0483e', away: '#3b7bd9' };

  // stat del motor (~95-175) -> 0..1
  function n01(v) { return Math.max(0, Math.min(1, ((v || 0) - 95) / 80)); }
  function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function rnd(a, b) { return a + Math.random() * (b - a); }
  // +1 si el elemento a gana al b (fuego > bosque > viento > montaña > fuego), -1 si pierde
  var GANA = { Fire: 'Forest', Forest: 'Wind', Wind: 'Mountain', Mountain: 'Fire' };
  function elem(a, b) { return GANA[a] === b ? 1 : GANA[b] === a ? -1 : 0; }

  // --- jugadores -------------------------------------------------------------------------------
  var jugadores = [];
  ['home', 'away'].forEach(function (lado) {
    DATOS.equipos[lado].jugadores.forEach(function (d) {
      var s = d.stats;
      // formación: y = 91 (portería propia) .. 14 (ataque); x = 10 (izquierda) .. 90 (derecha)
      var prof = (100 - d.y) / 100, ancho = d.x / 100;
      var bx = 2 + prof * 50, by = ancho * W;
      if (lado !== DER) { bx = L - bx; by = W - by; }
      var p = {
        id: d.id, nombre: d.nombre, lado: lado, linea: d.linea, gk: d.linea === 'GK', elemento: d.elemento,
        tiro: d.tiro, porteria: d.porteria, bx: bx, by: by, x: bx, y: by, vx: 0, vy: 0, dirx: lado === DER ? 1 : -1, diry: 0,
        vel: 6.2 + 2.6 * n01(s.agilidad), remate: n01((s.potencia + s.control) / 2), pase: n01((s.control + s.inteligencia) / 2),
        regate: n01((s.tecnica + s.agilidad) / 2), entrada: n01((s.presion + s.fisico) / 2), parada: n01((s.agilidad + s.fisico) / 2),
        energia: 1, aturdido: 0, amago: 0, cdEntrada: 0, img: null,
      };
      if (d.sprite) { p.img = new Image(); p.img.src = d.sprite; }
      jugadores.push(p);
    });
  });
  function equipo(lado) { return jugadores.filter(function (p) { return p.lado === lado; }); }
  function portero(lado) { return equipo(lado).find(function (p) { return p.gk; }) || equipo(lado)[0]; }
  function ataca(lado) { return lado === DER ? 1 : -1; }          // sentido de ataque en x
  function porteriaRival(lado) { return { x: lado === DER ? L : 0, y: W / 2 }; }

  // --- estado del partido ----------------------------------------------------------------------
  var balon = { x: L / 2, y: W / 2, vx: 0, vy: 0, dueno: null, ultimo: null, pasador: null, tiro: null, libre: 0 };
  var marcador = { home: 0, away: 0 }, goles = [];
  var supers = { home: DATOS.supertecnicas, away: DATOS.supertecnicas };
  var reloj = 0, duracion = 300, jugando = false, pausa = false, simulando = false, fin = false;
  // mirando: los dos equipos los lleva la IA y lo ves a 1× o 4×; "Saltar al campo" te da el mando
  var mirando = false, velocidad = 1;
  // para depurar desde la consola: __arcade() da el estado del partido
  window.__arcade = function () {
    return { reloj: reloj, pausa: pausa, mirando: mirando, jugando: jugando, yo: yo && { nombre: yo.nombre, x: yo.x, y: yo.y },
             conBalon: balon.dueno && balon.dueno.nombre, foco: document.hasFocus() };
  };
  var yo = null, mensaje = null, carga = null, teclas = {};
  var cartel = null;   // rótulo de supertécnica en pantalla

  function minuto() { return Math.min(90, Math.max(1, Math.ceil(reloj / duracion * 90))); }
  function decir(txt, seg, color) { mensaje = { txt: txt, t: seg || 1.6, color: color || '#fff' }; }

  function saque(lado) {
    jugadores.forEach(function (p) {
      p.x = p.bx; p.y = p.by; p.vx = p.vy = 0; p.aturdido = 0;
      // nadie en campo contrario en el saque
      if (p.lado === DER) p.x = Math.min(p.x, L / 2 - 1); else p.x = Math.max(p.x, L / 2 + 1);
    });
    var sacador = equipo(lado).filter(function (p) { return !p.gk; })
      .sort(function (a, b) { return Math.abs(a.bx - L / 2) - Math.abs(b.bx - L / 2); })[0];
    sacador.x = L / 2 - ataca(lado) * 0.6; sacador.y = W / 2;
    balon.x = L / 2; balon.y = W / 2; balon.vx = balon.vy = 0; balon.tiro = null;
    darBalon(sacador);
  }
  function darBalon(p) {
    if (balon.dueno && balon.dueno.lado === p.lado && balon.dueno !== p) balon.pasador = balon.dueno;
    balon.dueno = p; balon.ultimo = p; balon.tiro = null; balon.vx = balon.vy = 0;
  }
  function soltar(vx, vy) {
    var p = balon.dueno;
    balon.dueno = null; balon.vx = vx; balon.vy = vy; balon.libre = 0.25; balon.ultimo = p;
  }

  // --- acciones ----------------------------------------------------------------------------------
  function pasar(p, objetivo, alHueco) {
    if (!objetivo) return;
    var tx = objetivo.x, ty = objetivo.y;
    if (alHueco) { tx += ataca(p.lado) * 7; ty += objetivo.vy * 0.6; }
    var d = Math.hypot(tx - p.x, ty - p.y) || 1;
    var error = (1 - p.pase) * 0.12 + (alHueco ? 0.04 : 0);
    var ang = Math.atan2(ty - p.y, tx - p.x) + rnd(-error, error);
    var v = clamp(9 + d * 0.9, 12, 30);
    balon.pasador = p;
    soltar(Math.cos(ang) * v, Math.sin(ang) * v);
    objetivo.esperaPase = 1.2;
  }
  function chutar(p, fuerza, apunta, tecnica) {
    var g = porteriaRival(p.lado);
    var ty = g.y + (apunta || 0) * 2.9 + rnd(-0.6, 0.6);
    var error = (1 - p.remate) * 0.07 + fuerza * 0.05;
    if (tecnica) error = 0.01;
    var ang = Math.atan2(ty - p.y, g.x - p.x) + rnd(-error, error);
    var v = tecnica ? 36 : 16 + 16 * fuerza * (0.6 + 0.4 * p.remate);
    soltar(Math.cos(ang) * v, Math.sin(ang) * v);
    balon.tiro = { quien: p, fuerza: fuerza, tecnica: tecnica || null, decidido: false, probados: [] };
  }
  function companeroHacia(p, dx, dy) {
    var mejor = null, nota = -1e9;
    equipo(p.lado).forEach(function (c) {
      if (c === p || c.gk) return;
      var vx = c.x - p.x, vy = c.y - p.y, d = Math.hypot(vx, vy) || 1;
      if (d < 3 || d > 40) return;
      var cono = (vx * dx + vy * dy) / d;         // 1 = justo hacia donde miras
      var libre = Math.min.apply(null, equipo(rival(p.lado)).map(function (r) { return dist(r, c); }));
      var n = cono * 3 + Math.min(libre, 8) * 0.25 + (c.x - p.x) * ataca(p.lado) * 0.04 - d * 0.03;
      if (n > nota) { nota = n; mejor = c; }
    });
    return mejor;
  }
  function rival(lado) { return lado === 'home' ? 'away' : 'home'; }
  function entrar(def) {
    var due = balon.dueno;
    if (!due || due.lado === def.lado || def.cdEntrada > 0) return;
    def.cdEntrada = 0.9;
    if (dist(def, due) > 2.1) { def.aturdido = 0.35; return; }
    if (due.amago > 0) { def.aturdido = 0.7; decir(due.nombre + ' se va con un amago', 1); return; }
    var p = 0.42 + 0.4 * (def.entrada - due.regate) + 0.08 * elem(def.elemento, due.elemento);
    if (Math.random() < clamp(p, 0.12, 0.85)) {
      darBalon(def); due.aturdido = 0.6;
    } else {
      def.aturdido = 0.6;
    }
  }
  function usarSuper(p) {
    if (!p.tiro || supers[p.lado] <= 0) return false;
    if (Math.abs(porteriaRival(p.lado).x - p.x) > 34) return false;
    supers[p.lado] -= 1;
    cartel = { nombre: p.tiro, quien: p.nombre, t: 1.8, img: DATOS.rotulos[p.tiro] };
    chutar(p, 1, rnd(-1, 1), p.tiro);
    return true;
  }

  // --- portero ante un tiro: decide una vez cuando el balón llega -------------------------------
  function decidirTiro(gk) {
    var t = balon.tiro;
    t.decidido = true;
    var centro = Math.abs(balon.y - W / 2) / (PORTERIA / 2);   // 0 centro .. 1 palo
    var pSave = 0.38 + 0.42 * gk.parada - 0.28 * t.fuerza - 0.18 * centro - 0.1 * t.quien.remate
      + 0.06 * elem(gk.elemento, t.quien.elemento);
    if (t.tecnica) {
      // supertécnica: solo la para otra del portero (y no siempre)
      if (gk.porteria && supers[gk.lado] > 0 && Math.random() < (gk.lado === MIO ? 1 : 0.4)) {
        supers[gk.lado] -= 1;
        cartel = { nombre: gk.porteria, quien: gk.nombre, t: 1.6, img: DATOS.rotulos[gk.porteria] };
        pSave = 0.5 + 0.3 * (gk.parada - t.quien.remate) + 0.1 * elem(gk.elemento, t.quien.elemento);
      } else pSave = 0;
    }
    if (Math.random() < clamp(pSave, 0, 0.92)) {
      darBalon(gk);
      gk.retenido = 0.8;
      decir('¡Parada de ' + gk.nombre + '!', 1.2);
    }
  }

  function gol(ladoQueMarca) {
    var t = balon.tiro, autor = t && t.quien.lado === ladoQueMarca ? t.quien : (balon.ultimo && balon.ultimo.lado === ladoQueMarca ? balon.ultimo : null);
    autor = autor || equipo(ladoQueMarca).filter(function (p) { return !p.gk; })[0];
    var asist = balon.pasador && balon.pasador.lado === ladoQueMarca && balon.pasador !== autor ? balon.pasador : null;
    marcador[ladoQueMarca] += 1;
    goles.push({ lado: ladoQueMarca, id: autor.id, minuto: minuto(), asist: asist ? asist.id : null,
                 tec: t && t.tecnica && t.quien === autor ? t.tecnica : null });
    decir('¡GOOOL de ' + autor.nombre + '!', 2.2, ladoQueMarca === MIO ? '#7CFC00' : '#ff7a7a');
    balon.pasador = null;
    saque(rival(ladoQueMarca));
    if (!simulando) pausaCorta = 1.6 / velocidad;
  }
  var pausaCorta = 0;

  // --- IA --------------------------------------------------------------------------------------
  function objetivoForma(p, conBalon) {
    var a = ataca(p.lado);
    var desplaza = (balon.x - L / 2) * 0.55 + (conBalon ? 7 : -3) * a;
    var x = p.bx + desplaza, y = p.by + (balon.y - W / 2) * 0.28;
    if (p.gk) { x = p.lado === DER ? 1.5 : L - 1.5; y = clamp(balon.y, W / 2 - 3, W / 2 + 3); }
    return { x: clamp(x, 1, L - 1), y: clamp(y, 1, W - 1) };
  }
  function moverHacia(p, tx, ty, sprint, dt) {
    var dx = tx - p.x, dy = ty - p.y, d = Math.hypot(dx, dy);
    if (d < 0.15) { p.vx = p.vy = 0; return; }
    var v = p.vel * (sprint && p.energia > 0.1 ? 1.32 : 1) * (0.7 + 0.3 * p.energia) * (p === balon.dueno ? 0.9 : 1);
    v = Math.min(v, d / dt);
    p.vx = dx / d * v; p.vy = dy / d * v;
    p.dirx = dx / d; p.diry = dy / d;
    if (sprint) p.energia = Math.max(0, p.energia - 0.18 * dt);
  }
  function iaConBalon(p, dt) {
    var g = porteriaRival(p.lado), dGol = dist(p, g);
    var presion = equipo(rival(p.lado)).filter(function (r) { return dist(r, p) < 4.5 && (r.x - p.x) * ataca(p.lado) > -1; }).length;
    p.pensar = (p.pensar || rnd(0.3, 0.9)) - dt;
    if (p.retenido > 0) { p.retenido -= dt; moverHacia(p, p.x + ataca(p.lado) * 3, W / 2, false, dt); return; }
    if (p.gk) { pasar(p, companeroHacia(p, ataca(p.lado), 0), false); return; }
    if (dGol < 30 && p.tiro && supers[p.lado] > 0 && Math.random() < 0.004) { usarSuper(p); return; }
    if (dGol < 24 && (dGol < 15 || Math.random() < 0.02)) { chutar(p, rnd(0.55, 1), rnd(-1, 1)); return; }
    if (p.pensar <= 0) {
      p.pensar = rnd(0.5, 1.3);
      if (presion >= 1 && Math.random() < 0.65) { pasar(p, companeroHacia(p, ataca(p.lado), rnd(-0.5, 0.5)), Math.random() < 0.3); return; }
      if (presion >= 1 && Math.random() < 0.3) p.amago = 0.5;
    }
    var ty = p.y + (W / 2 - p.y) * 0.25;
    moverHacia(p, p.x + ataca(p.lado) * 5, ty, dGol > 30 && presion === 0, dt);
  }
  function iaSinBalon(p, dt, perseguidores) {
    var due = balon.dueno;
    if (p.esperaPase > 0 && !due) { moverHacia(p, balon.x, balon.y, true, dt); return; }
    if (perseguidores.indexOf(p) >= 0) {
      var tx = due ? due.x - ataca(p.lado) * 0.8 : balon.x + balon.vx * 0.25, ty = due ? due.y : balon.y + balon.vy * 0.25;
      moverHacia(p, tx, ty, true, dt);
      if (due && due.lado !== p.lado && dist(p, due) < 1.8 && Math.random() < 0.06) entrar(p);
      return;
    }
    var o = objetivoForma(p, due && due.lado === p.lado);
    moverHacia(p, o.x, o.y, false, dt);
  }

  // --- control humano ----------------------------------------------------------------------------
  function elegirYo(forzar) {
    var mios = equipo(MIO).filter(function (p) { return !p.gk; });
    if (balon.dueno && balon.dueno.lado === MIO) { yo = balon.dueno; return; }
    if (forzar || !yo || (balon.dueno && dist(yo, balon) > 14)) {
      yo = mios.sort(function (a, b) { return dist(a, balon) - dist(b, balon); })[0];
    }
  }
  function entradaHumana(dt) {
    var dx = (teclas.d || teclas.arrowright ? 1 : 0) - (teclas.a || teclas.arrowleft ? 1 : 0);
    var dy = (teclas.s || teclas.arrowdown ? 1 : 0) - (teclas.w || teclas.arrowup ? 1 : 0);
    if (dx || dy) {
      var n = Math.hypot(dx, dy);
      moverHacia(yo, yo.x + dx / n * 5, yo.y + dy / n * 5, teclas.shift, dt);
    } else { yo.vx = yo.vy = 0; }
    if (carga !== null) carga = Math.min(1, carga + dt);
  }

  // --- bucle -----------------------------------------------------------------------------------
  function paso(dt) {
    if (pausaCorta > 0) { pausaCorta -= dt; return; }
    reloj += dt;
    if (cartel) cartel.t -= dt;
    if (mensaje) { mensaje.t -= dt; if (mensaje.t <= 0) mensaje = null; }
    if (!simulando && !mirando) elegirYo(false);
    // quién va a por el balón: el más cercano de cada equipo (+1 si el rival lo tiene en tu campo)
    var perseguidores = [];
    ['home', 'away'].forEach(function (lado) {
      if (balon.dueno && balon.dueno.lado === lado) return;
      var orden = equipo(lado).filter(function (p) { return !p.gk; })
        .sort(function (a, b) { return dist(a, balon) - dist(b, balon); });
      perseguidores.push(orden[0]);
      if (balon.dueno && (balon.x - L / 2) * ataca(lado) < 0) perseguidores.push(orden[1]);
    });
    jugadores.forEach(function (p) {
      p.aturdido = Math.max(0, p.aturdido - dt); p.amago = Math.max(0, p.amago - dt);
      p.cdEntrada = Math.max(0, p.cdEntrada - dt); p.esperaPase = Math.max(0, (p.esperaPase || 0) - dt);
      p.energia = Math.min(1, p.energia + 0.05 * dt);
      if (p.aturdido > 0) { p.vx *= 0.8; p.vy *= 0.8; }
      else if (p === yo && !simulando && !mirando) entradaHumana(dt);
      else if (p === balon.dueno) iaConBalon(p, dt);
      else iaSinBalon(p, dt, perseguidores);
      p.x = clamp(p.x + p.vx * dt, 0.5, L - 0.5); p.y = clamp(p.y + p.vy * dt, 0.5, W - 0.5);
    });
    // balón
    if (balon.dueno) {
      var d = balon.dueno;
      balon.x = d.x + d.dirx * 0.9; balon.y = d.y + d.diry * 0.9;
    } else {
      balon.x += balon.vx * dt; balon.y += balon.vy * dt;
      var roce = Math.pow(balon.tiro && !balon.tiro.decidido ? 0.8 : 0.55, dt);   // los tiros frenan menos
      balon.vx *= roce; balon.vy *= roce;
      balon.libre = Math.max(0, balon.libre - dt);
      // tiro a puerta: el portero decide cuando llega
      var t = balon.tiro;
      if (t && !t.decidido) {
        var gk = portero(rival(t.quien.lado));
        if (Math.abs(balon.x - gk.x) < 2.5) decidirTiro(gk);
      }
      // ¿gol o fuera?
      if (balon.x <= 0 || balon.x >= L) {
        var ladoGol = balon.x >= L ? DER : rival(DER);     // la portería derecha la defiende el rival
        if (Math.abs(balon.y - W / 2) <= PORTERIA / 2) { gol(ladoGol); return; }
        saqueDePuerta(balon.x >= L ? rival(DER) : DER);
        return;
      }
      if (balon.y <= 0 || balon.y >= W) { banda(); return; }
      if (balon.libre <= 0 && !balon.dueno) {
        var cerca = jugadores.filter(function (p) { return p.aturdido <= 0 && dist(p, balon) < 1.3; })
          .sort(function (a, b) { return dist(a, balon) - dist(b, balon); });
        if (t && !t.decidido) {
          // tiro en juego: cada defensor que pasa cerca tiene UNA oportunidad de bloquearlo
          cerca.forEach(function (p) {
            if (p.gk || p.lado === t.quien.lado || t.probados.indexOf(p) >= 0 || balon.dueno) return;
            t.probados.push(p);
            if (Math.random() < 0.1 + 0.18 * p.entrada) { darBalon(p); decir('¡Bloqueo de ' + p.nombre + '!', 1); }
          });
        } else if (cerca[0]) {
          var rapido = Math.hypot(balon.vx, balon.vy) > 22;   // pase fuerte: más difícil de cortar
          if (!rapido || cerca[0].lado === (balon.ultimo && balon.ultimo.lado) || Math.random() < 0.1 + 0.25 * cerca[0].entrada) darBalon(cerca[0]);
        }
      }
    }
    if (reloj >= duracion) terminar();
  }
  function saqueDePuerta(lado) { var gk = portero(lado); gk.x = gk.bx; gk.y = W / 2; darBalon(gk); gk.retenido = 0.6; }
  function banda() {
    var lado = balon.ultimo ? rival(balon.ultimo.lado) : 'home';
    balon.y = clamp(balon.y, 1, W - 1); balon.vx = balon.vy = 0;
    var p = equipo(lado).filter(function (q) { return !q.gk; }).sort(function (a, b) { return dist(a, balon) - dist(b, balon); })[0];
    p.x = balon.x; p.y = balon.y; darBalon(p);
  }

  // --- dibujo ----------------------------------------------------------------------------------
  function X(x) { return x * ESC; }
  function dibujar() {
    ctx.fillStyle = '#2f8f46'; ctx.fillRect(0, 0, canvas.width, canvas.height);
    for (var i = 0; i < 10; i += 2) { ctx.fillStyle = '#2a8540'; ctx.fillRect(X(i * L / 10), 0, X(L / 10), canvas.height); }
    ctx.strokeStyle = 'rgba(255,255,255,.75)'; ctx.lineWidth = 2;
    ctx.strokeRect(X(0.3), X(0.3), X(L - 0.6), X(W - 0.6));
    ctx.beginPath(); ctx.moveTo(X(L / 2), 0); ctx.lineTo(X(L / 2), canvas.height); ctx.stroke();
    ctx.beginPath(); ctx.arc(X(L / 2), X(W / 2), X(9.15), 0, Math.PI * 2); ctx.stroke();
    [0, L].forEach(function (gx) {
      var s = gx ? -1 : 1;
      ctx.strokeRect(X(gx === 0 ? 0 : L - 16.5), X(W / 2 - 20.15), X(16.5), X(40.3));
      ctx.strokeRect(X(gx === 0 ? 0 : L - 5.5), X(W / 2 - 9.15), X(5.5), X(18.3));
      ctx.fillStyle = 'rgba(255,255,255,.9)';
      ctx.fillRect(X(gx === 0 ? -0.2 : L - 0.6), X(W / 2 - PORTERIA / 2), X(0.8), X(PORTERIA));
      void s;
    });
    jugadores.forEach(function (p) {
      var r = X(1.25);
      // base del color del equipo (portero con borde dorado) y el sprite encima
      ctx.beginPath(); ctx.ellipse(X(p.x), X(p.y) + r * 0.55, r * 1.25, r * 0.6, 0, 0, Math.PI * 2);
      ctx.fillStyle = COLOR[p.lado]; ctx.fill();
      ctx.lineWidth = p.gk ? 3 : 1.5; ctx.strokeStyle = p.gk ? '#ffd24a' : 'rgba(0,0,0,.5)'; ctx.stroke();
      if (p.img && p.img.complete && p.img.naturalWidth) ctx.drawImage(p.img, X(p.x) - r * 1.2, X(p.y) - r * 1.7, r * 2.4, r * 2.4);
      else { ctx.beginPath(); ctx.arc(X(p.x), X(p.y), r * 0.8, 0, Math.PI * 2); ctx.fillStyle = COLOR[p.lado]; ctx.fill(); }
      if (p === yo && !simulando && !mirando) {
        ctx.strokeStyle = '#ffe14d'; ctx.lineWidth = 3;
        ctx.beginPath(); ctx.arc(X(p.x), X(p.y), r + 5, 0, Math.PI * 2); ctx.stroke();
      }
      if (p === yo || p === balon.dueno) {
        ctx.font = 'bold 13px system-ui'; ctx.textAlign = 'center'; ctx.fillStyle = '#fff';
        ctx.strokeStyle = 'rgba(0,0,0,.7)'; ctx.lineWidth = 3;
        ctx.strokeText(p.nombre, X(p.x), X(p.y) - r - 14); ctx.fillText(p.nombre, X(p.x), X(p.y) - r - 14);
      }
    });
    ctx.beginPath(); ctx.arc(X(balon.x), X(balon.y), X(0.55), 0, Math.PI * 2);
    ctx.fillStyle = '#fff'; ctx.fill(); ctx.strokeStyle = '#111'; ctx.lineWidth = 1.5; ctx.stroke();
    // marcador
    ctx.fillStyle = 'rgba(0,0,0,.6)'; ctx.fillRect(X(L / 2) - 230, 8, 460, 34);
    ctx.font = 'bold 18px system-ui'; ctx.textAlign = 'center'; ctx.fillStyle = '#fff';
    ctx.fillText(DATOS.equipos.home.nombre + '  ' + marcador.home + ' - ' + marcador.away + '  ' + DATOS.equipos.away.nombre
      + '   ' + minuto() + "'", X(L / 2), 31);
    // tu jugador: energía, carga del tiro y supertécnicas
    if (yo && !simulando && !mirando) {
      ctx.fillStyle = 'rgba(0,0,0,.55)'; ctx.fillRect(10, canvas.height - 46, 330, 36);
      ctx.fillStyle = '#ddd'; ctx.font = '12px system-ui'; ctx.textAlign = 'left';
      ctx.fillText('Energía', 18, canvas.height - 30);
      ctx.fillStyle = '#7CFC00'; ctx.fillRect(70, canvas.height - 40, 100 * yo.energia, 10);
      ctx.fillStyle = '#ddd'; ctx.fillText('✨ ' + supers[MIO] + '/' + DATOS.supertecnicas + (yo.tiro ? ' · ' + yo.tiro : ''), 180, canvas.height - 30);
      if (carga !== null) { ctx.fillStyle = '#ffb02e'; ctx.fillRect(70, canvas.height - 24, 100 * carga, 8); ctx.fillStyle = '#ddd'; ctx.fillText('Tiro', 18, canvas.height - 16); }
    }
    if (cartel && cartel.t > 0) {
      ctx.fillStyle = 'rgba(0,0,0,.55)'; ctx.fillRect(0, X(W / 2) - 60, canvas.width, 120);
      if (cartel.img && cartel.imgEl === undefined) { cartel.imgEl = new Image(); cartel.imgEl.src = cartel.img; }
      if (cartel.imgEl && cartel.imgEl.complete && cartel.imgEl.naturalWidth) {
        var w = Math.min(520, cartel.imgEl.naturalWidth), h = w * cartel.imgEl.naturalHeight / cartel.imgEl.naturalWidth;
        ctx.drawImage(cartel.imgEl, X(L / 2) - w / 2, X(W / 2) - h / 2 - 10, w, h);
      } else {
        ctx.font = 'bold 40px system-ui'; ctx.textAlign = 'center'; ctx.fillStyle = '#ffd24a'; ctx.fillText('✨ ' + cartel.nombre, X(L / 2), X(W / 2));
      }
      ctx.font = '16px system-ui'; ctx.fillStyle = '#fff'; ctx.textAlign = 'center'; ctx.fillText(cartel.quien, X(L / 2), X(W / 2) + 48);
    }
    if (mensaje) {
      ctx.font = 'bold 30px system-ui'; ctx.textAlign = 'center'; ctx.lineWidth = 4; ctx.strokeStyle = 'rgba(0,0,0,.8)';
      ctx.strokeText(mensaje.txt, X(L / 2), 90); ctx.fillStyle = mensaje.color; ctx.fillText(mensaje.txt, X(L / 2), 90);
    }
    if (mirando && !simulando) {
      ctx.font = 'bold 14px system-ui'; ctx.textAlign = 'left'; ctx.fillStyle = 'rgba(0,0,0,.55)';
      ctx.fillRect(10, canvas.height - 36, 300, 26); ctx.fillStyle = '#fff';
      ctx.fillText('👀 Viendo el partido a ' + velocidad + '× · pulsa "Saltar al campo"', 18, canvas.height - 18);
    }
    var sinFoco = jugando && !simulando && !mirando && !document.hasFocus();
    if (pausa || sinFoco) {
      ctx.fillStyle = 'rgba(0,0,0,.5)'; ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.font = 'bold 36px system-ui'; ctx.fillStyle = '#fff'; ctx.textAlign = 'center';
      ctx.fillText(pausa ? 'PAUSA' : 'Haz clic en el campo para jugar', X(L / 2), X(W / 2));
      ctx.font = '18px system-ui';
      ctx.fillText(pausa ? 'Pulsa P o haz clic en el campo para seguir' : 'El teclado está en otra ventana', X(L / 2), X(W / 2) + 34);
    }
  }

  var ultimo = null, acumulado = 0;
  function bucle(ahora) {
    if (fin) return;
    if (ultimo === null) ultimo = ahora;
    // con pocos fotogramas (navegadores lentos) se recupera hasta medio segundo por fotograma
    acumulado = Math.min(0.5, acumulado + (ahora - ultimo) / 1000); ultimo = ahora;
    while (acumulado >= DT) {
      for (var v = 0; v < velocidad && jugando && !pausa && !fin; v++) paso(DT);
      acumulado -= DT; if (fin) return;
    }
    dibujar();
    requestAnimationFrame(bucle);
  }

  function terminar() {
    if (fin) return;
    fin = true; jugando = false;
    dibujar();
    decir('¡Final del partido!', 5);
    dibujar();
    document.getElementById('arcade-goles').value = JSON.stringify(goles);
    setTimeout(function () { document.getElementById('arcade-form').submit(); }, 1500);
  }
  // simular el resto: los dos equipos con IA y a toda velocidad, sin pintar
  function simularResto() {
    if (fin) return;
    simulando = true; jugando = true; pausa = false; yo = null; carga = null; velocidad = 1;
    (function tanda() {
      for (var i = 0; i < 4000 && !fin; i++) paso(DT);
      dibujar();
      if (!fin) setTimeout(tanda, 0);
    })();
  }

  // --- teclado ---------------------------------------------------------------------------------
  var JUEGO = ['w', 'a', 's', 'd', 'arrowup', 'arrowdown', 'arrowleft', 'arrowright', ' ', 'shift', 'q', 'f', 'e', 'z', 'r', 'p'];
  document.addEventListener('keydown', function (e) {
    var k = e.key.toLowerCase();
    if (!jugando || simulando || JUEGO.indexOf(k) < 0) return;
    if (mirando && k !== 'p') return;
    e.preventDefault();
    if (e.repeat && k !== ' ') return;
    teclas[k] = true;
    if (k === 'p') { pausa = !pausa; return; }
    if (pausa || pausaCorta > 0 || !yo) return;
    var tengo = balon.dueno === yo;
    if (k === ' ' && tengo && carga === null) carga = 0;
    else if (k === ' ' && !tengo) entrar(yo);
    else if (k === 'q' && tengo) pasar(yo, companeroHacia(yo, yo.dirx, yo.diry), false);
    else if (k === 'f' && tengo) pasar(yo, companeroHacia(yo, yo.dirx, yo.diry), true);
    else if (k === 'e' && tengo) yo.amago = 0.6;
    else if (k === 'z' && tengo) { if (!usarSuper(yo)) decir(yo.tiro ? 'Acércate al área (o no te quedan)' : yo.nombre + ' no tiene supertécnica de tiro', 1.2); }
    else if (k === 'r') elegirYo(true);
  });
  document.addEventListener('keyup', function (e) {
    var k = e.key.toLowerCase();
    if (jugando && k === ' ') e.preventDefault();   // que Espacio no "pulse" el botón que tenga el foco
    teclas[k] = false;
    if (k === ' ' && carga !== null && yo && balon.dueno === yo && !simulando) {
      var apunta = (teclas.s || teclas.arrowdown ? 1 : 0) - (teclas.w || teclas.arrowup ? 1 : 0);
      chutar(yo, Math.max(0.2, carga), apunta || rnd(-0.5, 0.5));  // W arriba, S abajo (en pantalla)
    }
    if (k === ' ') carga = null;
  });

  var btnVer = document.getElementById('arcade-ver'), btnSalto = document.getElementById('arcade-salto'),
      btnVel = document.getElementById('arcade-vel');
  function botones() {
    btnSalto.textContent = mirando ? '🎮 Saltar al campo' : '👀 Dejárselo a la IA';
    btnVel.hidden = !mirando;
    btnVel.textContent = 'Velocidad ' + velocidad + '×';
  }
  function empezar(viendo) {
    var m = document.querySelector('input[name=duracion]:checked');
    duracion = (m ? +m.value : 5) * 60;
    document.getElementById('arcade-start').hidden = true;
    document.querySelector('.arcade-bar').hidden = false;
    mirando = viendo; velocidad = 1; botones();
    saque(MIO); jugando = true; canvas.focus();
  }
  document.getElementById('arcade-go').addEventListener('click', function () { empezar(false); });
  btnVer.addEventListener('click', function () { empezar(true); });
  btnSalto.addEventListener('click', function () {
    if (!jugando || simulando) return;
    mirando = !mirando; velocidad = 1; yo = null; carga = null; teclas = {};
    if (!mirando) { elegirYo(true); decir('¡Saltas al campo!', 1.2, '#ffe14d'); }
    botones(); canvas.focus();
  });
  btnVel.addEventListener('click', function () { velocidad = velocidad === 1 ? 4 : 1; botones(); canvas.focus(); });
  document.getElementById('arcade-pause').addEventListener('click', function () { if (jugando) pausa = !pausa; canvas.focus(); });
  document.getElementById('arcade-sim').addEventListener('click', function () {
    if (!jugando) { saque(MIO); duracion = 300; document.getElementById('arcade-start').hidden = true; }
    simularResto();
  });
  // clic en el campo: le da el teclado al juego y quita la pausa
  canvas.addEventListener('click', function () { canvas.focus(); if (jugando && pausa) pausa = false; });
  window.addEventListener('blur', function () { if (jugando && !simulando && !mirando) pausa = true; teclas = {}; });
  requestAnimationFrame(bucle);
})();
