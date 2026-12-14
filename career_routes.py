"""Modo carrera: lista de carreras, crear una, elegir club y ver plantillas.
La lógica del reparto está en career.py; aquí solo están las páginas."""

import json

from flask import abort, flash, redirect, render_template, request, session, url_for

from career import (FORMAS, FORMACION_NOMBRE, asegurar_polivalencia, roles_de, HUECO_ETIQUETA, HUECO_ROL, ROL_NOMBRE, asegurar_roles, coordenadas, disponible, puestos,
                    linea_hueco, rol_de, asegurar_calendario, asegurar_edades, historial,
                    ligas_con_stats, premios, ranking_stats, clasificacion, crear_carrera, jornada_actual,
                    jugar_jornada, media_en, mejor_once, nueva_temporada, once_guardado,
                    once_para, partido_pendiente, plantilla, penal_cansancio, NOMBRE_ENTRENAMIENTO,
                    al_motor, elegir_once, sinergia, ESTILOS, EJERCICIOS, EJERCICIO_BONO, DESCANSO_EJERCICIO)
import career_board
import career_cups
import career_duels
import career_events
import career_market
from league_engine import compute_match_pitch_positions
from core import ROTULOS_MANIFEST, get_db, login_required, row_to_dict, rows_to_list

ORDEN_POSICION = {"GK": 0, "DF": 1, "MF": 2, "FW": 3}
SIMULAR_MAX = 10   # "Simular hasta lo importante": jornadas como mucho por clic

# Media del once ideal (los 11 mejores) de cada club de una carrera.
SQL_CLUBES = """
    SELECT c.*, ROUND(AVG(t.media), 1) AS once_media
    FROM career_clubs c
    LEFT JOIN (
        SELECT club_id, media,
               ROW_NUMBER() OVER (PARTITION BY club_id ORDER BY media DESC) AS n
        FROM career_players WHERE career_id = ? AND club_id IS NOT NULL
    ) t ON t.club_id = c.id AND t.n <= 11
    WHERE c.career_id = ?
    GROUP BY c.id
    ORDER BY c.id  -- orden de seed/clubes.txt: así las ligas salen como en el fichero
"""


def _carrera_o_404(career_id):
    """La carrera, solo si es del usuario conectado (si no, 404: no se ve la de otro)."""
    row = get_db().execute("SELECT * FROM careers WHERE id = ? AND user_id = ?",
                           (career_id, session["user_id"])).fetchone()
    if row is None:
        abort(404)
    carrera = row_to_dict(row)
    # carreras creadas antes de existir edad, dinero o contratos: se completan al entrar
    db = get_db()
    asegurar_edades(db, carrera["id"], carrera["seed"])
    asegurar_roles(db, carrera["id"], carrera["seed"])
    asegurar_polivalencia(db, carrera["id"], carrera["seed"])
    career_market.asegurar_presupuestos(db, carrera["id"])
    if carrera["user_club_id"]:
        career_market.asegurar_contratos(db, carrera)
    return carrera


def _ligas(career_id):
    """Clubes agrupados por liga: [("España · 1ª", [clubes...]), ...]."""
    ligas, orden_pais = {}, {}
    for c in rows_to_list(get_db().execute(SQL_CLUBES, (career_id, career_id))):
        orden_pais.setdefault(c["country"], len(orden_pais))  # orden de clubes.txt
        ligas.setdefault((c["country"], c["division"]), []).append(c)
    for clubes in ligas.values():
        clubes.sort(key=lambda c: (-c["stars"], -(c["once_media"] or 0)))
    return [(f"{pais} · {div}ª", clubes) for (pais, div), clubes
            in sorted(ligas.items(), key=lambda x: (orden_pais[x[0][0]], x[0][1]))]


def _partidos_del_club(career_id, temporada, club_id):
    """Partidos de un club en la temporada, por jornada, con nombres y si juega en casa."""
    filas = rows_to_list(get_db().execute(
        """SELECT f.id, f.round, f.home_goals, f.away_goals, f.home_club_id, f.away_club_id,
                  f.competition, f.country, f.cup_round, f.winner_club_id,
                  h.name AS home_name, a.name AS away_name
           FROM career_fixtures f
           JOIN career_clubs h ON h.id = f.home_club_id JOIN career_clubs a ON a.id = f.away_club_id
           WHERE f.career_id = ? AND f.season = ? AND ? IN (f.home_club_id, f.away_club_id)
           ORDER BY f.round, f.competition = 'liga'""", (career_id, temporada, club_id)))
    for f in filas:
        f["en_casa"] = f["home_club_id"] == club_id
        f["rival"] = f["away_name"] if f["en_casa"] else f["home_name"]
        if f["home_goals"] is not None:
            mios, suyos = ((f["home_goals"], f["away_goals"]) if f["en_casa"]
                           else (f["away_goals"], f["home_goals"]))
            f["resultado"] = "G" if mios > suyos else "E" if mios == suyos else "P"
            if f["competition"] != "liga" and mios == suyos:  # penaltis: cuenta quién pasó
                f["resultado"] = "G" if f["winner_club_id"] == club_id else "P"
        f["comp_nombre"] = (None if f["competition"] == "liga"
                            else f"{career_cups.nombre_competicion(f['competition'], f['country'])} · {f['cup_round']}")
    return filas


