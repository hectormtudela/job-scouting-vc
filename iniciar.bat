@echo off
chcp 65001 >nul
cd /d "%~dp0app"
if exist .venv\Scripts\python.exe goto run
echo Preparando Job Scout por primera vez (tarda unos minutos, solo esta vez)...
where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
if not exist .venv\Scripts\python.exe (
  echo.
  echo No encuentro Python. Instalalo desde https://www.python.org/downloads/
  echo y marca la casilla "Add python.exe to PATH". Despues vuelve a abrir este archivo.
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install --quiet --upgrade pip
.venv\Scripts\python -m pip install --quiet -r ..\requirements.txt
.venv\Scripts\python -m playwright install chromium
:run
echo.
echo Job Scout se abre en tu navegador. Para cerrarlo, cierra esta ventana.
.venv\Scripts\python app.py
pause
