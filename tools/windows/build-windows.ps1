# Build the Windows installer and portable ZIP natively on Windows.
#
# The batch wrapper (build.bat) calls this file.  The runtime is copied from
# an MSYS2 UCRT64 installation, so no Wine or Linux is involved.

[CmdletBinding()]
param(
    [string]$Source = "",
    [string]$Output = "",
    [string]$Work = "",
    [string]$Version = "",
    [string]$Msys2Root = $(if ($env:MSYS2_ROOT) { $env:MSYS2_ROOT } else { 'C:\msys64' }),
    [string]$WebView2Loader = $env:WEBVIEW2_LOADER_PATH,
    [string]$WebView2Bootstrapper = $env:WEBVIEW2_BOOTSTRAPPER_PATH,
    [switch]$SkipInstaller,
    [switch]$SkipPortable,
    [switch]$Tests,
    [switch]$KeepWork
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Write-Step([string]$Text) {
    Write-Host ""
    Write-Host "==> $Text"
}

function Require-Path([string]$Path, [string]$Description) {
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "$Description not found: $Path"
    }
}

if (-not $Source) {
    $Source = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
}
$Source = (Resolve-Path -LiteralPath $Source).Path
Require-Path (Join-Path $Source 'webstudio') 'WebStudio source tree'

