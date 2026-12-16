# Finds a Python the app can use, or downloads one. Prints how to run it as the last line:
#   local      -> .python\python.exe in the project (downloaded here)
#   py -3.12   -> the Windows py launcher with that version
#   python     -> python on PATH
# (a short word rather than a path, so names like C:\Users\Pena with accents survive the trip to cmd)
#
# 1. A Python 3.10-3.13 already on this PC (the "py" launcher or python on PATH) is used as is.
# 2. Otherwise the official Python 3.12 package from nuget.org (published by the Python core team)
#    is downloaded once into the project's ".python" folder. Nothing is installed in Windows,
#    no admin rights are needed, and PATH and other settings are not changed. Delete ".python"
#    to remove it.
# The download is checked against a fixed SHA-256 so a changed or damaged file is refused.

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"          # the progress bar makes downloads very slow

$Version = "3.12.10"
$Sha256  = "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8"
$Url     = "https://api.nuget.org/v3-flatcontainer/python/$Version/python.$Version.nupkg"
$Root    = Split-Path -Parent $PSScriptRoot
$Local   = Join-Path $Root ".python"
$LocalPy = Join-Path $Local "python.exe"

function Test-Python([string]$exe, [string[]]$pre) {
    # only the exit code is used: reading a path back would garble accented folder names
    try {
        & $exe @pre -c "import sys, venv, ensurepip; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 3)" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

# already downloaded earlier
if (Test-Path $LocalPy) {
    $p = Test-Python $LocalPy @()
    if ($p) { Write-Output "local"; exit 0 }
}

# a suitable Python already installed
foreach ($v in "3.12", "3.13", "3.11", "3.10") {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $p = Test-Python "py" @("-$v")
        if ($p) { Write-Output "py -$v"; exit 0 }
    }
}
if (Get-Command python -ErrorAction SilentlyContinue) {
    $p = Test-Python "python" @()       # the Microsoft Store placeholder fails this test, which is fine
    if ($p) { Write-Output "python"; exit 0 }
}

# download our own copy
Write-Host "Python 3.10-3.13 isn't installed. Downloading Python $Version (about 15 MB) into .python ..."
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("python-$Version-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp | Out-Null
try {
    $pkg = Join-Path $tmp "python.zip"
    try {
        Invoke-WebRequest -Uri $Url -OutFile $pkg -UseBasicParsing
    } catch {
        Write-Host "Download failed: $($_.Exception.Message)"
        Write-Host "Check the internet connection (or a proxy/firewall blocking nuget.org) and try again,"
        Write-Host "or install Python 3.12 yourself from https://www.python.org/downloads/windows/"
        exit 1
    }
    $hash = (Get-FileHash -Algorithm SHA256 $pkg).Hash.ToLower()
    if ($hash -ne $Sha256) {
        Write-Host "The downloaded file isn't the expected one (checksum mismatch), so it was not used."
        Write-Host "Expected $Sha256"
        Write-Host "Got      $hash"
        exit 1
    }
    Expand-Archive -Path $pkg -DestinationPath (Join-Path $tmp "x") -Force
    if (Test-Path $Local) { Remove-Item -Recurse -Force $Local }
    # copy, not move: the project may be on another drive (USB stick) than the temp folder
    Copy-Item -Recurse (Join-Path $tmp "x\tools") $Local
} finally {
    Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
$p = Test-Python $LocalPy @()
if (-not $p) { Write-Host "Python was downloaded but doesn't start. Try installing it from python.org instead."; exit 1 }
Write-Host "Python $Version is ready (in .python)."
Write-Output "local"
