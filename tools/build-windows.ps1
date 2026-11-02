# Build the Windows installer and portable ZIP natively on Windows.
#
# The batch wrapper (build.bat) calls this file.  The runtime is copied from
# an MSYS2 UCRT64 installation, so no Wine or Linux is involved.  cef2gtk and
# CEF are fetched at pinned versions; no local cef2gtk checkout is required.

[CmdletBinding()]
param(
    [string]$Source = "",
    [string]$Output = "",
    [string]$Work = "",
    [string]$Version = "",
    [string]$Msys2Root = $(if ($env:MSYS2_ROOT) { $env:MSYS2_ROOT } else { 'C:\msys64' }),
    [string]$CefArchive = $env:CEF2GTK_ARCHIVE,
    [string]$Cef2GtkArchive = $env:CEF2GTK_SOURCE_ARCHIVE,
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
    $Source = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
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
$Gxx = Join-Path $Ucrt 'bin\g++.exe'
Require-Path $Python 'MSYS2 UCRT64 Python'
Require-Path $Gxx 'MSYS2 UCRT64 g++ (for cef2gtk)'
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

$CefVersion = '134.3.11+g7c94248+chromium-134.0.6998.178'
$CefArchiveName = "cef_binary_${CefVersion}_windows64_minimal.tar.bz2"
$CefArchiveSha1 = '5f98646b593702c1d79d637670875eb1e857d64c'
$CefUrl = 'https://cef-builds.spotifycdn.com/' + [Uri]::EscapeDataString($CefArchiveName)
$Cef2GtkCommit = '7950794745b0fb9c55d684ad85763d56cce74067'
$Cef2GtkArchiveName = "cef2gtk-$Cef2GtkCommit.tar.gz"
$Cef2GtkArchiveSha256 = '9c30b567a58417e0d4747d73e8d6da24d7d16c87727e84da53d3e4182672a299'
$Cef2GtkUrl = "https://github.com/allaeddineomc/cef2gtk/archive/$Cef2GtkCommit.tar.gz"
$CefReleaseFiles = @(
    'chrome_elf.dll', 'd3dcompiler_47.dll', 'dxcompiler.dll', 'dxil.dll',
    'libEGL.dll', 'libGLESv2.dll', 'libcef.dll',
    'v8_context_snapshot.bin',
    'vk_swiftshader.dll', 'vk_swiftshader_icd.json', 'vulkan-1.dll'
)
$CefResourceFiles = @(
    'chrome_100_percent.pak', 'chrome_200_percent.pak', 'icudtl.dat',
    'resources.pak'
)

function Get-CefArchive([string]$Destination) {
    if ($CefArchive) {
        if (-not (Test-Path -LiteralPath $CefArchive -PathType Leaf)) {
            throw "CEF archive is not a file: $CefArchive"
        }
        return (Resolve-Path -LiteralPath $CefArchive).Path
    }
    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        $hash = (Get-FileHash -LiteralPath $Destination -Algorithm SHA1).Hash.ToLowerInvariant()
        if ($hash -eq $CefArchiveSha1) {
            return $Destination
        }
        Remove-Item -LiteralPath $Destination -Force
    }
    Write-Step "Downloading official CEF $CefVersion"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $CefUrl -OutFile $Destination -UseBasicParsing -TimeoutSec 600
    $hash = (Get-FileHash -LiteralPath $Destination -Algorithm SHA1).Hash.ToLowerInvariant()
    if ($hash -ne $CefArchiveSha1) {
        throw "CEF archive hash mismatch: $hash (expected $CefArchiveSha1)"
    }
    return $Destination
}

function Copy-CefRuntime([string]$SourceRoot, [string]$Destination, [switch]$Extracted) {
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $Destination 'locales') | Out-Null
    $release = if ($Extracted) { Join-Path $SourceRoot 'Release' } else { $SourceRoot }
    $resources = if ($Extracted) { Join-Path $SourceRoot 'Resources' } else { $SourceRoot }
    foreach ($name in $CefReleaseFiles) {
        $path = Join-Path $release $name
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "CEF release file is missing: $path"
        }
        Copy-Item -LiteralPath $path -Destination (Join-Path $Destination $name) -Force
    }
    foreach ($name in $CefResourceFiles) {
        $path = Join-Path $resources $name
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw "CEF resource file is missing: $path"
        }
        Copy-Item -LiteralPath $path -Destination (Join-Path $Destination $name) -Force
    }
    $locale = Join-Path $resources 'locales\en-US.pak'
    if (-not (Test-Path -LiteralPath $locale -PathType Leaf)) {
        throw "CEF locale is missing: $locale"
    }
    Copy-Item -LiteralPath $locale -Destination (Join-Path $Destination 'locales\en-US.pak') -Force
}

