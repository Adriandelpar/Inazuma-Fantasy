#!/usr/bin/env python3
"""
fetch_wiki.py — Descarga sprites y nombres en español desde la wiki de Inazuma (Fandom).

Uso (desde la raíz del repo, con el venv activado):
    python tools/fetch_wiki.py              # todo: consultas + imágenes + relleno
    python tools/fetch_wiki.py --solo-nombres
    python tools/fetch_wiki.py --limite 50  # prueba con 50 nombres

Qué hace:
  1. Lee seed/players.json y agrupa por nombre (un mismo personaje aparece en varios juegos).
  2. Pregunta a la API de MediaWiki de la wiki inglesa, en lotes de 50 títulos:
       - prop=pageimages  -> URL de la imagen principal del infobox
       - prop=langlinks   -> título de la página en la wiki en español (= nombre en español)
     Sigue redirecciones. Guarda todo en seed/wiki_cache.json (si lo relanzas, no repite).
  3. Descarga cada imagen a static/sprites/<sprite_file>. Si el fichero ya existe, lo salta.
  4. Personajes sin imagen -> imagen de relleno (static/sprites/_placeholder.png copiada
     con su nombre) y van a seed/no_encontrados.txt.
  5. Escribe seed/nombres_es.json con {id: {"en":..., "es":..., "sprite_file":...}}.
     NO toca players.json ni la base de datos: eso se aplica en un paso aparte.

Es reanudable: puedes cortarlo con Ctrl+C y volver a lanzarlo.
"""
import argparse
import json
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import requests

API_EN = "https://inazuma-eleven.fandom.com/api.php"
USER_AGENT = "InazumaCareer-personal/0.1 (uso privado, script de un solo uso)"
LOTE = 50              # máximo de títulos por consulta que permite MediaWiki
PAUSA_API = 1.0        # segundos entre consultas a la API
PAUSA_IMG = 0.3        # segundos entre descargas de imágenes

RAIZ = Path(__file__).resolve().parent.parent
SEED = RAIZ / "seed" / "players.json"
CACHE = RAIZ / "seed" / "wiki_cache.json"
SALIDA_NOMBRES = RAIZ / "seed" / "nombres_es.json"
NO_ENCONTRADOS = RAIZ / "seed" / "no_encontrados.txt"
SPRITES = RAIZ / "static" / "sprites"
PLACEHOLDER = SPRITES / "_placeholder.png"

sesion = requests.Session()
sesion.headers["User-Agent"] = USER_AGENT


def slug(nombre):
    """Mismo estilo que los sprite_file del seed: 'Mark Evans' -> 'mark_evans.png'.
    Se usa solo para los 121 personajes con apóstrofo que vienen sin sprite_file."""
    s = nombre.lower().replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s + ".png"


def cargar_cache():
    if CACHE.exists():
        return json.loads(CACHE.read_text(encoding="utf-8"))
    return {}


