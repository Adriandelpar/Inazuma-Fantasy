"""
career_duels.py — Tu partido de la carrera jugado con duelos (estilo Inazuma Eleven de Nintendo).

Cómo funciona:
  1. preparar(): el motor normal (scoring.simulate_fixture) simula tu partido entero, y de ahí salen
     las JUGADAS clave: todos los goles y algunos disparos más (JUGADAS_MIN..JUGADAS_MAX).
  2. Cada jugada se decide con duelos en los que eliges tú: primero regate contra robo y, si el
     atacante gana, tiro contra parada. Atacando eliges cómo regatear/tirar; defendiendo, cómo
     robar/parar. Cada opción usa una stat del jugador y cada opción defensiva "lee" una de ataque.
  3. Supertécnica: gana el duelo seguro, salvo que el rival use otra más fuerte. Hay
     SUPERTECNICAS por equipo y partido, para ti y para el rival.
  4. Al acabar, el resultado de las jugadas sustituye al del motor y jugar_jornada (career.py)
     lo usa en vez de simular (resultado()). El resto del partido (pases, puntos...) es del motor.
"""
import json
import random
import zlib

JUGADAS_MIN, JUGADAS_MAX = 7, 9
# Supertécnicas por equipo y partido; el mismo jugador puede usar varias (probado con 2 y 1 por
# jugador: Adrián prefirió 3 sin límite por jugador).
SUPERTECNICAS = 3
# Prob. de ganar el atacante con stats iguales (la parada parte más igualada que el regate).
BASE = {"regate": 0.7, "tiro": 0.6}
LEER = 0.15                  # si la defensa lee tu opción, -15 %; si no, +15 %
PROB_SUPER_RIVAL = {"regate": 0.3, "tiro": 0.45}
# El rival se guarda menos las suyas si va perdiendo o si a ti ya no te quedan (nada se las puede parar).
SUPER_RIVAL_EXTRA = 0.25

# fase -> (opciones del atacante, opciones del defensor); opción -> (nombre, stat)
OPCIONES = {
    "regate": ({"velocidad": ("Velocidad", "agilidad"), "habilidad": ("Habilidad", "tecnica")},
               {"anticipar": ("Anticipar", "presion"), "entrada": ("Entrada", "fisico")}),
    "tiro": ({"colocado": ("Colocado", "control"), "potente": ("Potente", "potencia")},
             {"estirada": ("Estirada", "agilidad"), "blocar": ("Blocar", "fisico")}),
}
# (opción del atacante, opción del defensor) en las que la defensa acierta
LEE = {("velocidad", "anticipar"), ("habilidad", "entrada"), ("colocado", "estirada"), ("potente", "blocar"),
       ("raso", "cortar"), ("alto", "marcar")}
# Jugada en el campo: cuando atacas eliges el camino (ruta()); el rival lo elige con VIA_RIVAL.
#   regate: te vas del defensa (BASE regate) y tiras con ventaja (+REGATE_BONO, te plantas solo)
#   pase:   más seguro (BASE pase), pero tira el compañero que elijas (sus stats, su elemento, su técnica)
#   lejos:  sin duelo previo, pero el tiro sale con -LEJOS
OPCIONES["pase"] = ({"raso": ("Pase raso", "control"), "alto": ("Pase alto", "tecnica")},
                    {"cortar": ("Cortar", "presion"), "marcar": ("Marcar", "inteligencia")})
BASE["pase"] = 0.8
REGATE_BONO, LEJOS = 0.08, 0.20
VIA_RIVAL = [("regate", 60), ("pase", 25), ("lejos", 15)]
PRIMERA_FASE = {"regate": "regate", "pase": "pase", "lejos": "tiro"}
# categoría de supertécnica (seed: tecnicas_por_tipo) para (fase, ataca?)
CATEGORIA = {("regate", True): "regate", ("regate", False): "defensa",
             ("tiro", True): "tiro", ("tiro", False): "porteria"}
TIROS = ("goal", "save", "block", "shot_off")
# Elementos (como en los juegos): fuego > bosque > viento > montaña > fuego. El que tiene ventaja
# suma ELEMENTO a su probabilidad, o a la fuerza de su supertécnica (x100).
ELEMENTO = 0.10
EMOJI_ELEMENTO = {"Fire": "🔥", "Forest": "🌳", "Wind": "🌪️", "Mountain": "⛰️"}
NOMBRE_ELEMENTO = {"Fire": "Fuego", "Forest": "Bosque", "Wind": "Viento", "Mountain": "Montaña"}
# La IA se fija en lo que más repites: con al menos MIN_HABITO elecciones en esa fase, te "lee"
# con prob. = parte de veces que repites esa opción x LEER_HABITO (hasta 60 %).
MIN_HABITO, LEER_HABITO = 2, 0.7
# Nivel de una supertécnica según las veces que ha salido en partido (career_players.tec_usos):
# (usos mínimos, nivel, fuerza extra)
NIVELES_TECNICA = [(15, 4, 18), (8, 3, 12), (3, 2, 6), (0, 1, 0)]
# Barra de precisión: en cada duelo un marcador recorre la barra y lo paras al elegir la opción.
# La zona buena de cada opción es más ancha cuanto mejor es tu stat frente a las del rival.
# Dentro de la zona tu probabilidad sube (más cuanto más al centro); fuera, baja.
ZONA_BASE, ZONA_POR_PUNTO, ZONA_MIN, ZONA_MAX = 0.16, 0.0025, 0.07, 0.28
ZONA_ELEMENTO = 0.03          # la ventaja de elemento también agranda (o encoge) la zona
ZONA_SUPER = 0.11             # supertécnica: zona estrecha; si fallas, se gasta y sale una jugada normal
BONO_ZONA = (0.08, 0.14)      # dentro: +8 % en el borde, hasta +22 % en el centro
FALLO_ZONA = 0.15             # fuera: −15 %
PERFECTO = 0.8                # precisión (0 borde .. 1 centro) desde la que es "¡Perfecto!"
# Descanso: mentalidad para la 2ª parte -> (suma a tus ataques, suma a los ataques del rival)
# Intercambio real (antes ofensiva y defensiva daban +5 % neto y "equilibrada" nunca convenía):
# ofensiva = partido abierto para los dos; defensiva = cerrado para los dos.
MENTALIDAD = {"equilibrada": (0, 0), "ofensiva": (0.10, 0.10), "defensiva": (-0.10, -0.10)}
MENTALIDAD_NOMBRE = {"equilibrada": "Equilibrada", "ofensiva": "Ofensiva", "defensiva": "Defensiva"}
CAMBIOS = 3
# Penaltis (copas, si acaba en empate): eliges a dónde tiras o a dónde se tira tu portero.
DIRECCIONES = {"izquierda": "izquierda", "centro": "centro", "derecha": "derecha"}
PEN_GOL = 0.92       # portero al otro lado: gol salvo que se vaya fuera
PEN_PARADA = 0.6     # portero al mismo lado: prob. de parar con stats iguales (portero agilidad vs potencia)
# Cada jugador tiene un lado favorito (fijo): el rival tira/se tira ahí el PEN_FAVORITO de las veces.
# El del portero lo ves en la propia tanda (se tira muchas veces); el del tirador, si lo has ojeado.
PEN_FAVORITO = 0.6
TANDA = 5


