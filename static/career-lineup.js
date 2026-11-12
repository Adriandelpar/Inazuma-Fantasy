// Campo interactivo de la alineación del modo carrera (templates/career/lineup.html).
// Los datos (huecos con su sitio en el campo, jugadores y su media en cada hueco) los calcula
// el servidor; aquí solo se pinta y se intercambian jugadores. Al guardar se envían los
// inputs ocultos slot_0..slot_10 del formulario.
document.addEventListener('DOMContentLoaded', function () {
  var datosEl = document.getElementById('career-lineup-data');
  var campo = document.getElementById('career-pitch');
  var banquillo = document.getElementById('career-bench');
  var form = document.getElementById('career-lineup-form');
  if (!datosEl || !campo || !banquillo || !form) return;

  var datos = JSON.parse(datosEl.textContent);
  var huecos = datos.huecos;
  var porId = {};
  datos.jugadores.forEach(function (j) { porId[j.id] = j; });
  var once = datos.once.slice();
  var seleccionado = null;   // {tipo: 'hueco', i} o {tipo: 'banco', id}
  var mediaEl = document.getElementById('career-media-once');
  var avisoEl = document.getElementById('career-lineup-dirty');

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // Color del número según lo que pierde fuera de su sitio
  function claseMedia(j, i) {
    var perdida = j.media - j.en_hueco[i];
    if (perdida <= 0) return 'cl-ok';
    if (perdida <= 3) return 'cl-meh';
    return 'cl-mal';
  }

  function ficha(j, etiqueta, numero, clase, titulo) {
    var extra = '';
    if (j.lesion) extra += '<span class="cl-baja" title="Lesionado ' + j.lesion + ' jornadas">🚑</span>';
    else if (j.sancion) extra += '<span class="cl-baja" title="Sancionado">🟥</span>';
    if (j.forma) extra += '<span class="cl-forma ' + (j.forma > 0 ? 'career-up' : 'career-down') + '" title="Forma ' +
      (j.forma > 0 ? '+' : '') + j.forma + '">' + (j.forma > 0 ? '▲' : '▼') + Math.abs(j.forma) + '</span>';
    return '<span class="cl-etiqueta">' + esc(etiqueta) + '</span>' +
      '<span class="pitch-player-badge">' +
      (j.sprite ? '<img src="' + esc(j.sprite) + '" alt="" draggable="false">' : '<span class="pitch-player-placeholder">⚽</span>') +
      '</span>' +
      '<span class="cl-media ' + clase + '">' + numero + '</span>' + extra +
      '<span class="pitch-player-name">' + esc(j.nombre.split(' ')[0]) + '</span>';
  }

  function pintar() {
    campo.querySelectorAll('.cl-ficha').forEach(function (n) { n.remove(); });
    huecos.forEach(function (h, i) {
      var j = porId[once[i]];
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'cl-ficha pitch-player cl-' + h.linea.toLowerCase();
      b.style.left = h.x + '%';
      b.style.top = h.y + '%';
      b.dataset.tipo = 'hueco';
      b.dataset.i = i;
      b.title = h.rol + ': ' + j.nombre + ' (' + j.rol + (j.roles.length ? '/' + j.roles.join('/') : '') + ' ' + j.media + ', ' + j.en_hueco[i] + ' aquí)';
      b.setAttribute('aria-label', h.codigo + ', ' + h.rol + ': ' + j.nombre + ', media ' + j.en_hueco[i] + ' en este puesto');
      b.innerHTML = ficha(j, h.codigo, j.en_hueco[i], claseMedia(j, i));
      if (seleccionado && seleccionado.tipo === 'hueco' && seleccionado.i === i) b.classList.add('is-sel');
      campo.appendChild(b);
    });

    banquillo.innerHTML = '';
    datos.jugadores.forEach(function (j) {
      if (once.indexOf(j.id) !== -1) return;
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'cl-ficha cl-banco pitch-player cl-' + j.linea.toLowerCase();
      b.dataset.tipo = 'banco';
      b.dataset.id = j.id;
      b.title = j.nombre + ' (' + j.rol + (j.roles.length ? '/' + j.roles.join('/') : '') + ' ' + j.media + ')';
      b.setAttribute('aria-label', 'Suplente: ' + j.nombre + ', ' + j.rol + ', media ' + j.media);
      b.innerHTML = ficha(j, j.rol, j.media, 'cl-ok');
      if (seleccionado && seleccionado.tipo === 'banco' && seleccionado.id === j.id) b.classList.add('is-sel');
      banquillo.appendChild(b);
    });

    var suma = 0;
    once.forEach(function (id, i) { suma += porId[id].en_hueco[i]; });
    if (mediaEl) mediaEl.textContent = (Math.round(suma / once.length * 10) / 10).toString();
    once.forEach(function (id, i) {
      var input = form.querySelector('input[name="slot_' + i + '"]');
      if (input) input.value = id;
    });
  }

  function destinoDe(el) {
    var f = el && el.closest ? el.closest('.cl-ficha') : null;
    if (!f) return null;
    return f.dataset.tipo === 'hueco' ? { tipo: 'hueco', i: +f.dataset.i } : { tipo: 'banco', id: +f.dataset.id };
  }

  function intercambiar(a, b) {
    if (!a || !b) return;
    if (a.tipo === 'banco' && b.tipo === 'banco') return;
    if (a.tipo === 'banco') { var t = a; a = b; b = t; }   // a siempre es un hueco
    if (b.tipo === 'hueco') {
      if (a.i === b.i) return;
      var x = once[a.i]; once[a.i] = once[b.i]; once[b.i] = x;
    } else {
      once[a.i] = b.id;
    }
    if (avisoEl) avisoEl.hidden = false;
    pintar();
  }

  function tocar(d) {
    if (!seleccionado) { seleccionado = d; pintar(); return; }
    var mismo = seleccionado.tipo === d.tipo && (d.tipo === 'hueco' ? seleccionado.i === d.i : seleccionado.id === d.id);
    if (mismo) { seleccionado = null; pintar(); return; }
    if (seleccionado.tipo === 'banco' && d.tipo === 'banco') { seleccionado = d; pintar(); return; }
    var origen = seleccionado;
    seleccionado = null;
    intercambiar(origen, d);
  }

  // Arrastrar: pointer events (ratón y dedo). Si apenas se mueve, cuenta como un toque.
  var arrastre = null;
  function inicio(e) {
    var d = destinoDe(e.target);
    if (!d || e.button > 0) return;
    arrastre = { origen: d, el: e.target.closest('.cl-ficha'), x: e.clientX, y: e.clientY, fantasma: null };
  }
  function mover(e) {
    if (!arrastre) return;
    if (!arrastre.fantasma) {
      if (Math.abs(e.clientX - arrastre.x) + Math.abs(e.clientY - arrastre.y) < 8) return;
      arrastre.fantasma = arrastre.el.cloneNode(true);
      arrastre.fantasma.classList.add('cl-fantasma');
      document.body.appendChild(arrastre.fantasma);
      arrastre.el.classList.add('cl-origen');
    }
    e.preventDefault();
    arrastre.fantasma.style.left = e.clientX + 'px';
    arrastre.fantasma.style.top = e.clientY + 'px';
    document.querySelectorAll('.cl-ficha.is-over').forEach(function (n) { n.classList.remove('is-over'); });
    arrastre.fantasma.hidden = true;
    var bajo = document.elementFromPoint(e.clientX, e.clientY);
    arrastre.fantasma.hidden = false;
    var f = bajo && bajo.closest ? bajo.closest('.cl-ficha') : null;
    if (f && f !== arrastre.el) f.classList.add('is-over');
  }
  function fin(e) {
    if (!arrastre) return;
    var a = arrastre;
    arrastre = null;
    if (!a.fantasma) { tocar(a.origen); return; }
    a.fantasma.remove();
    a.el.classList.remove('cl-origen');
    document.querySelectorAll('.cl-ficha.is-over').forEach(function (n) { n.classList.remove('is-over'); });
    var bajo = document.elementFromPoint(e.clientX, e.clientY);
    seleccionado = null;
    intercambiar(a.origen, destinoDe(bajo));
    if (!destinoDe(bajo)) pintar();
  }
  function cancelar() {
    if (arrastre && arrastre.fantasma) {
      arrastre.fantasma.remove();
      arrastre.el.classList.remove('cl-origen');
    }
    arrastre = null;
  }

  [campo, banquillo].forEach(function (zona) {
    zona.addEventListener('pointerdown', inicio);
    // teclado: Enter/Espacio disparan click en el botón; los toques los gestiona pointerup
    zona.addEventListener('click', function (e) {
      if (e.detail === 0) { var d = destinoDe(e.target); if (d) tocar(d); }
    });
  });
  document.addEventListener('pointermove', mover, { passive: false });
  document.addEventListener('pointerup', fin);
  document.addEventListener('pointercancel', cancelar);

  // Avisar si se va de la página con cambios sin guardar
  var enviando = false;
  form.addEventListener('submit', function () { enviando = true; });
  window.addEventListener('beforeunload', function (e) {
    if (!enviando && avisoEl && !avisoEl.hidden) { e.preventDefault(); e.returnValue = ''; }
  });

  pintar();
});
