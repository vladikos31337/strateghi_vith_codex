@echo off
cd /d "%~dp0"
py -3 neiroset.py
set "strategy_exit_code=%errorlevel%"
if not "%strategy_exit_code%"=="0" pause
exit /b %strategy_exit_code%