def _jugador(d):
    """Jugador para los duelos. Las stats del motor salen del perfil del puesto (todos los porteros con
    más agilidad que físico, todos los delanteros con más potencia que control...), así que siempre
    convenía la misma opción. Aquí cada jugador tiene su estilo, fijo por su nombre: la mitad de los
    porteros son de blocar, la mitad de los tiradores de tiro colocado y la mitad de regate en velocidad."""
    tec = d.get("tecnicas_por_tipo") or "{}"
    stats = {s: d[s] for s in ("potencia", "control", "tecnica", "presion", "fisico", "agilidad", "inteligencia")}
    estilo = zlib.crc32(d["nombre"].encode())
    if d.get("posicion") == "GK":
        if estilo & 1:
            stats["agilidad"], stats["fisico"] = stats["fisico"], stats["agilidad"]
    else:
        if estilo & 1:
            stats["potencia"], stats["control"] = stats["control"], stats["potencia"]
        if estilo & 2:
            stats["agilidad"], stats["tecnica"] = stats["tecnica"], stats["agilidad"]
    return {"id": d["id"], "nombre": d["nombre"], "sprite_url": d.get("sprite_url"), "elemento": d.get("elemento"),
            "stats": stats,
            "tecnicas": tec if isinstance(tec, dict) else json.loads(tec),
            "usos": json.loads(d.get("tec_usos") or "{}")}


def nivel_tecnica(usos):
    """(nivel, fuerza extra) de una supertécnica que ha salido `usos` veces."""
    return next((nv, extra) for minimo, nv, extra in NIVELES_TECNICA if usos >= minimo)


def ventaja_elemento(a, b):
    """+1 si el elemento a gana al b, -1 si pierde, 0 si nada."""
    from scoring import ELEMENT_ADVANTAGE
    return 1 if ELEMENT_ADVANTAGE.get(a) == b else -1 if ELEMENT_ADVANTAGE.get(b) == a else 0


