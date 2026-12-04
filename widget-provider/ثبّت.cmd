@echo off
chcp 65001 >nul
echo تثبيت ويدجت تجميع للوحة Widgets وشاشة القفل...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install.ps1"
pause
