#!/usr/bin/env python3
"""
valoraciones.py — Calcula una valoración tipo FIFA (media y potencial) para cada personaje.

Uso (desde la raíz del repo, con el venv activado):
    python tools/valoraciones.py              # genera seed/valoraciones.json y enseña un resumen
    python tools/valoraciones.py --ver Rubú   # enseña cómo ha quedado un personaje concreto

De dónde sale la media:

  1. STATS REALES (peso 0.8). Salen de seed/stats_wiki.json (lo genera tools/fetch_stats.py).
     Cada juego usa stats y escalas distintas (un 173 de Block en Galaxy no es comparable con
     un 120 de Guard en IE3), así que cada versión se compara solo con las de SU MISMO JUEGO y
     SU MISMA POSICIÓN: se hace una suma ponderada de las stats que importan para su puesto
     (PESOS, abajo) y se pasa a percentil (0 = el peor de su grupo, 1 = el mejor).
     De todas las versiones del personaje se queda la mejor.
     Si una versión no tiene stats en la wiki (Ares, Orion y casi todo Victory Road) se usan
     las 7 stats del seed, comparadas también por posición. Son plantillas por escalones, así
     que distinguen poco: por eso a esos personajes los decide sobre todo la fama.
  2. FAMA (peso 0.2), con pistas del seed, cada una en percentil:
       - precio que le dio el autor original                                peso 0.40
       - número de supertécnicas (el genérico trae 7; los protagonistas 13+) peso 0.25
       - en cuántos juegos distintos aparece                                peso 0.10
       - si tiene página en la wiki española (seed/wiki_cache.json)         peso 0.15
       - si NO es scout (los scouts son los reclutables genéricos)          peso 0.10

La suma se vuelve a pasar a percentil y se reparte en una curva normal (66 ± 8, recortada a
50-92): pocos cracks arriba y mucha clase media, como en el FIFA. Los personajes sin ninguna stat de la wiki se
listan en seed/sin_stats.txt para que puedas revisarlos y, si hace falta, ajustarlos.

El potencial es la media a la que puede llegar con los años de carrera:
  - crece más si es joven (Grade 7 / Elementary) y menos si es adulto
  - los que no son scout tienen más margen
  - un 4% al azar son "tapados" con +15-25 de crecimiento: personajes secundarios que explotan
  - los de seed/joyas.txt (lo editas tú con nano, uno por línea) siempre tienen potencial alto

Las versiones de un mismo personaje (Shawn Froste en IE2, GO, Ares...) se juntan en una sola
entrada; al crear cada carrera se elige una de ellas al azar.
"""
import argparse
import json
import random
from statistics import NormalDist
import sys
from collections import defaultdict
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SEED = RAIZ / "seed" / "players.json"
CACHE = RAIZ / "seed" / "wiki_cache.json"
JOYAS = RAIZ / "seed" / "joyas.txt"
AJUSTES = RAIZ / "seed" / "ajustes.txt"
SALIDA = RAIZ / "seed" / "valoraciones.json"
STATS_WIKI = RAIZ / "seed" / "stats_wiki.json"
NOMBRES = RAIZ / "seed" / "nombres_es.json"
SIN_STATS = RAIZ / "seed" / "sin_stats.txt"

PESO_STATS, PESO_FAMA = 0.8, 0.2

# Juego del seed -> título de la pestaña en la wiki (lo que no está aquí, va con stats del seed)
JUEGO_WIKI = {
    "Inazuma Eleven": "Inazuma Eleven",
    "Inazuma Eleven 2: Firestorm / Blizzard": "Inazuma Eleven 2",
    "Inazuma Eleven 3: Lightning Bolt / Bomb Blast / Team Ogre Attacks!": "Inazuma Eleven 3",
    "Inazuma Eleven GO: Light / Shadow": "Inazuma Eleven GO",
    "Inazuma Eleven GO Chrono Stones: Wildfire / Thunderflash": "Inazuma Eleven GO 2: Chrono Stone",
    "Inazuma Eleven GO Galaxy: Big Bang / Supernova": "Inazuma Eleven GO Galaxy",
    "Inazuma Eleven: Victory Road": "Inazuma Eleven Eiyuutachi no Victory Road",
}