def preparar(conn, carrera, fixture):
    """Simula tu partido con el motor y guarda las jugadas que vas a decidir tú."""
    from career import VENTAJA_LOCAL, al_motor_club, elegir_once
    from scoring import simulate_fixture
    import career_market
    h, a = fixture["home_club_id"], fixture["away_club_id"]
    nombres = {c["id"]: c["name"] for c in conn.execute(
        "SELECT id, name FROM career_clubs WHERE id IN (?, ?)", (h, a))}
    onces = {"home": elegir_once(conn, carrera, h)[1], "away": elegir_once(conn, carrera, a)[1]}
    lados = {"home": al_motor_club(onces["home"], carrera, h, VENTAJA_LOCAL),
             "away": al_motor_club(onces["away"], carrera, a)}
    res = simulate_fixture(lados["home"], nombres[h], lados["away"], nombres[a])
    rng = random.Random()
    tiros = [i for i, e in enumerate(res["events"]) if e["type"] in TIROS]
    goles = [i for i in tiros if res["events"][i]["type"] == "goal"][:JUGADAS_MAX]
    otros = [i for i in tiros if i not in goles]
    elegidas = sorted(goles + rng.sample(otros, min(len(otros), max(0, JUGADAS_MIN - len(goles)))))
    jugadores, jugadas = {}, []
    mi_lado = "home" if carrera["user_club_id"] == h else "away"
    for i in elegidas:
        e = res["events"][i]
        ataca = e["side"] if e["type"] in ("goal", "shot_off") else ("away" if e["side"] == "home" else "home")
        tirador = e["player_id"] if e["type"] in ("goal", "shot_off") else e["shooter_id"]
        defiende = "away" if ataca == "home" else "home"
        rivales = lados[defiende]
        portero = next((p for p in rivales if p["posicion"] == "GK"), rivales[0])
        defensas = ([p for p in rivales if p["posicion"] == "DF"] or [p for p in rivales if p["posicion"] != "GK"]
                    or rivales)
        defensa = rng.choice(defensas)
        for p in (defensa, portero, next(p for p in lados[ataca] if p["id"] == tirador)):
            jugadores[str(p["id"])] = _jugador(p)
        # dos compañeros a los que se puede pasar: medios y delanteros (defensas solo si no hay más)
        cerca = [p for p in lados[ataca] if p["id"] != tirador and p["posicion"] in ("MF", "FW")]
        if len(cerca) < 2:
            cerca = [p for p in lados[ataca] if p["id"] != tirador and p["posicion"] != "GK"]
        companeros = rng.sample(cerca, 2) if len(cerca) >= 2 else []
        jugada = {"evento": i, "minuto": e["minute"], "ataca": ataca, "tirador": tirador, "tirador_motor": tirador,
                  "defensa": defensa["id"], "portero": portero["id"], "gol_motor": e["type"] == "goal",
                  "resultado": None, "companeros": [p["id"] for p in companeros], "via": None, "receptor": None}
        if ataca != mi_lado:  # el rival ya trae decidido su camino
            via = rng.choices([v for v, _ in VIA_RIVAL], weights=[w for _, w in VIA_RIVAL])[0]
            if via == "pase" and not companeros:
                via = "regate"
            jugada["via"] = via
            if via == "pase":
                jugada["receptor"] = max(companeros, key=lambda p: max(p["potencia"], p["control"]))["id"]
        jugadas.append(jugada)
    lanzadores, porteros = {}, {}
    for lado, once in lados.items():
        campo = sorted((p for p in once if p["posicion"] != "GK"), key=lambda p: -p["potencia"])
        portero = next((p for p in once if p["posicion"] == "GK"), campo[-1])
        lanzadores[lado], porteros[lado] = [p["id"] for p in campo], portero["id"]
        for p in campo + [portero]:
            jugadores.setdefault(str(p["id"]), _jugador(p))
    goles_fuera = {s: sum(1 for i, e in enumerate(res["events"]) if e["type"] == "goal" and e["side"] == s
                          and i not in elegidas) for s in ("home", "away")}
    estado = {"mi_lado": mi_lado,
              "nombres": {"home": nombres[h], "away": nombres[a]},
              "marcador": goles_fuera, "jugadas": jugadas, "actual": 0, "fase": "regate",
              "super": {"home": SUPERTECNICAS, "away": SUPERTECNICAS},
              "jugadores": jugadores, "ultimo": None, "log": [],
              "copa": fixture["competition"] != "liga", "lanzadores": lanzadores, "porteros": porteros,
              "penaltis": None, "mentalidad": "equilibrada", "descanso_hecho": False,
              "ojeados": [i for i, n in career_market.niveles_ojeo(conn, carrera["id"]).items() if n],
              # para los cambios del descanso: tu once (id -> hueco) y si juegas en casa
              "mis_huecos": {str(j["id"]): hu for j, hu in onces["home" if carrera["user_club_id"] == h else "away"]}}
    estado["fase"] = _fase_inicial(estado)
    with conn:
        conn.execute("INSERT OR REPLACE INTO career_live (career_id, fixture_id, res_json, state_json)"
                     " VALUES (?, ?, ?, ?)", (carrera["id"], fixture["id"], json.dumps(res, ensure_ascii=False),
                                              json.dumps(estado, ensure_ascii=False)))
    return estado


def _fase_inicial(estado):
    """Fase con la que empieza la jugada en curso: si atacas, eliges camino; si no, el del rival."""
    if estado["actual"] >= len(estado["jugadas"]):
        return "regate"
    j = estado["jugadas"][estado["actual"]]
    if "companeros" not in j:  # partido empezado con una versión anterior
        return "regate"
    return "ruta" if j["ataca"] == estado["mi_lado"] else PRIMERA_FASE[j["via"]]


def ruta(conn, career_id, valor):
    """Eliges el camino de tu jugada: 'regate', 'lejos' o 'pase:<id del compañero>'."""
    _, estado = cargar(conn, career_id)
    if not estado or estado["fase"] != "ruta" or estado["actual"] >= len(estado["jugadas"]) or en_descanso(estado):
        return estado
    j = estado["jugadas"][estado["actual"]]
    via, _, receptor = valor.partition(":")
    if via == "pase":
        if not receptor.isdigit() or int(receptor) not in j["companeros"]:
            return estado
        j["receptor"] = int(receptor)
    elif via not in PRIMERA_FASE:
        return estado
    j["via"], estado["fase"] = via, PRIMERA_FASE[via]
    _guardar(conn, career_id, estado)
    return estado


def cargar(conn, career_id):
    """(fixture_id, estado) del partido en directo de la carrera, o (None, None)."""
    r = conn.execute("SELECT fixture_id, state_json FROM career_live WHERE career_id = ?", (career_id,)).fetchone()
    return (r["fixture_id"], json.loads(r["state_json"])) if r else (None, None)


def _guardar(conn, career_id, estado):
    with conn:
        conn.execute("UPDATE career_live SET state_json = ? WHERE career_id = ?",
                     (json.dumps(estado, ensure_ascii=False), career_id))


def _hay_penaltis(estado):
    return bool(estado.get("copa")) and estado["marcador"]["home"] == estado["marcador"]["away"]


def terminado(estado):
    if estado["actual"] < len(estado["jugadas"]):
        return False
    return not _hay_penaltis(estado) or bool(estado["penaltis"] and estado["penaltis"]["ganador"])


def _abrir_penaltis(estado):
    if estado["actual"] >= len(estado["jugadas"]) and _hay_penaltis(estado) and not estado.get("penaltis"):
        estado["penaltis"] = {"tiros": [], "ganador": None}


