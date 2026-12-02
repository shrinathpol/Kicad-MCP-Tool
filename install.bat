@echo off
title KiCad MCP AI Assistant - One-Click Setup
echo ============================================================
echo   KiCad MCP AI Assistant - Easy One-Click Windows Setup
echo ============================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup_wizard.ps1" %*
echo.
pause
