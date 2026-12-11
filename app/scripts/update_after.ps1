# 채널 스튜디오 배포판: 새 판으로 바꾼 뒤 부품 목록(requirements.txt)이 바뀌었을 때 부르는 도우미.
# 윈도우는 쓰고 있는 부품 파일을 바꿀 수 없어서, 스튜디오가 꺼질 때까지 기다렸다가 부품을 깔고 다시 켠다.
param(
  [Parameter(Mandatory = $true)][string]$Root,
  [int]$WaitPid = 0,
  [int]$Port = 8765
)
$ErrorActionPreference = 'Continue'
$env:PYTHONUTF8 = '1'
$log = Join-Path $Root 'logs\update-after.txt'
New-Item -ItemType Directory -Force -Path (Join-Path $Root 'logs') | Out-Null
"[$(Get-Date -Format s)] 새 판 부품 설치 시작" | Out-File -FilePath $log -Append -Encoding utf8
if ($WaitPid -gt 0) {
  try { Wait-Process -Id $WaitPid -Timeout 120 -ErrorAction SilentlyContinue } catch {}
}
$vpy = Join-Path $Root '.venv\Scripts\python.exe'
$req = Join-Path $Root 'requirements.txt'
& $vpy -m pip install -r $req --quiet --disable-pip-version-check *>> $log
"[$(Get-Date -Format s)] 부품 설치 끝(코드 $LASTEXITCODE). 스튜디오를 다시 켜요" | Out-File -FilePath $log -Append -Encoding utf8
$vpyw = Join-Path $Root '.venv\Scripts\pythonw.exe'
Start-Process -FilePath $vpyw -ArgumentList @('-m', 'firstcall', 'studio', '--no-window', '--port', "$Port") -WorkingDirectory $Root
