# 채널 스튜디오 끄기(배포판 지우기 전에 설치 파일이 부른다). 이 폴더의 .venv 로 켠 스튜디오만 끈다
param([string]$Root = (Split-Path -Parent $PSScriptRoot))
$venv = (Join-Path $Root '.venv').ToLower()
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
  Where-Object { $_.ExecutablePath -and $_.ExecutablePath.ToLower().StartsWith($venv) } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
