"""
hermes.py — Inazuma Eleven: Hermes como programa de escritorio (ventana propia, sin terminal).

Arranca el servidor Flask en un puerto libre de 127.0.0.1 (solo este ordenador) y lo abre en una
ventana con pywebview (en Windows usa el WebView2 de Edge, que ya viene con Windows 10/11).
La partida se guarda en la carpeta del usuario, no junto al programa, para que no se pierda al
actualizar: Windows %APPDATA%\\InazumaHermes, Linux ~/.local/share/InazumaHermes.
La primera vez copia ahí la base de datos que venga con el programa, si trae una; si no, crea una nueva.

Uso:  python hermes.py      (o el .exe que crea crear_exe_windows.bat)
"""
import os
import shutil
import sys
import threading
from pathlib import Path

NOMBRE = "Inazuma Eleven: Hermes"
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))  # _MEIPASS: dentro del .exe
DATOS = Path(os.environ.get("APPDATA") or Path.home() / ".local" / "share") / "InazumaHermes"


def preparar_partida():
    DATOS.mkdir(parents=True, exist_ok=True)
    partida = DATOS / "inazuma_fantasy.sqlite"
    inicial = BASE / "inazuma_fantasy.sqlite"
    if not partida.exists() and inicial.exists():
        shutil.copy2(inicial, partida)
    os.environ["INAZUMA_DB"] = str(partida)  # antes de importar app (db.py lee DB_PATH al importarse)
    return partida


def main():
    preparar_partida()
    from werkzeug.serving import make_server
    from app import app

    servidor = make_server("127.0.0.1", 0, app, threaded=True)  # puerto 0: el sistema da uno libre
    url = f"http://127.0.0.1:{servidor.server_port}/career"
    print(f"{NOMBRE} en {url}", flush=True)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    try:
        import webview
        webview.create_window(NOMBRE, url, width=1280, height=860, min_size=(400, 600))
        # icon: en Linux; en Windows la ventana usa el del .exe (--icon en crear_exe_windows.bat)
        webview.start(icon=str(BASE / "static" / "img" / "icono-hermes.png"))  # hasta cerrar la ventana
    except Exception as e:  # sin motor de ventana (p. ej. Windows sin WebView2): al navegador
        print(f"No se pudo abrir la ventana ({e}); se abre en el navegador", flush=True)
        import webbrowser
        webbrowser.open(url)
        servidor.serve_forever()  # shortcut: sigue hasta cerrar el proceso; sin botón de salir
    servidor.shutdown()


if __name__ == "__main__":
    main()
