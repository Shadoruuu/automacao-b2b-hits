@echo off
rem Sobe a interface web da Automacao B2B para a rede local (porta 8000).
rem Deixe esta janela aberta: fechar a janela desliga o servidor.
cd /d "%~dp0"
for /f "tokens=2 delims=:" %%i in ('ipconfig ^| findstr /c:"IPv4"') do for /f "tokens=*" %%j in ("%%i") do echo Acesse pela rede: http://%%j:8000
".venv\Scripts\python.exe" -m uvicorn web.app:app --host 0.0.0.0 --port 8000
pause
