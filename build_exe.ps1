$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (Get-Process -Name TxtPress -ErrorAction SilentlyContinue) {
    Write-Error "TxtPress.exe is currently running. Please close it before building."
    exit 1
}

Write-Host "1/4 Cleaning temporary files..."
Remove-Item -Recurse -Force "build",".pytest_cache","native\wasapi_capture\obj" -ErrorAction SilentlyContinue
Get-ChildItem -Path "src","tests" -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "2/4 Building native WASAPI capture helper..."
dotnet build native\wasapi_capture\wasapi_capture.csproj -c Release -o native\wasapi_capture\bin\release_out --nologo
Remove-Item -Force "native\wasapi_capture\bin\release_out\wasapi_capture.pdb" -ErrorAction SilentlyContinue

Write-Host "3/4 Checking Python virtual environment..."
$needsVenv = -not (Test-Path ".venv\Scripts\python.exe")
if (-not $needsVenv) {
    $cfg = Get-Content ".venv\pyvenv.cfg" -Raw -ErrorAction SilentlyContinue
    if ($cfg -match "Undercooked") {
        Remove-Item -Recurse -Force ".venv"
        $needsVenv = $true
    }
}
if ($needsVenv) {
    python -m venv .venv
}
if (-not (Test-Path ".venv\Scripts\pyinstaller.exe")) {
    .\.venv\Scripts\python.exe -m pip install -q -r requirements.txt pyinstaller
}

Write-Host "4/4 Building optimized dist\TxtPress\TxtPress.exe..."
.\.venv\Scripts\pyinstaller.exe --noconfirm --clean TxtPress.spec

Write-Host "Cleaning temporary build files..."
Remove-Item -Recurse -Force "build",".pytest_cache","native\wasapi_capture\obj" -ErrorAction SilentlyContinue
Remove-Item -Force "native\wasapi_capture\bin\release_out\wasapi_capture.pdb" -ErrorAction SilentlyContinue
Get-ChildItem -Path "src","tests" -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

$distSizeMB = [math]::Round(((Get-ChildItem -Recurse -File "dist\TxtPress" | Measure-Object -Property Length -Sum).Sum / 1MB), 1)
Write-Host "Done! dist\TxtPress size: $distSizeMB MB"
Write-Host "Run: .\dist\TxtPress\TxtPress.exe"
