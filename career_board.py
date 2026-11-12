"""
career_board.py — La directiva: lo que te piden, cuánto se fían de ti y si te echan.

  - Objetivo de la temporada según lo fuerte que es tu plantilla dentro de tu liga (puesto del once
    ideal): el más fuerte de 1ª debe ganar la liga; los 4 siguientes, acabar entre los 4 primeros...
  - Confianza (0-100): sube y baja con cada partido y, desde la jornada PRESION_DESDE, según vayas
    por encima o por debajo del puesto pedido. A 0 te echan en plena temporada.
  - Al cerrar la temporada: cumplir sube confianza y reputación; fallar las baja y, si la confianza
    queda por debajo de DESPIDO_FIN, te echan.
  - Reputación (0-100, misma escala que el prestigio de los clubes): si te echan te llaman clubes
    peores; si destacas, te llaman clubes mejores (puedes irte o quedarte).
  - Prestigio de un club: percentil de su once ideal entre todos los clubes de la carrera.
"""
import json
import random

CONFIANZA_INICIAL = 60
POR_RESULTADO = {1: 3, 0: 0, -1: -4}   # ganar / empatar / perder (liga)
COPA = {1: 2, -1: -3}                  # pasar ronda / caer
PRESION_DESDE = 10                     # jornada de liga desde la que cuenta el puesto
DESPIDO_FIN = 25
OFERTAS = 3
RIVALIDAD = 2      # contra tu rival, la confianza se mueve el doble


def prestigio(conn, career_id):
    """{club_id: 0-100}: percentil de la media del once ideal (11 mejores) entre todos los clubes."""
    filas = conn.execute(
        """SELECT club_id, AVG(media) FROM (
               SELECT club_id, media, ROW_NUMBER() OVER (PARTITION BY club_id ORDER BY media DESC) AS n
               FROM career_players WHERE career_id = ? AND club_id IS NOT NULL)
           WHERE n <= 11 GROUP BY club_id ORDER BY AVG(media)""", (career_id,)).fetchall()
    return {r[0]: round(100 * i / max(1, len(filas) - 1)) for i, r in enumerate(filas)}


def rival(conn, carrera):
    """Tu rival: el club de tu liga con el prestigio más parecido al tuyo. None si no tienes club."""
    mio = carrera["user_club_id"]
    if not mio:
        return None
    club = conn.execute("SELECT country, division FROM career_clubs WHERE id = ?", (mio,)).fetchone()
    ids = [r[0] for r in conn.execute("SELECT id FROM career_clubs WHERE career_id = ? AND country = ? AND division = ?"
                                      " AND id != ?", (carrera["id"], club["country"], club["division"], mio))]
    pres = prestigio(conn, carrera["id"])
    return min(ids, key=lambda i: abs(pres.get(i, 0) - pres.get(mio, 0)), default=None)


