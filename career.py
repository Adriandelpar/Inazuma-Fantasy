"""
career.py — Modo carrera: crea una carrera nueva y reparte los personajes entre los clubes.

Uso desde la raíz del repo, con el venv activado:
    python career.py --probar            # reparto de prueba sin tocar la base de datos
    python career.py --probar --semilla 7

Cómo se reparte (todo sale de la semilla, que se guarda en la carrera: misma semilla = mismo
reparto, carrera nueva = semilla nueva = reparto distinto):

  1. Cada personaje de seed/valoraciones.json elige UNA de sus versiones al azar; la versión
     decide su posición (y luego su sprite y sus técnicas). La media es la del personaje.
  2. Los clubes de seed/clubes.txt se ordenan por prestigio: estrellas, un poco menos si son de
     2ª división, y algo de azar. El mejor club "apunta" al percentil 1.0 de los jugadores y el
     peor al 0.0.
  3. Los personajes se recorren de mejor a peor (media + un poco de azar). Cada uno va a un club
     al azar, con más probabilidad cuanto más cerca esté su nivel del nivel al que apunta el
     club (campana de anchura DISPERSION). Así los cracks suelen ir a los grandes, pero no siempre.
  4. Cada plantilla tiene PLANTILLA plazas con mínimos por puesto (MINIMOS): un club no acepta
     un jugador si con él ya no le quedarían plazas para cubrir los mínimos que le faltan.
  5. Cuando no quedan plazas, el resto (los peores) son agentes libres (club_id NULL).
"""
import argparse
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).parent
VALORACIONES = BASE_DIR / "seed" / "valoraciones.json"
CLUBES = BASE_DIR / "seed" / "clubes.txt"

PLANTILLA = 25
MINIMOS = {"GK": 3, "DF": 8, "MF": 7, "FW": 5}
DISPERSION = 0.05       # más alto = más azar en qué club acaba cada jugador
AZAR_MEDIA = 3          # ruido (en puntos de media) al ordenar de mejor a peor
CASTIGO_SEGUNDA = 0.8   # estrellas que "pierde" un club de 2ª al ordenar por prestigio


def cargar_clubes(ruta=CLUBES):
    """clubes.txt -> [{"name", "country", "division", "stars"}]."""
    clubes, pais, division = [], None, None
    for n, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        if linea.startswith("["):
            pais, _, division = linea.strip("[]").rpartition(" ")
            division = int(division)
            continue
        estrellas, sep, nombre = linea.partition("|")
        if not sep or pais is None or not estrellas.strip().isdigit():
            raise ValueError(f"clubes.txt línea {n}: esperaba 'estrellas | nombre' bajo [País N]: {linea!r}")
        e = int(estrellas)
        if not 1 <= e <= 5:
            raise ValueError(f"clubes.txt línea {n}: las estrellas van de 1 a 5: {linea!r}")
        clubes.append({"name": nombre.strip(), "country": pais, "division": division, "stars": e})
    return clubes


def repartir(valoraciones, clubes, semilla):
    """Reparto puro (sin base de datos).
    Devuelve [{"personaje", "player_id", "posicion", "media", "potencial", "club": índice|None}]."""
    rng = random.Random(semilla)

    jugadores = []
    for nombre, v in sorted(valoraciones.items()):
        vid = rng.choice(v["versiones"])
        jugadores.append({"personaje": nombre, "player_id": vid,
                          "posicion": v["posicion_de"][str(vid)],
                          "media": v["media"], "potencial": v["potencial"], "club": None})
    jugadores.sort(key=lambda j: -(j["media"] + rng.gauss(0, AZAR_MEDIA)))

    prestigio = [c["stars"] - (CASTIGO_SEGUNDA if c["division"] > 1 else 0) + rng.gauss(0, 0.4)
                 for c in clubes]
    orden = sorted(range(len(clubes)), key=lambda i: -prestigio[i])
    objetivo = {i: 1 - (pos + 0.5) / len(clubes) for pos, i in enumerate(orden)}

    plazas = len(clubes) * PLANTILLA
    cuenta = [Counter() for _ in clubes]
    total = [0] * len(clubes)

    def acepta(i, pos):
        if total[i] >= PLANTILLA:
            return False
        faltan_otros = sum(max(0, m - cuenta[i][q]) for q, m in MINIMOS.items() if q != pos)
        return cuenta[i][pos] < MINIMOS.get(pos, 0) or PLANTILLA - total[i] - faltan_otros > 0

    colocados = 0
    for rango, j in enumerate(jugadores):
        if colocados == plazas:
            break
        nivel = 1 - rango / max(1, min(plazas, len(jugadores)) - 1)  # percentil entre los que entran
        candidatos = [i for i in range(len(clubes)) if acepta(i, j["posicion"])]
        if not candidatos:
            continue  # ese puesto está lleno en todos los clubes: se queda libre
        pesos = [math.exp(-((nivel - objetivo[i]) / DISPERSION) ** 2 / 2) + 1e-12 for i in candidatos]
        i = rng.choices(candidatos, weights=pesos)[0]
        j["club"] = i
        cuenta[i][j["posicion"]] += 1
        total[i] += 1
        colocados += 1
    return jugadores


def _valoraciones_con_posicion(conn=None):
    """valoraciones.json + la posición de cada versión (de la BD o de seed/players.json)."""
    val = json.loads(VALORACIONES.read_text(encoding="utf-8"))
    if conn is not None:
        pos = {r["id"]: r["posicion"] for r in conn.execute("SELECT id, posicion FROM players")}
    else:
        seed = json.loads((BASE_DIR / "seed" / "players.json").read_text(encoding="utf-8"))
        pos = {p["id"]: p["posicion"] for p in seed}
    for v in val.values():
        v["posicion_de"] = {str(i): pos[i] for i in v["versiones"]}
    return val


def crear_carrera(conn, user_id, nombre, semilla=None):
    """Crea la carrera, sus clubes y el reparto. Devuelve el id de la carrera."""
    semilla = random.SystemRandom().randrange(2**31) if semilla is None else semilla
    clubes = cargar_clubes()
    reparto = repartir(_valoraciones_con_posicion(conn), clubes, semilla)
    with conn:  # todo o nada: si algo falla no queda una carrera a medias
        cid = conn.execute("INSERT INTO careers (user_id, name, seed) VALUES (?, ?, ?)",
                           (user_id, nombre, semilla)).lastrowid
        ids = [conn.execute("INSERT INTO career_clubs (career_id, name, country, division, stars)"
                            " VALUES (?, ?, ?, ?, ?)",
                            (cid, c["name"], c["country"], c["division"], c["stars"])).lastrowid
               for c in clubes]
        conn.executemany(
            "INSERT INTO career_players (career_id, personaje, player_id, club_id, media, potencial)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [(cid, j["personaje"], j["player_id"], None if j["club"] is None else ids[j["club"]],
              j["media"], j["potencial"]) for j in reparto])
        generar_calendario(conn, cid, TEMPORADA_INICIAL, semilla)
    asegurar_edades(conn, cid, semilla)
    asegurar_roles(conn, cid, semilla)
    asegurar_polivalencia(conn, cid, semilla)
    return cid


# ---------------------------------------------------------------------------
# Partidos. El motor (scoring.simulate_fixture) usa las 7 stats en escala ~95-175.
# Las de carrera no se guardan: salen de la media + el puesto + una semilla por
# jugador, así cuando un jugador mejora sus stats suben solas.
# ---------------------------------------------------------------------------
TEMPORADA_INICIAL = 2026
VENTAJA_LOCAL = 3  # puntos de media extra al local: calibrado, local gana ~41 %, empate ~33 %
STAT_BASE, STAT_POR_PUNTO = 135, 1.0  # media 68 -> 135; calibrado: 83 vs 63 gana ~80%, 72 vs 68 ~46%
PERFIL = {  # stats en las que destaca cada puesto (lo que usa scoring.py para cada acción)
    "FW": dict(potencia=12, tecnica=6, control=3, fisico=-3, presion=-8, agilidad=0, inteligencia=-4),
    "MF": dict(potencia=-2, tecnica=8, control=10, fisico=-4, presion=0, agilidad=0, inteligencia=4),
    "DF": dict(potencia=-8, tecnica=-6, control=-2, fisico=10, presion=10, agilidad=0, inteligencia=4),
    "GK": dict(potencia=-12, tecnica=-6, control=-6, fisico=4, presion=-6, agilidad=14, inteligencia=12),
}
# --- Tácticas: puestos concretos ---------------------------------------------------------
# Cada jugador tiene un ROL natural (más fino que GK/DF/MF/FW). Cada formación son 11 huecos;
# cada hueco tiene un rol y la línea con la que lo ve el motor de partidos.
ROL_NOMBRE = {"POR": "Portero", "LAT": "Lateral", "DFC": "Central", "CAR": "Carrilero",
              "MCD": "Pivote", "MC": "Centrocampista", "MB": "Medio de banda", "MCO": "Mediapunta",
              "EXT": "Extremo", "DC": "Delantero centro"}
