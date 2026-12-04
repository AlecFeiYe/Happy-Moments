@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto check_environment
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto use_python
py -3 -m venv .venv
if errorlevel 1 goto environment_failed
goto install
:use_python
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto python_missing
python -m venv .venv
if errorlevel 1 goto environment_failed
:install
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto dependencies_failed
goto start
:check_environment
".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto environment_failed
".venv\Scripts\python.exe" -c "import flask, reportlab" >nul 2>nul
if errorlevel 1 goto install
:start
echo Application folder: %CD%
".venv\Scripts\python.exe" create_launcher.py
echo To stop the server, press Ctrl+C, not Ctrl+Z.
".venv\Scripts\python.exe" app.py %*
if errorlevel 1 goto application_failed
exit /b 0
:python_missing
echo.
echo No working Python 3.10+ was found through py or python.
echo Install Python or fix PATH, then reopen this launcher.
goto finish_error
:environment_failed
echo.
echo The project Python environment could not start or be created.
echo If Python was moved or upgraded, rename .venv to .venv-old and retry.
echo Keep your database and backups when repairing the Python environment.
goto finish_error
:dependencies_failed
echo.
echo Python is available, but installing Flask dependencies failed.
echo Check the installation error above and your internet connection.
goto finish_error
:application_failed
echo.
echo Python is available. The application stopped with an error.
echo Read the error above. A busy or reserved port is not a missing Python installation.
echo Default startup tries nearby ports and then asks Windows for an available port.
echo Use --port 5100 to select a port explicitly.
echo If another app window is still running, stop it with Ctrl+C before restarting.
:finish_error
pause
exit /b 1
