@echo off
rem Crea el programa de Windows de Inazuma Eleven: Hermes (carpeta dist\InazumaHermes).
rem Necesita Python 3 instalado (python.org, marcando "Add python.exe to PATH") solo para crearlo:
rem el programa que sale funciona en cualquier Windows 10/11 sin Python.
rem Uso: doble clic en este fichero, dentro de la carpeta Inazuma-Fantasy.
rem No lleva tu partida: cada uno empieza la suya (se guarda en %APPDATA%\InazumaHermes).
cd /d "%~dp0"

if not exist venv-win\Scripts\python.exe (
    echo Creando el entorno de Python...
    py -3 -m venv venv-win || python -m venv venv-win || goto :error
)
echo Instalando lo necesario...
venv-win\Scripts\python -m pip install -q -r requirements.txt pywebview pyinstaller || goto :error

echo Creando el programa (tarda unos minutos)...
venv-win\Scripts\pyinstaller --noconfirm --windowed --name InazumaHermes --icon static\img\icono-hermes.ico ^
    --add-data "templates;templates" --add-data "static;static" --add-data "seed;seed" ^
    --add-data "draft_data;draft_data" ^
    hermes.py || goto :error

echo.
echo Listo: abre dist\InazumaHermes\InazumaHermes.exe
echo Puedes copiar la carpeta dist\InazumaHermes entera a donde quieras y crear un acceso directo al .exe.
pause
exit /b 0

:error
echo.
echo Algo ha fallado: copia el mensaje de arriba y pasaselo a Claude.
pause
exit /b 1
