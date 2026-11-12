#!/usr/bin/env python3
"""
fetch_stats.py — Descarga de la wiki las stats reales (sección ==Parameters==) de cada personaje.

Uso (desde la raíz del repo, con el venv activado):
    python tools/fetch_stats.py              # descarga lo que falte y genera seed/stats_wiki.json
    python tools/fetch_stats.py --limite 100 # prueba con 100 páginas
    python tools/fetch_stats.py --ver "Gouenji Shuuya"   # enseña lo extraído de una página

Por qué: las stats de seed/players.json son plantillas por escalones (casi todos suman lo mismo).
Las de verdad están en la wiki, una página por personaje (títulos en seed/wiki_cache.json, "pagina").

Qué hace:
  1. Pide el wikitext a la API de MediaWiki en lotes de 50 páginas por petición
     (prop=revisions), así son ~100 peticiones y no ~4900.
  2. Guarda SOLO la sección ==Parameters== de cada página en seed/wiki_params_cache.json
     (la página entera ocuparía cientos de MB). Es reanudable: lo ya bajado no se repite.
  3. Extrae las stats numéricas de cada juego y forma a seed/stats_wiki.json:
       {pagina: {"Inazuma Eleven 3": [{"forma": "Normal form", "stats": {"Kick": 78, ...}}, ...]}}
     Las de Strikers (letras A/B/S) se descartan porque no son números.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

from fetch_wiki import API_EN, LOTE, PAUSA_API, cargar_cache, sesion

RAIZ = Path(__file__).resolve().parent.parent
CACHE_PARAMS = RAIZ / "seed" / "wiki_params_cache.json"
SALIDA = RAIZ / "seed" / "stats_wiki.json"


def seccion_parameters(wikitext):
    """Texto entre '==Parameters==' y el siguiente encabezado de nivel 2. '' si no hay."""
    m = re.search(r"^==\s*Parameters\s*==\s*$", wikitext, re.M)
    if not m:
        return ""
    fin = re.search(r"^==[^=]", wikitext[m.end():], re.M)
    return wikitext[m.end(): m.end() + fin.start()] if fin else wikitext[m.end():]


def pedir_lote(titulos):
    """Una petición para hasta 50 páginas. Devuelve {titulo: seccion_parameters}, o None si falla."""
    params = {
        "action": "query", "format": "json", "formatversion": "2",
        "prop": "revisions", "rvprop": "content", "rvslots": "main",
        "titles": "|".join(titulos),
    }
    for intento in range(5):
        try:
            r = sesion.get(API_EN, params=params, timeout=60)
            if r.status_code == 429 or r.status_code >= 500:
                raise RuntimeError(f"HTTP {r.status_code}")
            r.raise_for_status()
            q = r.json()["query"]
            break
        except Exception as e:  # red, JSON roto o respuesta sin "query": reintentar
            espera = 5 * (intento + 1)
            print(f"  ! fallo en la API ({e}), reintento en {espera}s")
            time.sleep(espera)
    else:
        return None

    # La API devuelve el título normalizado; deshacerlo para casar con el que pedimos.
    norm = {n["to"]: n["from"] for n in q.get("normalized", [])}
    res = {}
    for p in q.get("pages", []):
        titulo = norm.get(p["title"], p["title"])
        revs = p.get("revisions") or []
        texto = revs[0]["slots"]["main"].get("content", "") if revs else ""
        res[titulo] = seccion_parameters(texto)
    return res


def extraer(seccion):
    """Sección Parameters -> {juego: [{"forma": str|None, "stats": {stat: int}}]}."""
    # Cambio de juego, ';etiqueta' o '----' => la siguiente stat abre una forma nueva.
    juegos, juego, forma, nueva = {}, None, None, True
    for linea in seccion.splitlines():
        linea = linea.strip()
        m = re.match(r"^\|([^|=]+?)\|$", linea)
        if m:
            juego, forma, nueva = m.group(1).strip(), None, True
        elif linea.startswith(";"):
            forma, nueva = re.sub(r"'{2,}", "", linea[1:]).strip(), True
        elif linea.startswith("----"):
            forma, nueva = None, True
        elif juego and (m := re.match(r"^\*\s*'''([^']+)'''\s*:\s*(\d+)\s*$", linea)):
            if nueva:
                juegos.setdefault(juego, []).append({"forma": forma, "stats": {}})
                nueva = False
            juegos[juego][-1]["stats"][m.group(1).strip()] = int(m.group(2))
    # quitar formas vacías y juegos sin stats numéricas (Strikers)
    return {j: [f for f in fs if f["stats"]] for j, fs in juegos.items()
            if any(f["stats"] for f in fs)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limite", type=int, default=0, help="descargar solo N páginas (pruebas)")
    ap.add_argument("--ver", help="enseña lo extraído de una página")
    args = ap.parse_args()

    paginas = sorted({v["pagina"] for v in cargar_cache().values() if v.get("existe")})
    cache = json.loads(CACHE_PARAMS.read_text(encoding="utf-8")) if CACHE_PARAMS.exists() else {}
    pendientes = [p for p in paginas if p not in cache]
    if args.limite:
        pendientes = pendientes[: args.limite]
    print(f"{len(paginas)} páginas, {len(pendientes)} por descargar")

    try:
        for i in range(0, len(pendientes), LOTE):
            lote = pendientes[i:i + LOTE]
            res = pedir_lote(lote)
            if res is None:
                print("  ! la API no responde; guardo lo que llevo. Relánzalo más tarde.")
                break
            for t in lote:
                cache[t] = res.get(t, "")
            CACHE_PARAMS.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
            print(f"  {min(i + LOTE, len(pendientes))}/{len(pendientes)}", flush=True)
            time.sleep(PAUSA_API)
    except KeyboardInterrupt:
        CACHE_PARAMS.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        sys.exit("\nCortado. Lo descargado está guardado; vuelve a lanzarlo para seguir.")

    stats = {p: s for p, txt in cache.items() if (s := extraer(txt))}
    SALIDA.write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")

    if args.ver:
        print(json.dumps(stats.get(args.ver) or extraer(cache.get(args.ver, "")),
                         ensure_ascii=False, indent=1))
        return
    from collections import Counter
    cuenta = Counter(j for s in stats.values() for j in s)
    print(f"{len(stats)} de {len(cache)} páginas con stats -> {SALIDA.relative_to(RAIZ)}")
    for j, n in cuenta.most_common():
        print(f"  {n:5}  {j}")


if __name__ == "__main__":
    main()