def potencia_tecnica(nombre, stat, usos=0):
    """Fuerza de una supertécnica: la stat del jugador, un extra fijo de cada técnica (-10..+10) y
    lo que ha subido de nivel con el uso."""
    return stat + zlib.crc32(nombre.encode()) % 21 - 10 + nivel_tecnica(usos)[1]


def en_descanso(estado):
    """True si toca el descanso: la siguiente jugada es de la 2ª parte y aún no lo has hecho."""
    return (estado["actual"] < len(estado["jugadas"]) and not estado.get("descanso_hecho", True)
            and estado["jugadas"][estado["actual"]]["minuto"] > 45)


def descanso(conn, carrera, mentalidad, cambios):
    """Cierra el descanso: mentalidad para la 2ª parte y hasta CAMBIOS cambios [(sale_id, entra_id)].
    El que entra ocupa el hueco del que sale en las jugadas que quedan (y en los penaltis)."""
    from career import VENTAJA_LOCAL, al_motor_club, plantilla
    _, estado = cargar(conn, carrera["id"])
    if not estado or not en_descanso(estado) or mentalidad not in MENTALIDAD:
        return estado
    estado["mentalidad"] = mentalidad
    mios = {j["id"]: j for j in plantilla(conn, carrera["id"], carrera["user_club_id"])}
    casa = VENTAJA_LOCAL if estado["mi_lado"] == "home" else 0
    hechos = []
    for sale, entra in cambios[:CAMBIOS]:
        hueco = estado["mis_huecos"].get(str(sale))
        if hueco is None or str(entra) in estado["mis_huecos"] or entra not in mios:
            continue
        once_ahora = [(mios[int(i)], hu) for i, hu in estado["mis_huecos"].items() if int(i) in mios]
        nuevo = _jugador(al_motor_club([(mios[entra], hueco)], carrera, carrera["user_club_id"], casa, once_ahora)[0])
        estado["jugadores"][str(entra)] = nuevo
        estado["mis_huecos"][str(entra)] = estado["mis_huecos"].pop(str(sale))
        for j in estado["jugadas"][estado["actual"]:]:
            for k in ("tirador", "defensa", "portero", "receptor"):
                if j.get(k) == sale:
                    j[k] = entra
            j["companeros"] = [entra if i == sale else i for i in j.get("companeros", [])]
        lado = estado["mi_lado"]
        estado["lanzadores"][lado] = [entra if i == sale else i for i in estado["lanzadores"][lado]]
        if estado["porteros"][lado] == sale:
            estado["porteros"][lado] = entra
        hechos.append(f"🔁 Entra {nuevo['nombre']} por {estado['jugadores'].get(str(sale), {}).get('nombre', '?')}")
    estado["descanso_hecho"] = True
    estado["log"] += hechos + [f"⏸ Descanso: mentalidad {MENTALIDAD_NOMBRE[mentalidad].lower()}"]
    _guardar(conn, carrera["id"], estado)
    return estado


def duelo_actual(estado):
    """Lo que hace falta para pintar el duelo en curso, desde tu punto de vista. None si terminó
    (o si toca el descanso)."""
    if estado["actual"] >= len(estado["jugadas"]) or en_descanso(estado):
        return None
    j = estado["jugadas"][estado["actual"]]
    fase = estado["fase"]
    jug = estado["jugadores"]
    atacante = jug[str(j["tirador"])]
    if fase == "ruta":  # mini-campo: a quién tienes delante y a quién puedes pasar
        portero = jug[str(j["portero"])]
        return {"ruta": True, "jugada": j, "fase": fase, "ataco": True, "yo": atacante, "rival": jug[str(j["defensa"])],
                "portero": portero, "regate_bono": REGATE_BONO, "lejos": LEJOS,
                "companeros": [{"j": jug[str(c)], "ventaja": ventaja_elemento(jug[str(c)].get("elemento"), portero.get("elemento")),
                                "tecnica": _mejor_tecnica(jug[str(c)], "tiro", True)} for c in j["companeros"]],
                "ventaja_regate": ventaja_elemento(atacante.get("elemento"), jug[str(j["defensa"])].get("elemento")),
                "ventaja_tiro": ventaja_elemento(atacante.get("elemento"), portero.get("elemento"))}
    defensor = jug[str(j["portero"] if fase == "tiro" else j["defensa"])]
    ataco = j["ataca"] == estado["mi_lado"]
    yo, rival = (atacante, defensor) if ataco else (defensor, atacante)
    mis_op, sus_op = OPCIONES[fase] if ataco else OPCIONES[fase][::-1]
    ventaja = ventaja_elemento(yo.get("elemento"), rival.get("elemento"))
    suya = sum(rival["stats"][s] for _, s in sus_op.values()) / len(sus_op)  # no sabes qué hará: su media

    def ancho(stat):
        return max(ZONA_MIN, min(ZONA_MAX, ZONA_BASE + (stat - suya) * ZONA_POR_PUNTO + ventaja * ZONA_ELEMENTO))
    # el centro de la zona es fijo para cada duelo (recargar la página no lo cambia)
    semilla = zlib.crc32(f"{j['evento']}-{estado['actual']}-{fase}-{yo['id']}".encode())
    return {"jugada": j, "fase": fase, "ataco": ataco, "atacante": atacante, "defensor": defensor,
            "yo": yo, "rival": rival, "via": j.get("via"),
            "receptor": jug.get(str(j.get("receptor"))) if fase == "pase" else None,
            "centro": 0.2 + (semilla % 600) / 1000, "ancho_super": ZONA_SUPER,
            "opciones": [(k, n, yo["stats"][s], ancho(yo["stats"][s])) for k, (n, s) in mis_op.items()],
            "opciones_rival": [(n, rival["stats"][s]) for n, s in sus_op.values()],
            "tecnica": _mejor_tecnica(yo, fase, ataco), "super_quedan": estado["super"][estado["mi_lado"]],
            "ventaja": ventaja}


