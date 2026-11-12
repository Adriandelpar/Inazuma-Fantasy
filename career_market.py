"""
career_market.py — Mercado del modo carrera: dinero, valor de los jugadores, comprar y vender
con negociación, y ofertas de los bots.

Reglas (todas en constantes de abajo para poder retocarlas):
  - Presupuesto inicial según estrellas y división (PRESUPUESTO). Cada temporada nueva cada club
    cobra INGRESOS_TEMPORADA de ese presupuesto base.
  - Valor de un jugador (M€): crece exponencialmente con la media (60 ≈ 0,7 M€, 70 ≈ 3,6,
    80 ≈ 19, 90 ≈ 98) y un poco más si le queda margen hasta su potencial.
  - Comprar: el club vendedor tiene un precio "en la cabeza" que no ves: el valor, más si el
    jugador es titular suyo, con algo de azar fijo por temporada, y un 5 % más por cada oferta
    que ya le hayas hecho por ese jugador esta temporada (se cansa). Si ofreces eso o más,
    acepta; si te quedas a menos de un 20 % por debajo, te contraoferta con su precio; si no,
    rechaza. Nunca vende si se queda por debajo de los mínimos por puesto o de MIN_PLANTILLA.
  - Agentes libres: solo pagas la prima de fichaje (PRIMA_LIBRE del valor).
  - Vender: los bots hacen ofertas al jugar cada jornada con el mercado abierto: casi seguro
    por los que pongas en venta y de vez en cuando por tus mejores jugadores. Aceptas, rechazas
    o contraofertas (el bot acepta tu contraoferta si no sube demasiado su oferta).
  - Las ofertas que no contestes caducan al jugar la jornada siguiente.
  - Ventanas: pretemporada (temporada acabada) y jornadas 1-4 (verano), y dos jornadas
    alrededor de la mitad de la temporada (invierno).
  - Un bot que se queda corto tras venderte a alguien ficha al mejor agente libre del puesto.
  - Salarios: SALARIO × valor por temporada. Contratos de 1-4 temporadas al empezar y de
    CONTRATO_FICHAJE al fichar. Al cerrar la temporada cada club cobra sus ingresos y paga los
    salarios. A los bots les caducan contratos y renuevan a quien les sirve; a ti se te van libres
    los que no hayas renovado (botón Renovar en la ficha, con una subida de RENOVACION_SUBIDA).
  - Los bots fichan entre ellos: buscan mejorar su puesto más flojo comprando a clubes de menos
    nivel o agentes libres (MOVIMIENTOS_VERANO al cerrar la temporada, MOVIMIENTOS_JORNADA en cada
    jornada con el mercado abierto).
"""
import random

from career import MINIMOS, jornada_actual, linea_hueco, media_en, mejor_once, plantilla

PRESUPUESTO = {1: {5: 150, 4: 80, 3: 40, 2: 20, 1: 12},
               2: {5: 30, 4: 20, 3: 12, 2: 8, 1: 5}}  # división -> estrellas -> M€
INGRESOS_TEMPORADA = 0.5  # parte fija (patrocinios, estadio): la mitad del presupuesto base
# Premios reales (temporada 2024-25, M€; fuentes en diseno-modo-carrera.md). Liga: lo que cobra
# cada puesto por la clasificación. No hay premio aparte por el título ni por ascender (en la
# realidad el campeón ya cobra lo máximo y el que sube cobra como uno de 1ª al año siguiente).
_PCT_LALIGA = [17, 15, 13, 11, 9, 7, 5.5, 4.5, 3.5, 3, 2.5, 2, 1.75, 1.5, 1.25, 1, 0.75, 0.5, 0.4, 0.25]
PREMIO_LIGA = {  # (país, división) -> función(posición, nº de equipos) -> M€
    ("Inglaterra", 1): lambda pos, n: 3.1 * (n + 1 - pos),            # Premier: ~3,1 por puesto (62 el campeón)
    ("España", 1): lambda pos, n: 323 * _PCT_LALIGA[min(pos, 20) - 1] / 100,  # LaLiga: 25 % del reparto por puesto
    ("Italia", 1): lambda pos, n: 100 * _PCT_LALIGA[min(pos, 20) - 1] / 100,  # Serie A: ~100 M€ por puesto
    ("Alemania", 1): lambda pos, n: 2.5 * (n + 1 - pos),               # Bundesliga: ~2,5 por puesto
    # En 2ª el puesto apenas da dinero (Championship: "insignificante"; Serie B y 2. Bundesliga
    # reparten casi todo a partes iguales); lo que cuenta es subir y, al bajar, la ayuda al descenso.
    ("Inglaterra", 2): lambda pos, n: 0.1 * (n + 1 - pos),
    ("España", 2): lambda pos, n: 30 * _PCT_LALIGA[min(pos, 20) - 1] / 100,
    ("Italia", 2): lambda pos, n: 15 * _PCT_LALIGA[min(pos, 20) - 1] / 100,
    ("Alemania", 2): lambda pos, n: 0.5 * (n + 1 - pos),
}
# Ayuda al descenso (temporada siguiente a bajar): parachute de la Premier (~49 M£ el 1er año),
# ayuda al descenso de LaLiga y paracadute de la Serie A; la Bundesliga no tiene.
AYUDA_DESCENSO = {"Inglaterra": 57, "España": 10, "Italia": 15, "Alemania": 0}
# Copas nacionales: (campeón, finalista, por eliminatoria ganada)
PREMIO_COPA = {"España": (1.8, 0.9, 0.15), "Inglaterra": (4.6, 2.3, 0.3),
               "Alemania": (4.3, 2.2, 0.8), "Italia": (7.1, 3.5, 0.3)}
