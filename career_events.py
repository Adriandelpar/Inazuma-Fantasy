"""
career_events.py — Moral y bandeja del vestuario: entre jornadas tus jugadores te piden cosas.

Moral (career_players.moral, -3..+3, solo en tu club): suma a la media en los partidos (career.al_motor).
Tras cada jornada de liga (tras_jornada):
  - Cuenta las jornadas seguidas sin jugar (sin_jugar) y vigila los minutos prometidos (promesa).
  - Puede abrir UN evento nuevo (como mucho ABIERTOS a la vez):
      minutos    un jugador bueno lleva SIN_JUGAR_QUEJA jornadas sin jugar: prometer minutos / venderlo / que espere
      renovacion una de tus 3 estrellas acaba contrato el año que viene y quiere renovar ya
      subida     ha subido mucho de media esta temporada y pide más sueldo
      crisis     3 derrotas seguidas: charla / día libre
  - Los eventos sin contestar en CADUCA jornadas se cierran solos con la peor opción.
"""
import random

ABIERTOS = 2
CADUCA = 3
SIN_JUGAR_QUEJA = 4
PROMESA_JORNADAS = 5
PROB_EVENTO = 0.2           # por jornada, si hay alguno posible
PROB_VUELVE_MORAL = 0.15    # la moral vuelve poco a poco a 0

# kind -> {opción: texto del botón}
OPCIONES = {
    "minutos": {"prometer": f"Prometerle minutos ({PROMESA_JORNADAS} jornadas)", "vender": "Ponerle en venta",
                "esperar": "Que espere su momento"},
    "renovacion": {"renovar": "Renovar 3 temporadas (+25 % de sueldo)", "esperar": "Más adelante"},
    "subida": {"subir": "Subirle un 20 %", "no": "No"},
    "crisis": {"charla": "Charla motivadora", "libre": "Día libre (descansan, la directiva no lo ve bien)"},
}
PEOR = {"minutos": "esperar", "renovacion": "esperar", "subida": "no", "crisis": "charla"}


def _moral(conn, ids, cambio):
    conn.executemany("UPDATE career_players SET moral = MAX(-3, MIN(3, moral + ?)) WHERE id = ?",
                     [(cambio, i) for i in ids])


def abiertos(conn, career_id):
    return [dict(r, opciones=OPCIONES.get(r["kind"], {})) for r in conn.execute(
        "SELECT * FROM career_events WHERE career_id = ? AND status = 'open' ORDER BY id", (career_id,))]


def _nuevo(conn, carrera, temporada, ronda, kind, player_id, texto):
    conn.execute("INSERT INTO career_events (career_id, season, round, kind, player_id, text, status)"
                 " VALUES (?, ?, ?, ?, ?, ?, ?)", (carrera["id"], temporada, ronda, kind, player_id, texto,
                                                   "open" if kind in OPCIONES else "done"))


def tras_jornada(conn, carrera, temporada, ronda, titulares, rng=None):
    """Tras una jornada de liga de tu club. `titulares`: ids de tu once de esa jornada."""
    rng = rng or random.Random()
    cid, club = carrera["id"], carrera["user_club_id"]
    js = [dict(r) for r in conn.execute(
        "SELECT id, personaje, media, media_temporada, salary, contract_until, moral, sin_jugar, promesa"
        " FROM career_players WHERE club_id = ?", (club,))]
    with conn:
        # caducan los que no contestaste
        for ev in conn.execute("SELECT * FROM career_events WHERE career_id = ? AND status = 'open'"
                               " AND (season < ? OR round <= ?)", (cid, temporada, ronda - CADUCA)).fetchall():
            responder(conn, carrera, ev["id"], PEOR[ev["kind"]], auto=True)
        for j in js:
            juega = j["id"] in titulares
            conn.execute("UPDATE career_players SET sin_jugar = ? WHERE id = ?", (0 if juega else j["sin_jugar"] + 1, j["id"]))
            if j["promesa"]:
                if juega:
                    conn.execute("UPDATE career_players SET promesa = 0 WHERE id = ?", (j["id"],))
                    _moral(conn, [j["id"]], 1)
                elif j["promesa"] == 1:
                    conn.execute("UPDATE career_players SET promesa = 0 WHERE id = ?", (j["id"],))
                    _moral(conn, [j["id"]], -2)
                    _nuevo(conn, carrera, temporada, ronda, "promesa_rota", j["id"],
                           f"{j['personaje']} está enfadado: le prometiste minutos y no ha jugado.")
                else:
                    conn.execute("UPDATE career_players SET promesa = promesa - 1 WHERE id = ?", (j["id"],))
            if j["moral"] and rng.random() < PROB_VUELVE_MORAL:
                conn.execute("UPDATE career_players SET moral = moral - ? WHERE id = ?", (1 if j["moral"] > 0 else -1, j["id"]))
        if len(abiertos(conn, cid)) >= ABIERTOS or rng.random() > PROB_EVENTO:
            return
        ya = {r[0] for r in conn.execute("SELECT player_id FROM career_events WHERE career_id = ? AND status = 'open'", (cid,))}
        posibles = []
        nivel = sorted((j["media"] for j in js), reverse=True)[:11]
        corte = (sum(nivel) / len(nivel) - 3) if nivel else 0
        for j in js:
            if j["id"] in ya:
                continue
            if j["sin_jugar"] + 1 >= SIN_JUGAR_QUEJA and j["media"] >= corte and not j["promesa"] and j["id"] not in titulares:
                posibles.append(("minutos", j, f"{j['personaje']} ({j['media']}) lleva {j['sin_jugar'] + 1} jornadas sin jugar y quiere minutos."))
            if j["media_temporada"] and j["media"] - j["media_temporada"] >= 4:
                posibles.append(("subida", j, f"{j['personaje']} ha subido de {j['media_temporada']} a {j['media']} esta temporada y pide más sueldo."))
        for j in sorted(js, key=lambda x: -x["media"])[:3]:
            if j["id"] not in ya and j["contract_until"] == temporada + 1:
                posibles.append(("renovacion", j, f"{j['personaje']}, de tus mejores, acaba contrato la temporada que viene y quiere renovar ya."))
        ultimos = conn.execute(
            """SELECT home_club_id, home_goals, away_goals FROM career_fixtures WHERE career_id = ? AND season = ?
               AND competition = 'liga' AND home_goals IS NOT NULL AND ? IN (home_club_id, away_club_id)
               ORDER BY round DESC LIMIT 3""", (cid, temporada, club)).fetchall()
        if len(ultimos) == 3 and all((f["home_goals"] < f["away_goals"]) == (f["home_club_id"] == club)
                                     and f["home_goals"] != f["away_goals"] for f in ultimos):
            posibles.append(("crisis", None, "Tres derrotas seguidas: el vestuario está tocado."))
        if posibles:
            kind, j, texto = rng.choice(posibles)
            _nuevo(conn, carrera, temporada, ronda, kind, j["id"] if j else None, texto)