# Qué stats cuentan para cada puesto, según la familia de juegos. Las de Victory Road son las
# mismas 7 del seed y siguen a scoring.py (tiro potencia+tecnica, defensa fisico+presion,
# portero agilidad+inteligencia, pase/regate control+tecnica).
_DS = {  # IE1, IE2, IE3
    "FW": {"Kick": 3, "Control": 1, "Speed": 1, "Body": 1},
    "MF": {"Control": 2, "Kick": 1, "Speed": 1, "Stamina": 1, "Guard": 1},
    "DF": {"Guard": 3, "Body": 2, "Speed": 1},
    "GK": {"Guard": 2, "Body": 2, "Guts": 2, "Speed": 1},
}
_GO = {  # GO, Chrono Stone, Galaxy
    "FW": {"Kick": 3, "Technique": 1, "Dribbling": 1, "Speed": 1},
    "MF": {"Dribbling": 2, "Technique": 2, "Kick": 1, "Speed": 1, "Stamina": 1},
    "DF": {"Block": 3, "Speed": 1, "Stamina": 1, "Technique": 1},
    "GK": {"Catch": 3, "Technique": 1, "Block": 1},
}
_VR = {
    "FW": {"Kick": 3, "Technique": 2, "Control": 1},
    "MF": {"Control": 2, "Technique": 2, "Intelligence": 1, "Pressure": 1},
    "DF": {"Physical": 2, "Pressure": 2, "Intelligence": 1},
    "GK": {"Agility": 2, "Intelligence": 2, "Physical": 1},
}
PESOS = {"Inazuma Eleven": _DS, "Inazuma Eleven 2": _DS, "Inazuma Eleven 3": _DS,
         "Inazuma Eleven GO": _GO, "Inazuma Eleven GO 2: Chrono Stone": _GO,
         "Inazuma Eleven GO Galaxy": _GO,
         "Inazuma Eleven Eiyuutachi no Victory Road": _VR, "seed": _VR, "seed Ares/Orion": _GO}
ARES_ORION = {"Inazuma Eleven Ares", "Inazuma Eleven Orion"}
SEED_A_VR = {"potencia": "Kick", "control": "Control", "tecnica": "Technique",
             "presion": "Pressure", "fisico": "Physical", "agilidad": "Agility",
             "inteligencia": "Intelligence"}

MEDIA_MIN, MEDIA_MAX = 50, 92
MEDIA_CENTRO, MEDIA_DESV = 66, 8  # curva normal de medias: súbelos si quieres más nivel general
POTENCIAL_MAX = 97
SEMILLA = 2026  # fija: la valoración base es la misma siempre; el azar de cada carrera va aparte

JOYAS_POR_DEFECTO = """\
# Personajes con potencial alto garantizado, uno por línea (nombre tal cual sale en el juego).
# Las líneas que empiezan por # se ignoran.
Rubú
Meteo Garnet
"""

CRECIMIENTO_EDAD = {  # crecimiento extra según edad
    "Elementary": 6, "Child": 6, "Grade 7": 5, "Grade 8": 3, "Grade 9": 1,
    "High School": 0, "Adult": -2, "Elder": -4,
}


def percentiles(valores):
    """{clave: valor} -> {clave: percentil 0..1}. Los empates comparten percentil."""
    orden = sorted(set(valores.values()))
    if len(orden) == 1:
        return {k: 0.5 for k in valores}
    pos = {v: i / (len(orden) - 1) for i, v in enumerate(orden)}
    return {k: pos[v] for k, v in valores.items()}


AJUSTES_POR_DEFECTO = """\
# Ajustes manuales de media: "Nombre = media", uno por línea. Mandan sobre la fórmula.
# El potencial nunca queda por debajo de la media que pongas aquí.
# Ejemplo (quita la # para activarlo):
# Steve Grim = 72
"""


def cargar_ajustes():
    if not AJUSTES.exists():
        AJUSTES.write_text(AJUSTES_POR_DEFECTO, encoding="utf-8")
    ajustes = {}
    for l in AJUSTES.read_text(encoding="utf-8").splitlines():
        if "=" in l and not l.lstrip().startswith("#"):
            nombre, _, valor = l.rpartition("=")
            try:
                ajustes[nombre.strip()] = int(valor)
            except ValueError:
                print(f"  ! línea de ajustes.txt ignorada: {l!r}")
    return ajustes


