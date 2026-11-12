"""
career_cups.py — Copas del modo carrera: una copa nacional por país y una copa europea.

  - Copa nacional: todos los clubes de 1ª y 2ª de ese país, eliminatorias a partido único.
    Si no son potencia de 2, ronda previa entre los peor clasificados (los mejores descansan).
  - Copa de Europa: los 4 primeros de cada 1ª de la temporada anterior (16 equipos; en la
    primera temporada, los 4 de más nivel de cada país). Octavos, cuartos, semis y final.
  - Se juegan en jornadas fijas (RONDAS_COPA, RONDAS_EUROPA), "entre semana": el mismo botón de
    jugar jornada juega la liga y la copa que toque. Empate = penaltis (career.jugar_jornada).
  - La siguiente ronda se sortea en cuanto acaba la anterior. Premios en PREMIOS (M€).
  - Los partidos van en career_fixtures con competition = 'copa' / 'europa' y cup_round.
"""
import random

RONDAS_COPA = [3, 7, 11, 15, 19, 23]
RONDAS_EUROPA = [10, 17, 24, 31]
EUROPA_POR_PAIS = 4
NOMBRE_COPA = {"España": "Copa del Rey", "Inglaterra": "FA Cup", "Italia": "Coppa Italia",
               "Alemania": "DFB-Pokal"}
NOMBRE_EUROPA = "Copa de Europa"


def nombre_ronda(equipos):
    return {2: "Final", 4: "Semifinales", 8: "Cuartos", 16: "Octavos",
            32: "Dieciseisavos"}.get(equipos, "Ronda previa")


def nombre_competicion(competition, country):
    return NOMBRE_EUROPA if competition == "europa" else NOMBRE_COPA.get(country, f"Copa de {country}")


def _ranking(conn, career_id, temporada, pais):
    """Clubes de un país del mejor al peor: por la clasificación de la temporada anterior si la
    hay; si no, por división, estrellas y nivel del once."""
    from career import clasificacion
    previa = []
    for division in (1, 2):
        previa += [t["club_id"] for t in clasificacion(conn, career_id, temporada - 1, pais, division)]
    clubes = conn.execute(
        """SELECT c.id, c.division, c.stars, (SELECT AVG(media) FROM (SELECT media FROM career_players
               WHERE club_id = c.id ORDER BY media DESC LIMIT 11)) AS nivel
           FROM career_clubs c WHERE c.career_id = ? AND c.country = ?""", (career_id, pais)).fetchall()
    if len(previa) == len(clubes):
        return previa
    return [c["id"] for c in sorted(clubes, key=lambda c: (c["division"], -c["stars"], -(c["nivel"] or 0)))]


def _emparejar(conn, career_id, temporada, ronda, competition, country, equipos, rng, nombre=None):
    rng.shuffle(equipos)
    nombre = nombre or nombre_ronda(len(equipos))
    conn.executemany(
        """INSERT INTO career_fixtures (career_id, season, round, country, division, home_club_id,
               away_club_id, competition, cup_round) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?)""",
        [(career_id, temporada, ronda, country, equipos[i], equipos[i + 1], competition, nombre)
         for i in range(0, len(equipos) - 1, 2)])


def generar(conn, career_id, temporada, semilla):
    """Primera ronda de todas las copas de la temporada (se llama al crear el calendario)."""
    rng = random.Random(f"{semilla}-copas-{temporada}")
    paises = [r[0] for r in conn.execute(
        "SELECT country FROM career_clubs WHERE career_id = ? GROUP BY country ORDER BY MIN(id)", (career_id,))]
    europa = []
    for pais in paises:
        ranking = _ranking(conn, career_id, temporada, pais)
        europa += ranking[:EUROPA_POR_PAIS]
        n = len(ranking)
        potencia = 1 << (n.bit_length() - 1)
        if n == potencia:
            _emparejar(conn, career_id, temporada, RONDAS_COPA[0], "copa", pais, list(ranking), rng)
        else:  # previa: juegan los 2·(n − potencia) peores; el resto pasa directo
            _emparejar(conn, career_id, temporada, RONDAS_COPA[0], "copa", pais,
                       ranking[-2 * (n - potencia):], rng, nombre="Ronda previa")
    if len(europa) >= 2:
        _emparejar(conn, career_id, temporada, RONDAS_EUROPA[0], "europa", None, europa, rng)


def _siguiente(rondas, actual):
    return next((r for r in rondas if r > actual), None)


def avanzar(conn, carrera, temporada, ronda):
    """Tras jugar la jornada `ronda`: si una copa acaba de cerrar una ronda, sortea la siguiente
    o, si era la final, reparte los premios."""
    cid = carrera["id"]
    rng = random.Random(f"{carrera['seed']}-sorteo-{temporada}-{ronda}")
    grupos = conn.execute("""SELECT competition, country FROM career_fixtures WHERE career_id = ? AND season = ?
                             AND round = ? AND competition != 'liga' GROUP BY competition, country""",
                          (cid, temporada, ronda)).fetchall()
    for g in grupos:
        comp, pais = g["competition"], g["country"]
        filtro = "competition = ? AND " + ("country = ?" if pais else "country IS NULL")
        args = (comp, pais) if pais else (comp,)
        jugados = conn.execute(f"SELECT * FROM career_fixtures WHERE career_id = ? AND season = ? AND {filtro}",
                               (cid, temporada) + args).fetchall()
        if any(f["home_goals"] is None for f in jugados):
            continue
        actuales = [f for f in jugados if f["round"] == ronda]
        if actuales[0]["cup_round"] == "Final":
            continue  # los premios se cobran al cerrar la temporada (career_market.premios_temporada)
        perdedores = {f["home_club_id"] if f["winner_club_id"] == f["away_club_id"] else f["away_club_id"]
                      for f in jugados}
        if comp == "copa":  # siguen todos los del país menos los eliminados (incluye a los que descansaron)
            quedan = [r[0] for r in conn.execute("SELECT id FROM career_clubs WHERE career_id = ? AND country = ?",
                                                 (cid, pais)) if r[0] not in perdedores]
        else:
            quedan = [f["winner_club_id"] for f in actuales]
        proxima = _siguiente(RONDAS_COPA if comp == "copa" else RONDAS_EUROPA, ronda)
        if len(quedan) >= 2 and proxima:
            _emparejar(conn, cid, temporada, proxima, comp, pais, quedan, rng)


def campeones(conn, career_id, temporada):
    """{nombre de la copa: club campeón} de una temporada (solo las que ya han jugado la final)."""
    return {nombre_competicion(r["competition"], r["country"]): r["name"] for r in conn.execute(
        """SELECT f.competition, f.country, c.name FROM career_fixtures f JOIN career_clubs c ON c.id = f.winner_club_id
           WHERE f.career_id = ? AND f.season = ? AND f.cup_round = 'Final' AND f.winner_club_id IS NOT NULL
           ORDER BY f.competition DESC, f.id""", (career_id, temporada))}