# Copa de Europa (como la Champions): jugarla + llegar a octavos, cuartos, semis, final y ganarla
PREMIO_EUROPA = {"Octavos": 18.6 + 11, "Cuartos": 12.5, "Semifinales": 15, "Final": 18.5, "Campeón": 6.5}
PRIMA_LIBRE = 0.7  # alta a propósito: si no, fichar libres y revenderlos sería un chollo
MIN_PLANTILLA, MAX_PLANTILLA = 18, 30
SOBREPRECIO_TITULAR = 1.25
SOBREPRECIO_SUPLENTE = 1.05
CANSANCIO_POR_OFERTA = 0.03
CANSANCIO_MAX = 5        # a partir de 5 ofertas ya no sube más (como mucho ~1,5 × valor)
MARGEN_CONTRAOFERTA = 0.8      # a partir de este % de su precio te contraofertan en vez de rechazar
PROB_OFERTA_EN_VENTA = 0.6     # por jornada y jugador en venta
PROB_OFERTA_SORPRESA = 0.15    # por jornada, una oferta por uno de tus mejores sin estar en venta
TOLERANCIA_CONTRAOFERTA_BOT = 1.15  # el bot acepta tu contraoferta si no pasa de su oferta × esto
SALARIO = 0.08           # salario por temporada = 8 % del valor × lo que paga el club (SUELDO_ESTRELLAS)
SUELDO_ESTRELLAS = {1: 0.85, 2: 1.0, 3: 1.15, 4: 1.3, 5: 1.45}  # los grandes pagan más
SALARIO_MINIMO = 0.02    # 20.000 €
CONTRATO_FICHAJE = 4     # temporadas de contrato al fichar a alguien
RENOVACION_SUBIDA = 1.15  # al renovar pide un 15 % más de lo que le tocaría
RENOVACION_ANOS = 3
MOVIMIENTOS_VERANO = 40
MOVIMIENTOS_JORNADA = 6
# Bots con dinero de sobra: más de RICO × su presupuesto base. Pueden fichar a clubes de su nivel
# pagando SOBREPRECIO_RICO, y al cerrar la temporada invierten parte del exceso (si no, los
# grandes acumulaban: 150 -> 500 M€ en 3 temporadas).
RICO = 1.5
SOBREPRECIO_RICO = 1.5
EXCESO = 1.3              # por encima de EXCESO × base...
INVERSION_EXCESO = 0.6    # ...cada verano gastan este % de lo que sobra (estadio, staff, cantera)


VALOR_MAXIMO = 220  # M€: lo que vale el mejor del mundo siendo muy joven (~93 de media, ≤ 21 años)
EDAD_VALOR = [(21, 1.2), (25, 1.1), (29, 1.0), (31, 0.75), (33, 0.5), (99, 0.3)]


def valor(media, potencial, edad=None):
    """Valor de mercado en M€. Por media: 60 ≈ 0,7, 70 ≈ 3,8, 80 ≈ 20, 85 ≈ 47, 90 ≈ 110, 93 ≈ 183
    (con el freno de evolución el mejor del mundo ronda 91-93); × edad (hasta 21 ×1,2 ... 34+ ×0,3);
    +1,5 % por punto de margen hasta su potencial (máx. +15 %). Tope VALOR_MAXIMO.
    Sin edad (salarios) cuenta como 26-29 años."""
    base = 0.7 * 1.1837 ** (media - 60)
    factor_edad = next(f for tope, f in EDAD_VALOR if edad <= tope) if edad else 1.0
    margen = 1 + min(0.15, 0.015 * max(0, potencial - media))
    return round(min(VALOR_MAXIMO, base * factor_edad * margen), 2)


def salario(media, potencial, estrellas=2):
    """Salario por temporada en M€ (el club que paga decide cuánto, por sus estrellas)."""
    return max(SALARIO_MINIMO, round(valor(media, potencial) * SALARIO * SUELDO_ESTRELLAS.get(estrellas, 1), 3))


def _estrellas(conn, club_id):
    r = conn.execute("SELECT stars FROM career_clubs WHERE id = ?", (club_id,)).fetchone() if club_id else None
    return r[0] if r else 2


def euros(m):
    """12.345 -> '12,3 M€'; 0.75 -> '750.000 €'."""
    if m < 1:
        return f"{round(m * 1000) * 1000:,} €".replace(",", ".")
    return f"{m:,.1f} M€".replace(",", "X").replace(".", ",").replace("X", ".")


def asegurar_presupuestos(conn, career_id):
    """Clubes sin presupuesto (carreras creadas antes del mercado): se les pone el inicial."""
    filas = conn.execute("SELECT id, division, stars FROM career_clubs WHERE career_id = ?"
                         " AND budget IS NULL", (career_id,)).fetchall()
    if filas:
        with conn:
            conn.executemany("UPDATE career_clubs SET budget = ? WHERE id = ?",
                             [(PRESUPUESTO[c["division"]][c["stars"]], c["id"]) for c in filas])


def ventana(conn, career_id):
    """(abierta, texto) del mercado ahora mismo."""
    temporada, ronda = jornada_actual(conn, career_id)
    total = conn.execute("SELECT MAX(round) FROM career_fixtures WHERE career_id = ? AND season = ?",
                         (career_id, temporada)).fetchone()[0] or 0
    if ronda is None:
        return True, "Pretemporada: mercado de verano abierto"
    if ronda <= 4:
        return True, f"Mercado de verano abierto hasta la jornada 4 (ahora la {ronda})"
    mitad = total // 2
    if mitad - 1 <= ronda <= mitad + 2:
        return True, f"Mercado de invierno abierto hasta la jornada {mitad + 2}"
    if ronda < mitad - 1:
        return False, f"Mercado cerrado: abre el de invierno en la jornada {mitad - 1}"
    return False, "Mercado cerrado hasta el final de la temporada"


def _club(conn, club_id):
    return conn.execute("SELECT * FROM career_clubs WHERE id = ?", (club_id,)).fetchone()


def _puede_soltar(conn, career_id, club_id, posicion):
    """¿Puede el club soltar un jugador de esa posición? Se permite bajar hasta 2 por debajo del
    mínimo del reparto (los bots reponen con agentes libres), pero nunca quedarse con menos de 1."""
    n, de_pos = conn.execute(
        """SELECT COUNT(*), SUM(p.posicion = ?) FROM career_players cp JOIN players p ON p.id = cp.player_id
           WHERE cp.career_id = ? AND cp.club_id = ?""", (posicion, career_id, club_id)).fetchone()
    return n - 1 >= MIN_PLANTILLA and (de_pos or 0) - 1 >= max(1, MINIMOS.get(posicion, 0) - 2)


def _jugador(conn, career_id, cp_id):
    return conn.execute(
        """SELECT cp.*, p.posicion FROM career_players cp JOIN players p ON p.id = cp.player_id
           WHERE cp.id = ? AND cp.career_id = ?""", (cp_id, career_id)).fetchone()