HUECO_ROL = {"POR": "POR", "LD": "LAT", "LI": "LAT", "DFC": "DFC", "CAD": "CAR", "CAI": "CAR",
             "CDD": "CAR", "CDI": "CAR",
             "MCD": "MCD", "MC": "MC", "MD": "MB", "MI": "MB", "MCO": "MCO", "ED": "EXT", "EI": "EXT",
             "DC": "DC"}
LINEA_ROL = {"POR": "GK", "LAT": "DF", "DFC": "DF", "CAR": "DF", "MCD": "MF", "MC": "MF", "MB": "MF",
             "MCO": "MF", "EXT": "FW", "DC": "FW"}
# Huecos en orden: portero, defensa, medio, ataque (el orden de las líneas no cambia respecto a
# las alineaciones guardadas antes de existir los roles). Carrileros: CAD/CAI con defensa de 3
# (el motor los ve como medios) y CDD/CDI con defensa de 5 (los ve como defensas).
FORMACIONES = {
    # defensa de 4
    "4-4-2": ["POR", "LD", "DFC", "DFC", "LI", "MD", "MC", "MC", "MI", "DC", "DC"],
    "4-4-2 rombo": ["POR", "LD", "DFC", "DFC", "LI", "MC", "MCD", "MC", "MCO", "DC", "DC"],
    "4-4-1-1": ["POR", "LD", "DFC", "DFC", "LI", "MD", "MC", "MC", "MI", "MCO", "DC"],
    "4-3-3": ["POR", "LD", "DFC", "DFC", "LI", "MC", "MCD", "MC", "ED", "DC", "EI"],
    "4-3-3 ofensivo": ["POR", "LD", "DFC", "DFC", "LI", "MC", "MCO", "MC", "ED", "DC", "EI"],
    "4-2-3-1": ["POR", "LD", "DFC", "DFC", "LI", "MCD", "MCD", "MD", "MCO", "MI", "DC"],
    "4-1-4-1": ["POR", "LD", "DFC", "DFC", "LI", "MCD", "MD", "MC", "MC", "MI", "DC"],
    "4-5-1": ["POR", "LD", "DFC", "DFC", "LI", "MD", "MC", "MCD", "MC", "MI", "DC"],
    "4-2-2-2": ["POR", "LD", "DFC", "DFC", "LI", "MCD", "MCD", "MCO", "MCO", "DC", "DC"],
    "4-3-2-1": ["POR", "LD", "DFC", "DFC", "LI", "MC", "MCD", "MC", "MCO", "MCO", "DC"],
    # defensa de 3
    "3-5-2": ["POR", "DFC", "DFC", "DFC", "CAD", "MC", "MCD", "MC", "CAI", "DC", "DC"],
    "3-4-3": ["POR", "DFC", "DFC", "DFC", "CAD", "MC", "MC", "CAI", "ED", "DC", "EI"],
    "3-4-1-2": ["POR", "DFC", "DFC", "DFC", "CAD", "MC", "MC", "CAI", "MCO", "DC", "DC"],
    "3-4-2-1": ["POR", "DFC", "DFC", "DFC", "CAD", "MC", "MC", "CAI", "MCO", "MCO", "DC"],
    # defensa de 5
    "5-3-2": ["POR", "CDD", "DFC", "DFC", "DFC", "CDI", "MC", "MCD", "MC", "DC", "DC"],
    "5-4-1": ["POR", "CDD", "DFC", "DFC", "DFC", "CDI", "MD", "MC", "MC", "MI", "DC"],
    "5-2-3": ["POR", "CDD", "DFC", "DFC", "DFC", "CDI", "MC", "MC", "ED", "DC", "EI"],
}
# Cómo se ve el nombre en pantalla ("4-3-3" se guarda así en las alineaciones de antes)
FORMACION_NOMBRE = {"4-3-3": "4-3-3 defensivo"}
FORMAS = FORMACIONES  # nombre antiguo (career_routes lo usa para validar)

# Dónde se dibuja cada hueco en el campo de la alineación: altura (% desde arriba, el ataque
# arriba) y lado (−1 izquierda, 0 centro, 1 derecha). Los carrileros de una defensa de 3 van
# más adelantados que los de una de 5.
ALTURA_HUECO = {"DC": 14, "ED": 20, "EI": 20, "MCO": 32, "CAD": 44, "CAI": 44, "MD": 46, "MI": 46,
                "MC": 50, "MCD": 62, "CDD": 68, "CDI": 68, "LD": 72, "LI": 72, "DFC": 77, "POR": 91}
LADO_HUECO = {"LI": -1, "MI": -1, "EI": -1, "CAI": -1, "CDI": -1,
              "LD": 1, "MD": 1, "ED": 1, "CAD": 1, "CDD": 1}


def coordenadas(formacion):
    """[(x %, y %)] de cada hueco de la formación, en su orden. Los huecos a la misma altura se
    reparten a lo ancho: izquierda, centro y derecha."""
    return coordenadas_huecos(FORMACIONES[formacion])


def coordenadas_huecos(huecos):
    """Como coordenadas(), para una lista de huecos cualquiera (p. ej. el once de un bot)."""
    filas = defaultdict(list)
    for i, h in enumerate(huecos):
        filas[ALTURA_HUECO[h]].append(i)
    salida = [None] * len(huecos)
    for y, indices in filas.items():
        indices.sort(key=lambda i: LADO_HUECO.get(huecos[i], 0))
        for k, i in enumerate(indices):
            lado = LADO_HUECO.get(huecos[i], 0)
            # los de banda pegados a la cal; los del centro, repartidos entre medias
            x = 10 if lado < 0 else 90 if lado > 0 else None
            salida[i] = [x, y]
        centro = [i for i in indices if LADO_HUECO.get(huecos[i], 0) == 0]
        xs = {1: [50], 2: [35, 65], 3: [25, 50, 75]}.get(len(centro)) or [
            15 + 70 * k / (len(centro) - 1) for k in range(len(centro))]
        for i, x in zip(centro, xs):
            salida[i][0] = x
    return [tuple(c) for c in salida]


HUECO_ETIQUETA = {"CDD": "CAD", "CDI": "CAI"}  # cómo se ve en pantalla


def linea_hueco(hueco):
    """Línea (GK/DF/MF/FW) con la que el motor ve un hueco."""
    if hueco in ("CAD", "CAI"):
        return "MF"
    return LINEA_ROL[HUECO_ROL[hueco]]


# "Altura" de cada rol en el campo y si juega por dentro (C) o por banda (B). La penalización
# por jugar fuera del rol natural sale de la distancia entre los dos: 5 puntos por unidad de
# altura y 3 por cambiar de dentro a banda. Algunos casos se fijan a mano (OVERRIDE).
ALTURA_ROL = {"LAT": (1.0, "B"), "DFC": (1.0, "C"), "CAR": (1.5, "B"), "MCD": (1.6, "C"),
              "MC": (2.0, "C"), "MB": (2.0, "B"), "MCO": (2.4, "C"), "EXT": (2.7, "B"), "DC": (3.0, "C")}
PENALIZACION_OVERRIDE = {("LAT", "CAR"): 1, ("CAR", "LAT"): 1, ("MB", "CAR"): 2, ("CAR", "MB"): 2}
PENALIZACION_PORTERO = 30
# Reparto de roles naturales dentro de cada línea (al crear la carrera, con azar fijo por jugador)
ROLES_DE_LINEA = {"GK": [("POR", 1)], "DF": [("DFC", 0.55), ("LAT", 0.45)],
                  "MF": [("MC", 0.35), ("MCD", 0.25), ("MCO", 0.2), ("MB", 0.2)],
                  "FW": [("DC", 0.6), ("EXT", 0.4)]}
