[CmdletBinding()]
param(
    [ValidatePattern('^\d+\.\d+\.\d+(\.\d+)?$')]
    [string]$Version = (Get-Date -Format 'yyyy.M.d.HHmm'),
    [string]$Python,
    [string]$InnoCompiler
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$packaging = Join-Path $root 'packaging\windows'
$output = Join-Path $root 'dist'
$buildId = [guid]::NewGuid().ToString('N').Substring(0, 12)
$stage = Join-Path $root "build\windows\$buildId"
$cache = Join-Path $root 'build\windows\downloads'

function Invoke-Tool([string]$File, [string[]]$Arguments) {
    & $File @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$File exited with code $LASTEXITCODE."
    }
}

function Copy-Tree([string]$Source, [string]$Destination, [string[]]$Filters) {
    & robocopy.exe $Source $Destination /E /XJ /R:1 /W:1 /NFL /NDL /NJH /NJS /NP @Filters
    if ($LASTEXITCODE -ge 8) {
        throw "Could not copy $Source (robocopy exit code $LASTEXITCODE)."
    }
}

function Get-BuildDownload([string]$Url, [string]$Name) {
    $path = Join-Path $cache $Name
    if (!(Test-Path -LiteralPath $path)) {
        $partial = "$path.$buildId.part"
        Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $partial
        Move-Item -LiteralPath $partial -Destination $path -Force
    }
    return $path
}

if (!$InnoCompiler) {
    $innoCommand = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    $InnoCompiler = @(
        $innoCommand.Source
        (Join-Path $root 'build\windows\tools\Inno\ISCC.exe')
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
}
if (!$InnoCompiler) {
    throw 'Install Inno Setup 6 (winget install --id JRSoftware.InnoSetup -e), then run this command again.'
}
if (!$Python) {
    $projectPython = Join-Path $root '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $projectPython) {
        $Python = $projectPython
    } else {
        $Python = 'python.exe'
    }
}

$base = & $Python -c "import platform, sys; assert (3, 11) <= sys.version_info[:2] <= (3, 14) and platform.machine().lower() == 'amd64', 'Use x64 Python 3.11 through 3.14'; print(sys.base_prefix)"
if ($LASTEXITCODE -ne 0 -or !$base) {
    throw 'Set -Python to a working x64 Python 3.11 through 3.14 executable with pip.'
}
$pythonTag = & $Python -c "import sys; print(f'python{sys.version_info.major}{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0 -or !$pythonTag) {
    throw 'Could not identify the Python runtime.'
}

$payload = Join-Path $stage 'payload'
$runtime = Join-Path $payload 'python'
$desktop = Join-Path $stage 'desktop'
$service = Join-Path $stage 'service'
New-Item -ItemType Directory -Force -Path $cache, $output, $runtime, $desktop, $service | Out-Null

Write-Host 'Staging Python, dependencies, and current application source...'
Get-ChildItem -LiteralPath $base -File |
    Where-Object { $_.Name -in @('python.exe', 'LICENSE.txt') -or $_.Extension -eq '.dll' } |
    Copy-Item -Destination $runtime
Copy-Tree (Join-Path $base 'DLLs') (Join-Path $runtime 'DLLs') @()
Copy-Tree (Join-Path $base 'Lib') (Join-Path $runtime 'Lib') @('/XD', 'site-packages', '__pycache__', 'test', 'tests')
$packages = Join-Path $runtime 'Lib\site-packages'
Invoke-Tool $Python @('-m', 'pip', 'install', '--disable-pip-version-check',
    '--no-compile', '--target', $packages, '-r', (Join-Path $root 'requirements.txt'))

# Isolate the shipped Python from user site-packages and workstation environment paths.
@('Lib', 'DLLs', 'Lib\site-packages', '..', 'import site') |
    Set-Content -LiteralPath (Join-Path $runtime "$pythonTag._pth") -Encoding Ascii
Copy-Tree (Join-Path $root 'fx_trading_platform') (Join-Path $payload 'fx_trading_platform') @(
    '/XD', '__pycache__', 'tests', 'data', 'logs', '.streamlit',
    '/XF', '.env*', '*.db*', '*.sqlite*', '*.log', '*.key', '*.pem', '*.pyc')
Copy-Item -LiteralPath (Join-Path $packaging 'service.py') -Destination $payload
Copy-Item -LiteralPath (Join-Path $root 'fx_trading_platform\.env.example') -Destination $desktop
Invoke-Tool (Join-Path $runtime 'python.exe') @('-B', '-c',
    'import MetaTrader5; from streamlit.web import bootstrap; from fx_trading_platform.dashboard import app')

Write-Host 'Building the desktop launcher and staging the Windows service...'
$webViewVersion = '1.0.3595.46'
$webViewZip = Get-BuildDownload "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$webViewVersion/microsoft.web.webview2.$webViewVersion.nupkg" "webview2-$webViewVersion.zip"
$sdk = Join-Path $stage 'webview-sdk'
Expand-Archive -LiteralPath $webViewZip -DestinationPath $sdk
$assemblyDir = Join-Path $sdk 'lib\net462'
$core = Join-Path $assemblyDir 'Microsoft.Web.WebView2.Core.dll'
$forms = Join-Path $assemblyDir 'Microsoft.Web.WebView2.WinForms.dll'
Copy-Item -LiteralPath $core, $forms, (Join-Path $sdk 'runtimes\win-x64\native\WebView2Loader.dll') -Destination $desktop
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$brand = Join-Path $root 'fx_trading_platform\dashboard\assets'
$appIcon = Join-Path $brand 'fx-maestro.ico'
Copy-Item -LiteralPath (Join-Path $brand 'fx-maestro.png') -Destination $desktop
Copy-Item -LiteralPath (Join-Path $root 'fx_trading_platform\dashboard\design_tokens.json') -Destination $desktop
Invoke-Tool $compiler @('/nologo', '/target:winexe', '/platform:x64',
    "/out:$desktop\FX-Maestro.exe", "/win32icon:$appIcon", "/reference:$core", "/reference:$forms",
    '/reference:System.Net.Http.dll', '/reference:System.ServiceProcess.dll', '/reference:System.Web.Extensions.dll',
    (Join-Path $packaging 'Desktop.cs'), (Join-Path $packaging 'StartupScreen.cs'))

$wrapper = Get-BuildDownload 'https://github.com/winsw/winsw/releases/download/v2.12.0/WinSW-x64.exe' 'WinSW-2.12.0-x64.exe'
Copy-Item -LiteralPath $wrapper -Destination (Join-Path $service 'FXMaestroService.exe')
$serviceConfig = Get-Content -Raw -LiteralPath (Join-Path $packaging 'FXMaestroService.xml')
$serviceConfig.Replace('%BASE%\payload', "%BASE%\releases\$buildId") |
    Set-Content -LiteralPath (Join-Path $service 'FXMaestroService.xml') -Encoding UTF8
$bootstrapper = Get-BuildDownload 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' 'MicrosoftEdgeWebview2Setup.exe'
Copy-Item -LiteralPath $bootstrapper -Destination $stage

Write-Host 'Compiling the Windows setup executable...'
$compiled = Join-Path $stage 'installer'
Invoke-Tool $InnoCompiler @('/Q', "/DReleaseVersion=$Version", "/DStage=$stage", "/DBuildId=$buildId",
    "/DOutputPath=$compiled", "/DAppIcon=$appIcon", (Join-Path $packaging 'setup.iss'))
Copy-Item -LiteralPath (Join-Path $compiled 'FX-Maestro-Setup.exe') -Destination $output -Force
Write-Host "Installer created at $output\FX-Maestro-Setup.exe"