def precio_pedido(conn, carrera, j):
    """Lo que el club de `j` quiere de verdad por él (el usuario no lo ve directamente)."""
    temporada, _ = jornada_actual(conn, carrera["id"])
    base = valor(j["media"], j["potencial"], j["age"])
    if j["club_id"] is None:
        return round(base * PRIMA_LIBRE, 2)
    titulares = {x["id"] for x, _ in mejor_once(plantilla(conn, carrera["id"], j["club_id"]))[1]}
    rng = random.Random(f"{carrera['seed']}-precio-{temporada}-{j['id']}")
    previas = conn.execute("SELECT COUNT(*) FROM career_offers WHERE career_id = ? AND season = ?"
                           " AND player_id = ? AND from_user = 1", (carrera["id"], temporada, j["id"])).fetchone()[0]
    factor = SOBREPRECIO_TITULAR if j["id"] in titulares else SOBREPRECIO_SUPLENTE
    return round(base * factor * rng.uniform(0.95, 1.08) * (1 + CANSANCIO_POR_OFERTA) ** min(previas, CANSANCIO_MAX), 2)


def _traspasar(conn, career_id, j, comprador_id, importe, sueldo=None, anos=CONTRATO_FICHAJE):
    """Mueve al jugador y el dinero. El vendedor, si se queda corto, ficha a un agente libre."""
    vendedor_id = j["club_id"]
    temporada, _ = jornada_actual(conn, career_id)
    conn.execute("UPDATE career_players SET club_id = ?, listed = 0, loan_from = NULL, salary = ?,"
                 " contract_until = ? WHERE id = ?",
                 (comprador_id, sueldo or salario(j["media"], j["potencial"], _estrellas(conn, comprador_id)),
                  temporada + anos - 1, j["id"]))
    conn.execute("UPDATE career_clubs SET budget = budget - ? WHERE id = ?", (importe, comprador_id))
    if vendedor_id is not None:
        conn.execute("UPDATE career_clubs SET budget = budget + ? WHERE id = ?", (importe, vendedor_id))
        # el resto de ofertas por este jugador ya no valen
        conn.execute("UPDATE career_offers SET status = 'expired' WHERE career_id = ? AND player_id = ?"
                     " AND status IN ('pending', 'countered', 'agreed')", (career_id, j["id"]))
        if vendedor_id != _usuario(conn, career_id):  # tú repones fichando; los bots, solos
            _reponer(conn, career_id, vendedor_id, j["posicion"])


def _usuario(conn, career_id):
    return conn.execute("SELECT user_club_id FROM careers WHERE id = ?", (career_id,)).fetchone()[0]


def _reponer(conn, career_id, club_id, posicion, objetivo=25):
    """Si al club le falta gente en `posicion` o tiene menos de `objetivo`, ficha gratis al mejor
    libre de ese puesto."""
    n, de_pos = conn.execute(
        """SELECT COUNT(*), SUM(p.posicion = ?) FROM career_players cp JOIN players p ON p.id = cp.player_id
           WHERE cp.career_id = ? AND cp.club_id = ?""", (posicion, career_id, club_id)).fetchone()
    if n >= objetivo and (de_pos or 0) >= MINIMOS.get(posicion, 0):
        return
    libre = conn.execute(
        """SELECT cp.id, cp.media, cp.potencial FROM career_players cp JOIN players p ON p.id = cp.player_id
           WHERE cp.career_id = ? AND cp.club_id IS NULL AND cp.retired = 0 AND p.posicion = ?
           ORDER BY cp.media DESC LIMIT 1""", (career_id, posicion)).fetchone()
    if libre:
        temporada, _ = jornada_actual(conn, career_id)
        conn.execute("UPDATE career_players SET club_id = ?, salary = ?, contract_until = ? WHERE id = ?",
                     (club_id, salario(libre["media"], libre["potencial"], _estrellas(conn, club_id)), temporada + 1, libre["id"]))