ROL_POR_DEFECTO = {"GK": "POR", "DF": "DFC", "MF": "MC", "FW": "DC"}


# Polivalencia: puestos secundarios en los que un jugador rinde igual que en el suyo.
# Cuántos tiene (pesos para 0, 1, 2, 3) y cuáles son probables según su puesto natural.
POLIVALENCIA = [0.30, 0.45, 0.20, 0.05]
VECINOS_ROL = {"POR": [], "DFC": [("MCD", 3), ("LAT", 2)], "LAT": [("CAR", 6), ("MB", 2), ("DFC", 2)],
               "MCD": [("MC", 5), ("DFC", 3)], "MC": [("MCO", 5), ("MCD", 4), ("MB", 2)],
               "MCO": [("MC", 5), ("EXT", 3), ("DC", 3)], "MB": [("EXT", 5), ("CAR", 3), ("MC", 3)],
               "EXT": [("MB", 5), ("DC", 3), ("MCO", 2)], "DC": [("EXT", 4), ("MCO", 3)]}
APRENDER_PARTIDOS = 8       # partidos en un puesto cercano para aprenderlo
APRENDER_MAX_PENAL = 6      # solo se aprenden puestos que no estén demasiado lejos del suyo


def roles_de(jugador):
    """Puestos en los que rinde al 100 %: el natural y los secundarios."""
    extra = jugador.get("roles_extra") or ""
    return {rol_de(jugador)} | {r for r in extra.split(",") if r}


def sortear_secundarios(natural, rng):
    vecinos = list(VECINOS_ROL.get(natural, []))
    n = min(len(vecinos), rng.choices(range(len(POLIVALENCIA)), weights=POLIVALENCIA)[0])
    elegidos = []
    for _ in range(n):
        r = rng.choices([v for v, _ in vecinos], weights=[w for _, w in vecinos])[0]
        elegidos.append(r)
        vecinos = [v for v in vecinos if v[0] != r]
    return elegidos


def asegurar_polivalencia(conn, career_id, semilla):
    """Puestos secundarios a quien no los tenga (carreras nuevas o de antes de existir)."""
    filas = conn.execute("SELECT id, personaje, rol FROM career_players WHERE career_id = ? AND roles_extra IS NULL"
                         " AND rol IS NOT NULL", (career_id,)).fetchall()
    if filas:
        with conn:
            conn.executemany("UPDATE career_players SET roles_extra = ? WHERE id = ?", [
                (",".join(sortear_secundarios(f["rol"], random.Random(f"{semilla}-poli-{f['personaje']}"))), f["id"])
                for f in filas])


def penalizacion_rol(natural, rol):
    if natural == rol:
        return 0
    if "POR" in (natural, rol):
        return PENALIZACION_PORTERO
    if (natural, rol) in PENALIZACION_OVERRIDE:
        return PENALIZACION_OVERRIDE[(natural, rol)]
    (a1, c1), (a2, c2) = ALTURA_ROL[natural], ALTURA_ROL[rol]
    return round(5 * abs(a1 - a2) + (3 if c1 != c2 else 0))


def rol_de(jugador):
    return jugador.get("rol") or ROL_POR_DEFECTO.get(jugador["posicion"], "MC")


def asegurar_roles(conn, career_id, semilla):
    """Pone rol natural a quien no lo tenga (carreras nuevas o de antes de existir los roles)."""
    filas = conn.execute(
        """SELECT cp.id, cp.personaje, p.posicion FROM career_players cp JOIN players p ON p.id = cp.player_id
           WHERE cp.career_id = ? AND cp.rol IS NULL""", (career_id,)).fetchall()
    if filas:
        with conn:
            conn.executemany("UPDATE career_players SET rol = ? WHERE id = ?", [
                (random.Random(f"{semilla}-rol-{f['personaje']}").choices(
                    [r for r, _ in ROLES_DE_LINEA[f["posicion"]]],
                    weights=[w for _, w in ROLES_DE_LINEA[f["posicion"]]])[0], f["id"]) for f in filas])


def stats_carrera(media, posicion, semilla_jugador):
    """Las 7 stats del motor para un jugador de carrera. Mismo jugador = mismo reparto de stats."""
    rng = random.Random(semilla_jugador)
    base = STAT_BASE + (media - 68) * STAT_POR_PUNTO
    return {s: round(base + d + rng.uniform(-5, 5)) for s, d in PERFIL.get(posicion, PERFIL["MF"]).items()}


