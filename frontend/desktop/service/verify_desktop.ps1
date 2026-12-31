param(
    [Parameter(Mandatory=$true)][string]$Executable,
    [Parameter(Mandatory=$true)][string]$Label
)
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:RUNNER_TEMP "desktop-poc-$Label-data-$([guid]::NewGuid())"
$env:MAINTENANCE_POC_ROOT = $root
$env:MAINTENANCE_POC_WRITER = '1'
$process = Start-Process -FilePath (Resolve-Path $Executable).Path -PassThru
try {
    $book = Join-Path $root 'DESKTOP-POC.xlsx'
    for ($attempt = 0; $attempt -lt 90; $attempt++) {
        $process.Refresh()
        if ($process.HasExited) { throw "$Label desktop exited with code $($process.ExitCode)" }
        if (Test-Path $book) { break }
        Start-Sleep -Seconds 1
    }
    if (!(Test-Path $book)) { throw "$Label desktop did not initialize the synthetic workbook" }
    python -c "import sys; from pathlib import Path; sys.path.insert(0, 'service'); from store import ExcelStore; r, d=ExcelStore(Path(sys.argv[1]),False).read(); assert r==0 and not any(d.values()); print('Native startup created a valid synthetic workbook')" $root
    if ($LASTEXITCODE -ne 0) { throw 'Workbook check failed' }
    Write-Host "$Label desktop launch and workbook initialization passed."
} finally {
    if (!$process.HasExited) {
        if ($process.CloseMainWindow()) { $null = $process.WaitForExit(5000) }
        if (!$process.HasExited) { Stop-Process -Id $process.Id -Force }
    }
    Remove-Item Env:MAINTENANCE_POC_ROOT -ErrorAction SilentlyContinue
    Remove-Item Env:MAINTENANCE_POC_WRITER -ErrorAction SilentlyContinue
}