if (-not $Output) {
    $Output = Join-Path $Source 'dist'
} elseif (-not [IO.Path]::IsPathRooted($Output)) {
    $Output = Join-Path $Source $Output
}
$Output = [IO.Path]::GetFullPath($Output)
if ($Output.TrimEnd('\') -eq $Source.TrimEnd('\')) {
    throw "Refusing to use the source root as the output directory: $Output"
}
New-Item -ItemType Directory -Force -Path $Output | Out-Null

if (-not $Work) {
    # Keep the path short: Windows PowerShell 5.1 can still hit MAX_PATH on
    # deeply nested site-packages files when long-path support is disabled.
    $Work = Join-Path $env:TEMP ('wsbuild-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
} elseif (-not [IO.Path]::IsPathRooted($Work)) {
    $Work = Join-Path $Source $Work
}
$Work = [IO.Path]::GetFullPath($Work)
$workRoot = [IO.Path]::GetPathRoot($Work)
if ($Work -eq $workRoot -or $Work -eq $Source -or $Work -eq $env:TEMP -or $Work -eq $HOME) {
    throw "Refusing to use $Work as the temporary build directory"
}
if ($Source.StartsWith($Work.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw "The temporary build directory must not contain the source tree: $Work"
}
if ($Work.StartsWith($Source.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw "The temporary build directory must not be inside the source tree: $Work"
}
$outputFull = $Output.TrimEnd('\')
$workFull = $Work.TrimEnd('\')
if ($outputFull -eq $workFull -or $outputFull.StartsWith($workFull + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw "The output directory must not be inside the temporary build directory: $Output"
}
if (Test-Path -LiteralPath $Work) {
    Remove-Item -LiteralPath $Work -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $Work | Out-Null

$Ucrt = Join-Path $Msys2Root 'ucrt64'
$Python = Join-Path $Ucrt 'bin\python.exe'
$Makensis = Join-Path $Ucrt 'bin\makensis.exe'
Require-Path $Python 'MSYS2 UCRT64 Python'
if (-not $SkipInstaller) {
    Require-Path $Makensis 'NSIS makensis'
}

if (-not $Version) {
    $init = Get-Content -LiteralPath (Join-Path $Source 'webstudio\__init__.py') -Raw
    if ($init -match '__version__\s*=\s*"([^"]+)"') {
        $Version = $Matches[1]
    } else {
        throw 'Could not read __version__ from webstudio\__init__.py'
    }
}

$Stage = Join-Path $Work 'stage\WebStudio'
$Runtime = Join-Path $Stage 'runtime\ucrt64'
$App = Join-Path $Stage 'app'
$OutDir = Join-Path $Work 'out'
$stageDirectories = @(
    (Join-Path $Runtime 'bin'),
    (Join-Path $Runtime 'lib'),
    (Join-Path $Runtime 'share'),
    (Join-Path $Runtime 'etc'),
    $App,
    $OutDir
)
New-Item -ItemType Directory -Force -Path $stageDirectories | Out-Null

$WebView2Version = '1.0.4370.26'
$WebView2NupkgSha = '1c0dacac84b70109b3fd42f90c53a0ba942abc3a87590d7a4e0ccd86e4a06cf4'
$WebView2LoaderSha = '37996d81f0f3a13e93549f74f722fce25d70b00e93e4a470c34b75d7231bfd1d'
$WebView2Url = "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$WebView2Version/microsoft.web.webview2.$WebView2Version.nupkg"

function Resolve-WebView2Loader {
    if ($WebView2Loader) {
        if (-not (Test-Path -LiteralPath $WebView2Loader -PathType Leaf)) {
            throw "WebView2Loader.dll is not a file: $WebView2Loader"
        }
        return (Resolve-Path -LiteralPath $WebView2Loader).Path
    }

    $dest = Join-Path $Work 'WebView2Loader.dll'
    if (Test-Path -LiteralPath $dest) {
        $existingHash = (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($existingHash -eq $WebView2LoaderSha) {
            return $dest
        }
        Remove-Item -LiteralPath $dest -Force
    }

    Write-Step "Downloading WebView2Loader.dll $WebView2Version"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $archive = Join-Path $Work 'webview2.zip'
    Invoke-WebRequest -Uri $WebView2Url -OutFile $archive -UseBasicParsing -TimeoutSec 120
    $archiveHash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($archiveHash -ne $WebView2NupkgSha) {
        throw "WebView2 package hash mismatch: $archiveHash"
    }

    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $zip = [System.IO.Compression.ZipFile]::OpenRead($archive)
    try {
        $entry = $zip.GetEntry('runtimes/win-x64/native/WebView2Loader.dll')
        if ($null -eq $entry) {
            throw 'WebView2Loader.dll is missing from the NuGet package'
        }
        [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $dest, $true)
    } finally {
        $zip.Dispose()
    }

    $loaderHash = (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($loaderHash -ne $WebView2LoaderSha) {
        throw "WebView2Loader.dll hash mismatch: $loaderHash"
    }
    return $dest
}

try {
    Write-Step 'Assembling the UCRT64 GTK/Python runtime'

    Copy-Item -Path (Join-Path $Ucrt 'bin\*.dll') -Destination (Join-Path $Runtime 'bin') -Force
    Copy-Item -Path (Join-Path $Ucrt 'bin\python*.exe') -Destination (Join-Path $Runtime 'bin') -Force
    foreach ($helper in @(
        'gspawn-win64-helper.exe',
        'gspawn-win64-helper-console.exe',
        'gdbus.exe',
        'gapplication.exe',
        'glib-compile-schemas.exe',
        'gdk-pixbuf-query-loaders.exe'
    )) {
        $path = Join-Path $Ucrt "bin\$helper"
        if (Test-Path -LiteralPath $path) {
            Copy-Item -LiteralPath $path -Destination (Join-Path $Runtime 'bin') -Force
        }
    }

    $pythonLibDir = Get-ChildItem -LiteralPath (Join-Path $Ucrt 'lib') `
        -Directory -Filter 'python3.*' |
        Sort-Object { [version]($_.Name -replace '^python', '') } -Descending |
        Select-Object -First 1
    if ($null -eq $pythonLibDir) {
        throw 'Could not find the UCRT64 Python library directory'
    }
    Copy-Item -LiteralPath $pythonLibDir.FullName `
        -Destination (Join-Path $Runtime 'lib') -Recurse -Force
    foreach ($directory in @(
        'girepository-1.0',
        'gdk-pixbuf-2.0',
        'glib-2.0',
        'gio',
        'graphene-1.0',
        'gtk-4.0'
    )) {
        $path = Join-Path $Ucrt "lib\$directory"
        if (Test-Path -LiteralPath $path) {
            Copy-Item -LiteralPath $path -Destination (Join-Path $Runtime 'lib') -Recurse -Force
        }
    }

    foreach ($directory in @(
        'glib-2.0',
        'icons',
        'fonts',
        'gtk-4.0',
        'libadwaita-1',
        'locale',
        'mime',
        'libthai',
        'iso-codes',
        'zoneinfo'
    )) {
        $path = Join-Path $Ucrt "share\$directory"
        if (Test-Path -LiteralPath $path) {
            Copy-Item -LiteralPath $path -Destination (Join-Path $Runtime 'share') -Recurse -Force
        }
    }
    Copy-Item -LiteralPath (Join-Path $Ucrt 'etc\fonts') `
        -Destination (Join-Path $Runtime 'etc') -Recurse -Force

    # Static/import libraries, tests and caches are not needed at runtime.
    Get-ChildItem -LiteralPath (Join-Path $Runtime 'lib') -Recurse -File |
        Where-Object {
            $_.Name -like '*.a' -or $_.Name -like '*.dll.a' -or $_.Name -like '*.la'
        } | Remove-Item -Force

    $pythonLib = Join-Path $Runtime "lib\$($pythonLibDir.Name)"
    $unneeded = @('test', 'tests', 'idlelib', 'tkinter', 'turtledemo', 'ensurepip', 'lib2to3')
    Get-ChildItem -LiteralPath $pythonLib -Recurse -Directory |
        Where-Object { $unneeded -contains $_.Name } |
        Sort-Object { $_.FullName.Length } -Descending |
        Remove-Item -Recurse -Force
    Get-ChildItem -LiteralPath $pythonLib -Recurse -Directory -Filter '__pycache__' |
        Remove-Item -Recurse -Force
    Get-ChildItem -LiteralPath $pythonLib -Recurse -File -Filter '*.pyc' |
        Remove-Item -Force

    Write-Step 'Compiling GSettings schemas'
    $env:PATH = "$(Join-Path $Runtime 'bin');$env:PATH"
    & (Join-Path $Runtime 'bin\glib-compile-schemas.exe') `
        (Join-Path $Runtime 'share\glib-2.0\schemas')
    if ($LASTEXITCODE -ne 0) {
        throw "glib-compile-schemas failed with exit code $LASTEXITCODE"
    }

    Write-Step 'Copying WebStudio'
    Copy-Item -LiteralPath (Join-Path $Source 'webstudio') `
        -Destination $App -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $Source 'packaging\windows\webstudio.pyw') `
        -Destination $Stage -Force
    Copy-Item -LiteralPath (Join-Path $Source 'packaging\windows\webstudio.cmd') `
        -Destination (Join-Path $Stage 'WebStudio.cmd') -Force

    $icon = Join-Path $Source 'packaging\windows\webstudio.ico'
    if (Test-Path -LiteralPath $icon) {
        Copy-Item -LiteralPath $icon -Destination $Stage -Force
    }

    $loader = Resolve-WebView2Loader
    Copy-Item -LiteralPath $loader -Destination (Join-Path $Runtime 'bin\WebView2Loader.dll') -Force
    Copy-Item -LiteralPath $loader -Destination (Join-Path $Stage 'WebView2Loader.dll') -Force
    if ($WebView2Bootstrapper) {
        if (-not (Test-Path -LiteralPath $WebView2Bootstrapper -PathType Leaf)) {
            throw "WebView2 bootstrapper is not a file: $WebView2Bootstrapper"
        }
        Copy-Item -LiteralPath $WebView2Bootstrapper `
            -Destination (Join-Path $Stage 'MicrosoftEdgeWebView2Setup.exe') -Force
    }

    Write-Step 'Compiling Python bytecode'
    $appPackage = Join-Path $App 'webstudio'
    Get-ChildItem -LiteralPath $appPackage -Recurse -Directory |
        Where-Object { $_.Name -in @('__pycache__', '.pytest_cache', '.ruff_cache', '.mypy_cache', '.build') } |
        Remove-Item -Recurse -Force
    Get-ChildItem -LiteralPath $appPackage -Recurse -File |
        Where-Object { $_.Extension -in @('.pyc', '.pyo') } |
        Remove-Item -Force
    & $Python -m compileall -q $appPackage
    if ($LASTEXITCODE -ne 0) {
        throw "Python compileall failed with exit code $LASTEXITCODE"
    }

    New-Item -ItemType File -Path (Join-Path $Stage 'portable.flag') -Force | Out-Null
    $vbsContent = @'
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = fso.BuildPath(base, "runtime\ucrt64\bin\pythonw.exe")
script = fso.BuildPath(base, "webstudio.pyw")
Set shell = CreateObject("WScript.Shell")
command = """" & pythonw & """ """ & script & """"
shell.Run command, 0, False
'@
    $vbsContent | Set-Content -LiteralPath (Join-Path $Stage 'WebStudio.vbs') -Encoding ASCII

    $readmeContent = @"
WebStudio $Version (Windows x64)

Portable build: double-click WebStudio.vbs for a console-free launch, or
WebStudio.cmd to see the launcher output.  Settings, profiles, cache and
WebView2 data are stored in the portable folder next to this file.

Installed build: use the Start menu or desktop shortcut.  Settings and data
are stored in the normal Windows AppData folders.

WebView2 requires the Microsoft Edge WebView2 Evergreen Runtime.  It is
normally already installed on Windows 10/11.  If the browser panel reports a
missing runtime, install it from Microsoft and start WebStudio again.

The bundled runtime includes GTK4, libadwaita, Python, PyGObject and the
WebView2 loader.  Do not move individual files out of this folder.
"@
    $readmeContent | Set-Content -LiteralPath (Join-Path $Stage 'README.txt') -Encoding UTF8

    if ($Tests) {
        Write-Step 'Running Windows unit tests'
        Push-Location $Source
        try {
            $env:PYTHONDONTWRITEBYTECODE = '1'
            $env:PYTHONPATH = $Source
            & $Python -m unittest discover -s tests -t .
            if ($LASTEXITCODE -ne 0) {
                throw "Tests failed with exit code $LASTEXITCODE"
            }
        } finally {
            Pop-Location
            Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue
            Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
        }
    }

    if (-not $SkipPortable) {
        Write-Step 'Creating portable ZIP'
        $zipPath = Join-Path $Output "WebStudio-$Version-windows-x64-portable.zip"
        if (Test-Path -LiteralPath $zipPath) {
            Remove-Item -LiteralPath $zipPath -Force
        }
        Compress-Archive -Path $Stage -DestinationPath $zipPath -CompressionLevel Optimal
    }

    if (-not $SkipInstaller) {
        Write-Step 'Building NSIS installer'
        $nsisDir = Join-Path $Ucrt 'share\nsis'
        if (Test-Path -LiteralPath $nsisDir) {
            $env:NSISDIR = $nsisDir
        }
        $setupPath = Join-Path $OutDir "WebStudio-$Version-windows-x64-setup.exe"
        $nsisArgs = @(
            "/DAPP_VERSION=$Version",
            "/DSOURCE_DIR=$Stage",
            "/DOUT_FILE=$setupPath",
            "/DICON_FILE=$(Join-Path $Stage 'webstudio.ico')",
            (Join-Path $Source 'packaging\windows\webstudio.nsi')
        )
        & $Makensis @nsisArgs
        if ($LASTEXITCODE -ne 0) {
            throw "makensis failed with exit code $LASTEXITCODE"
        }
        Copy-Item -LiteralPath $setupPath -Destination $Output -Force
    }

    Write-Step 'Writing SHA256SUMS'
    $artifacts = Get-ChildItem -LiteralPath $Output -Filter "WebStudio-$Version-*" -File |
        Sort-Object Name
    if ($artifacts) {
        $checksumLines = foreach ($file in $artifacts) {
            $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
            "$hash  $($file.Name)"
        }
        $checksumLines | Set-Content -LiteralPath (Join-Path $Output 'SHA256SUMS') -Encoding ASCII
    }

    Write-Host ""
    Write-Host "Windows artifacts in $Output:"
    $artifacts | Format-Table Name, Length
} finally {
    if ($KeepWork) {
        Write-Host ""
        Write-Host "Build tree kept: $Work"
    } else {
        Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
    }
}