def guardar_cache(cache):
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def consultar_lote(titulos):
    """Una petición a la API para hasta 50 títulos. Devuelve {titulo_original: {...}}."""
    params = {
        "action": "query",
        "format": "json",
        "formatversion": "2",
        "redirects": "1",
        "titles": "|".join(titulos),
        "prop": "pageimages|langlinks",
        "piprop": "original",
        "lllang": "es",
        "lllimit": "max",
    }
    for intento in range(5):
        try:
            r = sesion.get(API_EN, params=params, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            datos = r.json()
            break
        except (requests.RequestException, ValueError) as e:
            espera = 5 * (intento + 1)
            print(f"  ! fallo en la API ({e}), reintento en {espera}s")
            time.sleep(espera)
    else:
        print("  ! la API no responde tras 5 intentos; ese lote se queda sin datos")
        return {}

    q = datos.get("query", {})
    # La API normaliza y redirige títulos: hay que deshacer la cadena para saber
    # qué título original corresponde a cada página final.
    destino = {t: t for t in titulos}
    for n in q.get("normalized", []):
        for k, v in destino.items():
            if v == n["from"]:
                destino[k] = n["to"]
    for rd in q.get("redirects", []):
        for k, v in destino.items():
            if v == rd["from"]:
                destino[k] = rd["to"]

    paginas = {p["title"]: p for p in q.get("pages", [])}
    res = {}
    for original, final in destino.items():
        p = paginas.get(final, {})
        if p.get("missing") or not p:
            res[original] = {"existe": False}
            continue
        es = None
        for ll in p.get("langlinks", []):
            if ll.get("lang") == "es":
                es = ll.get("title")
        res[original] = {
            "existe": True,
            "pagina": final,
            "imagen": (p.get("original") or {}).get("source"),
            "es": es,
        }
    return res


def png_relleno(ruta, lado=128):
    """Genera un PNG gris con un círculo (silueta genérica) sin librerías externas."""
    filas = []
    c = lado / 2
    for y in range(lado):
        fila = bytearray([0])  # filtro 'None'
        for x in range(lado):
            d_cabeza = ((x - c) ** 2 + (y - lado * 0.38) ** 2) ** 0.5
            d_cuerpo = ((x - c) ** 2 / 1.0 + (y - lado * 1.0) ** 2) ** 0.5
            if d_cabeza < lado * 0.2 or d_cuerpo < lado * 0.42:
                fila += bytes([150, 150, 160, 255])
            else:
                fila += bytes([0, 0, 0, 0])
        filas.append(bytes(fila))

    def trozo(tipo, datos):
        return (struct.pack(">I", len(datos)) + tipo + datos
                + struct.pack(">I", zlib.crc32(tipo + datos) & 0xFFFFFFFF))

    png = b"\x89PNG\r\n\x1a\n"
    png += trozo(b"IHDR", struct.pack(">IIBBBBB", lado, lado, 8, 6, 0, 0, 0))
    png += trozo(b"IDAT", zlib.compress(b"".join(filas), 9))
    png += trozo(b"IEND", b"")
    ruta.write_bytes(png)


CABECERAS_IMG = {
    # El CDN de Fandom (static.wikia.nocookie.net) rechaza con 403 las imágenes
    # pedidas sin Referer (protección anti-hotlinking). Decimos que venimos de la wiki.
    "Referer": "https://inazuma-eleven.fandom.com/",
    "Accept": "image/avif,image/webp,image/png,image/*;q=0.8",
}


def descargar(url, ruta):
    """Descarga con curl, no con requests: el CDN identifica a requests por su huella TLS
    (cómo negocia la conexión HTTPS) y le da 403 aunque lleve las mismas cabeceras."""
    tmp = ruta.with_suffix(".part")
    for intento in range(3):
        res = subprocess.run(
            ["curl", "-sS", "-L", "--max-time", "60",
             "-e", CABECERAS_IMG["Referer"],
             "-o", str(tmp), "-w", "%{http_code} %{content_type}", url],
            capture_output=True, text=True)
        codigo, _, tipo = res.stdout.partition(" ")
        if res.returncode == 0 and codigo == "200" and tipo.startswith("image/"):
            tmp.replace(ruta)
            return True
        tmp.unlink(missing_ok=True)
        if codigo.startswith("4") and codigo != "429":
            print(f"  ! {ruta.name}: HTTP {codigo}")
            return False
        print(f"  ! fallo descargando {ruta.name} (HTTP {codigo or '-'} {res.stderr.strip()}), reintento")
        time.sleep(3 * (intento + 1))
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--solo-nombres", action="store_true", help="no descarga imágenes")
    ap.add_argument("--limite", type=int, default=0, help="procesar solo N nombres (pruebas)")
    args = ap.parse_args()

    jugadores = json.loads(SEED.read_text(encoding="utf-8"))
    SPRITES.mkdir(parents=True, exist_ok=True)

    # Asignar sprite_file a los que vienen sin él (los nombres con apóstrofo)
    for p in jugadores:
        if not p.get("sprite_file"):
            p["_sprite_sugerido"] = slug(p["nombre"])

    nombres = sorted({p["nombre"] for p in jugadores})
    if args.limite:
        nombres = nombres[: args.limite]

    # --- 1. Consultas a la API (con caché) ---
    cache = cargar_cache()
    pendientes = [n for n in nombres if n not in cache]
    print(f"{len(nombres)} nombres únicos, {len(pendientes)} sin consultar todavía")
    try:
        for i in range(0, len(pendientes), LOTE):
            lote = pendientes[i:i + LOTE]
            cache.update(consultar_lote(lote))
            guardar_cache(cache)
            print(f"  API: {min(i + LOTE, len(pendientes))}/{len(pendientes)}")
            time.sleep(PAUSA_API)
    except KeyboardInterrupt:
        guardar_cache(cache)
        print("\nCortado. La caché está guardada; vuelve a lanzarlo para seguir.")
        sys.exit(1)

    # --- 2. Imágenes ---
    sin_imagen = []
    if not args.solo_nombres:
        if not shutil.which("curl"):
            sys.exit("Hace falta curl para descargar las imágenes (sudo apt install curl)")
        if not PLACEHOLDER.exists():
            png_relleno(PLACEHOLDER)
        # sprite_file -> url (un mismo fichero puede usarlo más de un personaje)
        tareas = {}
        for p in jugadores:
            if p["nombre"] not in nombres:
                continue
            fichero = p.get("sprite_file") or p["_sprite_sugerido"]
            url = (cache.get(p["nombre"]) or {}).get("imagen")
            if url:
                tareas.setdefault(fichero, url)
            else:
                tareas.setdefault(fichero, None)

        hechas = 0
        try:
            for n, (fichero, url) in enumerate(sorted(tareas.items()), 1):
                ruta = SPRITES / fichero
                if ruta.exists() and ruta.stat().st_size > 0 and ruta.read_bytes() != PLACEHOLDER.read_bytes():
                    continue
                if url and descargar(url, ruta):
                    hechas += 1
                    time.sleep(PAUSA_IMG)
                else:
                    ruta.write_bytes(PLACEHOLDER.read_bytes())
                    sin_imagen.append(fichero)
                if n % 10 == 0 or n == len(tareas):
                    print(f"  imágenes: {n}/{len(tareas)} ({hechas} descargadas, "
                          f"{len(sin_imagen)} con relleno)", flush=True)
        except KeyboardInterrupt:
            print("\nCortado. Lo ya descargado se queda; vuelve a lanzarlo para seguir.")
            sys.exit(1)
        print(f"Imágenes: {hechas} descargadas, {len(sin_imagen)} con relleno")

    # --- 3. Nombres en español ---
    salida, no_es = {}, []
    for p in jugadores:
        if p["nombre"] not in nombres:
            continue
        info = cache.get(p["nombre"]) or {}
        es = info.get("es")
        if es:
            es = re.sub(r"\s*\(.*?\)\s*$", "", es)  # quita "(Inazuma Eleven GO)" y similares
        salida[p["id"]] = {
            "en": p["nombre"],
            "es": es or p["nombre"],
            "encontrado_es": bool(es),
            "sprite_file": p.get("sprite_file") or p["_sprite_sugerido"],
            "sprite_corregido": not p.get("sprite_file"),
        }
        if not es:
            no_es.append(f"{p['id']}\t{p['nombre']}\t{p['juego']}\t"
                         f"{'sin página' if not info.get('existe') else 'sin enlace a es'}")

    SALIDA_NOMBRES.write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    NO_ENCONTRADOS.write_text(
        "# id\tnombre\tjuego\tmotivo\n" + "\n".join(no_es)
        + ("\n\n# Sprites con imagen de relleno:\n" + "\n".join(sin_imagen) if sin_imagen else "")
        + "\n", encoding="utf-8")

    cambiados = sum(1 for v in salida.values() if v["es"] != v["en"])
    print(f"Nombres: {len(salida) - len(no_es)} con página en español "
          f"({cambiados} cambian de nombre), {len(no_es)} se quedan como están")
    print(f"-> {SALIDA_NOMBRES.relative_to(RAIZ)}  y  {NO_ENCONTRADOS.relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