def _mejor_tecnica(jugador, fase, ataca):
    """(nombre, potencia, nivel) de la supertécnica más fuerte que tiene para este duelo, o None."""
    nombres = jugador["tecnicas"].get(CATEGORIA.get((fase, ataca))) or []  # en el pase no hay
    stat = max(jugador["stats"][s] for _, s in OPCIONES[fase][0 if ataca else 1].values())
    usos = jugador.get("usos", {})
    return max(((n, potencia_tecnica(n, stat, usos.get(n, 0)), nivel_tecnica(usos.get(n, 0))[0]) for n in nombres),
               key=lambda t: t[1], default=None)


def _eleccion_rival(rng, estado, jugador, fase, ataca):
    """La IA: supertécnica a veces (si le quedan); si no, la opción de su mejor stat el 65 %."""
    lado = estado["jugadas"][estado["actual"]]["ataca"]
    if not ataca:
        lado = "away" if lado == "home" else "home"
    tec = _mejor_tecnica(jugador, fase, ataca)
    tuyo = estado["mi_lado"]
    apuro = estado["marcador"][lado] < estado["marcador"][tuyo] or estado["super"][tuyo] == 0
    if tec and estado["super"][lado] > 0 and rng.random() < PROB_SUPER_RIVAL[fase] + SUPER_RIVAL_EXTRA * apuro:
        estado["super"][lado] -= 1
        return "super", tec
    # tus costumbres: si repites una opción, la IA acaba leyéndola
    habitos = estado.setdefault("habitos", {}).get(f"{fase}-{'defensa' if ataca else 'ataque'}", {})
    total = sum(habitos.values())
    if total >= MIN_HABITO:
        tuya, veces = max(habitos.items(), key=lambda kv: kv[1])
        if rng.random() < min(0.6, veces / total * LEER_HABITO):
            if ataca:  # atacas a una defensa que suele hacer `tuya`: la opción que esa no lee
                return next(a for a in OPCIONES[fase][0] if (a, tuya) not in LEE), None
            return next(d for d in OPCIONES[fase][1] if (tuya, d) in LEE), None
    ops = sorted(OPCIONES[fase][0 if ataca else 1].items(), key=lambda kv: -jugador["stats"][kv[1][1]])
    return (ops[0] if rng.random() < 0.65 else ops[1])[0], None


def elegir(conn, career_id, eleccion, rng=None, pos=None):
    """Resuelve el duelo en curso con tu elección ('super' o una clave de OPCIONES) y el punto de la
    barra (0-1) donde paraste el marcador; sin `pos` (sin JavaScript), uno al azar. Devuelve el estado."""
    rng = rng or random.Random()
    pos = rng.random() if pos is None else max(0.0, min(1.0, pos))
    _, estado = cargar(conn, career_id)
    d = duelo_actual(estado) if estado else None
    if d is None or d.get("ruta"):
        return estado
    fase, j, mi_lado = d["fase"], d["jugada"], estado["mi_lado"]
    mias = OPCIONES[fase][0 if d["ataco"] else 1]
    if eleccion == "super":
        if not d["tecnica"] or estado["super"][mi_lado] <= 0:
            return estado
        estado["super"][mi_lado] -= 1
        mi = ("super", d["tecnica"])
        zona = d["ancho_super"]
    elif eleccion in mias:
        mi = (eleccion, None)
        zona = next(a for k, _, _, a in d["opciones"] if k == eleccion)
    else:
        return estado
    # precisión: 1 en el centro de la zona, 0 en el borde, negativa fuera
    precision = 1 - abs(pos - d["centro"]) / (zona / 2)
    fallada = None
    if eleccion == "super" and precision < 0:  # supertécnica fallada: se gasta y sale su mejor jugada normal
        fallada = d["tecnica"][0]
        eleccion = max(d["opciones"], key=lambda o: o[2])[0]
        mi = (eleccion, None)
    bono = BONO_ZONA[0] + BONO_ZONA[1] * precision if precision >= 0 else -FALLO_ZONA
    suya = _eleccion_rival(rng, estado, d["rival"], fase, not d["ataco"])
    at, de = (mi, suya) if d["ataco"] else (suya, mi)
    atq, dfs = d["atacante"], d["defensor"]
    leida = (at[0], de[0]) in LEE
    elem = ventaja_elemento(atq.get("elemento"), dfs.get("elemento"))  # +1: el atacante tiene ventaja
    if eleccion != "super":
        clave = f"{fase}-{'ataque' if d['ataco'] else 'defensa'}"
        habitos = estado.setdefault("habitos", {}).setdefault(clave, {})
        habitos[eleccion] = habitos.get(eleccion, 0) + 1
    # supertécnica contra nada: gana; contra otra: la más fuerte (empate, la defensa)
    if at[0] == "super" and de[0] == "super":
        gana_ataque = at[1][1] + elem * ELEMENTO * 100 > de[1][1]
    elif "super" in (at[0], de[0]):
        gana_ataque = at[0] == "super"
    else:
        sa = atq["stats"][OPCIONES[fase][0][at[0]][1]]
        sd = dfs["stats"][OPCIONES[fase][1][de[0]][1]]
        p = BASE[fase] + (sa - sd) / 100 + (-LEER if leida else LEER) + elem * ELEMENTO
        p += MENTALIDAD[estado.get("mentalidad", "equilibrada")][0 if d["ataco"] else 1]
        p += bono if d["ataco"] else -bono
        if fase == "tiro":  # tras irse en el regate tira solo; desde lejos, peor
            p += {"regate": REGATE_BONO, "lejos": -LEJOS}.get(j.get("via"), 0)
        gana_ataque = rng.random() < max(0.1, min(0.9, p))

    def texto(quien, el, lado):
        return (f"✨ {quien['nombre']} usa {el[1][0]}" if el[0] == "super"
                else f"{quien['nombre']} ({OPCIONES[fase][lado][el[0]][0].lower()})")
    if fase == "regate":
        fin = None if gana_ataque else "robo"
        frase = (f"{texto(atq, at, 0)} se va de {dfs['nombre']}" if gana_ataque
                 else f"{texto(dfs, de, 1)} le roba el balón a {atq['nombre']}")
    elif fase == "pase":
        fin = None if gana_ataque else "robo"
        receptor = estado["jugadores"][str(j["receptor"])]
        frase = (f"{texto(atq, at, 0)} conecta con {receptor['nombre']}" if gana_ataque
                 else f"{texto(dfs, de, 1)} corta el pase de {atq['nombre']} a {receptor['nombre']}")
        if gana_ataque:  # ahora tira el que la recibe; el pasador se lleva la asistencia si es gol
            j["asistente"], j["tirador"] = j["tirador"], j["receptor"]
    else:
        fin = "gol" if gana_ataque else "parada"
        lejos = " desde lejos" if j.get("via") == "lejos" else ""
        frase = (f"{texto(atq, at, 0)}{lejos}… ¡GOL!" if gana_ataque
                 else f"{texto(dfs, de, 1)} para el tiro{lejos} de {atq['nombre']}")
    if elem:
        frase += f" ({EMOJI_ELEMENTO.get((atq if elem > 0 else dfs)['elemento'], '')} ventaja de elemento)"
    estado["ultimo"] = {"frase": f"{j['minuto']}' {frase}", "bueno": gana_ataque == d["ataco"],
                        "tecnicas": [q[1][0] for q in (at, de) if q[0] == "super"],
                        "leida": leida and "super" not in (at[0], de[0]),
                        "precision": ("perfecto" if precision >= PERFECTO else "bien" if precision >= 0 else "fuera"),
                        "fallada": fallada}
    estado["log"].append(estado["ultimo"]["frase"])
    if fin is None:
        estado["fase"] = "tiro"
    else:
        j["resultado"] = fin
        if fin == "gol":
            estado["marcador"][j["ataca"]] += 1
            j["tecnica_gol"] = at[1][0] if at[0] == "super" else None
        elif de[0] == "super":
            j["tecnica_def"] = de[1][0]
        estado["actual"] += 1
        estado["fase"] = _fase_inicial(estado)
        _abrir_penaltis(estado)
    _guardar(conn, career_id, estado)
    return estado