def _objetivo(conn, carrera, club):
    """(puesto pedido, texto) según el puesto del once ideal del club dentro de su liga."""
    ids = [r[0] for r in conn.execute("SELECT id FROM career_clubs WHERE career_id = ? AND country = ?"
                                      " AND division = ?", (carrera["id"], club["country"], club["division"]))]
    pres = prestigio(conn, carrera["id"])
    rango = 1 + sorted(ids, key=lambda i: -pres.get(i, 0)).index(club["id"])
    n = len(ids)
    if club["division"] == 1:
        opciones = [(1, 1, "Ganar la liga"), (4, 4, "Acabar entre los 4 primeros"),
                    (n // 2, n // 2, "Acabar en la mitad de arriba"), (n, n - 3, "No descender")]
    else:
        opciones = [(3, 3, "Ascender (acabar entre los 3 primeros)"),
                    (n // 2, n // 2, "Acabar en la mitad de arriba"), (n, n - 3, "No acabar en los 3 últimos")]
    return next((meta, texto) for tope, meta, texto in opciones if rango <= tope)


def asegurar(conn, carrera):
    """Pone objetivo de la temporada, confianza y reputación si faltan. Devuelve la carrera al día."""
    from career import jornada_actual
    if not carrera["user_club_id"]:
        return carrera
    temporada, _ = jornada_actual(conn, carrera["id"])
    cambios = {}
    if carrera.get("reputation") is None:
        cambios["reputation"] = prestigio(conn, carrera["id"]).get(carrera["user_club_id"], 50)
    if carrera.get("confidence") is None:
        cambios["confidence"] = CONFIANZA_INICIAL
    if carrera.get("board_season") != temporada:
        club = conn.execute("SELECT * FROM career_clubs WHERE id = ?", (carrera["user_club_id"],)).fetchone()
        cambios["board_goal"], cambios["board_goal_text"] = _objetivo(conn, carrera, club)
        cambios["board_season"] = temporada
    if cambios:
        with conn:
            conn.execute(f"UPDATE careers SET {', '.join(f'{k} = ?' for k in cambios)} WHERE id = ?",
                         (*cambios.values(), carrera["id"]))
        carrera = dict(carrera, **cambios)
    return carrera


def _ofertas(conn, carrera, desde, hasta, n, rng):
    """Hasta n clubes (no el tuyo) con prestigio entre desde y hasta; si no hay, los más cercanos."""
    pres = prestigio(conn, carrera["id"])
    pres.pop(carrera["user_club_id"], None)
    dentro = [c for c, p in pres.items() if desde <= p <= hasta]
    if len(dentro) < n:
        centro = (desde + hasta) / 2
        dentro = sorted(pres, key=lambda c: abs(pres[c] - centro))[:n * 2]
    return rng.sample(dentro, min(n, len(dentro)))


def despedir(conn, carrera, rng=None):
    """Te echan: te quedas sin club hasta que aceptes una de las ofertas (clubes peores)."""
    rng = rng or random.Random()
    rep = max(0, (carrera.get("reputation") or 50) - 10)
    ofertas = _ofertas(conn, carrera, rep - 35, rep - 5, OFERTAS, rng)
    with conn:
        # lo que tenías a medias con tu club se cae
        conn.execute("UPDATE career_offers SET status = 'expired' WHERE career_id = ? AND from_user = 1"
                     " AND status IN ('pending', 'countered', 'agreed')", (carrera["id"],))
        conn.execute("UPDATE career_players SET listed = 0 WHERE club_id = ?", (carrera["user_club_id"],))
        conn.execute("DELETE FROM career_live WHERE career_id = ?", (carrera["id"],))
        conn.execute("UPDATE careers SET user_club_id = NULL, formation = NULL, lineup = NULL, reputation = ?,"
                     " job_offers = ?, board_season = NULL WHERE id = ?",
                     (rep, json.dumps(ofertas), carrera["id"]))


def fichar_por(conn, carrera, club_id):
    """Aceptas la oferta de otro club. False si ese club no te ha llamado."""
    if club_id not in json.loads(carrera.get("job_offers") or "[]"):
        return False
    with conn:
        conn.execute("UPDATE career_offers SET status = 'expired' WHERE career_id = ? AND from_user = 1"
                     " AND status IN ('pending', 'countered', 'agreed')", (carrera["id"],))
        conn.execute("DELETE FROM career_live WHERE career_id = ?", (carrera["id"],))
        conn.execute("UPDATE careers SET user_club_id = ?, formation = NULL, lineup = NULL, job_offers = NULL,"
                     " confidence = ?, board_season = NULL WHERE id = ?",
                     (club_id, CONFIANZA_INICIAL, carrera["id"]))
    return True


def tras_partido(conn, carrera, fixture):
    """Ajusta la confianza tras tu partido. Devuelve (cambio, despedido)."""
    from career import clasificacion
    mio = carrera["user_club_id"]
    local = fixture["home_club_id"] == mio
    gf, gc = (fixture["home_goals"], fixture["away_goals"]) if local else (fixture["away_goals"], fixture["home_goals"])
    if fixture["competition"] == "liga":
        cambio = POR_RESULTADO[(gf > gc) - (gf < gc)]
        if fixture["round"] >= PRESION_DESDE:
            tabla = clasificacion(conn, carrera["id"], fixture["season"], fixture["country"], fixture["division"])
            puesto = next(i for i, t in enumerate(tabla, 1) if t["club_id"] == mio)
            meta = carrera["board_goal"]
            cambio += 1 if puesto <= meta else -min(4, (puesto - meta + 1) // 2)
    else:
        cambio = COPA[1 if fixture["winner_club_id"] == mio else -1]
    if rival(conn, carrera) in (fixture["home_club_id"], fixture["away_club_id"]):
        cambio *= RIVALIDAD
    confianza = max(0, min(100, (carrera["confidence"] or CONFIANZA_INICIAL) + cambio))
    with conn:
        conn.execute("UPDATE careers SET confidence = ? WHERE id = ?", (confianza, carrera["id"]))
    if confianza == 0:
        despedir(conn, dict(carrera, confidence=0))
        return cambio, True
    return cambio, False


def cierre(conn, carrera, puesto, titulos, rng=None):
    """Balance de la directiva al acabar la temporada (tras nueva_temporada y el cierre del mercado).
    `titulos`: cuántos títulos ha ganado tu club (liga y copas). Devuelve un dict para la pantalla."""
    rng = rng or random.Random()
    meta, texto = carrera["board_goal"], carrera["board_goal_text"]
    conf, rep = carrera["confidence"] or CONFIANZA_INICIAL, carrera["reputation"] or 50
    if puesto is None or meta is None:
        return None
    if puesto <= meta:
        veredicto, conf, rep = "cumplido", min(100, max(conf, 50) + 15), rep + 4 + 4 * titulos
    elif puesto <= meta + 2:
        veredicto, conf, rep = "casi", conf - 15, rep - 2 + 4 * titulos
    else:
        veredicto, conf, rep = "fallado", conf - 30, rep - 6 + 4 * titulos
    conf, rep = max(0, conf), max(0, min(100, rep))
    with conn:
        conn.execute("UPDATE careers SET confidence = ?, reputation = ?, board_season = NULL WHERE id = ?",
                     (conf, rep, carrera["id"]))
    carrera = dict(carrera, confidence=conf, reputation=rep)
    res = {"objetivo": texto, "meta": meta, "puesto": puesto, "veredicto": veredicto,
           "confianza": conf, "reputacion": rep, "despedido": False, "ofertas": []}
    if conf <= DESPIDO_FIN:
        despedir(conn, carrera, rng)
        res["despedido"] = True
    else:
        mi_prestigio = prestigio(conn, carrera["id"]).get(carrera["user_club_id"], 50)
        if veredicto == "cumplido" and rep >= mi_prestigio + 8:  # destacas: te llaman clubes mejores
            ofertas = _ofertas(conn, carrera, mi_prestigio + 5, rep + 5, 2, rng)
            with conn:
                conn.execute("UPDATE careers SET job_offers = ? WHERE id = ?", (json.dumps(ofertas), carrera["id"]))
            res["ofertas"] = ofertas
        else:
            with conn:
                conn.execute("UPDATE careers SET job_offers = NULL WHERE id = ?", (carrera["id"],))
    return res
