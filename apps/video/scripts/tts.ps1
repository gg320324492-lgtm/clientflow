# CF-217 中文旁白生成脚本（Windows System.Speech，Microsoft Huihui Desktop）
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File scripts/tts.ps1
# 读取 scripts/narration.json，逐句合成到 .cache/voice/line-<chapter>-<index>.wav
param(
  [string]$Narration = "scripts/narration.json",
  [string]$OutDir = ".cache/voice",
  [switch]$Force
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if (-not [System.IO.Path]::IsPathRooted($Narration)) { $Narration = Join-Path $root $Narration }
if (-not [System.IO.Path]::IsPathRooted($OutDir)) { $OutDir = Join-Path $root $OutDir }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$json = [System.IO.File]::ReadAllText($Narration, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SelectVoice($json.voice)
$synth.Rate = [int]$json.rate
$synth.Volume = 100

$made = 0
foreach ($ch in $json.chapters) {
  $idx = 0
  foreach ($line in $ch.lines) {
    $idx++
    $name = "line-{0}-{1:d2}.wav" -f $ch.id, $idx
    $path = Join-Path $OutDir $name
    if ($Force -or -not (Test-Path $path)) {
      $synth.SetOutputToWaveFile($path)
      $synth.Speak([string]$line)
      $synth.SetOutputToNull()
      $made++
      Write-Host "tts: $name"
    }
  }
}
$synth.Dispose()
Write-Host "TTS 完成，新生成 $made 个片段，输出目录：$OutDir"
