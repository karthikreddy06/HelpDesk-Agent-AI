$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$pgBin = 'C:\Program Files\PostgreSQL\18\bin'
$data = Join-Path $root 'embedded_pg_data\dev'
$envFile = Join-Path $root '.env'
if (-not (Test-Path (Join-Path $pgBin 'initdb.exe'))) { throw 'PostgreSQL 18 binaries not found.' }
if (Test-Path $envFile) { throw '.env already exists; refusing to replace it.' }

function New-Secret {
    $bytes = New-Object byte[] 24
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ([BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
}

$postgresPassword = New-Secret
$appPassword = New-Secret
$roPassword = New-Secret
New-Item -ItemType Directory -Path (Split-Path $data) -Force | Out-Null
$passwordFile = Join-Path $root 'embedded_pg_data\init-password.tmp'
try {
    [System.IO.File]::WriteAllText($passwordFile, $postgresPassword + "`n")
    & (Join-Path $pgBin 'initdb.exe') -D $data -U postgres --auth-host=scram-sha-256 --auth-local=trust --pwfile=$passwordFile | Out-Null
    if ($LASTEXITCODE -ne 0) { throw 'initdb failed.' }
} finally {
    Remove-Item -LiteralPath $passwordFile -ErrorAction SilentlyContinue
}

$lines = @(
    'APP_ENV=development',
    'LOG_LEVEL=INFO',
    'POSTGRES_DB=helpdesk',
    "POSTGRES_PASSWORD=$postgresPassword",
    "POSTGRES_SUPER_DSN=postgresql://postgres:${postgresPassword}@127.0.0.1:55432/helpdesk",
    "HELPDESK_APP_PASSWORD=$appPassword",
    "HELPDESK_RO_PASSWORD=$roPassword",
    "POSTGRES_DSN=postgresql://helpdesk_app:${appPassword}@127.0.0.1:55432/helpdesk",
    'DEMO_EMPLOYEE_ID=E102',
    'DEMO_ALLOWED_EMPLOYEE_IDS=E102',
    'MCP_TRANSPORT=stdio',
    'QDRANT_URL=',
    'QDRANT_PATH=./qdrant_storage/policies',
    'QDRANT_COLLECTION=northwind_policies',
    'POLICY_DIR=./data/policies',
    'EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2',
    'RETRIEVAL_TOP_K=5',
    'RETRIEVAL_THRESHOLD=0.30',
    'LLM_PROVIDER=ollama',
    'LLM_FALLBACK_ENABLED=false',
    'GROQ_API_KEY=',
    'OLLAMA_BASE_URL=http://127.0.0.1:11434',
    'OLLAMA_MODEL=qwen2.5:3b',
    'LLM_TIMEOUT=120',
    'API_HOST=127.0.0.1',
    'API_PORT=8000',
    'STT_DEVICE=cpu',
    'STT_COMPUTE_TYPE=int8',
    'STT_BEAM_SIZE=5',
    'TTS_PROVIDER=piper',
    'TTS_EDGE_ENABLED=false'
)
[System.IO.File]::WriteAllLines($envFile, $lines)
Write-Output 'Created isolated PostgreSQL cluster and ignored .env on port 55432.'