def generar_calendario(conn, career_id, temporada, semilla):
    """Liga a doble vuelta en cada división. Orden de equipos barajado con la semilla."""
    rng = random.Random(f"{semilla}-{temporada}")
    por_liga = defaultdict(list)
    for c in conn.execute("SELECT id, country, division FROM career_clubs WHERE career_id = ?"
                          " ORDER BY id", (career_id,)):
        por_liga[(c["country"], c["division"])].append(c["id"])
    filas = []
    for (pais, division), ids in por_liga.items():
        rng.shuffle(ids)
        equipos = ids + ([None] if len(ids) % 2 else [])  # impar: uno descansa cada jornada
        n = len(equipos)
        ida = []
        for r in range(n - 1):  # método del círculo: todos contra todos una vez
            pares = [(equipos[i], equipos[n - 1 - i]) for i in range(n // 2)]
            # alternar por jornada: así nadie encadena más de 2 partidos seguidos en casa o fuera
            ida.append([(b, a) if r % 2 else (a, b) for a, b in pares])
            equipos = [equipos[0], equipos[-1]] + equipos[1:-1]
        vuelta = [[(b, a) for a, b in jornada] for jornada in ida]
        for r, jornada in enumerate(ida + vuelta, 1):
            filas += [(career_id, temporada, r, pais, division, a, b) for a, b in jornada if a and b]
    conn.executemany("INSERT INTO career_fixtures (career_id, season, round, country, division,"
                     " home_club_id, away_club_id) VALUES (?, ?, ?, ?, ?, ?, ?)", filas)
    import career_cups  # aquí: career_cups importa career
    career_cups.generar(conn, career_id, temporada, semilla)


def asegurar_calendario(conn, carrera):
    """Las carreras creadas antes de existir el calendario no lo tienen: se crea al entrar."""
    if not conn.execute("SELECT 1 FROM career_fixtures WHERE career_id = ? LIMIT 1",
                        (carrera["id"],)).fetchone():
        with conn:
            generar_calendario(conn, carrera["id"], TEMPORADA_INICIAL, carrera["seed"])


def jornada_actual(conn, career_id):
    """(temporada, siguiente jornada por jugar) o (temporada, None) si la temporada ha acabado."""
    temporada = conn.execute("SELECT MAX(season) FROM career_fixtures WHERE career_id = ?",
                             (career_id,)).fetchone()[0] or TEMPORADA_INICIAL
    r = conn.execute("SELECT MIN(round) FROM career_fixtures WHERE career_id = ? AND season = ?"
                     " AND home_goals IS NULL", (career_id, temporada)).fetchone()[0]
    return temporada, r


def plantilla(conn, career_id, club_id):
    """Jugadores de un club con lo que necesita el motor (sin stats: van según el puesto)."""
    return [dict(r, nombre=r["personaje"]) for r in conn.execute(
        """SELECT cp.id, cp.personaje, cp.media, cp.potencial, cp.age, cp.rol, cp.roles_extra, cp.adapt,
                  cp.form, cp.injured, cp.tec_usos, cp.fatigue, cp.moral, cp.sin_jugar, cp.promesa,
                  cp.suspended, p.posicion, p.elemento, p.arquetipo,
                  p.tecnicas, p.tecnicas_por_tipo, p.sprite_url, p.juego
           FROM career_players cp JOIN players p ON p.id = cp.player_id
           WHERE cp.career_id = ? AND cp.club_id = ?""", (career_id, club_id))]


def puestos(formacion):
    """Los 11 huecos de una formación, p. ej. '4-3-3' -> ['POR', 'LD', 'DFC', ..., 'EI']."""
    return FORMACIONES[formacion]


def media_en(jugador, hueco):
    """Media de un jugador jugando en un hueco (su forma y lesiones aparte). En su puesto natural o
    en uno secundario rinde al 100 %; si no, la penalización se mide desde el más cercano."""
    rol = HUECO_ROL[hueco]
    return jugador["media"] - min(penalizacion_rol(r, rol) for r in roles_de(jugador))


def once_para(jugadores, formacion):
    """El mejor once para una formación: [(jugador, hueco)] en el orden de puestos().
    Por pasadas: primero cada hueco con los mejores de ese rol exacto, luego con los de su
    misma línea, y lo que quede con quien rinda más ahí (con su penalización)."""
    libres = sorted(jugadores, key=lambda j: -j["media"])
    once = [None] * len(puestos(formacion))
    pasadas = [lambda j, h: HUECO_ROL[h] in roles_de(j),
               lambda j, h: LINEA_ROL[rol_de(j)] == linea_hueco(h) or rol_de(j) in ("LAT", "MB") and HUECO_ROL[h] == "CAR",
               lambda j, h: True]
    for encaja in pasadas:
        for i, hueco in enumerate(puestos(formacion)):
            if once[i] is None:
                candidatos = [j for j in libres if encaja(j, hueco)]
                if candidatos:
                    j = max(candidatos, key=lambda j: media_en(j, hueco))
                    libres.remove(j)
                    once[i] = (j, hueco)
    return [x for x in once if x]


def mejor_once(jugadores):
    """El once de más media entre todas las formaciones. Devuelve (formación, [(jugador, puesto)])."""
    return max(((f, once_para(jugadores, f)) for f in FORMAS),
               key=lambda x: sum(media_en(j, p) for j, p in x[1]))


def disponible(j):
    return not j.get("injured") and not j.get("suspended")


def once_guardado(jugadores, formacion, lineup_json):
    """El once que eligió el usuario, si sigue siendo válido (11 jugadores suyos, sin repetir).
    Si no (no ha elegido, o vendió a alguien), None y se usa el automático."""
    if not formacion or formacion not in FORMAS or not lineup_json:
        return None
    ids = json.loads(lineup_json)
    por_id = {j["id"]: j for j in jugadores}
    if len(ids) != 11 or len(set(ids)) != 11 or not all(i in por_id for i in ids):
        return None
    return list(zip((por_id[i] for i in ids), puestos(formacion)))


def cubrir_bajas(once, jugadores):
    """Cambia a los lesionados/sancionados de un once por el mejor suplente disponible para su hueco."""
    usados = {j["id"] for j, _ in once}
    salida = []
    for j, hueco in once:
        if not disponible(j):
            banquillo = [b for b in jugadores if b["id"] not in usados and disponible(b)]
            if banquillo:
                j = max(banquillo, key=lambda b: media_en(b, hueco))
                usados.add(j["id"])
        salida.append((j, hueco))
    return salida


def al_motor(once, semilla, extra=0):
    """[(jugador, hueco)] -> dicts para scoring.simulate_fixture, con stats según el hueco.
    La forma (−3..+3), la moral (−3..+3) y `extra` (ventaja de jugar en casa) suman a su media;
    el cansancio resta (penal_cansancio)."""
    salida = []
    for j, hueco in once:
        linea = linea_hueco(hueco)
        # arquetipo=None: en la carrera no cuentan las afinidades (Tensión, Brecha...), por decisión
        # de Adrián. El motor ignora a quien no tiene arquetipo, así que no dan efectos ni puntos.
        d = dict(j, posicion=linea, arquetipo=None)
        d.update(stats_carrera(media_en(j, hueco) + (j.get("form") or 0) + (j.get("moral") or 0)
                               - penal_cansancio(j) + extra, linea,
                               f"{semilla}-{j['personaje']}"))
        salida.append(d)
    return salida


# --- Estilo de juego y entrenamiento semanal (solo tu club) ---------------------------------------
# Estilo: sube las stats en las que se apoya, más cuanto mejor le encaje tu once (sinergia): el
# encaje es cuánto destacan esas stats sobre las demás en tus once titulares, así que depende de
# la formación (más medios -> toque; más defensas -> muro; más delanteros -> contraataque).
STATS_MOTOR = ("potencia", "control", "tecnica", "presion", "fisico", "agilidad", "inteligencia")
ESTILOS = {
    "equilibrado": ("Equilibrado", (), "Sin puntos fuertes ni débiles."),
    "toque": ("Toque", ("control", "inteligencia"), "Pases y paciencia: mejor con muchos medios."),
    "presion": ("Presión alta", ("presion", "agilidad"), "Robar arriba: cansa más a tus titulares."),
    "contra": ("Contraataque", ("potencia", "agilidad"), "Salir rápido y tirar: mejor con delanteros."),
    "muro": ("Muro", ("fisico", "presion"), "Cerrarse atrás: mejor con muchos defensas."),
}
SINERGIA_MIN, SINERGIA_MAX = -6, 9
PRESION_CANSANCIO = 8         # presión alta: cansancio extra por partido a tus titulares
# Ejercicio de la semana: uno antes de cada partido; da +EJERCICIO_BONO a sus stats en ese partido
# y, si es jornada de liga, tu plantilla mejora un EJERCICIO_RITMO más rápido esa jornada.
EJERCICIOS = {
    "tiro": ("Tiro a puerta", ("potencia", "control")),
    "pase": ("Rondos de pase", ("control", "inteligencia")),
    "defensa": ("Defensa en bloque", ("presion", "fisico")),
    "velocidad": ("Velocidad y regate", ("agilidad", "tecnica")),
    "descanso": ("Recuperación", ()),
}
EJERCICIO_BONO = 4
EJERCICIO_RITMO = 1.15
DESCANSO_EJERCICIO = 15       # "Recuperación": -15 de cansancio a toda la plantilla al momento


def _campo(fila, clave):
    return fila[clave] if clave in fila.keys() else None


def sinergia(motor, estilo):
    """Puntos que el estilo suma a sus stats con este once (lista de al_motor), entre −6 y +9."""
    claves = ESTILOS.get(estilo, ESTILOS["equilibrado"])[1]
    if not claves or not motor:
        return 0
    encaje = sum(sum(d[c] for c in claves) / len(claves) - sum(d[c] for c in STATS_MOTOR) / len(STATS_MOTOR)
                 for d in motor) / len(motor)
    return round(max(SINERGIA_MIN, min(SINERGIA_MAX, 3 + 1.5 * encaje)))


def al_motor_club(once, carrera, club_id, extra=0, once_entero=None):
    """al_motor() y, si es tu club, el estilo de juego y el ejercicio de la semana.
    `once_entero`: para un cambio suelto, el once con el que se mide la sinergia."""
    motor = al_motor(once, carrera["seed"], extra)
    if club_id != carrera["user_club_id"]:
        return motor
    estilo = _campo(carrera, "style") if _campo(carrera, "style") in ESTILOS else "equilibrado"
    bono = sinergia(al_motor(once_entero, carrera["seed"], extra) if once_entero else motor, estilo)
    ejercicio = EJERCICIOS.get(_campo(carrera, "drill"), ("", ()))[1]
    for d in motor:
        for c in ESTILOS[estilo][1]:
            d[c] += bono
        for c in ejercicio:
            d[c] += EJERCICIO_BONO
    return motor


# --- Forma, lesiones y sanciones -----------------------------------------------------------
PROB_FORMA = 0.4        # tras ganar/perder, cada titular sube/baja 1 de forma con esta prob.
FORMA_MAX = 3
PROB_LESION = 0.012     # por titular y partido (~1 lesión cada 4 partidos de un equipo)
# Cansancio 0-100 (career_players.fatigue): cada partido suma CANSANCIO_PARTIDO al que juega y cada
# jornada de liga todos recuperan según el entrenamiento de su club. Un titular que solo juega liga
# se queda en ~25 (sin efecto); las copas entre semana cansan y obligan a rotar.
CANSANCIO_PARTIDO = 25
CANSANCIO_SIN_EFECTO = 40   # por encima resta media: (cansancio - 40) / 12, hasta -5 a 100
# entrenamiento de tu club (careers.training): (recuperación por jornada, ritmo de mejora, lesiones)
ENTRENAMIENTO = {"suave": (35, 0.8, 0.7), "normal": (25, 1.0, 1.0), "duro": (15, 1.3, 1.5)}
NOMBRE_ENTRENAMIENTO = {"suave": "Suave", "normal": "Normal", "duro": "Duro"}
DURACION_LESION = [(1, 40), (2, 25), (3, 15), (5, 12), (8, 6), (12, 2)]  # (jornadas, peso)
PROB_ROJA = 0.007       # por titular y partido: 1 partido de sanción
PROB_RECUPERA_FORMA = 0.5  # los suplentes vuelven hacia forma 0 con esta prob. por jornada
PROB_VUELTA_FORMA = 0.3    # y los titulares, cuando el resultado no les cambia la forma


def penal_cansancio(j):
    """Puntos de media que le quita el cansancio."""
    return max(0, (j.get("fatigue") or 0) - CANSANCIO_SIN_EFECTO) / 12


def _aprender(j, rol, aprendizaje):
    """Suma un partido jugado en `rol` si no lo domina; a los APRENDER_PARTIDOS lo aprende."""
    if rol == "POR" or rol in roles_de(j):
        return
    if min(penalizacion_rol(r, rol) for r in roles_de(j)) > APRENDER_MAX_PENAL:
        return  # demasiado lejos de lo suyo (un central de delantero no "aprende")
    adapt, extra = aprendizaje.get(j["id"], (json.loads(j.get("adapt") or "{}"), j.get("roles_extra") or ""))
    adapt[rol] = adapt.get(rol, 0) + 1
    if adapt[rol] >= APRENDER_PARTIDOS:
        del adapt[rol]
        extra = ",".join([r for r in extra.split(",") if r] + [rol])
        j["roles_extra"] = extra  # ya cuenta para el siguiente partido de la jornada
    aprendizaje[j["id"]] = (adapt, extra)


def elegir_once(conn, carrera, club_id):
    """(plantilla, once) con el que sale un club: tu alineación guardada o la mejor disponible."""
    js = plantilla(conn, carrera["id"], club_id)
    elegido = (once_guardado(js, carrera["formation"], carrera["lineup"])
               if club_id == carrera["user_club_id"] else None)
    if elegido:
        return js, cubrir_bajas(elegido, js)
    # sin alineación guardada (los bots): eligen con la media que tendrían cansados, así rotan solos
    candidatos = [j for j in js if disponible(j)] or js
    por_id = {j["id"]: j for j in candidatos}
    once = mejor_once([dict(j, media=j["media"] - penal_cansancio(j)) for j in candidatos])[1]
    return js, [(por_id[j["id"]], h) for j, h in once]


def partido_pendiente(conn, carrera):
    """Tu partido del próximo clic en Jugar (la copa va antes que la liga), o None."""
    temporada, ronda = jornada_actual(conn, carrera["id"])
    if ronda is None:
        return None
    mios = conn.execute("SELECT * FROM career_fixtures WHERE career_id = ? AND season = ? AND round = ?"
                        " AND home_goals IS NULL AND ? IN (home_club_id, away_club_id)",
                        (carrera["id"], temporada, ronda, carrera["user_club_id"])).fetchall()
    return next((p for p in mios if p["competition"] != "liga"), mios[0] if mios else None)


def jugar_jornada(conn, career_id):
    """Juega la siguiente jornada (ligas y, si toca, copas). Devuelve la jornada jugada o None."""
    from scoring import simulate_fixture  # aquí para que career.py se pueda probar sin Flask
    import career_cups
    import career_duels
    carrera = conn.execute("SELECT * FROM careers WHERE id = ?", (career_id,)).fetchone()
    temporada, ronda = jornada_actual(conn, career_id)
    if ronda is None:
        return None
    partidos = conn.execute("SELECT * FROM career_fixtures WHERE career_id = ? AND season = ?"
                            " AND round = ? AND home_goals IS NULL ORDER BY id",
                            (career_id, temporada, ronda)).fetchall()
    # Si te toca copa esta jornada, se juega aparte ("entre semana"): primero las copas, y la
    # liga en el siguiente clic. Si no juegas copa, todo de una vez.
    copa_mia = any(p["competition"] != "liga" and carrera["user_club_id"] in (p["home_club_id"], p["away_club_id"])
                   for p in partidos)
    if copa_mia:
        partidos = [p for p in partidos if p["competition"] != "liga"]
    rng = random.Random(f"{carrera['seed']}-jornada-{temporada}-{ronda}-{copa_mia}")
    nombres = {c["id"]: c["name"] for c in conn.execute(
        "SELECT id, name FROM career_clubs WHERE career_id = ?", (career_id,))}
    plantillas, onces = {}, {}
    bajas_previas = {r[0] for r in conn.execute(
        "SELECT id FROM career_players WHERE career_id = ? AND (injured > 0 OR suspended > 0)", (career_id,))}

    def once(club_id):
        if club_id not in onces:
            plantillas[club_id], onces[club_id] = elegir_once(conn, carrera, club_id)
        return onces[club_id]

    forma, lesiones, sanciones, stats = {}, {}, {}, []
    entreno = carrera["training"] if carrera["training"] in ENTRENAMIENTO else "normal"
    tecnicas_usadas = {}  # id -> {técnica: veces} en esta jornada
    aprendizaje = {}  # id -> (adapt dict, roles_extra str) de quien ha jugado fuera de sus puestos
    with conn:
        for p in partidos:
            h, a = p["home_club_id"], p["away_club_id"]
            # tu partido, si lo has jugado con duelos, ya tiene el resultado (career_duels)
            oh, oa = once(h), once(a)
            res = career_duels.resultado(conn, career_id, p["id"]) or simulate_fixture(
                al_motor_club(oh, carrera, h, VENTAJA_LOCAL), nombres[h], al_motor_club(oa, carrera, a), nombres[a])
            hg, ag = res["home_goals"], res["away_goals"]
            ganador = h if hg > ag else a if ag > hg else None
            timeline = list(res["timeline"])
            if p["competition"] != "liga" and ganador is None:
                if res.get("ganador_penaltis"):  # tanda jugada por ti (career_duels): ya está en la crónica
                    ganador = h if res["ganador_penaltis"] == "home" else a
                else:
                    ganador = rng.choice((h, a))
                    timeline.append(f"🥅 Empate: pasa {nombres[ganador]} en los penaltis")
            liga = (f"{p['country']} {p['division']}" if p["competition"] == "liga"
                    else career_cups.nombre_competicion(p["competition"], p["country"]))
            for club, puntos, resultado in ((h, res["home_players"], (hg > ag) - (hg < ag)),
                                            (a, res["away_players"], (ag > hg) - (ag < hg))):
                for j, hueco in onces[club]:
                    _aprender(j, HUECO_ROL[hueco], aprendizaje)
                    r = puntos.get(j["id"]) or {}
                    stats.append((career_id, temporada, j["id"], club, p["competition"], 1,
                                  r.get("goals", 0), r.get("assists", 0), r.get("points", 0), liga))
                    f = forma.get(j["id"], j.get("form") or 0)
                    if resultado and rng.random() < PROB_FORMA:
                        f = max(-FORMA_MAX, min(FORMA_MAX, f + resultado))
                    elif f and rng.random() < PROB_VUELTA_FORMA:  # sin esto las rachas se eternizan
                        f -= 1 if f > 0 else -1
                    forma[j["id"]] = f
                    riesgo = (1 + (j.get("fatigue") or 0) / 100) * (
                        ENTRENAMIENTO[entreno][2] if club == carrera["user_club_id"] else 1)
                    if rng.random() < PROB_LESION * riesgo:
                        n = rng.choices([d for d, _ in DURACION_LESION], weights=[w for _, w in DURACION_LESION])[0]
                        lesiones[j["id"]] = n
                        timeline.append(f"🚑 {j['personaje']} ({nombres[club]}) se lesiona: {n} jornada{'s' if n > 1 else ''}")
                    elif rng.random() < PROB_ROJA:
                        sanciones[j["id"]] = 1
                        timeline.append(f"🟥 Roja a {j['personaje']} ({nombres[club]}): 1 partido de sanción")
            for ev in res["events"]:  # supertécnicas que han salido: suben de nivel (career_duels)
                if ev.get("super_technique") and ev.get("player_id") and ev.get("technique_name"):
                    usos = tecnicas_usadas.setdefault(ev["player_id"], {})
                    usos[ev["technique_name"]] = usos.get(ev["technique_name"], 0) + 1
            mio = carrera["user_club_id"] in (h, a)
            conn.execute("UPDATE career_fixtures SET home_goals = ?, away_goals = ?, timeline = ?,"
                         " winner_club_id = ? WHERE id = ?",
                         (hg, ag, json.dumps(timeline, ensure_ascii=False) if mio else None, ganador, p["id"]))
            if mio:  # para la repetición en directo (static/replay.js, la misma del fantasy)
                def lineup(club):
                    return json.dumps([{"id": j["id"], "nombre": j["personaje"], "posicion": linea_hueco(hu),
                                        "sprite_url": j.get("sprite_url")} for j, hu in onces[club]], ensure_ascii=False)
                conn.execute("UPDATE career_fixtures SET events_json = ?, home_lineup_json = ?, away_lineup_json = ?"
                             " WHERE id = ?", (json.dumps(res["events"], ensure_ascii=False), lineup(h), lineup(a), p["id"]))
        # suplentes: la forma vuelve poco a poco a 0
        titulares = {j["id"] for o in onces.values() for j, _ in o}
        for js in plantillas.values():
            for j in js:
                if j["id"] not in titulares and j.get("form") and rng.random() < PROB_RECUPERA_FORMA:
                    forma[j["id"]] = j["form"] - (1 if j["form"] > 0 else -1)
        conn.executemany("UPDATE career_players SET form = ? WHERE id = ?", [(f, i) for i, f in forma.items()])
        # cansancio: en las jornadas de liga todos recuperan (tu club según tu entrenamiento); el que juega se cansa
        if any(p["competition"] == "liga" for p in partidos):
            conn.execute("UPDATE career_players SET fatigue = MAX(0, fatigue - ?) WHERE career_id = ?"
                         " AND club_id IS NOT ?", (ENTRENAMIENTO["normal"][0], career_id, carrera["user_club_id"]))
            conn.execute("UPDATE career_players SET fatigue = MAX(0, fatigue - ?) WHERE club_id = ?",
                         (ENTRENAMIENTO[entreno][0], carrera["user_club_id"]))
        conn.executemany("UPDATE career_players SET fatigue = MIN(100, fatigue + ?) WHERE id = ?",
                         [(CANSANCIO_PARTIDO, i) for i in titulares])
        mio_jugo = carrera["user_club_id"] in onces
        ejercicio = _campo(carrera, "drill")
        if mio_jugo:  # tu partido de este paso: presión alta cansa más; el ejercicio de la semana se gasta
            if _campo(carrera, "style") == "presion":
                conn.executemany("UPDATE career_players SET fatigue = MIN(100, fatigue + ?) WHERE id = ?",
                                 [(PRESION_CANSANCIO, j["id"]) for j, _ in onces[carrera["user_club_id"]]])
            conn.execute("UPDATE careers SET drill = NULL WHERE id = ?", (career_id,))
        previos = {j["id"]: json.loads(j.get("tec_usos") or "{}") for js in plantillas.values() for j in js}
        for i, nuevos in tecnicas_usadas.items():
            total = previos.get(i, {})
            for n, v in nuevos.items():
                total[n] = total.get(n, 0) + v
            conn.execute("UPDATE career_players SET tec_usos = ? WHERE id = ?", (json.dumps(total, ensure_ascii=False), i))
        conn.executemany("UPDATE career_players SET adapt = ?, roles_extra = ? WHERE id = ?",
                         [(json.dumps(a), r, i) for i, (a, r) in aprendizaje.items()])
        # las bajas que ya había se descuentan una jornada; las nuevas empiezan a contar ahora
        conn.executemany("UPDATE career_players SET injured = MAX(0, injured - 1), suspended = MAX(0, suspended - 1)"
                         " WHERE id = ?", [(i,) for i in bajas_previas])
        conn.executemany("UPDATE career_players SET injured = ? WHERE id = ?", [(n, i) for i, n in lesiones.items()])
        conn.executemany("UPDATE career_players SET suspended = ? WHERE id = ?", [(n, i) for i, n in sanciones.items()])
        conn.executemany(
            """INSERT INTO career_player_stats (career_id, season, player_id, club_id, competition,
                   apps, goals, assists, points, league) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(career_id, season, player_id, club_id, competition) DO UPDATE SET
                   apps = apps + excluded.apps, goals = goals + excluded.goals,
                   assists = assists + excluded.assists, points = points + excluded.points""", stats)
        career_cups.avanzar(conn, carrera, temporada, ronda)
        if not copa_mia:  # la evolución va con las jornadas de liga
            evolucion_jornada(conn, career_id, {s[2]: s[8] for s in stats if s[2] in titulares}, rng,
                              carrera["user_club_id"], ENTRENAMIENTO[entreno][1]
                              * (EJERCICIO_RITMO if mio_jugo and ejercicio and ejercicio != "descanso" else 1))
    return ronda


PLAZAS_ASCENSO = 3     # suben los 3 primeros de 2ª y bajan los 3 últimos de 1ª, en cada país

# --- Edad y evolución -------------------------------------------------------------------
# Edad "futbolística": la del anime (12-14 años) no sirve para una carrera de muchas temporadas.
# Las edades se reparten con la forma que tendría una liga estable (la misma gente de cada edad
# hasta los 30 y luego cada vez menos, según las retiradas), para que no se retire una generación
# entera de golpe. El curso escolar solo ordena: los de primaria salen más jóvenes que los de
# Grade 9 y estos más que los adultos, con algo de azar (ORDEN_CURSO ± AZAR_CURSO).
ORDEN_CURSO = {"Elementary": 0, "Child": 0, "Grade 7": 1, "Grade 8": 2, "Grade 9": 3,
               "Exobeing": 3, "High School": 4, "Adult": 5, "Elder": 6}
AZAR_CURSO = 2.0
EDAD_MIN, EDAD_MAX = 16, 36
EDAD_MAX_INICIAL = 29  # Adrián: "33 es mucho", máximo 28-29 al empezar
# (edad máxima, rango) -> parte de lo que le falta para su potencial que gana cada temporada;
# a partir de 30, puntos de media que pierde.
# Evolución durante la temporada, jornada a jornada (evolucion_jornada). Hasta los 29: parte de lo
# que le falta para su potencial que gana en una temporada entera; desde los 30: puntos que pierde.
# Adrián (2026-11-09): con 0.18/0.10/0.03 un titular joven subía ~1 punto por temporada; ahora ~3-4,
# más si juega bien (RENDIMIENTO).
CRECIMIENTO_EDAD = [(21, 0.45), (25, 0.28), (29, 0.10)]
DECLIVE_EDAD = [(31, 1.5), (33, 2.5), (99, 4.0)]
# Cuanto mejor es, más le cuesta mejorar (sin esto en 3 temporadas había ~50 jugadores de 90+;
# simulado: con este freno se mantienen ~5 de 90+ y ~50 de 85+ temporada tras temporada).
FRENO_MEDIA = [(73, 1.0), (79, 0.8), (85, 0.4), (99, 0.12)]
JORNADAS_TEMPORADA = 40      # para repartir el cambio de una temporada en pasitos de ±1
FACTOR_JUGAR = (1.4, 0.6)    # hasta los 29: jugar esa jornada acelera, no jugar frena
# Si juega, el 1.4 se multiplica por puntos del partido / PUNTOS_NORMALES (entre 0.4 y 2):
# un partidazo le hace crecer el doble que uno normal.
PUNTOS_NORMALES = 5.2        # media de puntos por partido en la carrera
RENDIMIENTO = (0.4, 2.0)
# prob. de retirarse con esa edad o menos: empieza pronto y suave para que no se vayan todos a la vez
RETIRADA = [(31, 0.05), (32, 0.1), (33, 0.2), (34, 0.35), (35, 0.55), (99, 0.85)]
MEDIA_MINIMA_PRO = 50   # con 30 o más y por debajo de esto, se retira
MIN_LIBRES = 400        # además del relevo normal, si quedan menos libres vuelven más juveniles


def _pesos_edad():
    """Peso de cada edad en una liga estable: 1 hasta que empiezan las retiradas, y luego lo que
    sobrevive a ellas."""
    pesos, vivo = {}, 1.0
    for edad in range(EDAD_MIN, EDAD_MAX + 1):
        pesos[edad] = vivo
        if edad >= 31:
            vivo *= 1 - next(p for tope, p in RETIRADA if edad <= tope)
    return pesos


def edades_iniciales(cursos, rng):
    """[curso de cada jugador] -> [edad de cada jugador], en el mismo orden."""
    # al empezar nadie pasa de EDAD_MAX_INICIAL: si no, la 1ª temporada se retiran demasiados
    pesos = {e: w for e, w in _pesos_edad().items() if e <= EDAD_MAX_INICIAL}
    edades = sorted(rng.choices(list(pesos), weights=list(pesos.values()), k=len(cursos)))
    orden = sorted(range(len(cursos)), key=lambda i: ORDEN_CURSO.get(cursos[i], 3) + rng.uniform(-AZAR_CURSO, AZAR_CURSO))
    salida = [0] * len(cursos)
    for edad, i in zip(edades, orden):
        salida[i] = edad
    return salida


def asegurar_edades(conn, career_id, semilla):
    """Pone edad a los jugadores que no la tengan (carreras nuevas o de antes de existir la edad),
    y apunta su media de partida si no está (para el resumen de fin de temporada)."""
    if conn.execute("SELECT 1 FROM career_players WHERE career_id = ? AND media_temporada IS NULL LIMIT 1",
                    (career_id,)).fetchone():
        with conn:
            conn.execute("UPDATE career_players SET media_temporada = media WHERE career_id = ?"
                         " AND media_temporada IS NULL", (career_id,))
    filas = conn.execute(
        """SELECT cp.id, p.grupo_edad, p.anio_escolar FROM career_players cp
           JOIN players p ON p.id = cp.player_id WHERE cp.career_id = ? AND cp.age IS NULL ORDER BY cp.id""",
        (career_id,)).fetchall()
    if filas:
        rng = random.Random(f"{semilla}-edades")
        cursos = [f["anio_escolar"] if f["anio_escolar"] and f["anio_escolar"] != "-" else f["grupo_edad"]
                  for f in filas]
        with conn:
            conn.executemany("UPDATE career_players SET age = ? WHERE id = ?",
                             [(e, f["id"]) for e, f in zip(edades_iniciales(cursos, rng), filas)])


def cambio_esperado(media, potencial, edad, jugo=None, puntos=None):
    """Puntos de media que ganaría (o perdería, si es negativo) en una temporada entera a este ritmo.
    `jugo`: si ha jugado esa jornada; `puntos`: los que hizo en ese partido (cuanto mejor, más crece)."""
    for tope, tasa in CRECIMIENTO_EDAD:
        if edad <= tope:
            factor = 1.0 if jugo is None else FACTOR_JUGAR[0 if jugo else 1]
            if jugo and puntos is not None:
                factor *= max(RENDIMIENTO[0], min(RENDIMIENTO[1], puntos / PUNTOS_NORMALES))
            freno = next(f for tope, f in FRENO_MEDIA if media <= tope)
            return max(0, potencial - media) * tasa * factor * freno
    return -next(p for tope, p in DECLIVE_EDAD if edad <= tope)


def evolucion_jornada(conn, career_id, jugaron, rng, club_entreno=None, ritmo=1.0):
    """Tras una jornada de liga, cada jugador sube o baja 1 punto con probabilidad
    cambio_esperado / JORNADAS_TEMPORADA: así la evolución va poco a poco durante la temporada.
    `jugaron`: {id: puntos en el partido} de los titulares. Los de `club_entreno` (el tuyo) mejoran
    a `ritmo` (según tu entrenamiento)."""
    cambios = []
    for j in conn.execute("SELECT id, club_id, media, potencial, age FROM career_players WHERE career_id = ?"
                          " AND retired = 0 AND age IS NOT NULL", (career_id,)):
        d = cambio_esperado(j["media"], j["potencial"], j["age"], j["id"] in jugaron, jugaron.get(j["id"]))
        if club_entreno and j["club_id"] == club_entreno:
            # entrenar duro también frena el declive de los veteranos (y suave lo acelera): si no,
            # con una plantilla mayor el entrenamiento suave salía gratis
            d *= ritmo if d > 0 else 2 - ritmo
        if d and rng.random() < abs(d) / JORNADAS_TEMPORADA:
            cambios.append((max(40, j["media"] + (1 if d > 0 else -1)), j["id"]))
    conn.executemany("UPDATE career_players SET media = ? WHERE id = ?", cambios)


def se_retira(media, edad, rng):
    if edad >= 30 and media < MEDIA_MINIMA_PRO:
        return True
    prob = next((p for tope, p in RETIRADA if edad <= tope), 0) if edad >= 31 else 0
    return rng.random() < prob


def es_filial(nombre):
    """Los filiales (Real Sociedad B, Celta Fortuna...) no pueden subir a la liga de su primer equipo."""
    return nombre.endswith(" B") or nombre in {"Celta Fortuna"}


def nueva_temporada(conn, career_id):
    """Cierra la temporada acabada: ascensos/descensos, mejora de jugadores y calendario nuevo.
    Devuelve {"temporada", "campeones": {liga: club}, "suben": [...], "bajan": [...],
    "mejoras": [(personaje, antes, después)]} o None si la temporada no ha terminado."""
    carrera = conn.execute("SELECT * FROM careers WHERE id = ?", (career_id,)).fetchone()
    temporada, ronda = jornada_actual(conn, career_id)
    if ronda is not None:
        return None
    resumen = {"temporada": temporada, "campeones": {}, "suben": [], "bajan": [], "mejoras": []}
    paises = [r["country"] for r in conn.execute(
        "SELECT country, MIN(id) FROM career_clubs WHERE career_id = ? GROUP BY country ORDER BY MIN(id)",
        (career_id,))]
    cambios = []
    for pais in paises:
        primera = clasificacion(conn, career_id, temporada, pais, 1)
        segunda = clasificacion(conn, career_id, temporada, pais, 2)
        resumen["campeones"][f"{pais} 1ª"] = primera[0]["name"]
        resumen["campeones"][f"{pais} 2ª"] = segunda[0]["name"]
        bajan = primera[-PLAZAS_ASCENSO:]
        suben = [t for t in segunda if not es_filial(t["name"])][:PLAZAS_ASCENSO]
        cambios += [(2, t["club_id"]) for t in bajan] + [(1, t["club_id"]) for t in suben]
        resumen["bajan"] += [f"{t['name']} ({pais})" for t in bajan]
        resumen["suben"] += [f"{t['name']} ({pais})" for t in suben]

    asegurar_edades(conn, career_id, carrera["seed"])
    rng = random.Random(f"{carrera['seed']}-evolucion-{temporada}")
    cambios_jugadores, retirados = [], []
    resumen["retirados"], resumen["juveniles"] = [], 0
    for j in conn.execute("SELECT id, personaje, media, potencial, club_id, age, media_temporada FROM career_players"
                          " WHERE career_id = ? AND retired = 0 ORDER BY id", (career_id,)).fetchall():
        nueva = j["media"]  # la evolución ya ha ido pasando jornada a jornada (evolucion_jornada)
        if se_retira(nueva, j["age"] + 1, rng):
            retirados.append((j["id"],))
            if j["club_id"] == carrera["user_club_id"]:
                resumen["retirados"].append((j["personaje"], j["age"] + 1))
            continue
        cambios_jugadores.append((nueva, j["age"] + 1, j["id"]))
        inicio = j["media_temporada"] if j["media_temporada"] is not None else nueva
        if nueva != inicio and j["club_id"] == carrera["user_club_id"]:
            resumen["mejoras"].append((j["personaje"], inicio, nueva))
    resumen["mejoras"].sort(key=lambda m: m[1] - m[2])  # los que más suben primero, los que bajan al final
    resumen["n_retirados"] = len(retirados)

    with conn:
        conn.executemany("UPDATE career_clubs SET division = ? WHERE id = ?", cambios)
        conn.executemany("UPDATE career_players SET media = ?, age = ?, media_temporada = media WHERE id = ?",
                         cambios_jugadores)
        # retired guarda la temporada en que se retiró (así no "renace" el mismo verano)
        conn.executemany(f"UPDATE career_players SET retired = {temporada}, club_id = NULL, listed = 0,"
                         " loan_from = NULL WHERE id = ?",
                         retirados)
        # Relevo: cada temporada vuelven como juveniles de 16-21 años (media baja, su potencial de
        # siempre, como los regens del FIFA) tantos retirados de temporadas anteriores como se
        # retiran en esta, y más si escasean los agentes libres. Así la población no se vacía y
        # las edades se van mezclando.
        libres = conn.execute("SELECT COUNT(*) FROM career_players WHERE career_id = ? AND club_id IS NULL"
                              " AND retired = 0", (career_id,)).fetchone()[0]
        de_ahora = {r[0] for r in retirados}
        antiguos = [r[0] for r in conn.execute("SELECT id FROM career_players WHERE career_id = ?"
                                               " AND retired > 0 AND retired < ? ORDER BY id", (career_id, temporada))
                    if r[0] not in de_ahora]
        cuantos = min(len(antiguos), max(len(retirados), MIN_LIBRES - libres))
        vuelven = rng.sample(antiguos, cuantos)
        conn.executemany("UPDATE career_players SET retired = 0, age = ?, media = ?, media_temporada = NULL, salary = NULL,"
                         " contract_until = NULL WHERE id = ?",
                         [(rng.randint(16, 21), rng.randint(45, 56), v) for v in vuelven])
        resumen["juveniles"] = len(vuelven)
        generar_calendario(conn, career_id, temporada + 1, carrera["seed"])
        conn.execute("UPDATE careers SET season = ? WHERE id = ?", (temporada + 1, career_id))
    return resumen


def clasificacion(conn, career_id, temporada, country, division):
    """Clasificación de una liga en una temporada: puntos, diferencia de goles, goles a favor.
    Sale de los partidos de esa liga (no de la división actual del club: puede haber ascendido)."""
    filas = {c["id"]: {"club_id": c["id"], "name": c["name"], "stars": c["stars"],
                       "pj": 0, "g": 0, "e": 0, "p": 0, "gf": 0, "gc": 0, "pts": 0}
             for c in conn.execute(
                 """SELECT id, name, stars FROM career_clubs WHERE id IN (
                        SELECT home_club_id FROM career_fixtures WHERE career_id = ? AND season = ?
                        AND country = ? AND division = ? AND competition = 'liga')""",
                 (career_id, temporada, country, division))}
    for f in conn.execute("SELECT home_club_id h, away_club_id a, home_goals hg, away_goals ag"
                          " FROM career_fixtures WHERE career_id = ? AND season = ? AND country = ?"
                          " AND division = ? AND competition = 'liga' AND home_goals IS NOT NULL",
                          (career_id, temporada, country, division)):
        for club, gf, gc in ((f["h"], f["hg"], f["ag"]), (f["a"], f["ag"], f["hg"])):
            t = filas[club]
            t["pj"] += 1; t["gf"] += gf; t["gc"] += gc
            if gf > gc: t["g"] += 1; t["pts"] += 3
            elif gf == gc: t["e"] += 1; t["pts"] += 1
            else: t["p"] += 1
    return sorted(filas.values(), key=lambda t: (-t["pts"], -(t["gf"] - t["gc"]), -t["gf"], t["name"]))


def _comprobar(reparto, clubes):
    """Autocomprobación: plantillas llenas, mínimos cumplidos, un personaje una sola vez."""
    assert len({j["personaje"] for j in reparto}) == len(reparto)
    por_club = defaultdict(list)
    for j in reparto:
        if j["club"] is not None:
            por_club[j["club"]].append(j)
    assert len(por_club) == len(clubes), "hay clubes sin jugadores"
    for i, js in por_club.items():
        c = Counter(j["posicion"] for j in js)
        assert len(js) == PLANTILLA, f"{clubes[i]['name']}: {len(js)} jugadores"
        for pos, m in MINIMOS.items():
            assert c[pos] >= m, f"{clubes[i]['name']}: {c[pos]} {pos}, mínimo {m}"
    return por_club


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probar", action="store_true", help="reparto de prueba, sin base de datos")
    ap.add_argument("--semilla", type=int, default=1)
    args = ap.parse_args()
    if not args.probar:
        ap.error("de momento solo hay --probar; las carreras se crean desde la app")

    clubes = cargar_clubes()
    reparto = repartir(_valoraciones_con_posicion(), clubes, args.semilla)
    por_club = _comprobar(reparto, clubes)
    libres = [j for j in reparto if j["club"] is None]
    print(f"Semilla {args.semilla}: {len(clubes)} clubes x {PLANTILLA}, "
          f"{len(reparto) - len(libres)} colocados, {len(libres)} libres "
          f"(media de los libres {sum(j['media'] for j in libres) / max(1, len(libres)):.1f})")

    def media(i):
        js = sorted(por_club[i], key=lambda j: -j["media"])[:11]
        return sum(j["media"] for j in js) / len(js)

    print("\nMedia del once ideal por estrellas y división:")
    grupos = defaultdict(list)
    for i, c in enumerate(clubes):
        grupos[(c["division"], c["stars"])].append(media(i))
    for (d, e), ms in sorted(grupos.items(), key=lambda x: (x[0][0], -x[0][1])):
        print(f"  {d}ª {'★' * e:<5} {len(ms):3} clubes  {min(ms):.0f}-{max(ms):.0f} (media {sum(ms)/len(ms):.1f})")
    print("\nDónde acaban algunos:")
    for n in ["Axel Blaze", "Mark Evans", "Shawn Froste", "Aiden Froste", "Rubú", "Meteo Garnet"]:
        j = next((j for j in reparto if j["personaje"] == n), None)
        if j:
            sitio = clubes[j["club"]]["name"] if j["club"] is not None else "libre"
            print(f"  {j['media']}  {n:<14} {j['posicion']}  -> {sitio}")


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# Estadísticas y premios
# ---------------------------------------------------------------------------
MIN_PARTIDOS_NOTA = 10      # para salir en "mejores notas"
MIN_PARTIDOS_BALON = 20     # para optar al mejor jugador de la temporada


def ranking_stats(conn, career_id, temporada, liga=None, orden="goals", limite=20):
    """Ranking de jugadores en una temporada (y liga/copa si se da): goles, asistencias o nota."""
    orden_sql = {"goals": "goles DESC, partidos ASC", "assists": "asistencias DESC, partidos ASC",
                 "nota": "nota DESC"}[orden]
    filtro, args = "", [career_id, temporada]
    if liga:
        filtro, args = " AND s.league = ?", args + [liga]
    minimo = MIN_PARTIDOS_NOTA if orden == "nota" else 1
    return [dict(r) for r in conn.execute(
        f"""SELECT s.player_id, cp.personaje, p.posicion, cp.rol, p.sprite_url, GROUP_CONCAT(DISTINCT c.name) AS club,
                   SUM(s.apps) AS partidos, SUM(s.goals) AS goles, SUM(s.assists) AS asistencias,
                   ROUND(SUM(s.points) * 1.0 / SUM(s.apps), 2) AS nota
            FROM career_player_stats s JOIN career_players cp ON cp.id = s.player_id
            JOIN players p ON p.id = cp.player_id JOIN career_clubs c ON c.id = s.club_id
            WHERE s.career_id = ? AND s.season = ?{filtro}
            GROUP BY s.player_id HAVING SUM(s.apps) >= {minimo}
            ORDER BY {orden_sql} LIMIT ?""", args + [limite])]


def ligas_con_stats(conn, career_id, temporada):
    return [r[0] for r in conn.execute(
        "SELECT league FROM career_player_stats WHERE career_id = ? AND season = ? AND league IS NOT NULL"
        " GROUP BY league ORDER BY MIN(competition = 'liga') DESC, league", (career_id, temporada))]


def premios(conn, career_id, temporada):
    """Pichichi de cada 1ª división, máximo goleador de cada copa y mejor jugador del año."""
    salida = {"pichichis": {}, "mejor": None}
    for liga in ligas_con_stats(conn, career_id, temporada):
        if liga.endswith(" 1") or not liga[-1].isdigit():
            top = ranking_stats(conn, career_id, temporada, liga, "goals", 1)
            if top:
                nombre = liga[:-2] + " 1ª" if liga.endswith(" 1") else liga
                salida["pichichis"][nombre] = top[0]
    mejores = [j for j in ranking_stats(conn, career_id, temporada, None, "nota", 50)
               if j["partidos"] >= MIN_PARTIDOS_BALON]
    salida["mejor"] = mejores[0] if mejores else None
    return salida


def historial(conn, career_id, player_id):
    """Temporadas de un jugador: club, partidos, goles, asistencias y nota (todas las competiciones)."""
    return [dict(r) for r in conn.execute(
        """SELECT s.season, c.name AS club, SUM(s.apps) AS partidos, SUM(s.goals) AS goles,
                  SUM(s.assists) AS asistencias, ROUND(SUM(s.points) * 1.0 / SUM(s.apps), 2) AS nota
           FROM career_player_stats s JOIN career_clubs c ON c.id = s.club_id
           WHERE s.career_id = ? AND s.player_id = ? GROUP BY s.season, s.club_id ORDER BY s.season DESC""",
        (career_id, player_id))]
