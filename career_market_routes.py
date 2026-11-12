"""Páginas del mercado del modo carrera: buscar jugadores, ficha de jugador con oferta,
poner en venta y responder ofertas. La lógica está en career_market.py."""

from flask import abort, flash, redirect, render_template, request, url_for

import career_market as m
from career import mejor_once, plantilla
from career_routes import ORDEN_POSICION, _carrera_o_404
from core import get_db, login_required, row_to_dict, rows_to_list

POR_PAGINA = 60


def _volver(defecto):
    """A `next` del formulario solo si es una ruta de esta app (nada de redirigir a otra web)."""
    nxt = request.form.get("next") or ""
    return nxt if nxt.startswith("/") and not nxt.startswith("//") else defecto


def _mensaje(estado, texto):
    flash(texto, {"accepted": "success", "countered": "info", "rejected": "error"}.get(estado, "error"))


def register_career_market_routes(app):
    app.template_filter("meuros")(m.euros)

    @app.context_processor
    def _mercado_en_plantillas():
        """Presupuesto y ofertas pendientes para la barra de la carrera (_nav.html)."""
        def estado_mercado(career):
            if not career or not career.get("user_club_id"):
                return None
            db = get_db()
            budget = db.execute("SELECT budget FROM career_clubs WHERE id = ?",
                                (career["user_club_id"],)).fetchone()[0]
            pendientes = db.execute(
                """SELECT COUNT(*) FROM career_offers WHERE career_id = ? AND
                   ((from_user = 0 AND status = 'pending') OR (from_user = 1 AND status IN ('countered', 'agreed')))""",
                (career["id"],)).fetchone()[0]
            abierta, texto = m.ventana(db, career["id"])
            return {"budget": budget, "pendientes": pendientes, "abierta": abierta, "texto": texto}
        from career import ROL_NOMBRE
        return {"estado_mercado": estado_mercado, "rol_nombre": ROL_NOMBRE}

    @app.route("/career/<int:career_id>/mercado")
    @login_required
    def career_market(career_id):
        carrera = _carrera_o_404(career_id)
        if not carrera["user_club_id"]:
            return redirect(url_for("career_choose", career_id=career_id))
        db = get_db()
        q = (request.args.get("q") or "").strip()
        pos = request.args.get("pos") if request.args.get("pos") in ORDEN_POSICION else ""
        min_media = request.args.get("min", type=int) or 0
        max_media = request.args.get("max", type=int) or 0
        solo_libres = request.args.get("libres") == "1"
        sql = ["""SELECT cp.id, cp.personaje, cp.media, cp.potencial, cp.age, cp.rol, cp.roles_extra, cp.club_id, p.posicion, p.sprite_url,
                         c.name AS club_name, c.division
                  FROM career_players cp JOIN players p ON p.id = cp.player_id
                  LEFT JOIN career_clubs c ON c.id = cp.club_id
                  WHERE cp.career_id = ? AND cp.retired = 0 AND (cp.club_id IS NULL OR cp.club_id != ?)"""]
        args = [career_id, carrera["user_club_id"]]
        if q:
            sql.append("AND cp.personaje LIKE ?")
            args.append(f"%{q}%")
        if pos:
            sql.append("AND p.posicion = ?")
            args.append(pos)
        if min_media:
            sql.append("AND cp.media >= ?")
            args.append(min_media)
        if max_media:
            sql.append("AND cp.media <= ?")
            args.append(max_media)
        if solo_libres:
            sql.append("AND cp.club_id IS NULL")
        sql.append("ORDER BY cp.media DESC, cp.age LIMIT ?")  # no por potencial: está oculto
        args.append(POR_PAGINA)
        jugadores = rows_to_list(db.execute(" ".join(sql), args))
        ojeos = m.niveles_ojeo(db, career_id)
        for j in jugadores:
            j["valor"] = m.valor_visible(j, ojeos.get(j["id"], 0))
            j["pot_txt"] = m.texto_potencial(j, ojeos.get(j["id"], 0))
        return render_template("career/market.html", career=carrera, jugadores=jugadores,
                               q=q, pos=pos, min_media=min_media, max_media=max_media,
                               solo_libres=solo_libres)

    @app.route("/career/<int:career_id>/jugador/<int:cp_id>")
    @login_required
    def career_player(career_id, cp_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        j = db.execute(
            """SELECT cp.*, p.posicion, p.sprite_url, p.juego, p.elemento, p.tecnicas_por_tipo,
                      c.name AS club_name, c.stars,
                      d.name AS loan_from_name
               FROM career_players cp JOIN players p ON p.id = cp.player_id
               LEFT JOIN career_clubs c ON c.id = cp.club_id LEFT JOIN career_clubs d ON d.id = cp.loan_from
               WHERE cp.id = ? AND cp.career_id = ?""", (cp_id, career_id)).fetchone()
        if j is None:
            abort(404)
        j = row_to_dict(j)
        es_mio = j["club_id"] == carrera["user_club_id"]
        cedido_mio = j["loan_from"] == carrera["user_club_id"]
        titular = False
        if j["club_id"]:
            titular = any(x["id"] == cp_id for x, _ in mejor_once(plantilla(db, career_id, j["club_id"]))[1])
        ofertas = rows_to_list(db.execute(
            """SELECT o.*, b.name AS buyer_name, s.name AS seller_name FROM career_offers o
               JOIN career_clubs b ON b.id = o.buyer_club_id LEFT JOIN career_clubs s ON s.id = o.seller_club_id
               WHERE o.career_id = ? AND o.player_id = ? ORDER BY o.id DESC LIMIT 20""", (career_id, cp_id)))
        temporada = m.jornada_actual(db, career_id)[0]
        from career import APRENDER_PARTIDOS, historial
        import json as _json
        j["aprendiendo"] = sorted(_json.loads(j.get("adapt") or "{}").items(), key=lambda x: -x[1])
        j["aprender_n"] = APRENDER_PARTIDOS
        nivel_ojeo = m.niveles_ojeo(db, career_id).get(cp_id, 0)
        conocido = es_mio or cedido_mio
        j["pot_txt"] = m.texto_potencial(j, nivel_ojeo, conocido)
        j["puede_ojear"] = not conocido and not j.get("retired") and nivel_ojeo < m.OJEO_MAX
        import career_duels
        usos = _json.loads(j.get("tec_usos") or "{}")
        tipos = {"tiro": "Tiro", "regate": "Regate", "defensa": "Defensa", "porteria": "Portería"}
        j["supertecnicas"] = [(tipos[t], n, career_duels.nivel_tecnica(usos.get(n, 0))[0], usos.get(n, 0))
                              for t, ns in _json.loads(j.get("tecnicas_por_tipo") or "{}").items() if t in tipos for n in ns]
        j["elemento_txt"] = (f"{career_duels.EMOJI_ELEMENTO.get(j['elemento'], '')} "
                             f"{career_duels.NOMBRE_ELEMENTO.get(j['elemento'], '')}").strip()
        return render_template("career/player.html", career=carrera, j=j, es_mio=es_mio, titular=titular,
                               historial=historial(db, career_id, cp_id), cedido_mio=cedido_mio,
                               temporada=temporada,
                               renovacion=round(max(j["salary"] or 0, m.salario(j["media"], j["potencial"], j.get("stars")))
                                                * m.RENOVACION_SUBIDA, 3),
                               valor=m.valor_visible(j, nivel_ojeo, conocido), ofertas=ofertas,
                               ojeo_coste=m.OJEO_COSTE)

    @app.route("/career/<int:career_id>/jugador/<int:cp_id>/ojear", methods=["POST"])
    @login_required
    def career_scout(career_id, cp_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        if db.execute("SELECT 1 FROM career_players WHERE id = ? AND career_id = ?", (cp_id, career_id)).fetchone() is None:
            abort(404)
        ok, msg = m.ojear(db, carrera, cp_id)
        flash(msg, "success" if ok else "error")
        return redirect(url_for("career_player", career_id=career_id, cp_id=cp_id))

    @app.route("/career/<int:career_id>/jugador/<int:cp_id>/oferta", methods=["POST"])
    @login_required
    def career_offer(career_id, cp_id):
        carrera = _carrera_o_404(career_id)
        importe = request.form.get("amount", type=float)
        if not importe:
            flash("Pon cuánto ofreces.", "error")
        else:
            _mensaje(*m.ofertar(get_db(), carrera, cp_id, round(importe, 2)))
        return redirect(url_for("career_player", career_id=career_id, cp_id=cp_id))

    @app.route("/career/<int:career_id>/jugador/<int:cp_id>/venta", methods=["POST"])
    @login_required
    def career_toggle_listed(career_id, cp_id):
        carrera = _carrera_o_404(career_id)
        db = get_db()
        cur = db.execute("UPDATE career_players SET listed = 1 - listed WHERE id = ? AND career_id = ?"
                         " AND club_id = ?", (cp_id, career_id, carrera["user_club_id"]))
        db.commit()
        if cur.rowcount == 0:
            abort(404)
        return redirect(_volver(url_for("career_player", career_id=career_id, cp_id=cp_id)))

    @app.route("/career/<int:career_id>/jugador/<int:cp_id>/renovar", methods=["POST"])
    @login_required
    def career_renew(career_id, cp_id):
        _mensaje(*m.renovar(get_db(), _carrera_o_404(career_id), cp_id))
        return redirect(_volver(url_for("career_player", career_id=career_id, cp_id=cp_id)))

    @app.route("/career/<int:career_id>/oferta/<int:offer_id>/contrato", methods=["POST"])
    @login_required
    def career_contract(career_id, offer_id):
        sueldo = request.form.get("sueldo", type=float)
        if not sueldo or sueldo <= 0:
            flash("Pon el salario que le ofreces.", "error")
        else:
            _mensaje(*m.negociar_contrato(get_db(), _carrera_o_404(career_id), offer_id, round(sueldo, 3),
                                          request.form.get("anos", type=int)))
        return redirect(_volver(url_for("career_offers", career_id=career_id)))

    @app.route("/career/<int:career_id>/jugador/<int:cp_id>/ceder", methods=["POST"])
    @login_required
    def career_loan(career_id, cp_id):
        _mensaje(*m.ceder(get_db(), _carrera_o_404(career_id), cp_id))
        return redirect(url_for("career_player", career_id=career_id, cp_id=cp_id))

    @app.route("/career/<int:career_id>/ofertas")
    @login_required
    def career_offers(career_id):
        carrera = _carrera_o_404(career_id)
        if not carrera["user_club_id"]:
            return redirect(url_for("career_choose", career_id=career_id))
        db = get_db()
        base = """SELECT o.*, cp.personaje, cp.media, p.posicion, b.name AS buyer_name, s.name AS seller_name
                  FROM career_offers o JOIN career_players cp ON cp.id = o.player_id
                  JOIN players p ON p.id = cp.player_id
                  JOIN career_clubs b ON b.id = o.buyer_club_id LEFT JOIN career_clubs s ON s.id = o.seller_club_id
                  WHERE o.career_id = ? """
        recibidas = rows_to_list(db.execute(base + "AND o.from_user = 0 AND o.status = 'pending' ORDER BY o.id DESC",
                                            (career_id,)))
        enviadas = rows_to_list(db.execute(base + "AND o.from_user = 1 ORDER BY o.id DESC LIMIT 40", (career_id,)))
        traspasos = rows_to_list(db.execute(base + "AND o.status = 'accepted' ORDER BY o.id DESC LIMIT 40",
                                            (career_id,)))
        en_venta = rows_to_list(db.execute(
            """SELECT cp.id, cp.personaje, cp.media, cp.potencial, cp.age, p.posicion FROM career_players cp
               JOIN players p ON p.id = cp.player_id WHERE cp.career_id = ? AND cp.club_id = ? AND cp.listed = 1
               ORDER BY cp.media DESC""", (career_id, carrera["user_club_id"])))
        for j in en_venta:
            j["valor"] = m.valor(j["media"], j["potencial"], j.get("age"))
        return render_template("career/offers.html", career=carrera, recibidas=recibidas, enviadas=enviadas,
                               traspasos=traspasos, en_venta=en_venta)

    @app.route("/career/<int:career_id>/oferta/<int:offer_id>/aceptar-contra", methods=["POST"])
    @login_required
    def career_accept_counter(career_id, offer_id):
        _mensaje(*m.aceptar_contraoferta(get_db(), _carrera_o_404(career_id), offer_id))
        return redirect(_volver(url_for("career_offers", career_id=career_id)))

    @app.route("/career/<int:career_id>/oferta/<int:offer_id>/responder", methods=["POST"])
    @login_required
    def career_answer_offer(career_id, offer_id):
        accion = request.form.get("accion")
        if accion not in ("aceptar", "rechazar", "contraofertar"):
            abort(400)
        _mensaje(*m.responder_oferta(get_db(), _carrera_o_404(career_id), offer_id, accion,
                                     request.form.get("contra", type=float)))
        return redirect(url_for("career_offers", career_id=career_id))