def _estilos(db, carrera):
    """[(clave, nombre, descripción, puntos)] con lo que suma cada estilo a tu once de ahora."""
    motor = al_motor(elegir_once(db, carrera, carrera["user_club_id"])[1], carrera["seed"])
    return [(k, nombre, desc, sinergia(motor, k)) for k, (nombre, _, desc) in ESTILOS.items()]


def register_career_routes(app):
    @app.route("/career")
    @login_required
    def careers():
        rows = get_db().execute(
            """SELECT k.*, c.name AS club_name FROM careers k
               LEFT JOIN career_clubs c ON c.id = k.user_club_id
               WHERE k.user_id = ? ORDER BY k.created_at DESC""",
            (session["user_id"],)).fetchall()
        return render_template("career/list.html", careers=rows_to_list(rows))

    @app.route("/career/new", methods=["POST"])
    @login_required
    def career_new():
        nombre = (request.form.get("name") or "").strip()[:60]
        if not nombre:
            flash("Ponle un nombre a la carrera.", "error")
            return redirect(url_for("careers"))
        cid = crear_carrera(get_db(), session["user_id"], nombre)
        flash("Carrera creada: los personajes se han repartido entre los clubes. Elige el tuyo.", "success")
        return redirect(url_for("career_choose", career_id=cid))

    @app.route("/career/<int:career_id>/elegir", methods=["GET", "POST"])
    @login_required
    def career_choose(career_id):
        carrera = _carrera_o_404(career_id)
        ofertas = json.loads(carrera.get("job_offers") or "[]")
        if request.method == "POST" and ofertas:
            if not career_board.fichar_por(get_db(), carrera, request.form.get("club_id", type=int)):
                abort(400)
            flash("Nuevo club: la directiva te pondrá su objetivo para esta temporada.", "success")
            return redirect(url_for("career_home", career_id=career_id))
        if request.method == "POST":
            if carrera["user_club_id"]:
                flash("Ya llevas un club en esta carrera.", "error")
                return redirect(url_for("career_club", career_id=career_id,
                                        club_id=carrera["user_club_id"]))
            club = get_db().execute("SELECT id FROM career_clubs WHERE id = ? AND career_id = ?",
                                    (request.form.get("club_id", type=int), career_id)).fetchone()
            if club is None:
                abort(400)
            db = get_db()
            db.execute("UPDATE careers SET user_club_id = ? WHERE id = ?", (club["id"], career_id))
            db.commit()
            return redirect(url_for("career_home", career_id=career_id))
        ligas = _ligas(career_id)
        if ofertas:  # solo los clubes que te han llamado
            ligas = [(n, [c for c in cs if c["id"] in ofertas]) for n, cs in ligas]
            ligas = [(n, cs) for n, cs in ligas if cs]
        return render_template("career/choose.html", career=carrera, ligas=ligas, ofertas=ofertas)

    @app.route("/career/<int:career_id>")
    @login_required
    def career_home(career_id):
        carrera = _carrera_o_404(career_id)
        if not carrera["user_club_id"]:
            return redirect(url_for("career_choose", career_id=career_id))
        db = get_db()
        asegurar_calendario(db, carrera)
        carrera = career_board.asegurar(db, carrera)
        club = row_to_dict(db.execute("SELECT * FROM career_clubs WHERE id = ?",
                                      (carrera["user_club_id"],)).fetchone())
        temporada, ronda = jornada_actual(db, career_id)
        ofertas = json.loads(carrera.get("job_offers") or "[]")
        llaman = rows_to_list(db.execute(
            f"SELECT id, name, country, division FROM career_clubs WHERE id IN ({','.join('?' * len(ofertas))})",
            ofertas)) if ofertas else []
        partidos = _partidos_del_club(career_id, temporada, club["id"])
        jugados = [p for p in partidos if p["home_goals"] is not None]
        pendientes = [p for p in partidos if p["home_goals"] is None]
        tabla = clasificacion(db, career_id, temporada, club["country"], club["division"])
        acaban = rows_to_list(db.execute(
            "SELECT id, personaje, media, age FROM career_players WHERE club_id = ? AND contract_until <= ?"
            " ORDER BY media DESC", (club["id"], temporada)))
        rival_id = career_board.rival(db, carrera)
        for f in partidos:
            f["derbi"] = rival_id in (f["home_club_id"], f["away_club_id"])
        return render_template("career/home.html", acaban=acaban, career=carrera, llaman=llaman,
                               estilo_nombre=ESTILOS.get(carrera.get("style") or "equilibrado", ESTILOS["equilibrado"])[0],
                               ejercicio_nombre=EJERCICIOS[carrera["drill"]][0] if carrera.get("drill") in EJERCICIOS else None,
                               rival=db.execute("SELECT name FROM career_clubs WHERE id = ?", (rival_id,)).fetchone(),
                               eventos=career_events.abiertos(db, career_id), club=club, temporada=temporada,
                               ronda=ronda, ultimos=jugados[-5:][::-1],
                               proximo=pendientes[0] if pendientes else None,
                               tabla=tabla, puesto=next(i for i, t in enumerate(tabla, 1)
                                                        if t["club_id"] == club["id"]))

    @app.route("/career/<int:career_id>/alineacion", methods=["GET", "POST"])
    @login_required
    def career_lineup(career_id):
        carrera = _carrera_o_404(career_id)
        if not carrera["user_club_id"]:
            return redirect(url_for("career_choose", career_id=career_id))
        db = get_db()
        jugadores = plantilla(db, career_id, carrera["user_club_id"])

        if request.method == "POST":
            if request.form.get("auto"):
                db.execute("UPDATE careers SET formation = NULL, lineup = NULL WHERE id = ?", (career_id,))
                db.commit()
                flash("Alineación automática: el equipo sacará su mejor once cada jornada.", "success")
                return redirect(url_for("career_lineup", career_id=career_id))
            formacion = request.form.get("formation")
            if formacion not in FORMAS:
                abort(400)
            ids = [request.form.get(f"slot_{i}", type=int) for i in range(11)]
            if once_guardado(jugadores, formacion, json.dumps(ids)) is None:
                flash("Cada puesto necesita un jugador distinto de tu plantilla.", "error")
                return redirect(url_for("career_lineup", career_id=career_id, f=formacion))
            db.execute("UPDATE careers SET formation = ?, lineup = ? WHERE id = ?",
                       (formacion, json.dumps(ids), career_id))
            db.commit()
            flash("Alineación guardada.", "success")
            return redirect(url_for("career_lineup", career_id=career_id))

        guardado = once_guardado(jugadores, carrera["formation"], carrera["lineup"])
        formacion = request.args.get("f")
        if formacion not in FORMAS:
            formacion = carrera["formation"] if guardado else mejor_once(jugadores)[0]
        once = guardado if guardado and formacion == carrera["formation"] else once_para(jugadores, formacion)
        jugadores.sort(key=lambda j: (ORDEN_POSICION.get(j["posicion"], 9), -j["media"]))
        for j in jugadores:
            j["rol"] = rol_de(j)
        huecos = [{"puesto": HUECO_ETIQUETA.get(h, h), "linea": linea_hueco(h), "rol": HUECO_ROL[h],
                   "rol_nombre": ROL_NOMBRE[HUECO_ROL[h]], "elegido": j["id"],
                   "opciones": [(o, media_en(o, h)) for o in jugadores]} for j, h in once]
        # Datos para el campo interactivo (static/career-lineup.js): huecos con su sitio en el campo
        # y jugadores con su media ya calculada en cada hueco (las reglas viven solo aquí).
        coords = coordenadas(formacion)
        campo = {
            "huecos": [{"codigo": HUECO_ETIQUETA.get(h, h), "linea": linea_hueco(h),
                        "rol": ROL_NOMBRE[HUECO_ROL[h]], "x": x, "y": y}
                       for h, (x, y) in zip(puestos(formacion), coords)],
            "jugadores": [{"id": j["id"], "nombre": j["personaje"], "rol": j["rol"], "linea": j["posicion"],
                           "roles": sorted(roles_de(j) - {j["rol"]}),
                           "media": j["media"], "forma": j.get("form") or 0, "lesion": j.get("injured") or 0,
                           "sancion": j.get("suspended") or 0, "sprite": j.get("sprite_url"),
                           "en_hueco": [media_en(j, h) for h in puestos(formacion)]} for j in jugadores],
            "once": [j["id"] for j, _ in once],
        }
        return render_template("career/lineup.html", career=carrera, formaciones=list(FORMAS),
                               nombre_formacion=FORMACION_NOMBRE,
                               formacion=formacion, huecos=huecos, es_auto=guardado is None, campo=campo,
                               media_once=round(sum(media_en(j, p) for j, p in once) / len(once), 1),
                               en_once={j["id"] for j, _ in once}, jugadores=jugadores,
                               bajas=[j for j in jugadores if not disponible(j)],
                               cansados=[dict(j, penal=penal_cansancio(j)) for j in sorted(
                                   jugadores, key=lambda x: -(x.get("fatigue") or 0)) if penal_cansancio(j) > 0],
                               entrenamientos=NOMBRE_ENTRENAMIENTO,
                               entreno=carrera.get("training") or "normal",
                               estilos=_estilos(db, carrera), estilo=carrera.get("style") or "equilibrado",
                               ejercicios=EJERCICIOS, ejercicio=carrera.get("drill"),
                               ejercicio_bono=EJERCICIO_BONO, descanso_ejercicio=DESCANSO_EJERCICIO)

    @app.route("/career/<int:career_id>/evento/<int:event_id>", methods=["POST"])
    @login_required
    def career_event(career_id, event_id):
        carrera = _carrera_o_404(career_id)
        msg = career_events.responder(get_db(), carrera, event_id, request.form.get("opcion", ""))
        flash(msg or "Ese asunto ya está resuelto.", "success" if msg else "error")
        return redirect(url_for("career_home", career_id=career_id))

    @app.route("/career/<int:career_id>/simular-hasta", methods=["POST"])
    @login_required
    def career_sim_until(career_id):
        """Simula jornadas (sin duelos) hasta algo que merezca tu atención: copa, rival, asuntos del
        vestuario, directiva descontenta, ofertas de clubes o fin de temporada. Como mucho SIMULAR_MAX."""
        db = get_db()
        jugadas, motivo = 0, None
        while jugadas < SIMULAR_MAX:
            carrera = career_board.asegurar(db, _carrera_o_404(career_id))
            if not carrera["user_club_id"]:
                break
            if jornada_actual(db, career_id)[1] is None:
                motivo = "se acabó la temporada"
                break
            pendiente = partido_pendiente(db, carrera)  # None: tu liga ya acabó, quedan otras
            if pendiente is None:
                pass
            elif pendiente["competition"] != "liga":
                motivo = "toca partido de copa"
            elif career_board.rival(db, carrera) in (pendiente["home_club_id"], pendiente["away_club_id"]):
                motivo = "toca el partido contra tu rival"
            elif career_events.abiertos(db, career_id):
                motivo = "tienes asuntos del vestuario"
            elif (carrera["confidence"] or 60) < 30:
                motivo = "la directiva está muy descontenta"
            elif carrera.get("job_offers"):
                motivo = "te ha llamado otro club"
            if motivo:
                break
            respuesta = career_play(career_id)  # el mismo clic de "Simular" (el formulario lleva rapido=1)
            jugadas += 1
            if "elegir" in (respuesta.location or ""):
                return respuesta  # te han despedido
        if motivo:
            flash(f"Simuladas {jugadas} jornada{'s' if jugadas != 1 else ''}: paro porque {motivo}.", "info")
        return redirect(url_for("career_home", career_id=career_id))

    @app.route("/career/<int:career_id>/historia")
    @login_required
    def career_history(career_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        temporadas = rows_to_list(db.execute("SELECT * FROM career_history WHERE career_id = ? ORDER BY season DESC",
                                             (career_id,)))
        for t in temporadas:
            t["titulos"] = json.loads(t["titulos"] or "[]")
        clubes = {t["club_id"] for t in temporadas} | ({carrera["user_club_id"]} if carrera["user_club_id"] else set())
        marcas = {"goles": [], "partidos": []}
        if clubes:
            q = ",".join("?" * len(clubes))
            for clave, col in (("goles", "SUM(s.goals)"), ("partidos", "SUM(s.apps)")):
                marcas[clave] = rows_to_list(db.execute(
                    f"""SELECT cp.id, cp.personaje, {col} AS n FROM career_player_stats s
                        JOIN career_players cp ON cp.id = s.player_id
                        WHERE s.career_id = ? AND s.club_id IN ({q}) GROUP BY cp.id ORDER BY n DESC LIMIT 10""",
                    (career_id, *clubes)))
        goleada = None
        if carrera["user_club_id"]:
            goleada = db.execute(
                f"""SELECT f.*, h.name AS home_name, a.name AS away_name,
                          CASE WHEN f.home_club_id IN ({q}) THEN f.home_goals - f.away_goals
                               ELSE f.away_goals - f.home_goals END AS dif
                   FROM career_fixtures f JOIN career_clubs h ON h.id = f.home_club_id
                   JOIN career_clubs a ON a.id = f.away_club_id
                   WHERE f.career_id = ? AND f.home_goals IS NOT NULL
                     AND (f.home_club_id IN ({q}) OR f.away_club_id IN ({q}))
                   ORDER BY dif DESC LIMIT 1""", (*clubes, career_id, *clubes, *clubes)).fetchone()
        return render_template("career/history.html", career=carrera, temporadas=temporadas, marcas=marcas,
                               goleada=goleada, titulos=sum(len(t["titulos"]) for t in temporadas))

    @app.route("/career/<int:career_id>/rotar", methods=["POST"])
    @login_required
    def career_rotate(career_id):
        """Cambia en tu alineación guardada a los cansados por el suplente que rinda más en su puesto."""
        carrera = _carrera_o_404(career_id)
        db = get_db()
        jugadores = plantilla(db, career_id, carrera["user_club_id"])
        once = once_guardado(jugadores, carrera["formation"], carrera["lineup"])
        if once is None:
            flash("Con la alineación automática el equipo ya rota solo según el cansancio.", "info")
            return redirect(url_for("career_lineup", career_id=career_id))
        rinde = lambda j, hueco: media_en(j, hueco) - penal_cansancio(j)
        usados, cambios, nuevo = {j["id"] for j, _ in once}, [], []
        for j, hueco in once:
            if penal_cansancio(j) > 0:
                banquillo = [b for b in jugadores if b["id"] not in usados and disponible(b)]
                mejor = max(banquillo, key=lambda b: rinde(b, hueco), default=None)
                if mejor and rinde(mejor, hueco) > rinde(j, hueco):
                    usados.add(mejor["id"])
                    cambios.append(f"{mejor['personaje']} por {j['personaje']}")
                    j = mejor
            nuevo.append(j["id"])
        if cambios:
            db.execute("UPDATE careers SET lineup = ? WHERE id = ?", (json.dumps(nuevo), career_id))
            db.commit()
        flash("Rotación: " + ", ".join(cambios) + "." if cambios
              else "Nadie del banquillo rinde más que tus titulares ahora mismo.", "success" if cambios else "info")
        return redirect(url_for("career_lineup", career_id=career_id))

    @app.route("/career/<int:career_id>/estilo", methods=["POST"])
    @login_required
    def career_style(career_id):
        _carrera_o_404(career_id)
        estilo = request.form.get("style")
        if estilo not in ESTILOS:
            abort(400)
        db = get_db()
        db.execute("UPDATE careers SET style = ? WHERE id = ?", (estilo, career_id))
        db.commit()
        flash(f"Estilo de juego: {ESTILOS[estilo][0].lower()}.", "success")
        return redirect(url_for("career_lineup", career_id=career_id))

    @app.route("/career/<int:career_id>/ejercicio", methods=["POST"])
    @login_required
    def career_drill(career_id):
        carrera = _carrera_o_404(career_id)
        ejercicio = request.form.get("drill")
        if ejercicio not in EJERCICIOS:
            abort(400)
        if carrera.get("drill"):
            flash("Esta semana ya habéis entrenado: el siguiente ejercicio, tras el partido.", "error")
            return redirect(url_for("career_lineup", career_id=career_id))
        db = get_db()
        db.execute("UPDATE careers SET drill = ? WHERE id = ?", (ejercicio, career_id))
        if ejercicio == "descanso":
            db.execute("UPDATE career_players SET fatigue = MAX(0, fatigue - ?) WHERE club_id = ?",
                       (DESCANSO_EJERCICIO, carrera["user_club_id"]))
        db.commit()
        flash(f"Ejercicio de la semana: {EJERCICIOS[ejercicio][0].lower()}.", "success")
        return redirect(url_for("career_lineup", career_id=career_id))

    @app.route("/career/<int:career_id>/entrenamiento", methods=["POST"])
    @login_required
    def career_training(career_id):
        _carrera_o_404(career_id)
        tipo = request.form.get("training")
        if tipo not in NOMBRE_ENTRENAMIENTO:
            abort(400)
        db = get_db()
        db.execute("UPDATE careers SET training = ? WHERE id = ?", (tipo, career_id))
        db.commit()
        flash(f"Entrenamiento {NOMBRE_ENTRENAMIENTO[tipo].lower()}.", "success")
        return redirect(url_for("career_lineup", career_id=career_id))

    @app.route("/career/<int:career_id>/jugar", methods=["POST"])
    @login_required
    def career_play(career_id):
        carrera = _carrera_o_404(career_id)
        if not carrera["user_club_id"]:
            return redirect(url_for("career_choose", career_id=career_id))
        db = get_db()
        asegurar_calendario(db, carrera)
        carrera = career_board.asegurar(db, carrera)
        # Tu partido se juega con duelos (career_duels) salvo que pidas simularlo.
        pendiente = partido_pendiente(db, carrera)
        if pendiente is not None:
            en_vivo, estado = career_duels.cargar(db, career_id)
            if en_vivo != pendiente["id"] and not request.form.get("rapido"):
                career_duels.preparar(db, carrera, pendiente)
                return redirect(url_for("career_live", career_id=career_id))
            if en_vivo == pendiente["id"] and not career_duels.terminado(estado):
                if not request.form.get("rapido"):
                    return redirect(url_for("career_live", career_id=career_id))
                career_duels.simular_resto(db, career_id)
                if not career_duels.terminado(career_duels.cargar(db, career_id)[1]):
                    return redirect(url_for("career_live", career_id=career_id))  # empate en copa: penaltis
        ronda = jugar_jornada(db, career_id)
        if ronda is None:
            flash("La temporada ha terminado.", "info")
            return redirect(url_for("career_home", career_id=career_id))
        temporada, siguiente = jornada_actual(db, career_id)
        solo_copa = siguiente == ronda  # se jugó la copa y la liga de esta jornada sigue pendiente
        # el mercado se mueve al cerrar la jornada entera (si no, la copa caducaría tus ofertas)
        nuevas = 0 if solo_copa else career_market.ofertas_de_bots(db, _carrera_o_404(career_id))
        if nuevas:
            flash(f"Has recibido {nuevas} oferta{'s' if nuevas > 1 else ''} por tus jugadores: míralas en la pestaña Ofertas.", "info")
        mio = db.execute(f"""SELECT * FROM career_fixtures WHERE career_id = ? AND season = ?
                            AND round = ? AND ? IN (home_club_id, away_club_id)
                            AND competition {'!=' if solo_copa else '='} 'liga'""",
                         (career_id, temporada, ronda, carrera["user_club_id"])).fetchone()
        if mio is None:  # liga corta ya terminada: tu club no juega esta jornada
            flash(f"Jornada {ronda} jugada (tu liga ya ha terminado).", "info")
            return redirect(url_for("career_home", career_id=career_id))
        if mio["competition"] == "liga":  # vestuario: minutos, promesas, peticiones (career_events)
            lado = "home_lineup_json" if mio["home_club_id"] == carrera["user_club_id"] else "away_lineup_json"
            once_mio = {x["id"] for x in json.loads(mio[lado] or "[]")}
            career_events.tras_jornada(db, carrera, temporada, ronda, once_mio)
            if career_events.abiertos(db, career_id):
                flash("Tienes asuntos del vestuario pendientes en el Resumen.", "info")
        _, despedido = career_board.tras_partido(db, carrera, mio)
        if despedido:
            flash("La directiva ha perdido la confianza en ti: estás despedido. Elige una de las ofertas.", "error")
            return redirect(url_for("career_choose", career_id=career_id))
        return redirect(url_for("career_match", career_id=career_id, fixture_id=mio["id"]))

    @app.route("/career/<int:career_id>/tiempo-real", methods=["GET", "POST"])
    @login_required
    def career_arcade(career_id):
        """Tu partido jugado en tiempo real en el navegador (static/career-arcade.js)."""
        carrera = _carrera_o_404(career_id)
        if not carrera["user_club_id"]:
            return redirect(url_for("career_choose", career_id=career_id))
        db = get_db()
        asegurar_calendario(db, carrera)
        pendiente = partido_pendiente(db, carrera)
        if pendiente is None:
            flash("No tienes partido pendiente en esta jornada.", "info")
            return redirect(url_for("career_home", career_id=career_id))
        if request.method == "POST":
            try:
                goles = json.loads(request.form.get("goles") or "[]")
            except ValueError:
                abort(400)
            career_duels.desde_arcade(db, carrera, pendiente, goles)
            return redirect(url_for("career_live", career_id=career_id))
        datos = career_duels.datos_arcade(db, carrera, pendiente)
        datos["rotulos"] = {n: url_for("static", filename=f"rotulos/{c}.webp") for n, c in datos["rotulos"].items()}
        comp = (None if pendiente["competition"] == "liga"
                else f"{career_cups.nombre_competicion(pendiente['competition'], pendiente['country'])} · {pendiente['cup_round']}")
        return render_template("career/arcade.html", career=carrera, datos=datos, comp=comp, ronda=pendiente["round"])

    @app.route("/career/<int:career_id>/directo", methods=["GET", "POST"])
    @login_required
    def career_live(career_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        if request.method == "POST":
            if request.form.get("descanso"):
                cambios = [(request.form.get(f"sale_{i}", type=int), request.form.get(f"entra_{i}", type=int))
                           for i in range(career_duels.CAMBIOS)]
                career_duels.descanso(db, carrera, request.form.get("mentalidad", ""),
                                      [(a, b) for a, b in cambios if a and b])
            elif request.form.get("ruta"):
                career_duels.ruta(db, career_id, request.form["ruta"])
            elif request.form.get("penalti"):
                career_duels.penalti(db, career_id, request.form["penalti"])
            else:
                career_duels.elegir(db, career_id, request.form.get("eleccion", ""),
                                    pos=request.form.get("pos", type=float))
            return redirect(url_for("career_live", career_id=career_id))
        fixture_id, estado = career_duels.cargar(db, career_id)
        if estado is None:
            return redirect(url_for("career_home", career_id=career_id))
        rotulos = {n: url_for("static", filename=f"rotulos/{c}.webp") for n, c in ROTULOS_MANIFEST.items()
                   if estado["ultimo"] and n in estado["ultimo"]["tecnicas"]}
        banquillo = []
        if career_duels.en_descanso(estado):
            banquillo = [dict(j, penal=penal_cansancio(j)) for j in plantilla(db, career_id, carrera["user_club_id"])
                         if str(j["id"]) not in estado["mis_huecos"] and disponible(j)]
            banquillo.sort(key=lambda j: -j["media"])
        return render_template("career/live.html", career=carrera, e=estado, d=career_duels.duelo_actual(estado),
                               descanso=career_duels.en_descanso(estado), banquillo=banquillo,
                               mentalidades=career_duels.MENTALIDAD_NOMBRE, n_cambios=career_duels.CAMBIOS,
                               pen=career_duels.penalti_actual(estado),
                               emoji_elemento=career_duels.EMOJI_ELEMENTO, nombre_elemento=career_duels.NOMBRE_ELEMENTO,
                               rotulos=rotulos, total=len(estado["jugadas"]))

    @app.route("/career/<int:career_id>/nueva-temporada", methods=["POST"])
    @login_required
    def career_new_season(career_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        carrera = career_board.asegurar(db, carrera)
        mio = row_to_dict(db.execute("SELECT * FROM career_clubs WHERE id = ?",
                                     (carrera["user_club_id"],)).fetchone())
        temporada, _ = jornada_actual(db, career_id)
        tabla = clasificacion(db, career_id, temporada, mio["country"], mio["division"]) if mio else []
        puesto = next((i for i, t in enumerate(tabla, 1) if t["club_id"] == mio["id"]), None)
        career_market.asegurar_presupuestos(db, career_id)
        galardones = premios(db, career_id, temporada)
        copas = career_cups.campeones(db, career_id, temporada)
        resumen = nueva_temporada(db, career_id)
        if resumen is None:
            flash("La temporada todavía no ha terminado.", "error")
            return redirect(url_for("career_home", career_id=career_id))
        cierre = career_market.cierre_temporada(db, _carrera_o_404(career_id))
        titulos = (puesto == 1) + sum(1 for c in copas.values() if mio and c == mio["name"])
        directiva = career_board.cierre(db, carrera, puesto, titulos)
        if mio:  # historia del míster
            ganados = ([f"Liga {mio['country']} {mio['division']}ª"] if puesto == 1 else []) + [
                c for c, campeon in copas.items() if campeon == mio["name"]]
            db.execute("INSERT OR REPLACE INTO career_history (career_id, season, club_id, club_name, league, puesto,"
                       " objetivo, veredicto, titulos) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (career_id, temporada, mio["id"], mio["name"], f"{mio['country']} {mio['division']}ª", puesto,
                        (directiva or {}).get("objetivo"), (directiva or {}).get("veredicto"),
                        json.dumps(ganados, ensure_ascii=False)))
            db.commit()
        llaman = {c["id"]: c["name"] for c in db.execute("SELECT id, name FROM career_clubs WHERE career_id = ?",
                                                          (career_id,))}
        division_nueva = db.execute("SELECT division FROM career_clubs WHERE id = ?",
                                    (mio["id"],)).fetchone()["division"]
        return render_template("career/season_end.html", career=_carrera_o_404(career_id),
                               r=resumen, club=mio, puesto=puesto, division_nueva=division_nueva,
                               cierre=cierre, galardones=galardones, copas=copas, directiva=directiva,
                               nombres_club=llaman)

    @app.route("/career/<int:career_id>/estadisticas")
    @login_required
    def career_stats(career_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        actual, _ = jornada_actual(db, career_id)
        temporadas = [r[0] for r in db.execute("SELECT DISTINCT season FROM career_player_stats"
                                               " WHERE career_id = ? ORDER BY season", (career_id,))] or [actual]
        temporada = request.args.get("t", type=int)
        if temporada not in temporadas:
            temporada = temporadas[-1]
        ligas = ligas_con_stats(db, career_id, temporada)
        liga = request.args.get("liga") if request.args.get("liga") in ligas else (ligas[0] if ligas else None)
        tablas = {o: ranking_stats(db, career_id, temporada, liga, o, 15) for o in ("goals", "assists", "nota")}
        return render_template("career/stats.html", career=carrera, temporadas=temporadas, temporada=temporada,
                               ligas=ligas, liga=liga, tablas=tablas)

    @app.route("/career/<int:career_id>/copas")
    @login_required
    def career_cups_page(career_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        actual, _ = jornada_actual(db, career_id)
        temporadas = [r[0] for r in db.execute("SELECT DISTINCT season FROM career_fixtures WHERE career_id = ?"
                                               " AND competition != 'liga' ORDER BY season", (career_id,))] or [actual]
        temporada = request.args.get("t", type=int)
        if temporada not in temporadas:
            temporada = temporadas[-1]
        copas = {}
        for f in rows_to_list(db.execute(
                """SELECT f.*, h.name AS home_name, a.name AS away_name FROM career_fixtures f
                   JOIN career_clubs h ON h.id = f.home_club_id JOIN career_clubs a ON a.id = f.away_club_id
                   WHERE f.career_id = ? AND f.season = ? AND f.competition != 'liga'
                   ORDER BY f.competition DESC, f.id""", (career_id, temporada))):
            nombre = career_cups.nombre_competicion(f["competition"], f["country"])
            copas.setdefault(nombre, {}).setdefault((f["round"], f["cup_round"]), []).append(f)
        return render_template("career/cups.html", career=carrera, temporadas=temporadas, temporada=temporada,
                               copas={n: sorted(r.items()) for n, r in copas.items()},
                               campeones=career_cups.campeones(db, career_id, temporada))

    @app.route("/career/<int:career_id>/liga")
    @login_required
    def career_league(career_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        # países en el orden de clubes.txt, y dentro de cada país 1ª antes que 2ª
        ligas = [(r["country"], r["division"]) for r in db.execute(
            """SELECT country, division FROM career_clubs WHERE career_id = ?
               GROUP BY country, division
               ORDER BY (SELECT MIN(id) FROM career_clubs c2 WHERE c2.career_id = career_clubs.career_id
                         AND c2.country = career_clubs.country), division""", (career_id,))]
        mio = db.execute("SELECT country, division FROM career_clubs WHERE id = ?",
                         (carrera["user_club_id"],)).fetchone()
        elegida = request.args.get("l", type=int)
        if elegida is None or not 0 <= elegida < len(ligas):
            elegida = ligas.index((mio["country"], mio["division"])) if mio else 0
        actual, ronda = jornada_actual(db, career_id)
        temporadas = [r[0] for r in db.execute("SELECT DISTINCT season FROM career_fixtures"
                                               " WHERE career_id = ? ORDER BY season", (career_id,))]
        temporada = request.args.get("t", type=int)
        if temporada not in temporadas:
            temporada = actual
        pais, division = ligas[elegida]
        return render_template("career/league.html", career=carrera, ligas=ligas, elegida=elegida,
                               temporada=temporada, temporadas=temporadas,
                               ronda=ronda if temporada == actual else None,
                               tabla=clasificacion(db, career_id, temporada, pais, division))

    @app.route("/career/<int:career_id>/calendario")
    @login_required
    def career_calendar(career_id):
        carrera = _carrera_o_404(career_id)
        if not carrera["user_club_id"]:
            return redirect(url_for("career_choose", career_id=career_id))
        asegurar_calendario(get_db(), carrera)
        temporada, _ = jornada_actual(get_db(), career_id)
        return render_template("career/calendar.html", career=carrera, temporada=temporada,
                               partidos=_partidos_del_club(career_id, temporada, carrera["user_club_id"]))

    @app.route("/career/<int:career_id>/partido/<int:fixture_id>")
    @login_required
    def career_match(career_id, fixture_id):
        carrera = _carrera_o_404(career_id)
        p = get_db().execute(
            """SELECT f.*, h.name AS home_name, a.name AS away_name FROM career_fixtures f
               JOIN career_clubs h ON h.id = f.home_club_id JOIN career_clubs a ON a.id = f.away_club_id
               WHERE f.id = ? AND f.career_id = ?""", (fixture_id, career_id)).fetchone()
        if p is None:
            abort(404)
        p = row_to_dict(p)
        p["timeline"] = json.loads(p["timeline"]) if p["timeline"] else []
        p["comp_nombre"] = (None if p["competition"] == "liga"
                            else f"{career_cups.nombre_competicion(p['competition'], p['country'])} · {p['cup_round']}")
        # Repetición en directo (static/replay.js, la misma del fantasy): eventos y onces de ese partido
        p["events"] = json.loads(p["events_json"]) if p["events_json"] else []
        for ev in p["events"]:
            if ev.get("super_technique") and ROTULOS_MANIFEST.get(ev.get("technique_name", "")):
                ev["rotulo_url"] = url_for("static", filename=f"rotulos/{ROTULOS_MANIFEST[ev['technique_name']]}.webp")
        p["pitch_home"] = compute_match_pitch_positions(json.loads(p["home_lineup_json"] or "[]"), "home")
        p["pitch_away"] = compute_match_pitch_positions(json.loads(p["away_lineup_json"] or "[]"), "away")
        return render_template("career/match.html", career=carrera, p=p)

    @app.route("/career/<int:career_id>/clubes")
    @login_required
    def career_clubs(career_id):
        carrera = _carrera_o_404(career_id)
        return render_template("career/clubs.html", career=carrera, ligas=_ligas(career_id))

    @app.route("/career/<int:career_id>/club/<int:club_id>")
    @login_required
    def career_club(career_id, club_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        club = db.execute("SELECT * FROM career_clubs WHERE id = ? AND career_id = ?",
                          (club_id, career_id)).fetchone()
        if club is None:
            abort(404)
        jugadores = rows_to_list(db.execute(
            """SELECT cp.id, cp.personaje, cp.media, cp.potencial, cp.listed, cp.age, cp.salary,
                      cp.contract_until, cp.rol, cp.roles_extra, cp.form, cp.injured, cp.suspended, cp.canterano,
                      cp.fatigue, cp.moral, cp.promesa,
                      cp.loan_from, p.posicion, p.juego, p.elemento, p.sprite_url
               FROM career_players cp JOIN players p ON p.id = cp.player_id
               WHERE cp.career_id = ? AND cp.club_id = ?""", (career_id, club_id)))
        jugadores.sort(key=lambda j: (ORDEN_POSICION.get(j["posicion"], 9), -j["media"]))
        ojeos = career_market.niveles_ojeo(db, career_id)
        for j in jugadores:  # potencial oculto salvo en tu club (career_market.rango_potencial)
            j["pot_txt"] = career_market.texto_potencial(j, ojeos.get(j["id"], 0), club_id == carrera["user_club_id"])
        once = sorted((j["media"] for j in jugadores), reverse=True)[:11]
        cedidos = rows_to_list(db.execute(
            """SELECT cp.id, cp.personaje, cp.media, cp.age, c.name AS club FROM career_players cp
               JOIN career_clubs c ON c.id = cp.club_id WHERE cp.career_id = ? AND cp.loan_from = ?""",
            (career_id, club_id)))
        return render_template("career/club.html", career=carrera, club=row_to_dict(club),
                               jugadores=jugadores,
                               once_media=round(sum(once) / len(once), 1) if once else None,
                               es_mio=club_id == carrera["user_club_id"], cedidos=cedidos,
                               temporada=jornada_actual(db, career_id)[0])
