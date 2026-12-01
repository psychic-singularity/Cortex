param(
    [string]$DatabaseUrl = 'postgresql+psycopg://cortex:cortex@127.0.0.1:55432/cortex'
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Run scripts/bootstrap.ps1 first'
}
$priorDatabaseUrl = $env:CORTEX_DATABASE_URL
$priorTestDatabaseUrl = $env:CORTEX_TEST_DATABASE_URL

function Invoke-CheckedPython {
    & $python @args
    if ($LASTEXITCODE -ne 0) { throw "Verification command failed: python $args" }
}

Push-Location $projectRoot
try {
    # The integration suite owns cortex_test and creates a temporary migration DB.
    # Use a disposable development database and a role allowed to create databases.
    $env:CORTEX_DATABASE_URL = $DatabaseUrl
    $env:CORTEX_TEST_DATABASE_URL = $DatabaseUrl
    Invoke-CheckedPython -m ruff check .
    Invoke-CheckedPython -m ruff format --check .
    Invoke-CheckedPython -m alembic upgrade head
    Invoke-CheckedPython -m alembic check
    Invoke-CheckedPython -m alembic current
    Invoke-CheckedPython -m pytest -q -p no:cacheprovider
    & (Join-Path $projectRoot '.venv\Scripts\cortex.exe') --help
    if ($LASTEXITCODE -ne 0) { throw 'CLI verification failed' }
    git diff --check
    if ($LASTEXITCODE -ne 0) { throw 'Whitespace verification failed' }
} finally {
    $env:CORTEX_DATABASE_URL = $priorDatabaseUrl
    $env:CORTEX_TEST_DATABASE_URL = $priorTestDatabaseUrl
    Pop-Location
}
