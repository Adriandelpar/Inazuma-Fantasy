#!/usr/bin/env python3
"""
aplicar_es.py — Aplica a seed/players.json y a la base de datos los nombres en español
y los sprite_file corregidos que sacó tools/fetch_wiki.py (seed/nombres_es.json).

Uso (desde la raíz del repo, con el venv activado):
    python tools/aplicar_es.py            # simulación: enseña qué cambiaría, no toca nada
    python tools/aplicar_es.py --aplicar  # hace copia de seguridad y aplica

Reglas para descartar un nombre en español (se queda el actual):
  1. Ya es el nombre de OTRO personaje del seed. Pasa con los alias: la wiki española
     mete a "Gazelle" dentro de la página de "Bryce Whitingale", pero en el juego son
     cartas distintas y acabarías con dos Bryce.
  2. Es un título descriptivo, no un nombre ("Entrenador del Mary Times").
  3. Está en la lista negra de errores vistos a mano.
"""
import argparse
import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SEED = RAIZ / "seed" / "players.json"
NOMBRES = RAIZ / "seed" / "nombres_es.json"
DB = RAIZ / "inazuma_fantasy.sqlite"

PREFIJOS_DESCRIPTIVOS = ("Entrenador", "Entrenadora", "Hermana", "Hermano", "Señora",
                         "Señor ", "Madre", "Padre", "Profesor ", "Profesora")
LISTA_NEGRA = {"Fake Victor"}   # nombre original -> no tocar


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aplicar", action="store_true", help="escribe los cambios (si no, solo simula)")
    args = ap.parse_args()

    jugadores = json.loads(SEED.read_text(encoding="utf-8"))
    nombres = {int(k): v for k, v in json.loads(NOMBRES.read_text(encoding="utf-8")).items()}
    nombres_actuales = {p["nombre"] for p in jugadores}

    renombrados, descartados, sprites = {}, {}, []
    for p in jugadores:
        info = nombres.get(p["id"])
        if not info:
            continue
        # sprite_file que faltaba (personajes con apóstrofo)
        if not p.get("sprite_file") and info.get("sprite_file"):
            sprites.append((p, info["sprite_file"]))

        en, es = p["nombre"], info["es"]
        if es == en:
            continue
        if es in nombres_actuales:
            descartados[en] = (es, "es el nombre de otro personaje (alias)")
        elif es.startswith(PREFIJOS_DESCRIPTIVOS):
            descartados[en] = (es, "título descriptivo")
        elif en in LISTA_NEGRA:
            descartados[en] = (es, "lista negra")
        else:
            renombrados.setdefault(en, es)

    print(f"== Se renombran {len(renombrados)} personajes ==")
    for en, es in sorted(renombrados.items()):
        print(f"  {en}  ->  {es}")
    print(f"\n== Se descartan {len(descartados)} (se quedan como están) ==")
    for en, (es, motivo) in sorted(descartados.items()):
        print(f"  {en}  (wiki: {es})  — {motivo}")
    print(f"\n== Se corrige el sprite de {len(sprites)} jugadores sin sprite_file ==")
    faltan = [f for _, f in sprites if not (RAIZ / "static" / "sprites" / f).exists()]
    if faltan:
        print(f"  ojo: {len(faltan)} de esos ficheros no están en static/sprites/: {faltan[:5]}")

    if not args.aplicar:
        print("\nSimulación: no se ha tocado nada. Lanza con --aplicar para escribir.")
        return

    # --- Copias de seguridad ---
    marca = datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(SEED, SEED.with_name(f"players.json.bak-{marca}"))
    if DB.exists():
        # Copia consistente aunque la base esté en modo WAL
        with sqlite3.connect(DB) as origen, sqlite3.connect(DB.with_name(f"{DB.name}.bak-{marca}")) as copia:
            origen.backup(copia)
    print(f"\nCopias de seguridad hechas con sufijo .bak-{marca}")

    # --- Seed ---
    for p in jugadores:
        if p["nombre"] in renombrados:
            viejo = p["nombre"]
            p["nombre"] = renombrados[viejo]
            if p.get("apodo") == viejo:       # p. ej. "Alpha" tenía apodo "Alpha"
                p["apodo"] = p["nombre"]
    for p, fichero in sprites:
        p["sprite_file"] = fichero
        p["sprite_url"] = f"/static/sprites/{fichero}"
    SEED.write_text(json.dumps(jugadores, ensure_ascii=False, indent=2), encoding="utf-8")
    print("seed/players.json actualizado")

    # --- Base de datos ---
    if DB.exists():
        con = sqlite3.connect(DB)
        with con:
            for p in jugadores:
                con.execute("UPDATE players SET nombre = ?, apodo = ?, sprite_url = ? WHERE id = ?",
                            (p["nombre"], p.get("apodo"), p.get("sprite_url"), p["id"]))
        con.close()
        print(f"{DB.name} actualizada")
    else:
        print(f"No hay {DB.name}; se creará con los nombres nuevos la próxima vez que arranque la app")


if __name__ == "__main__":
    main()
