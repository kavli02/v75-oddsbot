@echo off
REM Startar V75-oddsboten. Dubbelklicka, eller lagg en genvag i Autostart-mappen.
cd /d "%~dp0"
title V75-oddsbot
python -m v75bot run
pause