def ofertar(conn, carrera, cp_id, importe):
    """El usuario ofrece `importe` M€ por un jugador. Devuelve (estado, mensaje)."""
    abierta, texto = ventana(conn, carrera["id"])
    if not abierta:
        return "error", texto
    j = _jugador(conn, carrera["id"], cp_id)
    mio = _club(conn, carrera["user_club_id"])
    if j is None or j["club_id"] == mio["id"] or j["retired"]:
        return "error", "Ese jugador no se puede fichar."
    if j["loan_from"]:
        return "error", "Está cedido: su club dueño no negocia hasta que vuelva."
    if importe <= 0 or importe > mio["budget"]:
        return "error", f"No tienes tanto dinero: te quedan {euros(mio['budget'])}."
    n = conn.execute("SELECT COUNT(*) FROM career_players WHERE career_id = ? AND club_id = ?",
                     (carrera["id"], mio["id"])).fetchone()[0]
    if n >= MAX_PLANTILLA:
        return "error", f"Tu plantilla está llena ({MAX_PLANTILLA}). Vende a alguien antes."
    temporada, ronda = jornada_actual(conn, carrera["id"])
    pide = precio_pedido(conn, carrera, j)
    vendedor = _club(conn, j["club_id"]) if j["club_id"] else None

    def registrar(estado, contra=None):
        conn.execute("""INSERT INTO career_offers (career_id, season, round, player_id, buyer_club_id,
                        seller_club_id, amount, counter_amount, status, from_user)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                     (carrera["id"], temporada, ronda, j["id"], mio["id"], j["club_id"], importe, contra, estado))

    with conn:
        if vendedor and not _puede_soltar(conn, carrera["id"], vendedor["id"], j["posicion"]):
            registrar("rejected")
            return "rejected", f"{vendedor['name']} no quiere vender: se quedaría sin jugadores en ese puesto."
        if importe >= pide:
            registrar("agreed")
            conn.execute("UPDATE career_offers SET salary_ask = ? WHERE id = last_insert_rowid()",
                         (salario_pedido(conn, carrera, j),))
            quien = vendedor["name"] if vendedor else "Hay trato"
            return "countered", (f"{quien} acepta {euros(importe)}. Ahora tienes que convencer a "
                                 f"{j['personaje']}: ofrécele salario y años de contrato.")
        if importe >= pide * MARGEN_CONTRAOFERTA:
            registrar("countered", pide)
            quien = vendedor["name"] if vendedor else j["personaje"]
            return "countered", f"{quien} no acepta, pero te lo deja en {euros(pide)}."
        registrar("rejected")
        quien = vendedor["name"] if vendedor else j["personaje"]
        return "rejected", f"{quien} rechaza la oferta: se queda muy lejos de lo que pide."


def aceptar_contraoferta(conn, carrera, offer_id):
    """El usuario acepta lo que le pidieron en una contraoferta."""
    o = conn.execute("SELECT * FROM career_offers WHERE id = ? AND career_id = ? AND from_user = 1"
                     " AND status = 'countered'", (offer_id, carrera["id"])).fetchone()
    if o is None:
        return "error", "Esa contraoferta ya no está disponible."
    abierta, texto = ventana(conn, carrera["id"])
    if not abierta:
        return "error", texto
    j = _jugador(conn, carrera["id"], o["player_id"])
    mio = _club(conn, carrera["user_club_id"])
    if j["club_id"] != o["seller_club_id"]:
        return "error", "Ese jugador ya ha cambiado de club."
    if o["counter_amount"] > mio["budget"]:
        return "error", f"No tienes tanto dinero: te quedan {euros(mio['budget'])}."
    with conn:
        conn.execute("UPDATE career_offers SET status = 'agreed', amount = counter_amount, salary_ask = ?"
                     " WHERE id = ?", (salario_pedido(conn, carrera, j), o["id"]))
    return "countered", (f"Trato con el club por {euros(o['counter_amount'])}. Ahora negocia con "
                         f"{j['personaje']} su salario y sus años de contrato.")


def responder_oferta(conn, carrera, offer_id, accion, contra=None):
    """El usuario responde a una oferta de un bot: 'aceptar', 'rechazar' o 'contraofertar'."""
    o = conn.execute("SELECT * FROM career_offers WHERE id = ? AND career_id = ? AND from_user = 0"
                     " AND status = 'pending'", (offer_id, carrera["id"])).fetchone()
    if o is None:
        return "error", "Esa oferta ya no está disponible."
    j = _jugador(conn, carrera["id"], o["player_id"])
    comprador = _club(conn, o["buyer_club_id"])
    if accion == "rechazar":
        with conn:
            conn.execute("UPDATE career_offers SET status = 'rejected' WHERE id = ?", (o["id"],))
        return "rejected", f"Has rechazado la oferta de {comprador['name']} por {j['personaje']}."
    if not _puede_soltar(conn, carrera["id"], carrera["user_club_id"], j["posicion"]):
        return "error", "Si lo vendes te quedas por debajo de los mínimos de plantilla."
    importe = o["amount"]
    if accion == "contraofertar":
        if not contra or contra <= o["amount"]:
            return "error", "La contraoferta tiene que ser mayor que lo que te ofrecen."
        rng = random.Random(f"{carrera['seed']}-contra-{o['id']}")
        if contra > o["amount"] * TOLERANCIA_CONTRAOFERTA_BOT * rng.uniform(0.9, 1.1) or contra > comprador["budget"]:
            with conn:
                conn.execute("UPDATE career_offers SET status = 'rejected', counter_amount = ? WHERE id = ?",
                             (contra, o["id"]))
            return "rejected", f"{comprador['name']} no llega a {euros(contra)} y se retira."
        importe = contra
    with conn:
        conn.execute("UPDATE career_offers SET status = 'accepted', amount = ? WHERE id = ?", (importe, o["id"]))
        _traspasar(conn, carrera["id"], j, comprador["id"], importe)
    return "accepted", f"Vendido: {j['personaje']} se va al {comprador['name']} por {euros(importe)}."


def ofertas_de_bots(conn, carrera):
    """Al jugar una jornada: caducan las ofertas sin contestar y, con el mercado abierto, llegan
    ofertas nuevas por tus jugadores. Se llama justo después de career.jugar_jornada."""
    cid = carrera["id"]
    temporada, ronda = jornada_actual(conn, cid)
    with conn:
        conn.execute("UPDATE career_offers SET status = 'expired' WHERE career_id = ?"
                     " AND status IN ('pending', 'countered', 'agreed')", (cid,))
    abierta, _ = ventana(conn, cid)
    if not abierta or not carrera["user_club_id"]:
        return 0
    mercado_entre_bots(conn, carrera, MOVIMIENTOS_JORNADA)
    rng = random.Random(f"{carrera['seed']}-ofertas-{temporada}-{ronda}")
    mios = plantilla(conn, cid, carrera["user_club_id"])
    listados = {r["id"] for r in conn.execute("SELECT id FROM career_players WHERE career_id = ?"
                                              " AND club_id = ? AND listed = 1", (cid, carrera["user_club_id"]))}
    candidatos = [(j, rng.uniform(0.8, 1.1)) for j in mios if j["id"] in listados and rng.random() < PROB_OFERTA_EN_VENTA]
    if rng.random() < PROB_OFERTA_SORPRESA:
        mejores = sorted((j for j in mios if j["id"] not in listados), key=lambda j: -j["media"])[:6]
        if mejores:
            candidatos.append((rng.choice(mejores), rng.uniform(1.0, 1.3)))
    # el nivel de cada club: media de su once (los compradores buscan jugadores de su nivel o mejores)
    clubes = conn.execute(
        """SELECT c.id, c.budget, AVG(t.media) AS nivel FROM career_clubs c
           JOIN (SELECT club_id, media, ROW_NUMBER() OVER (PARTITION BY club_id ORDER BY media DESC) n
                 FROM career_players WHERE career_id = ? AND club_id IS NOT NULL) t
             ON t.club_id = c.id AND t.n <= 11
           WHERE c.career_id = ? AND c.id != ? GROUP BY c.id""",
        (cid, cid, carrera["user_club_id"])).fetchall()
    n = 0
    with conn:
        for j, factor in candidatos:
            importe = round(valor(j["media"], j["potencial"], j["age"]) * factor, 2)
            margen = 8 if j["id"] in listados else 4  # por los que vendes se conforman con menos
            posibles = [c for c in clubes if c["budget"] >= importe and j["media"] >= c["nivel"] - margen]
            if not posibles:
                continue
            c = rng.choice(posibles)
            conn.execute("""INSERT INTO career_offers (career_id, season, round, player_id, buyer_club_id,
                            seller_club_id, amount, status, from_user) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', 0)""",
                         (cid, temporada, ronda, j["id"], c["id"], carrera["user_club_id"], importe))
            n += 1
    return n


# ---------------------------------------------------------------------------
# Contratos, salarios y movimientos entre bots
# ---------------------------------------------------------------------------
def asegurar_contratos(conn, carrera):
    """Salario y contrato a los jugadores con club que no los tengan (carreras de antes, juveniles)."""
    temporada, _ = jornada_actual(conn, carrera["id"])
    filas = conn.execute("SELECT cp.id, cp.media, cp.potencial, c.stars FROM career_players cp"
                         " JOIN career_clubs c ON c.id = cp.club_id WHERE cp.career_id = ?"
                         " AND (cp.salary IS NULL OR cp.contract_until IS NULL)",
                         (carrera["id"],)).fetchall()
    if filas:
        rng = random.Random(f"{carrera['seed']}-contratos")
        with conn:
            conn.executemany("UPDATE career_players SET salary = ?, contract_until = ? WHERE id = ?",
                             [(salario(f["media"], f["potencial"], f["stars"]), temporada + rng.randint(0, 3), f["id"])
                              for f in filas])


