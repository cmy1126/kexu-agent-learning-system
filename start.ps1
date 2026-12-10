$projectDir = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
$runnerPath = Join-Path $projectDir "run.py"
$venv312 = Join-Path $projectDir ".venv312\Scripts\python.exe"
$legacyVenv = Join-Path $projectDir ".venv\Scripts\python.exe"
$python312 = "C:\Users\Asus\AppData\Local\Programs\Python\Python312\python.exe"
if (Test-Path -LiteralPath $venv312) {
  $pythonRunner = $venv312
  $sitePackages = Join-Path $projectDir ".venv312\Lib\site-packages"
} elseif (Test-Path -LiteralPath $legacyVenv) {
  $pythonRunner = $legacyVenv
  $sitePackages = Join-Path $projectDir ".venv\Lib\site-packages"
} elseif (Test-Path -LiteralPath $python312) {
  $pythonRunner = $python312
  $sitePackages = ""
} else {
  $pythonRunner = "python"
  $sitePackages = ""
}
if ($pythonRunner -eq "python" -and -not (Get-Command python -ErrorAction SilentlyContinue)) {
  Write-Host "Project dependencies are missing. Install requirements.txt first." -ForegroundColor Yellow
  exit 1
}
# Load allow-listed app settings from .env. Existing process variables take precedence.
$configPath = Join-Path $projectDir ".env"
$allowedEnvNames = @(
  "KEXU_DATABASE_URL",
  "KEXU_PORT",
  "KEXU_LLM_API_KEY",
  "KEXU_LLM_BASE_URL",
  "KEXU_LLM_MODEL",
  "KEXU_LLM_TIMEOUT",
  "KEXU_LLM_MAX_INPUT_CHARS",
  "KEXU_LLM_ENCRYPTION_KEY",
  "KEXU_WHISPER_API_KEY",
  "KEXU_WHISPER_BASE_URL",
  "KEXU_WHISPER_MODEL",
  "KEXU_WHISPER_BACKEND",
  "KEXU_WHISPER_DEVICE",
  "KEXU_WHISPER_COMPUTE_TYPE"
  "KEXU_WHISPER_LANGUAGE"
)
if (Test-Path -LiteralPath $configPath) {
  foreach ($line in Get-Content -LiteralPath $configPath -Encoding UTF8) {
    if ($line -match '^\s*([A-Z0-9_]+)\s*=\s*(.*?)\s*$' -and -not $line.TrimStart().StartsWith('#')) {
      $configName = $matches[1]
      $value = $matches[2].Trim().Trim('"')
      if ($allowedEnvNames -contains $configName -and -not [Environment]::GetEnvironmentVariable($configName, "Process")) {
        [Environment]::SetEnvironmentVariable($configName, $value, "Process")
      }
    }
  }
}
if (-not $env:KEXU_DATABASE_URL) {
  $sqlitePath = ($projectDir -replace '\\', '/') + "/data/ke-xu.sqlite3"
  $env:KEXU_DATABASE_URL = "sqlite:///$sqlitePath"
}
Write-Host "Starting Kexu FastAPI: http://localhost:4181" -ForegroundColor Cyan
$databaseType = if ($env:KEXU_DATABASE_URL -match '^mysql') { "MySQL" } else { "SQLite" }
Write-Host "Database: $databaseType" -ForegroundColor DarkGray
Write-Host "Python: $pythonRunner" -ForegroundColor DarkGray
& $pythonRunner $runnerPath
