# CF-217 旧版中文旁白脚本（Windows System.Speech，Microsoft Huihui Desktop）
# 已由 scripts/tts-edge.py（edge-tts · zh-CN-XiaoxiaoNeural）取代（CF-218）。
# 本文件仅保留为薄封装，把旧参数转发给 tts-edge.py，避免出现两套互相矛盾的入口。
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File scripts/tts.ps1 [-Force] [-Narration <json>] [-OutDir <dir>]
param(
  [string]$Narration = "scripts/narration.json",
  [string]$OutDir = ".cache/voice-edge",
  [switch]$Force
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$script = Join-Path $root "scripts/tts-edge.py"
$argsList = @($script, "--narration", $Narration, "--out-dir", $OutDir)
if ($Force) { $argsList += "--force" }

Write-Host "tts.ps1 已由 scripts/tts-edge.py（zh-CN-XiaoxiaoNeural）取代，正在转发…"
& python @argsList
exit $LASTEXITCODE
