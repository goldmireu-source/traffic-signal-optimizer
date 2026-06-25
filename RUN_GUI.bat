@echo off
REM 교통신호 최적화 시스템 GUI 실행 스크립트
REM 필수: Python 3.10 이상, pygame 설치됨

setlocal enabledelayedexpansion

REM 현재 디렉토리를 프로젝트 폴더로 설정
cd /d "%~dp0"

REM Python 버전 확인
python --version >nul 2>&1
if errorlevel 1 (
    echo ❌ Python이 설치되지 않았거나 PATH에 없습니다.
    echo 설치: https://www.python.org/downloads/
    pause
    exit /b 1
)

REM pygame 설치 확인
python -c "import pygame" >nul 2>&1
if errorlevel 1 (
    echo ⚠️  pygame이 설치되지 않았습니다.
    echo 설치 중...
    pip install pygame osmnx networkx scipy numpy
    if errorlevel 1 (
        echo ❌ pygame 설치 실패
        pause
        exit /b 1
    )
)

REM UTF-8 인코딩 설정
set PYTHONIOENCODING=utf-8

REM GUI 실행
echo.
echo 🚦 교통신호 최적화 시스템 GUI 시작...
echo 현재 설정: Pre-load 25%% + Uniform 1200/h
echo.
python main.py --interactive

pause