def renovar(conn, carrera, cp_id):
    """El usuario renueva a uno de sus jugadores al que le queda 1 temporada o menos."""
    temporada, _ = jornada_actual(conn, carrera["id"])
    j = _jugador(conn, carrera["id"], cp_id)
    if j is None or j["club_id"] != carrera["user_club_id"]:
        return "error", "Ese jugador no es tuyo."
    if j["contract_until"] is not None and j["contract_until"] > temporada:
        return "error", "Aún le queda más de una temporada de contrato."
    nuevo = round(max(j["salary"] or 0, salario(j["media"], j["potencial"], _estrellas(conn, j["club_id"])))
                  * RENOVACION_SUBIDA, 3)
    with conn:
        conn.execute("UPDATE career_players SET salary = ?, contract_until = ? WHERE id = ?",
                     (nuevo, temporada + RENOVACION_ANOS, j["id"]))
    return "accepted", (f"{j['personaje']} renueva hasta {temporada + RENOVACION_ANOS}-"
                        f"{(temporada + RENOVACION_ANOS + 1) % 100} por {euros(nuevo)} por temporada.")


def _niveles(conn, career_id):
    """{club_id: media de su once} de todos los clubes."""
    return {r["club_id"]: r["nivel"] for r in conn.execute(
        """SELECT club_id, AVG(media) AS nivel FROM (
               SELECT club_id, media, ROW_NUMBER() OVER (PARTITION BY club_id ORDER BY media DESC) n
               FROM career_players WHERE career_id = ? AND club_id IS NOT NULL) WHERE n <= 11
           GROUP BY club_id""", (career_id,))}


def completar_plantillas(conn, career_id, user_club_id):
    """Los bots que se han quedado cortos (retiradas, contratos) fichan agentes libres. Al usuario
    solo se le rellena hasta MIN_PLANTILLA, para que nunca se quede sin equipo que alinear.
    Devuelve los personajes que han llegado a tu club."""
    antes_mio = {r[0] for r in conn.execute("SELECT personaje FROM career_players WHERE club_id = ?", (user_club_id,))}
    for club in conn.execute("SELECT id FROM career_clubs WHERE career_id = ?", (career_id,)).fetchall():
        objetivo = MIN_PLANTILLA if club["id"] == user_club_id else 25
        for pos in MINIMOS:
            for _ in range(8):  # tope por puesto y vuelta: evita bucles si no quedan libres
                antes = conn.execute("SELECT COUNT(*) FROM career_players WHERE club_id = ?", (club["id"],)).fetchone()[0]
                _reponer(conn, career_id, club["id"], pos, objetivo)
                if conn.execute("SELECT COUNT(*) FROM career_players WHERE club_id = ?",
                                (club["id"],)).fetchone()[0] == antes:
                    break
    return sorted({r[0] for r in conn.execute("SELECT personaje FROM career_players WHERE club_id = ?",
                                               (user_club_id,))} - antes_mio)


def mercado_entre_bots(conn, carrera, movimientos):
    """Hasta `movimientos` fichajes entre bots. Devuelve cuántos se hicieron."""
    cid, mio = carrera["id"], carrera["user_club_id"]
    temporada, ronda = jornada_actual(conn, cid)
    rng = random.Random(f"{carrera['seed']}-bots-{temporada}-{ronda}")
    niveles = _niveles(conn, cid)
    clubes = [dict(c) for c in conn.execute("SELECT id, name, budget, division, stars FROM career_clubs"
                                             " WHERE career_id = ? AND id != ?", (cid, mio))]
    hechos = 0
    for _ in range(movimientos * 3):  # varios intentos: no todos encuentran a alguien
        if hechos >= movimientos or not clubes:
            break
        comprador = rng.choices(clubes, weights=[max(1, c["budget"]) for c in clubes])[0]
        js = plantilla(conn, cid, comprador["id"])
        if len(js) >= MAX_PLANTILLA:
            continue
        _, once = mejor_once(js)
        flojo, hueco = min(once, key=lambda x: media_en(*x))
        puesto = linea_hueco(hueco)  # los candidatos se buscan por línea (GK/DF/MF/FW)
        minimo = media_en(flojo, hueco) + (2 if comprador["budget"] > RICO * PRESUPUESTO[comprador["division"]][comprador["stars"]] else 3)
        nivel = niveles.get(comprador["id"], 60)
        rico = comprador["budget"] > RICO * PRESUPUESTO[comprador["division"]][comprador["stars"]]
        candidatos = conn.execute(
            """SELECT cp.*, p.posicion FROM career_players cp JOIN players p ON p.id = cp.player_id
               WHERE cp.career_id = ? AND cp.retired = 0 AND cp.loan_from IS NULL AND p.posicion = ? AND cp.media >= ?
                 AND (cp.club_id IS NULL OR cp.club_id NOT IN (?, ?))
               ORDER BY cp.media DESC LIMIT 40""",
            (cid, puesto, minimo, mio, comprador["id"])).fetchall()
        for j in candidatos:
            if media_en(dict(j), hueco) < minimo:
                continue  # rendiría poco en ese hueco concreto
            # normalmente no se lo quitan a un club de su nivel o mejor; un rico sí, pagando de más
            if j["club_id"] and niveles.get(j["club_id"], 0) >= nivel + (3 if rico else -2):
                continue
            recargo = SOBREPRECIO_RICO if rico and niveles.get(j["club_id"], 0) >= nivel - 2 else 1.25
            precio = round(valor(j["media"], j["potencial"], j["age"]) * (PRIMA_LIBRE if j["club_id"] is None else recargo), 2)
            if precio > comprador["budget"] * 0.6:
                continue
            if j["club_id"] and not _puede_soltar(conn, cid, j["club_id"], puesto):
                continue
            with conn:
                conn.execute("""INSERT INTO career_offers (career_id, season, round, player_id, buyer_club_id,
                                seller_club_id, amount, status, from_user) VALUES (?, ?, ?, ?, ?, ?, ?, 'accepted', 0)""",
                             (cid, temporada, ronda, j["id"], comprador["id"], j["club_id"], precio))
                _traspasar(conn, cid, j, comprador["id"], precio)
                if len(js) + 1 > 27:  # plantilla larga: libera al peor suplente
                    peor = min((x for x in js if x["id"] not in {o["id"] for o, _ in once}),
                               key=lambda x: x["media"], default=None)
                    if peor:
                        conn.execute("UPDATE career_players SET club_id = NULL, salary = NULL,"
                                     " contract_until = NULL WHERE id = ?", (peor["id"],))
            comprador["budget"] -= precio
            hechos += 1
            break
    return hechos


