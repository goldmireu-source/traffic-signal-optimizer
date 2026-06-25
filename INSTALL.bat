@echo off
REM 필수 패키지 설치 스크립트

setlocal enabledelayedexpansion

title 교통신호 최적화 시스템 - 패키지 설치

echo.
echo ================================================
echo   🚦 교통신호 최적화 시스템 - 설치
echo ================================================
echo.

REM Python 버전 확인
python --version >nul 2>&1
if errorlevel 1 (
    echo ❌ Python이 설치되지 않았습니다.
    echo 설치: https://www.python.org/downloads/
    echo (Python 3.10 또는 3.11 권장)
    pause
    exit /b 1
)

REM Python 버전 상세 확인
for /f "tokens=*" %%i in ('python --version') do set PYVER=%%i
echo ✅ %PYVER%

REM pip 업그레이드
echo.
echo 📦 pip 업그레이드 중...
python -m pip install --upgrade pip

REM 패키지 설치
echo.
echo 📥 필수 패키지 설치 중...
echo    - pygame (GUI)
echo    - osmnx (실제 도로망)
echo    - networkx (그래프)
echo    - scipy (수치 계산)
echo    - numpy (배열)
echo.

pip install -r requirements.txt

if errorlevel 1 (
    echo.
    echo ❌ 설치 실패
    pause
    exit /b 1
)

echo.
echo ================================================
echo   ✅ 설치 완료!
echo ================================================
echo.
echo 실행 방법:
echo   1. RUN_GUI.bat 실행 (권장)
echo   2. python main.py --interactive
echo.
pause