def lado_favorito(jugador):
    return list(DIRECCIONES)[zlib.crc32(f"pen-{jugador['nombre']}".encode()) % 3]


def penalti_actual(estado):
    """El penalti que toca en la tanda, desde tu punto de vista. None si no hay tanda en curso."""
    p = estado.get("penaltis")
    if not p or p["ganador"]:
        return None
    k = len(p["tiros"])
    lado = "home" if k % 2 == 0 else "away"
    otro = "away" if lado == "home" else "home"
    lanz = estado["lanzadores"][lado]
    goles = {s: sum(t["gol"] for t in p["tiros"] if t["lado"] == s) for s in ("home", "away")}
    return {"lado": lado, "chuto": lado == estado["mi_lado"], "numero": k // 2 + 1,
            "tirador": estado["jugadores"][str(lanz[(k // 2) % len(lanz)])],
            "portero": estado["jugadores"][str(estado["porteros"][otro])], "goles": goles,
            # tirador rival que has ojeado: sabes a dónde suele tirar
            "pista": (lado_favorito(estado["jugadores"][str(lanz[(k // 2) % len(lanz)])])
                      if lado != estado["mi_lado"] and lanz[(k // 2) % len(lanz)] in estado.get("ojeados", []) else None)}


def _ganador_tanda(tiros):
    """'home'/'away' si la tanda ya está decidida, si no None. 5 cada uno y luego muerte súbita."""
    n = {s: sum(1 for t in tiros if t["lado"] == s) for s in ("home", "away")}
    g = {s: sum(t["gol"] for t in tiros if t["lado"] == s) for s in ("home", "away")}
    if max(n.values()) <= TANDA:
        for a, b in (("home", "away"), ("away", "home")):
            if g[a] > g[b] + (TANDA - n[b]):  # el otro ya no le alcanza
                return a
        return None
    if n["home"] == n["away"] and g["home"] != g["away"]:
        return max(g, key=g.get)
    return None


def penalti(conn, career_id, direccion, rng=None):
    """Tira (o para) el penalti en curso hacia `direccion`. El rival tira de su lado favorito."""
    rng = rng or random.Random()
    _, estado = cargar(conn, career_id)
    d = penalti_actual(estado) if estado else None
    if d is None or direccion not in DIRECCIONES:
        return estado
    rival = d["portero"] if d["chuto"] else d["tirador"]
    otra = lado_favorito(rival) if rng.random() < PEN_FAVORITO else rng.choice(list(DIRECCIONES))
    tiro, estirada = (direccion, otra) if d["chuto"] else (otra, direccion)
    tir, por = d["tirador"], d["portero"]
    if tiro == estirada:
        p_parada = PEN_PARADA + (por["stats"]["agilidad"] - tir["stats"]["potencia"]) / 150
        gol = rng.random() >= max(0.3, min(0.85, p_parada))
        como = "¡GOL! El portero lo adivinó, pero no llega" if gol else f"¡PARADO por {por['nombre']}!"
    else:
        gol = rng.random() < PEN_GOL
        como = "¡GOL!" if gol else "¡Fuera!"
    p = estado["penaltis"]
    p["tiros"].append({"lado": d["lado"], "gol": gol})
    frase = (f"Penalti {d['numero']} ({estado['nombres'][d['lado']]}): {tir['nombre']} tira a la {tiro}, "
             f"{por['nombre']} se tira a la {estirada}. {como}")
    frase = frase.replace("tira a la centro", "tira al centro").replace("se tira a la centro", "se queda en el centro")
    estado["ultimo"] = {"frase": frase, "bueno": gol == d["chuto"], "tecnicas": [], "leida": False}
    estado["log"].append(frase)
    p["ganador"] = _ganador_tanda(p["tiros"])
    if p["ganador"]:
        g = {s: sum(t["gol"] for t in p["tiros"] if t["lado"] == s) for s in ("home", "away")}
        perdedor = "away" if p["ganador"] == "home" else "home"
        estado["log"].append(f"🥅 {estado['nombres'][p['ganador']]} gana la tanda de penaltis "
                             f"({g[p['ganador']]}-{g[perdedor]})")
    _guardar(conn, career_id, estado)
    return estado


def simular_resto(conn, career_id):
    """Las jugadas que quedan acaban como las simuló el motor."""
    _, estado = cargar(conn, career_id)
    if not estado:
        return
    for j in estado["jugadas"][estado["actual"]:]:
        j["resultado"] = "gol" if j["gol_motor"] else "parada"
        if j["gol_motor"]:
            estado["marcador"][j["ataca"]] += 1
    estado["actual"] = len(estado["jugadas"])
    _abrir_penaltis(estado)
    _guardar(conn, career_id, estado)


def _sumar(puntos, jugador_id, clave, n):
    puntos.setdefault(jugador_id, {})[clave] = max(0, puntos[jugador_id].get(clave, 0) + n)


def resultado(conn, career_id, fixture_id):
    """Resultado (formato de simulate_fixture) de tu partido con duelos si está terminado; lo borra.
    None si no lo jugaste con duelos. Se llama dentro de la transacción de jugar_jornada."""
    r = conn.execute("SELECT res_json, state_json FROM career_live WHERE career_id = ? AND fixture_id = ?",
                     (career_id, fixture_id)).fetchone()
    if r is None:
        return None
    estado = json.loads(r["state_json"])
    if not terminado(estado):
        return None
    conn.execute("DELETE FROM career_live WHERE career_id = ?", (career_id,))
    res = json.loads(r["res_json"])
    for lado in ("home_players", "away_players"):  # JSON pasa las claves a texto
        res[lado] = {int(k): v for k, v in res[lado].items()}
    eventos = res["events"]
    for j in estado["jugadas"]:
        e = eventos[j["evento"]]
        ataca, defiende = j["ataca"], "away" if j["ataca"] == "home" else "home"
        pts_at, pts_de = res[f"{ataca}_players"], res[f"{defiende}_players"]
        if j["gol_motor"]:  # se deshace el gol del motor; si lo hay, lo pone la jugada
            _sumar(pts_at, j.get("tirador_motor", j["tirador"]), "goals", -1)
            if e.get("assist_id"):
                _sumar(pts_at, e["assist_id"], "assists", -1)
        jug = estado["jugadores"]
        tir, quien = jug[str(j["tirador"])], jug[str(j["defensa"] if j["resultado"] == "robo" else j["portero"])]
        base = {"minute": j["minuto"]}
        if j["resultado"] == "gol":
            _sumar(pts_at, j["tirador"], "goals", 1)
            pasador = jug.get(str(j.get("asistente")))
            if pasador:
                _sumar(pts_at, pasador["id"], "assists", 1)
            nuevo = dict(base, type="goal", side=ataca, player=tir["nombre"], player_id=tir["id"],
                         sprite_url=tir["sprite_url"], assist=pasador["nombre"] if pasador else None,
                         assist_id=pasador["id"] if pasador else None)
            if j.get("tecnica_gol"):
                nuevo.update(super_technique=True, technique_name=j["tecnica_gol"])
        else:
            nuevo = dict(base, type="steal" if j["resultado"] == "robo" else "save", side=defiende,
                         player=quien["nombre"], player_id=quien["id"], sprite_url=quien["sprite_url"],
                         from_player=tir["nombre"], from_id=tir["id"], shooter=tir["nombre"], shooter_id=tir["id"])
            if j.get("tecnica_def"):
                nuevo.update(super_technique=True, technique_name=j["tecnica_def"])
        eventos[j["evento"]] = nuevo
    res["home_goals"], res["away_goals"] = estado["marcador"]["home"], estado["marcador"]["away"]
    res["events"] = [e for e in eventos if e["type"] != "clean_sheet"]
    for lado, rival in (("home", "away_goals"), ("away", "home_goals")):
        if res[rival] == 0:
            res["events"].append({"minute": 90, "type": "clean_sheet", "side": lado, "player": None})
    res["timeline"] = list(estado["log"])
    res["ganador_penaltis"] = (estado.get("penaltis") or {}).get("ganador")
    return res


# --- Partido en tiempo real (static/career-arcade.js) -----------------------------------------
# El partido se juega entero en el navegador; al acabar manda los goles y desde_arcade() los
# convierte en el resultado del partido, como si fuera una partida de duelos ya terminada
# (y si es copa y hay empate, la tanda de penaltis sigue en la pantalla de duelos).
MAX_GOLES_ARCADE = 30


def datos_arcade(conn, carrera, fixture):
    """Lo que necesita el navegador: los dos onces con su sitio en el campo, stats y técnicas."""
    from career import VENTAJA_LOCAL, al_motor_club, coordenadas_huecos, elegir_once
    from core import ROTULOS_MANIFEST
    h, a = fixture["home_club_id"], fixture["away_club_id"]
    nombres = {c["id"]: c["name"] for c in conn.execute("SELECT id, name FROM career_clubs WHERE id IN (?, ?)", (h, a))}
    equipos = {}
    for lado, club, extra in (("home", h, VENTAJA_LOCAL), ("away", a, 0)):
        once = elegir_once(conn, carrera, club)[1]
        motor = al_motor_club(once, carrera, club, extra)
        sitios = coordenadas_huecos([hu for _, hu in once])
        jugadores = []
        for (j, hueco), d, (x, y) in zip(once, motor, sitios):
            dj = _jugador(d)
            tec = dj["tecnicas"]
            jugadores.append({"id": dj["id"], "nombre": dj["nombre"], "sprite": dj["sprite_url"], "linea": d["posicion"],
                              "hueco": hueco, "x": x, "y": y, "stats": dj["stats"], "elemento": dj.get("elemento"),
                              "tiro": (tec.get("tiro") or [None])[0], "porteria": (tec.get("porteria") or [None])[0]})
        equipos[lado] = {"nombre": nombres[club], "jugadores": jugadores}
    tecnicas = {n for e in equipos.values() for j in e["jugadores"] for n in (j["tiro"], j["porteria"]) if n}
    return {"equipos": equipos, "mi_lado": "home" if carrera["user_club_id"] == h else "away",
            "copa": fixture["competition"] != "liga", "supertecnicas": SUPERTECNICAS,
            "rotulos": {n: ROTULOS_MANIFEST[n] for n in tecnicas if n in ROTULOS_MANIFEST}}


def desde_arcade(conn, carrera, fixture, goles):
    """Guarda el resultado de un partido jugado en tiempo real. `goles`: [{"lado", "id", "minuto",
    "asist", "tec"}] tal como los manda el navegador (se validan aquí). Devuelve el estado o None."""
    datos = datos_arcade(conn, carrera, fixture)
    ids = {lado: {j["id"]: j for j in e["jugadores"]} for lado, e in datos["equipos"].items()}
    limpios = []
    for g in goles[:MAX_GOLES_ARCADE] if isinstance(goles, list) else []:
        lado = g.get("lado") if isinstance(g, dict) else None
        if lado not in ids or g.get("id") not in ids[lado]:
            continue
        asist = g.get("asist") if g.get("asist") in ids[lado] and g.get("asist") != g["id"] else None
        tec = g.get("tec") if g.get("tec") and g.get("tec") == ids[lado][g["id"]]["tiro"] else None
        minuto = g.get("minuto") if isinstance(g.get("minuto"), int) and 1 <= g["minuto"] <= 95 else 90
        limpios.append({"lado": lado, "id": g["id"], "asist": asist, "tec": tec, "minuto": minuto})
    preparar(conn, carrera, fixture)  # deja lanzadores, porteros y el resto del partido del motor
    r = conn.execute("SELECT res_json, state_json FROM career_live WHERE career_id = ?", (carrera["id"],)).fetchone()
    res, estado = json.loads(r["res_json"]), json.loads(r["state_json"])
    eventos = [e for e in res["events"] if e["type"] not in ("goal", "clean_sheet")]
    for lado in ("home_players", "away_players"):
        for v in res[lado].values():
            v["goals"] = v["assists"] = 0
    marcador, log = {"home": 0, "away": 0}, []
    for g in sorted(limpios, key=lambda g: g["minuto"]):
        marcador[g["lado"]] += 1
        pts = res[f"{g['lado']}_players"]
        quien, pasador = ids[g["lado"]][g["id"]], ids[g["lado"]].get(g["asist"])
        pts.setdefault(str(quien["id"]), {})["goals"] = pts.get(str(quien["id"]), {}).get("goals", 0) + 1
        if pasador:
            pts.setdefault(str(pasador["id"]), {})["assists"] = pts.get(str(pasador["id"]), {}).get("assists", 0) + 1
        ev = {"minute": g["minuto"], "type": "goal", "side": g["lado"], "player": quien["nombre"], "player_id": quien["id"],
              "sprite_url": quien["sprite"], "assist": pasador["nombre"] if pasador else None,
              "assist_id": pasador["id"] if pasador else None}
        if g["tec"]:
            ev.update(super_technique=True, technique_name=g["tec"])
        eventos.append(ev)
        log.append(f"{g['minuto']}' ⚽ {'✨ ' + g['tec'] + ': ' if g['tec'] else ''}gol de {quien['nombre']}"
                   f"{' (asistencia de ' + pasador['nombre'] + ')' if pasador else ''} · {estado['nombres'][g['lado']]}")
    res["events"] = sorted(eventos, key=lambda e: e.get("minute") or 0)
    estado.update(jugadas=[], actual=0, marcador=marcador, log=log, descanso_hecho=True, arcade=True,
                  ultimo={"frase": f"Final: {estado['nombres']['home']} {marcador['home']} - {marcador['away']} "
                                   f"{estado['nombres']['away']}", "bueno": True, "tecnicas": [], "leida": False})
    _abrir_penaltis(estado)
    with conn:
        conn.execute("UPDATE career_live SET res_json = ?, state_json = ? WHERE career_id = ?",
                     (json.dumps(res, ensure_ascii=False), json.dumps(estado, ensure_ascii=False), carrera["id"]))
    return estado