def _sanear(conn, career_id, club_id):
    """Un bot en números rojos despide a sus suplentes más caros (sin bajar de MIN_PLANTILLA)
    hasta cuadrar: se ahorra su salario de la temporada que empieza."""
    deficit = -conn.execute("SELECT budget FROM career_clubs WHERE id = ?", (club_id,)).fetchone()[0]
    if deficit <= 0:
        return
    js = plantilla(conn, career_id, club_id)
    titulares = {j["id"] for j, _ in mejor_once(js)[1]}
    suplentes = sorted((j for j in js if j["id"] not in titulares),
                       key=lambda j: -(conn.execute("SELECT salary FROM career_players WHERE id = ?",
                                                    (j["id"],)).fetchone()[0] or 0))
    quedan = len(js)
    for j in suplentes:
        if deficit <= 0 or quedan <= MIN_PLANTILLA:
            break
        sal = conn.execute("SELECT salary FROM career_players WHERE id = ?", (j["id"],)).fetchone()[0] or 0
        conn.execute("UPDATE career_players SET club_id = NULL, salary = NULL, contract_until = NULL WHERE id = ?",
                     (j["id"],))
        conn.execute("UPDATE career_clubs SET budget = budget + ? WHERE id = ?", (sal, club_id))
        deficit -= sal
        quedan -= 1


def premios_temporada(conn, career_id, temporada):
    """{club_id: {concepto: M€}} por lo hecho en la temporada: puesto en liga (PREMIO_LIGA) y
    copas (PREMIO_COPA, PREMIO_EUROPA), con cifras de la vida real."""
    from career import clasificacion
    salida = {}
    ligas = conn.execute("SELECT DISTINCT country, division FROM career_fixtures WHERE career_id = ? AND season = ?"
                         " AND competition = 'liga'", (career_id, temporada)).fetchall()
    for liga in ligas:
        regla = PREMIO_LIGA.get((liga["country"], liga["division"]))
        tabla = clasificacion(conn, career_id, temporada, liga["country"], liga["division"])
        for pos, t in enumerate(tabla, 1):
            if regla:
                salida.setdefault(t["club_id"], {})[f"{pos}º en liga"] = regla(pos, len(tabla))
    # bajaron: jugaron esa temporada en 1ª y ahora están en 2ª
    for r in conn.execute("""SELECT DISTINCT c.id, c.country FROM career_clubs c JOIN career_fixtures f
                             ON f.home_club_id = c.id WHERE c.career_id = ? AND f.season = ?
                             AND f.competition = 'liga' AND f.division = 1 AND c.division = 2""",
                          (career_id, temporada)):
        if AYUDA_DESCENSO.get(r["country"]):
            salida.setdefault(r["id"], {})["Ayuda al descenso"] = AYUDA_DESCENSO[r["country"]]
    for f in conn.execute("""SELECT * FROM career_fixtures WHERE career_id = ? AND season = ?
                             AND competition != 'liga' AND winner_club_id IS NOT NULL""", (career_id, temporada)):
        perdedor = f["away_club_id"] if f["winner_club_id"] == f["home_club_id"] else f["home_club_id"]
        if f["competition"] == "copa":
            campeon, finalista, ronda = PREMIO_COPA.get(f["country"], (1, 0.5, 0.1))
            d = salida.setdefault(f["winner_club_id"], {})
            d["Copa: eliminatorias ganadas"] = d.get("Copa: eliminatorias ganadas", 0) + ronda
            if f["cup_round"] == "Final":
                d["Campeón de copa"] = campeon
                salida.setdefault(perdedor, {})["Finalista de copa"] = finalista
        else:  # Europa: se cobra por llegar a cada ronda (los dos que la juegan) y por ganarla
            for club in (f["home_club_id"], f["away_club_id"]):
                d = salida.setdefault(club, {})
                d[f"Europa: {f['cup_round'].lower()}"] = PREMIO_EUROPA.get(f["cup_round"], 0)
            if f["cup_round"] == "Final":
                salida[f["winner_club_id"]]["Campeón de Europa"] = PREMIO_EUROPA["Campeón"]
    return salida


def cierre_temporada(conn, carrera):
    """Tras career.nueva_temporada (la temporada ya es la nueva): contratos que vencen, salarios
    e ingresos, plantillas de los bots y su mercado de verano. Devuelve un resumen para la página."""
    cid, mio = carrera["id"], carrera["user_club_id"]
    asegurar_presupuestos(conn, cid)
    asegurar_contratos(conn, carrera)
    temporada, _ = jornada_actual(conn, cid)
    rng = random.Random(f"{carrera['seed']}-renovaciones-{temporada}")
    niveles = _niveles(conn, cid)
    resumen = {"se_van": [], "ingresos": 0, "salarios": 0}
    with conn:
        devolver_cedidos(conn, cid)
        premios = premios_temporada(conn, cid, temporada - 1)
        for c in conn.execute("SELECT id, division, stars FROM career_clubs WHERE career_id = ?", (cid,)).fetchall():
            fijo = PRESUPUESTO[c["division"]][c["stars"]] * INGRESOS_TEMPORADA
            desglose = premios.get(c["id"], {})
            ingresos = fijo + sum(desglose.values())
            salarios = conn.execute("SELECT COALESCE(SUM(salary), 0) FROM career_players WHERE club_id = ?",
                                    (c["id"],)).fetchone()[0]
            conn.execute("UPDATE career_clubs SET budget = budget + ? - ? WHERE id = ?", (ingresos, salarios, c["id"]))
            if c["id"] == mio:
                resumen["ingresos"], resumen["salarios"] = ingresos, salarios
                resumen["desglose"] = {"Patrocinios y estadio": fijo, **desglose}
            else:
                _sanear(conn, cid, c["id"])
                base = PRESUPUESTO[c["division"]][c["stars"]]
                conn.execute("UPDATE career_clubs SET budget = budget - ? * MAX(0, budget - ?) WHERE id = ?",
                             (INVERSION_EXCESO, EXCESO * base, c["id"]))
        for j in conn.execute("SELECT * FROM career_players WHERE career_id = ? AND club_id IS NOT NULL"
                              " AND contract_until < ?", (cid, temporada)).fetchall():
            sigue = (j["club_id"] != mio and j["age"] is not None and j["age"] <= 31
                     and j["media"] >= niveles.get(j["club_id"], 0) - 8)
            if sigue:
                conn.execute("UPDATE career_players SET contract_until = ?, salary = ? WHERE id = ?",
                             (temporada + rng.randint(1, 3), salario(j["media"], j["potencial"], _estrellas(conn, j["club_id"])),
                              j["id"]))
            else:
                conn.execute("UPDATE career_players SET club_id = NULL, salary = NULL, contract_until = NULL,"
                             " listed = 0 WHERE id = ?", (j["id"],))
                if j["club_id"] == mio:
                    resumen["se_van"].append(j["personaje"])
        resumen["canteranos"] = subir_canteranos(conn, carrera)
        resumen["llegan"] = completar_plantillas(conn, cid, mio)
    resumen["traspasos_bots"] = mercado_entre_bots(conn, carrera, MOVIMIENTOS_VERANO)
    return resumen


