# Windows PowerShell helper. Usage (from repo root):
#   .\scripts_dev.ps1 setup     # one-time install of backend + frontend deps
#   .\scripts_dev.ps1 backend   # start API on :8000
#   .\scripts_dev.ps1 frontend  # start UI on :5173
#   .\scripts_dev.ps1 test      # run backend tests
param([Parameter(Mandatory = $true)][ValidateSet("setup", "backend", "frontend", "test")][string]$Task)
$root = $PSScriptRoot
switch ($Task) {
  "setup" {
    Set-Location "$root\backend"
    if (-not (Test-Path .venv)) { python -m venv .venv }
    .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
    Set-Location "$root\frontend"; npm install
  }
  "backend"  { Set-Location "$root\backend";  .\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000 }
  "frontend" { Set-Location "$root\frontend"; npm run dev }
  "test"     { Set-Location "$root\backend";  .\.venv\Scripts\python.exe -m pytest -q }
}