def cargar_joyas():
    if not JOYAS.exists():
        JOYAS.write_text(JOYAS_POR_DEFECTO, encoding="utf-8")
    return {l.strip() for l in JOYAS.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")}


def stats_version(p, wiki, pagina_de):
    """(grupo, stats) de una versión: de la wiki si hay, si no del seed."""
    pagina = wiki.get(pagina_de.get(p["id"])) or {}
    propio = JUEGO_WIKI.get(p["juego"])
    # Primero su juego; si la wiki no lo trae, cualquier otro juego de su página (mismo
    # personaje, se compara con los de su posición en ESE juego). Victory Road al final.
    tabs = [propio] + [t for t in PESOS if t not in (propio, "seed")]
    for tab in tabs:
        # IE1 tiene versión japonesa/americana y europea; la europea es la del seed (PAL).
        formas = sorted(pagina.get(tab) or [], key=lambda f: "European" not in (f["forma"] or ""))
        pesos = PESOS.get(tab, {}).get(p["posicion"], {})
        for f in formas:  # primera forma (la normal) que tenga las stats que pide su puesto
            if pesos and all(s in f["stats"] for s in pesos):
                return tab, f["stats"]
    if p["juego"] in ARES_ORION:
        # Sin wiki: sus stats del seed traducidas a las de GO para usar la tabla _GO.
        # El portero en scoring.py para con agilidad+inteligencia, así que eso es su Catch.
        return "seed Ares/Orion", {
            "Kick": p["potencia"], "Dribbling": p["control"], "Technique": p["tecnica"],
            "Block": p["presion"], "Speed": p["agilidad"], "Stamina": p["fisico"],
            "Catch": (p["agilidad"] + p["inteligencia"]) / 2}
    return "seed", {SEED_A_VR[k]: p[k] for k in SEED_A_VR}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ver", help="enseña el detalle de un personaje")
    args = ap.parse_args()

    rng = random.Random(SEMILLA)
    jugadores = [p for p in json.loads(SEED.read_text(encoding="utf-8")) if p["rol"] == "Player"]
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    joyas = cargar_joyas()
    ajustes = cargar_ajustes()

    # Agrupar versiones por nombre. La wiki se consultó con el nombre en inglés de antes
    # de aplicar_es.py, así que para la pista "tiene página en español" usamos sprite_file,
    # que no ha cambiado.
    con_es = {k.lower().replace("'", "").replace(" ", "_") + ".png"
              for k, v in cache.items() if v.get("es")}
    personajes = defaultdict(list)
    for p in jugadores:
        personajes[p["nombre"]].append(p)

    precio = {n: max(v["price"] for v in vs) for n, vs in personajes.items()}
    tecnicas = {n: max(len(v["tecnicas"]) for v in vs) for n, vs in personajes.items()}
    juegos = {n: len({v["juego"] for v in vs}) for n, vs in personajes.items()}
    wiki_es = {n: int(any(v.get("sprite_file") in con_es for v in vs)) for n, vs in personajes.items()}
    no_scout = {n: int(not all(v["es_scout"] for v in vs)) for n, vs in personajes.items()}

    pistas = [(percentiles(precio), 0.40), (percentiles(tecnicas), 0.25),
              (percentiles(juegos), 0.10), (wiki_es, 0.15), (no_scout, 0.10)]
    fama = {n: sum(p[n] * w for p, w in pistas) for n in personajes}
    fama_pct = percentiles({n: round(f, 6) for n, f in fama.items()})

    # --- Stats: percentil de cada versión dentro de (juego, posición) ---
    if not STATS_WIKI.exists():
        sys.exit("Falta seed/stats_wiki.json: lanza antes  python tools/fetch_stats.py")
    wiki = json.loads(STATS_WIKI.read_text(encoding="utf-8"))
    nombres_en = json.loads(NOMBRES.read_text(encoding="utf-8"))
    pagina_de = {int(i): (cache.get(v["en"]) or {}).get("pagina") for i, v in nombres_en.items()}
    grupos = defaultdict(dict)  # (juego, posicion) -> {id: suma ponderada}
    fuente = {}
    for p in jugadores:
        g, st = stats_version(p, wiki, pagina_de)
        pesos = PESOS[g][p["posicion"]]
        grupos[(g, p["posicion"])][p["id"]] = sum(st[s] * w for s, w in pesos.items())
        fuente[p["id"]] = g
    pct_version = {}
    for valores in grupos.values():
        pct_version.update(percentiles(valores))
    stats_pct = {n: max(pct_version[v["id"]] for v in vs) for n, vs in personajes.items()}
    con_wiki = {n: any(not fuente[v["id"]].startswith("seed") for v in vs)
                for n, vs in personajes.items()}

    nota = percentiles({n: round(PESO_STATS * stats_pct[n] + PESO_FAMA * fama_pct[n], 6)
                        for n in personajes})

    salida = {}
    for n, vs in sorted(personajes.items()):
        f = nota[n]
        # Curva normal: el percentil se convierte en "cuántas desviaciones sobre la media" (z).
        # Con 66 ± 8 salen ~1% con 85+ y ~4% con 80+. Se recorta para que 0 y 1 no den infinito.
        z = NormalDist().inv_cdf(min(0.999, max(0.001, f)))
        media = MEDIA_CENTRO + MEDIA_DESV * z + rng.uniform(-1.5, 1.5)
        media = round(min(MEDIA_MAX, max(MEDIA_MIN, media)))

        edad = vs[0]["anio_escolar"] if vs[0]["anio_escolar"] != "-" else vs[0]["grupo_edad"]
        crec = CRECIMIENTO_EDAD.get(edad, 2)
        crec += rng.randint(2, 12) if no_scout[n] else rng.randint(0, 7)
        tapado = rng.random() < 0.04
        if tapado:
            crec += rng.randint(15, 25)
        potencial = media + max(0, crec)
        if n in joyas:
            potencial = max(potencial, rng.randint(88, 94))
        potencial = min(POTENCIAL_MAX, potencial)
        if n in ajustes:
            media = ajustes[n]
            potencial = max(potencial, media)

        salida[n] = {
            "versiones": [v["id"] for v in vs],
            "posiciones": sorted({v["posicion"] for v in vs}),
            "media": media,
            "potencial": potencial,
            "tapado": tapado,
            "joya": n in joyas,
            "fama": round(fama[n], 3),
            "stats_pct": round(stats_pct[n], 3),
            "con_stats_wiki": con_wiki[n],
            # percentil de cada versión en su juego y posición (para elegir versión en la carrera)
            "por_version": {str(v["id"]): {"juego": fuente[v["id"]],
                                           "pct": round(pct_version[v["id"]], 3)} for v in vs},
        }

    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    sin = sorted((n for n in salida if not con_wiki[n]), key=lambda n: -salida[n]["media"])
    SIN_STATS.write_text(
        "# Personajes sin stats en la wiki: su media sale de las stats del seed + fama.\n"
        "# media\tnombre\tjuegos. Si alguno está mal, corrígelo en seed/ajustes.txt\n"
        + "".join(f"{salida[n]['media']}\t{n}\t{', '.join(sorted({v['juego'] for v in personajes[n]}))}\n"
                  for n in sin), encoding="utf-8")

    if args.ver:
        v = salida.get(args.ver)
        print(json.dumps(v, ensure_ascii=False, indent=1) if v else f"No encuentro a {args.ver}")
        return

    medias = sorted((v["media"] for v in salida.values()), reverse=True)
    print(f"{len(salida)} personajes -> {SALIDA.relative_to(RAIZ)}")
    for corte in (85, 80, 75, 70, 65, 60, 55):
        print(f"  media >= {corte}: {sum(m >= corte for m in medias)}")
    print(f"  tapados: {sum(v['tapado'] for v in salida.values())}, joyas: {sum(v['joya'] for v in salida.values())}")
    print(f"  sin stats de la wiki: {len(sin)} -> {SIN_STATS.relative_to(RAIZ)}")
    print("\nTop 15:")
    for n, v in sorted(salida.items(), key=lambda x: -x[1]["media"])[:15]:
        print(f"  {v['media']} (pot {v['potencial']})  {n}")
    print("\nEjemplos:")
    for n in ["Mark Evans", "Axel Blaze", "Shawn Froste", "Rubú", "Meteo Garnet", "Bob Carlton"]:
        if n in salida:
            print(f"  {salida[n]['media']} (pot {salida[n]['potencial']})  {n}")


if __name__ == "__main__":
    main()