# ---------------------------------------------------------------------------
# Negociar con el jugador (después de cerrar el traspaso con su club)
# ---------------------------------------------------------------------------
MAX_INTENTOS_JUGADOR = 3
MARGEN_JUGADOR = 0.85      # por encima de esto de lo que pide, te contesta con su cifra
ANOS_CONTRATO = (1, 5)


def salario_pedido(conn, carrera, j):
    """Lo que pide el jugador por temporada para firmar con tu club. Base: su salario de mercado.
    Pide más si tu club tiene menos nivel que el suyo (le cuesta bajar de categoría) y un poco
    más si es agente libre (sabe que no hay traspaso)."""
    niveles = _niveles(conn, carrera["id"])
    base = salario(j["media"], j["potencial"], _estrellas(conn, carrera["user_club_id"]))
    mio = niveles.get(carrera["user_club_id"], 60)
    suyo = niveles.get(j["club_id"], j["media"]) if j["club_id"] else j["media"]
    factor = 1 + max(0, suyo - mio) * 0.04 + (0.1 if j["club_id"] is None else 0)
    rng = random.Random(f"{carrera['seed']}-sueldo-{j['id']}")
    return round(max(SALARIO_MINIMO, base * factor * rng.uniform(0.95, 1.15)), 3)


def _ajuste_anos(edad, anos):
    """Los jóvenes prefieren contratos cortos (para subir de sueldo pronto) y los veteranos largos."""
    if edad is not None and edad <= 23:
        return 1 + 0.03 * (anos - 3)
    if edad is not None and edad >= 29:
        return 1 - 0.04 * (anos - 3)
    return 1


def negociar_contrato(conn, carrera, offer_id, sueldo, anos):
    """El usuario ofrece `sueldo` M€/temporada y `anos` de contrato a un jugador cuyo club ya aceptó."""
    o = conn.execute("SELECT * FROM career_offers WHERE id = ? AND career_id = ? AND from_user = 1"
                     " AND status = 'agreed'", (offer_id, carrera["id"])).fetchone()
    if o is None:
        return "error", "Ese trato ya no está disponible."
    abierta, texto = ventana(conn, carrera["id"])
    if not abierta:
        return "error", texto
    anos = max(ANOS_CONTRATO[0], min(ANOS_CONTRATO[1], int(anos or 3)))
    j = _jugador(conn, carrera["id"], o["player_id"])
    mio = _club(conn, carrera["user_club_id"])
    if j["club_id"] != o["seller_club_id"]:
        return "error", "Ese jugador ya ha cambiado de club."
    if o["amount"] > mio["budget"]:
        return "error", f"No tienes para pagar el traspaso: te quedan {euros(mio['budget'])}."
    pide = round(o["salary_ask"] * _ajuste_anos(j["age"], anos), 3)
    intentos = o["tries"] + 1
    with conn:
        conn.execute("UPDATE career_offers SET salary_offer = ?, years = ?, tries = ? WHERE id = ?",
                     (sueldo, anos, intentos, o["id"]))
        if sueldo >= pide:
            conn.execute("UPDATE career_offers SET status = 'accepted' WHERE id = ?", (o["id"],))
            _traspasar(conn, carrera["id"], j, mio["id"], o["amount"], sueldo=sueldo, anos=anos)
            return "accepted", (f"¡Fichado! {j['personaje']} firma {anos} temporada{'s' if anos > 1 else ''} "
                                f"por {euros(sueldo)} al año. Traspaso: {euros(o['amount'])}.")
        if intentos >= MAX_INTENTOS_JUGADOR:
            conn.execute("UPDATE career_offers SET status = 'rejected' WHERE id = ?", (o["id"],))
            return "rejected", f"{j['personaje']} se cansa de negociar y no firma."
        if sueldo >= pide * MARGEN_JUGADOR:
            return "countered", (f"{j['personaje']} quiere {euros(pide)} al año por {anos} temporadas. "
                                 f"Te quedan {MAX_INTENTOS_JUGADOR - intentos} intentos.")
        return "rejected", (f"{j['personaje']} ni se lo plantea. Te quedan "
                            f"{MAX_INTENTOS_JUGADOR - intentos} intentos.")


# ---------------------------------------------------------------------------
# Cesiones y cantera
# ---------------------------------------------------------------------------
CANTERANOS_POR_TEMPORADA = (2, 3)


