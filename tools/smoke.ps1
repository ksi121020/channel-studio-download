# 깃허브 액션에서 설치 파일을 실제로 깔고 스튜디오를 켜서, 처음 설정 화면과 API 가 제대로 답하는지 본다.
param([Parameter(Mandatory = $true)][string]$Setup, [Parameter(Mandatory = $true)][string]$Version)
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:RUNNER_TEMP 'ChannelStudio'
$p = Start-Process -FilePath $Setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/DIR=$dir", '/LOG=setup-log.txt' -Wait -PassThru
if ($p.ExitCode -ne 0) { Get-Content setup-log.txt -Tail 60; throw "설치 파일이 실패했어요(코드 $($p.ExitCode))" }
$vpy = Join-Path $dir '.venv\Scripts\python.exe'
if (-not (Test-Path $vpy)) { Get-Content setup-log.txt -Tail 60; throw '파이썬 실행 환경(.venv)이 만들어지지 않았어요' }
foreach ($f in 'release.json', 'studio.bat', 'firstcall\__init__.py', 'firstcall\release.py', 'scripts\update_after.ps1') {
  if (-not (Test-Path (Join-Path $dir $f))) { throw "설치된 폴더에 $f 가 없어요" }
}
foreach ($f in 'config.yaml', '.env', 'secrets\client_secret.json', 'bundles', 'output') {
  if (Test-Path (Join-Path $dir $f)) { throw "배포판에 들어가면 안 되는 $f 가 있어요" }
}
$env:PYTHONUTF8 = '1'
$proc = Start-Process -FilePath $vpy -ArgumentList '-m', 'firstcall', 'studio', '--no-window', '--port', '8899' -WorkingDirectory $dir -PassThru
$session = Join-Path $dir 'data\studio\session.json'
$ok = $false
for ($i = 0; $i -lt 90; $i++) {
  Start-Sleep -Seconds 2
  if (Test-Path $session) {
    try { $ping = Invoke-RestMethod -Uri 'http://127.0.0.1:8899/api/ping' -TimeoutSec 5; if ($ping.version -eq $Version) { $ok = $true; break } } catch {}
  }
}
if (-not $ok) { Get-ChildItem (Join-Path $dir 'logs') -ErrorAction SilentlyContinue | ForEach-Object { Get-Content $_.FullName -Tail 40 }; throw '스튜디오가 켜지지 않았어요' }
$tok = (Get-Content $session -Raw -Encoding utf8 | ConvertFrom-Json).token
$h = @{ 'Cookie' = "fc_studio=$tok"; 'X-Studio' = '1' }
$st = Invoke-RestMethod -Uri 'http://127.0.0.1:8899/api/setup' -Headers $h -TimeoutSec 20
if (-not $st.release -or $st.done -or $st.steps.claude) { $st | ConvertTo-Json -Depth 5; throw '처음 설정 상태가 이상해요' }
if (-not (Test-Path (Join-Path $dir 'config.yaml'))) { throw '처음 켰을 때 빈 설정 파일(config.yaml)을 만들지 않았어요' }
try {
  Invoke-RestMethod -Uri 'http://127.0.0.1:8899/api/setup/key' -Method Post -Headers $h -ContentType 'application/json' -Body '{"which":"claude","key":"sk-ant-wrong"}' | Out-Null
  throw '틀린 키를 받아들였어요'
} catch { if ($_.Exception.Message -eq '틀린 키를 받아들였어요') { throw } }
$page = Invoke-WebRequest -Uri "http://127.0.0.1:8899/?k=$tok" -UseBasicParsing -TimeoutSec 20
if ($page.StatusCode -ne 200) { throw '화면이 열리지 않았어요' }
Write-Host "설치·켜기·처음 설정 확인 끝: $Version" -ForegroundColor Green
Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
