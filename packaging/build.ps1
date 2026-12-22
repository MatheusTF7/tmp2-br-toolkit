# Builds the Windows release: dist\TMP2 BR Toolkit\ (onedir) and dist\TMP2-BR-Toolkit-<version>-win64.zip.
# Usage, from any folder:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1 [-SkipTests] [-Voice <modelo.onnx>]
param(
    [switch]$SkipTests,
    [string]$Voice
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Ambiente virtual não encontrado em .venv. Crie-o e instale requirements-desktop.txt e requirements-build.txt." }
$tools = Join-Path $root ".tools\python"
if (Test-Path $tools) { $env:PYTHONPATH = $tools }
$env:PYTHONIOENCODING = "utf-8"

function Invoke-Step([string]$name, [scriptblock]$action) {
    Write-Host "==> $name"
    & $action
    if ($LASTEXITCODE -ne 0) { throw "Falhou: $name (código $LASTEXITCODE)" }
}

Push-Location $root
try {
    $version = (& $python -c "from tmp2_br_toolkit import __version__; print(__version__)").Trim()
    $name = "TMP2 BR Toolkit"
    $app = Join-Path $root "dist\$name"
    $zip = Join-Path $root "dist\TMP2-BR-Toolkit-$version-win64.zip"

    Invoke-Step "Auditoria do repositório" { & $python tools\audit_repo.py }
    if (-not $SkipTests) {
        Invoke-Step "Ruff" { & $python -m ruff check . }
        Invoke-Step "Pytest" { & $python -m pytest -q }
    }
    Invoke-Step "PyInstaller" { & $python -m PyInstaller --noconfirm --clean --log-level ERROR --distpath dist --workpath build packaging\tmp2-br-toolkit.spec }
    Invoke-Step "Licenças de terceiros" { & $python tools\third_party.py (Join-Path $app "licencas") }
    Copy-Item packaging\LEIA-ME.txt (Join-Path $app "LEIA-ME.txt")
    Copy-Item LICENSE (Join-Path $app "LICENSE.txt")

    $report = Join-Path $root "build\self-test.json"
    $arguments = @("--self-test", $report)
    if ($Voice) { $arguments += @("--voice", $Voice) }
    Write-Host "==> Autoteste do executável"
    $process = Start-Process -FilePath (Join-Path $app "$name.exe") -ArgumentList ($arguments | ForEach-Object { "`"$_`"" }) -Wait -PassThru -NoNewWindow
    Get-Content $report -Encoding UTF8
    if ($process.ExitCode -ne 0) { throw "O autoteste do executável falhou." }

    if (Test-Path $zip) { Remove-Item $zip -Confirm:$false }
    Invoke-Step "Pacote zip" { Compress-Archive -Path $app -DestinationPath $zip; $global:LASTEXITCODE = 0 }
    $size = [math]::Round((Get-Item $zip).Length / 1MB)
    Write-Host "Pronto: $zip ($size MB)"
}
finally {
    Pop-Location
}