def ceder(conn, carrera, cp_id):
    """Cede a un jugador tuyo hasta final de temporada a un club donde vaya a ser titular."""
    abierta, texto = ventana(conn, carrera["id"])
    if not abierta:
        return "error", texto
    j = _jugador(conn, carrera["id"], cp_id)
    if j is None or j["club_id"] != carrera["user_club_id"]:
        return "error", "Ese jugador no es tuyo."
    if not _puede_soltar(conn, carrera["id"], carrera["user_club_id"], j["posicion"]):
        return "error", "Si lo cedes te quedas sin jugadores suficientes en ese puesto."
    niveles = _niveles(conn, carrera["id"])
    destinos = [c for c in conn.execute(
        "SELECT c.id, c.name, (SELECT COUNT(*) FROM career_players WHERE club_id = c.id) n FROM career_clubs c"
        " WHERE c.career_id = ? AND c.id != ?", (carrera["id"], carrera["user_club_id"])).fetchall()
        if c["n"] < MAX_PLANTILLA and j["media"] >= niveles.get(c["id"], 99) - 2]
    if not destinos:
        return "error", "Ningún club lo quiere de titular ahora mismo."
    # el que más le necesita: el de nivel más alto entre los que le harían titular
    destino = max(destinos, key=lambda c: niveles.get(c["id"], 0))
    with conn:
        conn.execute("UPDATE career_players SET club_id = ?, loan_from = ?, listed = 0 WHERE id = ?",
                     (destino["id"], carrera["user_club_id"], j["id"]))
        conn.execute("UPDATE career_offers SET status = 'expired' WHERE career_id = ? AND player_id = ?"
                     " AND status IN ('pending', 'countered', 'agreed')", (carrera["id"], j["id"]))
    return "accepted", f"{j['personaje']} se va cedido al {destino['name']} hasta final de temporada."


def devolver_cedidos(conn, career_id):
    """Al cerrar la temporada, los cedidos vuelven a su club."""
    conn.execute("UPDATE career_players SET club_id = loan_from, loan_from = NULL WHERE career_id = ?"
                 " AND loan_from IS NOT NULL", (career_id,))


def subir_canteranos(conn, carrera):
    """Cada verano suben 2-3 juveniles a tu primer equipo. Salen de los retirados que "renacen"
    (como el relevo de career.nueva_temporada) o, si no hay, de los agentes libres más jóvenes."""
    cid, mio = carrera["id"], carrera["user_club_id"]
    temporada, _ = jornada_actual(conn, cid)
    rng = random.Random(f"{carrera['seed']}-cantera-{temporada}")
    hueco = MAX_PLANTILLA - conn.execute("SELECT COUNT(*) FROM career_players WHERE club_id = ?", (mio,)).fetchone()[0]
    n = min(hueco, rng.randint(*CANTERANOS_POR_TEMPORADA))
    if n <= 0:
        return []
    # retirados de temporadas anteriores (retired = temporada de la retirada)
    candidatos = [r[0] for r in conn.execute("SELECT id FROM career_players WHERE career_id = ? AND retired > 0"
                                             " AND retired < ? ORDER BY id", (cid, temporada - 1))]
    if len(candidatos) < n:
        candidatos += [r[0] for r in conn.execute(
            "SELECT id FROM career_players WHERE career_id = ? AND club_id IS NULL AND retired = 0"
            " ORDER BY age, id LIMIT 20", (cid,))]
    elegidos = rng.sample(candidatos, min(n, len(candidatos)))
    for i in elegidos:
        pot = conn.execute("SELECT potencial FROM career_players WHERE id = ?", (i,)).fetchone()[0]
        conn.execute("""UPDATE career_players SET retired = 0, club_id = ?, age = ?, media = ?, potencial = ?,
                        canterano = 1, salary = ?, contract_until = ?, form = 0, injured = 0, suspended = 0,
                        media_temporada = NULL WHERE id = ?""",
                     (mio, rng.randint(16, 17), rng.randint(46, 58), max(pot, rng.randint(65, 86)),
                      SALARIO_MINIMO, temporada + 2, i))
    return [r[0] for r in conn.execute(f"SELECT personaje FROM career_players WHERE id IN ({','.join('?' * len(elegidos))})",
                                       elegidos)] if elegidos else []


# --- Potencial oculto y ojeadores ------------------------------------------------------------
# El potencial de los jugadores que no son tuyos no se ve: se ve un rango que contiene el de verdad
# (no centrado, para que no se pueda deducir). Ojear cuesta dinero y estrecha el rango; a los tuyos
# (y a tus cedidos) los conoces del todo.
ANCHO_RANGO = {0: 8, 1: 3}      # nivel de ojeo -> media anchura del rango (nivel 2: exacto)
OJEO_COSTE = 1.0                # M€ por ojeo (con 0,2 se podía ojear a todo el mundo sin pensarlo)
OJEO_MAX = 2


def niveles_ojeo(conn, career_id):
    return dict(conn.execute("SELECT player_id, nivel FROM career_scouting WHERE career_id = ?", (career_id,)).fetchall())


def rango_potencial(j, nivel, conocido=False):
    """(mínimo, máximo) del potencial que ves de un jugador."""
    import zlib
    ancho = 0 if conocido else ANCHO_RANGO.get(nivel, 0)
    if not ancho:
        return j["potencial"], j["potencial"]
    bajo = j["potencial"] - zlib.crc32(f"{j['id']}-{nivel}".encode()) % (2 * ancho + 1)
    bajo = max(min(j["media"], j["potencial"]), bajo)  # el potencial puede ser menor que la media (veteranos)
    return bajo, min(99, max(bajo + 2 * ancho, j["potencial"]))


def valor_visible(j, nivel, conocido=False):
    """Valor de mercado que TÚ ves: con el centro del rango de potencial que conoces. Con el potencial
    real, un joven caro delataba su potencial y el ojeador sobraba. Los clubes negocian con el real."""
    bajo, alto = rango_potencial(j, nivel, conocido)
    return valor(j["media"], (bajo + alto) // 2, j.get("age"))


def texto_potencial(j, nivel, conocido=False):
    bajo, alto = rango_potencial(j, nivel, conocido)
    return str(bajo) if bajo == alto else f"{bajo}-{alto}"


def ojear(conn, carrera, cp_id):
    """Un ojeo más a un jugador: paga OJEO_COSTE. Devuelve (ok, mensaje)."""
    cid = carrera["id"]
    nivel = niveles_ojeo(conn, cid).get(cp_id, 0)
    if nivel >= OJEO_MAX:
        return False, "Ya lo conoces del todo."
    mio = _club(conn, carrera["user_club_id"])
    if mio is None or (mio["budget"] or 0) < OJEO_COSTE:
        return False, "No te llega el dinero para mandar al ojeador."
    with conn:
        conn.execute("UPDATE career_clubs SET budget = budget - ? WHERE id = ?", (OJEO_COSTE, mio["id"]))
        conn.execute("INSERT INTO career_scouting (career_id, player_id, nivel) VALUES (?, ?, ?)"
                     " ON CONFLICT(career_id, player_id) DO UPDATE SET nivel = excluded.nivel", (cid, cp_id, nivel + 1))
    return True, ("Informe del ojeador: ya sabes su potencial exacto." if nivel + 1 >= OJEO_MAX
                  else "Informe del ojeador: el rango de su potencial se ha estrechado.")
