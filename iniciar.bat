@echo off
chcp 65001 >nul
title Piano Studio
cd /d "%~dp0"
if not exist "app.py" goto extrair
set "PYTHONUTF8=1"
set "AMBIENTE=%USERPROFILE%\midi_env"
set "MPY=%AMBIENTE%\Scripts\python.exe"

"%MPY%" -c "import basic_pitch, onnxruntime, pkg_resources" >nul 2>nul
if not errorlevel 1 goto ferramentas
echo Preparando pela primeira vez...
py -3.10 -m venv "%AMBIENTE%"
if exist "%MPY%" goto pacotes
call py install 3.10
py -3.10 -m venv "%AMBIENTE%"
if exist "%MPY%" goto pacotes
winget install -e --id Python.Python.3.10
echo Feche esta janela e abra de novo.
pause
exit /b

:pacotes
"%MPY%" -m pip install basic-pitch==0.4.0 onnxruntime "numpy<2" "scipy<1.13" "setuptools<70"
if errorlevel 1 goto erro

:ferramentas
where yt-dlp >nul 2>nul
if errorlevel 1 winget install -e --id yt-dlp.yt-dlp
"%MPY%" app.py
pause
exit /b

:extrair
echo Extraia o ZIP inteiro antes de abrir o iniciar.bat.
pause
exit /b

:erro
echo A instalacao falhou. Tire um print da mensagem acima.
pause