function Expand-CefArchive {
    $archive = Get-CefArchive (Join-Path $Work 'cef_binary.tar.bz2')
    $extract = Join-Path $Work 'cef-extract'
    if (Test-Path -LiteralPath $extract) {
        Remove-Item -LiteralPath $extract -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $extract | Out-Null
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    Require-Path $tar 'Windows tar.exe (needed to extract CEF)'
    & $tar -xf $archive -C $extract
    if ($LASTEXITCODE -ne 0) {
        throw "Could not extract the CEF archive (tar exit $LASTEXITCODE)"
    }
    $root = Get-ChildItem -LiteralPath $extract -Directory | Select-Object -First 1
    if ($null -eq $root) {
        throw 'The CEF archive did not contain a top-level directory'
    }
    return $root.FullName
}

function Get-Cef2GtkArchive([string]$Destination) {
    if ($Cef2GtkArchive) {
        if (-not (Test-Path -LiteralPath $Cef2GtkArchive -PathType Leaf)) {
            throw "cef2gtk source archive is not a file: $Cef2GtkArchive"
        }
        return (Resolve-Path -LiteralPath $Cef2GtkArchive).Path
    }
    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        $hash = (Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($hash -eq $Cef2GtkArchiveSha256) {
            return $Destination
        }
        Remove-Item -LiteralPath $Destination -Force
    }
    Write-Step "Downloading cef2gtk $Cef2GtkCommit from GitHub"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $Cef2GtkUrl -OutFile $Destination -UseBasicParsing -TimeoutSec 300
    $hash = (Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne $Cef2GtkArchiveSha256) {
        throw "cef2gtk archive hash mismatch: $hash (expected $Cef2GtkArchiveSha256)"
    }
    return $Destination
}

function Expand-Cef2GtkSource {
    $archive = Get-Cef2GtkArchive (Join-Path $Work $Cef2GtkArchiveName)
    $extract = Join-Path $Work 'cef2gtk-extract'
    if (Test-Path -LiteralPath $extract) {
        Remove-Item -LiteralPath $extract -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $extract | Out-Null
    $tar = Join-Path $env:SystemRoot 'System32\tar.exe'
    Require-Path $tar 'Windows tar.exe (needed to extract cef2gtk)'
    & $tar -xf $archive -C $extract
    if ($LASTEXITCODE -ne 0) {
        throw "Could not extract the cef2gtk archive (tar exit $LASTEXITCODE)"
    }
    $root = Get-ChildItem -LiteralPath $extract -Directory | Select-Object -First 1
    if ($null -eq $root) {
        throw 'The cef2gtk archive did not contain a top-level directory'
    }
    return $root.FullName
}

function Install-CefRuntime([string]$Destination) {
    $root = Expand-CefArchive
    Copy-CefRuntime -SourceRoot $root -Destination $Destination -Extracted
    return $root
}

function Build-Cef2Gtk([string]$SourceRoot, [string]$Destination, [string]$CefRoot = '') {
    $include = Join-Path $SourceRoot 'third_party\cef'
    Require-Path (Join-Path $SourceRoot 'src\cef2gtk.cpp') 'cef2gtk native source'
    Require-Path (Join-Path $SourceRoot 'src\subprocess.cpp') 'cef2gtk subprocess source'
    Require-Path (Join-Path $SourceRoot 'include\cef2gtk.h') 'cef2gtk public header'
    if (-not (Test-Path -LiteralPath (Join-Path $include 'include\cef_config.h') -PathType Leaf)) {
        if (-not $CefRoot) {
            Write-Step 'Using official CEF headers from the downloaded archive'
            $CefRoot = Expand-CefArchive
        }
        $include = $CefRoot
    }
    Require-Path (Join-Path $include 'include\cef_config.h') 'official CEF headers'
    New-Item -ItemType Directory -Force -Path $Destination | Out-Null
    $env:PATH = "$(Join-Path $Ucrt 'bin');$env:PATH"
    & $Gxx -std=c++17 -O2 -shared -static `
        -I $include `
        -I (Join-Path $SourceRoot 'include') `
        -o (Join-Path $Destination 'cef2gtk.dll') `
        (Join-Path $SourceRoot 'src\cef2gtk.cpp') `
        -lole32 -loleaut32 -luuid
    if ($LASTEXITCODE -ne 0) {
        throw "cef2gtk native build failed with exit code $LASTEXITCODE"
    }
    # GUI subsystem: CEF's helper processes should not inherit the parent's
    # console.  Chromium logs a harmless frame-disconnect FATAL while the
    # helper exits; a CUI helper would print it into headless/webview stderr.
    & $Gxx -std=c++17 -O2 -static -municode -mwindows `
        -I $include `
        -I (Join-Path $SourceRoot 'include') `
        -o (Join-Path $Destination 'cef2gtk_subprocess.exe') `
        (Join-Path $SourceRoot 'src\subprocess.cpp') `
        -lole32 -loleaut32 -luuid
    if ($LASTEXITCODE -ne 0) {
        throw "cef2gtk subprocess build failed with exit code $LASTEXITCODE"
    }
}

try {
    Write-Step 'Fetching cef2gtk source from GitHub'
    $cef2gtkSource = Expand-Cef2GtkSource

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
    Copy-Item -LiteralPath (Join-Path $Source 'tools\assets\webstudio.pyw') `
        -Destination $Stage -Force
    Copy-Item -LiteralPath (Join-Path $Source 'tools\assets\webstudio.cmd') `
        -Destination (Join-Path $Stage 'WebStudio.cmd') -Force

    Write-Step 'Staging the cef2gtk Python binding'
    $cefPython = Join-Path $cef2gtkSource 'python\cef2gtk'
    Require-Path (Join-Path $cefPython '__init__.py') 'cef2gtk Python binding'
    Copy-Item -LiteralPath $cefPython `
        -Destination (Join-Path $App 'cef2gtk') -Recurse -Force

    Write-Step 'Staging CEF and building cef2gtk'
    $cefApp = Join-Path $App 'cef2gtk'
    $cefRoot = Install-CefRuntime (Join-Path $cefApp 'runtime')
    Build-Cef2Gtk $cef2gtkSource (Join-Path $cefApp 'runtime') $cefRoot

    $icon = Join-Path $Source 'tools\assets\webstudio.ico'
    if (Test-Path -LiteralPath $icon) {
        Copy-Item -LiteralPath $icon -Destination $Stage -Force
    }

    Write-Step 'Compiling Python bytecode'
    foreach ($appPackage in @(
        (Join-Path $App 'webstudio'),
        (Join-Path $App 'cef2gtk')
    )) {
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
WebStudio.cmd to see the launcher output.  Settings, profiles, cache and CEF
data are stored in the portable folder next to this file.

Installed build: use the Start menu or desktop shortcut.  Settings and data
are stored in the normal Windows AppData folders.

The bundled runtime includes GTK4, libadwaita, Python, PyGObject and the
official CEF off-screen runtime used by the browser panel.  Do not move
individual files out of this folder.
"@
    $readmeContent | Set-Content -LiteralPath (Join-Path $Stage 'README.txt') -Encoding UTF8

    if ($Tests) {
        Write-Step 'Running Windows unit tests'
        Push-Location $Source
        $testOut = Join-Path $Work 'tests.stdout.log'
        $testErr = Join-Path $Work 'tests.stderr.log'
        try {
            $env:PYTHONDONTWRITEBYTECODE = '1'
            $env:PYTHONPATH = "$Source;$cef2gtkSource\python"
            $env:CEF2GTK_BINDINGS = (Join-Path $cef2gtkSource 'python')
            $env:WEBSTUDIO_CEF2GTK_DIR = (Join-Path $App 'cef2gtk\runtime')
            $process = Start-Process -FilePath $Python `
                -ArgumentList @('-m', 'unittest', 'discover', '-s', 'tests', '-t', '.') `
                -NoNewWindow -Wait -PassThru `
                -RedirectStandardOutput $testOut `
                -RedirectStandardError $testErr `
                -WorkingDirectory $Source
            if (Test-Path -LiteralPath $testOut) {
                Get-Content -LiteralPath $testOut
            }
            if (Test-Path -LiteralPath $testErr) {
                Get-Content -LiteralPath $testErr
            }
            if ($process.ExitCode -ne 0) {
                throw "Tests failed with exit code $($process.ExitCode)"
            }
        } finally {
            Pop-Location
            Remove-Item Env:PYTHONDONTWRITEBYTECODE -ErrorAction SilentlyContinue
            Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
            Remove-Item Env:CEF2GTK_BINDINGS -ErrorAction SilentlyContinue
            Remove-Item Env:WEBSTUDIO_CEF2GTK_DIR -ErrorAction SilentlyContinue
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
            (Join-Path $Source 'tools\assets\webstudio.nsi')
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
    Write-Host "Windows artifacts in ${Output}:"
    $artifacts | Format-Table Name, Length
} finally {
    if ($KeepWork) {
        Write-Host ""
        Write-Host "Build tree kept: $Work"
    } else {
        Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
    }
}
