Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..")
try {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Virtual environment creation failed" }
    .\.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r backend/requirements.in
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }
    npm.cmd --prefix frontend ci --no-fund
    if ($LASTEXITCODE -ne 0) { throw "Frontend install failed" }
    npm.cmd --prefix frontend run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed" }
} finally {
    Pop-Location
}