def responder(conn, carrera, event_id, opcion, auto=False):
    """Aplica tu respuesta a un evento abierto. Devuelve un mensaje (None si no vale)."""
    from career import jornada_actual
    ev = conn.execute("SELECT * FROM career_events WHERE id = ? AND career_id = ? AND status = 'open'",
                      (event_id, carrera["id"])).fetchone()
    if ev is None or opcion not in OPCIONES.get(ev["kind"], {}):
        return None
    pid, club = ev["player_id"], carrera["user_club_id"]
    j = conn.execute("SELECT * FROM career_players WHERE id = ? AND club_id = ?", (pid, club)).fetchone() if pid else None
    nombre = j["personaje"] if j else ""
    temporada, _ = jornada_actual(conn, carrera["id"])
    msg = ""
    with conn:
        if ev["kind"] != "crisis" and j is None:
            msg = "Ya no está en tu club."
        elif opcion == "prometer":
            conn.execute("UPDATE career_players SET promesa = ? WHERE id = ?", (PROMESA_JORNADAS, pid))
            msg = f"Le prometes minutos a {nombre}: ponlo en el once en las próximas {PROMESA_JORNADAS} jornadas."
        elif opcion == "vender":
            conn.execute("UPDATE career_players SET listed = 1 WHERE id = ?", (pid,))
            msg = f"{nombre} está en venta."
        elif opcion == "esperar" and ev["kind"] == "minutos":
            _moral(conn, [pid], -1)
            msg = f"{nombre} acepta a regañadientes (moral −1)."
        elif opcion == "renovar":
            sueldo = round((j["salary"] or 0) * 1.25, 3)
            conn.execute("UPDATE career_players SET salary = ?, contract_until = ? WHERE id = ?", (sueldo, temporada + 3, pid))
            _moral(conn, [pid], 1)
            msg = f"{nombre} renueva hasta {temporada + 3} por {sueldo:.2f} M€/año (moral +1)."
        elif opcion == "esperar":
            _moral(conn, [pid], -1)
            msg = f"A {nombre} no le gusta esperar (moral −1)."
        elif opcion == "subir":
            conn.execute("UPDATE career_players SET salary = ROUND(salary * 1.2, 3) WHERE id = ?", (pid,))
            _moral(conn, [pid], 1)
            msg = f"{nombre} cobra un 20 % más (moral +1)."
        elif opcion == "no":
            _moral(conn, [pid], -2)
            msg = f"{nombre} se enfada (moral −2)."
        elif opcion in ("charla", "libre"):
            ids = [r[0] for r in conn.execute("SELECT id FROM career_players WHERE club_id = ?", (club,))]
            if opcion == "charla":
                cambio = random.choice((1, 1, 0, -1))
                _moral(conn, ids, cambio)
                msg = {1: "La charla funciona: el equipo sale con ganas (moral +1).", 0: "La charla no cambia nada.",
                       -1: "La charla sale mal (moral −1)."}[cambio]
            else:
                _moral(conn, ids, 1)
                conn.execute("UPDATE career_players SET fatigue = MAX(0, fatigue - 30) WHERE club_id = ?", (club,))
                conn.execute("UPDATE careers SET confidence = MAX(0, COALESCE(confidence, 60) - 3) WHERE id = ?",
                             (carrera["id"],))
                msg = "Día libre: descansan y se animan (moral +1), pero la directiva pierde algo de confianza."
        conn.execute("UPDATE career_events SET status = 'done', text = text || ? WHERE id = ?",
                     (f" → {'(sin respuesta) ' if auto else ''}{msg}", event_id))
    return msg
