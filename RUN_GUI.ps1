# 교통신호 최적화 시스템 GUI 실행 스크립트 (PowerShell)
# 필수: Python 3.10 이상, pygame 설치됨

Write-Host "🚦 교통신호 최적화 시스템" -ForegroundColor Cyan
Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan

# Python 버전 확인
try {
    $pythonVersion = & python --version 2>&1
    Write-Host "✅ Python: $pythonVersion" -ForegroundColor Green
} catch {
    Write-Host "❌ Python이 설치되지 않았거나 PATH에 없습니다." -ForegroundColor Red
    Write-Host "설치: https://www.python.org/downloads/" -ForegroundColor Yellow
    Read-Host "계속하려면 Enter를 누르세요"
    exit 1
}

# pygame 설치 확인
Write-Host "`n필수 라이브러리 확인 중..."
try {
    python -c "import pygame" 2>$null
    Write-Host "✅ pygame 설치됨" -ForegroundColor Green
} catch {
    Write-Host "⚠️  pygame 설치 중..." -ForegroundColor Yellow
    & pip install pygame osmnx networkx scipy numpy
    if ($LASTEXITCODE -ne 0) {
        Write-Host "❌ pygame 설치 실패" -ForegroundColor Red
        Read-Host "계속하려면 Enter를 누르세요"
        exit 1
    }
}

# 현재 설정 출력
Write-Host "`n━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan
Write-Host "📊 현재 설정:" -ForegroundColor Cyan
Write-Host "  • 초기 밀도: 25% (즉시 정체 형성)" -ForegroundColor White
Write-Host "  • 차량 유입: 1200대/시간 (균등 분산)" -ForegroundColor White
Write-Host "  • 예상 정체: 6-7% (안정적)" -ForegroundColor White
Write-Host "  • 도시 속도: 3.8~5.5 m/s" -ForegroundColor White
Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan

# GUI 실행
Write-Host "`n🚀 GUI 시작..." -ForegroundColor Green
$env:PYTHONIOENCODING = "utf-8"
& python main.py --interactive

Read-Host "`n종료하려면 Enter를 누르세요"
