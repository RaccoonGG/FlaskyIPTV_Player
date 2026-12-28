@echo off
REM Builds dist\DotaChatTranslator.exe with the built-in voice runtime.
REM The intermediate voice package is built first and then embedded in the EXE.
cd /d "%~dp0"
py -m pip install -q -r requirements-dev.txt || goto :error
py tools\build_voice_engine.py || goto :error
py tools\build_exe.py || goto :error
goto :eof
:error
echo Build failed.
exit /b 1
