# 채널 스튜디오 설치 (install.bat 이 실행)
# -Release: 배포판 설치 파일이 부른다(견본 영상·점검은 건너뛰고, 처음 설정은 스튜디오 화면이 안내한다)
param([switch]$Release)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONUTF8 = '1'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (Test-Path (Join-Path $Root 'release.json')) { $Release = $true }      # 배포판 폴더면 install.bat 으로 다시 깔아도 같게
Write-Host ''
Write-Host '===== 채널 스튜디오 설치 =====' -ForegroundColor Yellow

function Find-Python {
  if (Get-Command py -ErrorAction SilentlyContinue) {
    foreach ($v in '3.13', '3.12', '3.11', '3.10') {
      try {
        $p = & py "-$v" -c "import sys;print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() }
      } catch {}
    }
  }
  foreach ($c in @("$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
                   "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
                   "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe",
                   "$env:ProgramFiles\Python312\python.exe")) {
    if (Test-Path $c) { return $c }
  }
  $cmd = Get-Command python -ErrorAction SilentlyContinue
  if ($cmd -and $cmd.Source -notlike '*WindowsApps*') {
    $ok = & $cmd.Source -c "import sys;print(sys.version_info>=(3,10))"
    if ($ok -eq 'True') { return $cmd.Source }
  }
  return $null
}

$py = Find-Python
if (-not $py) {
  Write-Host '파이썬이 없어서 설치할게요. 몇 분 걸려요...'
  if (Get-Command winget -ErrorAction SilentlyContinue) {
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements --silent
    $py = Find-Python
  }
  if (-not $py) {
    # winget 이 없는 PC: python.org 공식 설치 파일을 받아 이 사용자에게만 조용히 설치한다
    try {
      $pyexe = Join-Path $env:TEMP 'python-3.12.10-amd64.exe'
      [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
      Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe' -OutFile $pyexe
      Start-Process -FilePath $pyexe -ArgumentList '/quiet', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=1', 'Include_test=0' -Wait
      $py = Find-Python
    } catch { Write-Host "파이썬을 내려받지 못했어요: $($_.Exception.Message)" -ForegroundColor Red }
  }
  if (-not $py) {
    Write-Host '파이썬 설치를 확인하지 못했어요.' -ForegroundColor Red
    Write-Host 'https://www.python.org/downloads/ 에서 파이썬을 설치한 뒤 install.bat 을 다시 실행해 주세요.'
    exit 1
  }
}
Write-Host "파이썬: $py"

if (-not (Test-Path "$Root\.venv\Scripts\python.exe")) {
  Write-Host '전용 실행 환경을 만들어요...'
  & $py -m venv "$Root\.venv"
}
$vpy = "$Root\.venv\Scripts\python.exe"
Write-Host '필요한 부품을 설치해요(처음에는 몇 분 걸려요)...'
& $vpy -m pip install --upgrade pip --quiet --disable-pip-version-check
& $vpy -m pip install -r "$Root\requirements.txt" --quiet --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { Write-Host '부품 설치에 실패했어요. 인터넷 연결을 확인해 주세요.' -ForegroundColor Red; exit 1 }

if ($Release) {
  Write-Host ''
  Write-Host '설치가 끝났어요. 채널 스튜디오를 켜면 처음 설정 화면이 순서대로 안내해요.' -ForegroundColor Green
  exit 0
}

Write-Host ''
& $vpy -m firstcall check
Write-Host ''
Write-Host '견본 영상을 하나 만들어 볼게요(윈도우 기본 목소리)...'
& $vpy -m firstcall sample --only checklist
Write-Host ''
Write-Host '설치가 끝났어요. 열린 폴더의 견본 영상을 확인해 보세요.' -ForegroundColor Green
Write-Host '다음 단계: connect.bat (Claude·목소리·유튜브 연결)'
