$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot

# Keep uv's cache and Python installation independent of the user's global setup.
$env:UV_CACHE_DIR = Join-Path $projectRoot '.uv-cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $projectRoot '.uv-python'
$env:UV_PYTHON_BIN_DIR = Join-Path $projectRoot '.uv-bin'

Push-Location $projectRoot
try {
    uv python install 3.12
    if ($LASTEXITCODE -ne 0) { throw 'Python installation failed' }
    uv sync --locked --python 3.12 --managed-python
    if ($LASTEXITCODE -ne 0) { throw 'Locked environment synchronization failed' }
    uv run --locked --no-sync python --version
    if ($LASTEXITCODE -ne 0) { throw 'Python environment verification failed' }
} finally {
    Pop-Location
}
