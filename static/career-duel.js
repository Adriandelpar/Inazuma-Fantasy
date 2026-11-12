// Barra de precisión de los duelos (templates/career/live.html).
// El marcador va y viene por la barra; al pulsar una jugada se para y se envía dónde quedó (0-1).
// El servidor (career_duels.elegir) decide con eso; sin este script elige un punto al azar.
(function () {
  var form = document.getElementById('duel-form');
  if (!form) return;
  var VUELTA_MS = 950;                       // lo que tarda en cruzar la barra
  var marcadores = form.querySelectorAll('.duel-marker');
  var botones = form.querySelectorAll('.duel-bar-btn');
  var fase = Math.random() * 2;              // cada duelo empieza en un punto distinto
  var inicio = performance.now();
  var pos = 0, parado = false;

  function paso(ahora) {
    if (parado) return;
    var t = ((ahora - inicio) / VUELTA_MS + fase) % 2;
    pos = t < 1 ? t : 2 - t;                 // onda triangular: ida y vuelta
    for (var i = 0; i < marcadores.length; i++) marcadores[i].style.left = (pos * 100) + '%';
    requestAnimationFrame(paso);
  }
  requestAnimationFrame(paso);

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    if (parado) return;                      // un solo intento por duelo
    var boton = e.submitter;
    if (!boton || boton.disabled) return;
    parado = true;
    document.getElementById('duel-pos').value = pos.toFixed(4);
    var elegido = document.getElementById('duel-eleccion');
    elegido.name = 'eleccion';
    elegido.value = boton.value;
    boton.classList.add('duel-chosen');
    for (var i = 0; i < botones.length; i++) botones[i].disabled = true;
    setTimeout(function () { form.submit(); }, 450);   // un momento para ver dónde quedó
  });

  document.addEventListener('keydown', function (e) {
    var n = '123'.indexOf(e.key);
    if (n >= 0 && botones[n] && !botones[n].disabled && !parado) { e.preventDefault(); form.requestSubmit(botones[n]); }
  });
})();
