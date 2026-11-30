# Building and developing Isoxya

This document covers building release artifacts, running a development
checkout, testing, and the source layout. For using Isoxya, see
[the README](README.md) and [the platform and AI documentation](docs/README.md).

## Building releases

The release output is one directory, `dist/`, containing:

```text
Isoxya-<version>-windows-x64-setup.exe
Isoxya-<version>-windows-x64-portable.zip
Isoxya-<version>-x86_64.flatpak
Isoxya-<version>-x86_64.AppImage
SHA256SUMS
```

Build the Windows artifacts natively on Windows.  Build the Linux artifacts
on Linux.  The Linux script can then collect both sets into one directory.

### CI releases

Versions use the release date in `YY.MM.DD` form, for example `26.12.10`.
Pushing a tag such as `v26.12.10` runs `.github/workflows/release.yml`.  The
tag must match `__version__` in `isoxya/__init__.py`; the workflow builds the
Flatpak, AppImage, Windows installer and portable ZIP, writes one
`SHA256SUMS`, and publishes them as a GitHub release.  A manual workflow run
builds the same artifacts but does not publish unless it is run on a tag.

### Windows

Requirements:

- Windows 10/11 x64.
- MSYS2 at `C:\msys64` (or pass `-Msys2Root DIR` / set `MSYS2_ROOT`).
- The UCRT64 GTK4/PyGObject/NSIS packages.  In an MSYS2 UCRT64 shell:

```sh
pacman -S --needed \
  mingw-w64-ucrt-x86_64-python \
  mingw-w64-ucrt-x86_64-python-gobject \
  mingw-w64-ucrt-x86_64-gtk4 \
  mingw-w64-ucrt-x86_64-libadwaita \
  mingw-w64-ucrt-x86_64-adwaita-icon-theme \
  mingw-w64-ucrt-x86_64-gdk-pixbuf2 \
  mingw-w64-ucrt-x86_64-librsvg \
  mingw-w64-ucrt-x86_64-shared-mime-info \
  mingw-w64-ucrt-x86_64-hicolor-icon-theme \
  mingw-w64-ucrt-x86_64-nsis \
  mingw-w64-ucrt-x86_64-python-urllib3 \
  mingw-w64-ucrt-x86_64-python-pillow \
  mingw-w64-ucrt-x86_64-cantarell-fonts
```

- The CEF 134 Windows x64 minimal archive.  The build downloads the pinned
  archive automatically, or pass `-CefArchive PATH` to use a local copy.
- The cef2gtk source archive.  The build downloads the pinned commit from
  GitHub automatically, or pass `-Cef2GtkArchive PATH` to use a local copy.
- `g++` from MSYS2 UCRT64, used to compile `cef2gtk.dll` and its helper.

Run from the repository root in `cmd.exe`:

```bat
tools\build.bat
```

Useful options:

```bat
tools\build.bat -Output C:\build\dist
tools\build.bat -Msys2Root D:\msys64
tools\build.bat -CefArchive C:\path\to\cef_binary.tar.bz2
tools\build.bat -Cef2GtkArchive C:\path\to\cef2gtk.tar.gz
tools\build.bat -SkipInstaller
tools\build.bat -SkipPortable
tools\build.bat -Tests
tools\build.bat -KeepWork
```

The script stages the runtime in `%TEMP%`, removes it on exit, and writes the
installer, portable ZIP and `SHA256SUMS` to `dist\`.  The cef2gtk source is
fetched from GitHub at a pinned commit, so no local cef2gtk checkout is needed.

For Python-only development on an existing checkout, install the binding
separately:

```sh
python -m pip install "git+https://github.com/Isoxya/cef2gtk.git#subdirectory=python"
```

### Linux

Requirements:

- `flatpak` and `flatpak-builder`.
- `org.gnome.Platform//51` and `org.gnome.Sdk//51` from Flathub.
- `appimagetool` (preferred) or `linuxdeploy`.  The AppImage stage copies the
  complete GNOME runtime into the AppDir, so it does not need linuxdeploy's
  dependency-deployment pass.

The Flatpak build vendors the pinned Python dependencies and uses the GNOME
runtime's GTK and WebKitGTK.  It does not download or bundle CEF.

Build both Linux artifacts (Windows is skipped by default):

```sh
tools/build-release.sh
```

#### Fedora container

Flatpak-builder needs a nested mount namespace.  In a rootless Podman
container that means running the build container with `--privileged`:

```sh
podman run --rm -it --privileged \
  -v "$PWD:/work:Z" -w /work \
  registry.fedoraproject.org/fedora-toolbox:45 bash

dnf install -y flatpak flatpak-builder python3 which tar gzip
flatpak remote-add --if-not-exists flathub \
  https://flathub.org/repo/flathub.flatpakrepo
flatpak install -y --noninteractive flathub \
  org.gnome.Platform//51 org.gnome.Sdk//51

curl -fL -o /usr/local/bin/appimagetool \
  https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
chmod +x /usr/local/bin/appimagetool

APPIMAGE_EXTRACT_AND_RUN=1 tools/build-release.sh
```

`APPIMAGE_EXTRACT_AND_RUN=1` lets appimagetool run without FUSE in the
container.  The same environment variable is needed if the host cannot mount
AppImages.

Collect artifacts built on Windows too (copy the Windows `dist\` folder to the
Linux machine first):

```sh
tools/build-release.sh --windows-artifacts /path/to/windows/dist
```

Other options:

```sh
tools/build-release.sh --only flatpak
tools/build-release.sh --only appimage
tools/build-release.sh --output /tmp/isoxya-dist
tools/build-release.sh --keep-work
```

The script builds from a throw-away source snapshot, keeps Flatpak state in its
work directory, stages artifacts first, and removes the work directory on
success or failure.

### Packaging notes


- The AppImage is assembled from the GNOME Flatpak runtime plus the app's
  Flatpak build tree.  It is self-contained, but larger than an AppImage built
  against host libraries.
- The Windows portable ZIP bundles the UCRT64 GTK/Python runtime and the CEF
  off-screen runtime.  No separate browser runtime installation is needed.
- A portable build stores settings, profiles, cache and CEF data in the
  `portable/` folder beside the launcher.  The installer does not ship
  `portable.flag`, so installed copies use normal Windows AppData folders.
- The installer registers `.isy` files for the current user.  Opening a
  project file launches the editor and loads that project.  If Isoxya is
  already running, the second process forwards the file through a local named
  pipe and exits, so only one editor window opens.  Uninstalling removes only
  the file type and ProgID values that Isoxya added.
- The Windows browser is CEF in off-screen rendering mode.  It does not use a
  child HWND, so GTK owns clipping, stacking, overview and window handling.
- Linux uses WebKitGTK 6.0 for the embedded browser.  Isoxya does not offer
  a CEF backend on Linux; the `cef2gtk` library retains its own Linux support
  for other applications.
- Wine is only for the GTK core, build tooling and mocked tests.  CEF browser
  behavior must be tested on Windows.  Native Windows builds should use
  `tools/build.bat`.


## Development checkout

On Linux, install the distribution packages for GTK4, libadwaita, PyGObject,
and WebKitGTK 6.0, then run from the repository root:

```sh
git clone https://github.com/Isoxya/desktop.git
cd isoxya
python3 -m isoxya.main
```

## Linux development notes


- A GNOME Builder staging run can print
  `flatpak-spawn --sandbox is not usable. Sandboxed processes will be spawned
  without a sandbox.`  Builder runs the app on the SDK runtime, and the host
  Flatpak installation must also have that SDK for WebKit's sandbox probe to
  succeed.  WebKit then falls back to the outer Flatpak sandbox.  An installed
  Flatpak uses the Platform runtime and does not print this warning.
- If a file selected through the portal is reported as missing during a
  Builder staging run, check the host Flatpak overrides.  A global
  `filesystems=host` entry, or a per-app `filesystems=home` entry, makes the
  document portal return the original host path instead of a document path.
  The staging sandbox only mounts the paths in its run configuration, so it
  cannot read that host path.  Remove the conflicting override for the test,
  or add the same `--filesystem=...` option to the staging run.  Isoxya
  already retries document paths and rewrites them between
  `$XDG_RUNTIME_DIR/doc`, `/run/flatpak/doc`, and `by-app/<app-id>`.


## Testing

The test suite is headless by default. GTK and WebKit tests are skipped when
the desktop stack is unavailable:

```sh
python3 -m unittest
```

On a headless Linux machine, opt into the GTK tests and run them under Xvfb:

```sh
ISOXYA_GTK_TESTS=1 xvfb-run -a python3 -m unittest
```

## Source layout

```text
isoxya/
├── actions/        action catalog, runtime interpreter, browser actions
├── ai/             provider adapters, streaming, agent tools
├── browser/        embedded browser, profiles, recorder, CEF/WebKit drivers
├── graph/          flow graph model, ports, wiring, layout
├── project/        .isy archive, schema, persistence
├── projects/       project manager, import/export, recent projects
├── runs/           concurrent run registry and run notices
├── settings/       preferences, AI and browser settings
├── ui/             GTK shell, panels, dialogs, file pickers
└── variables/      typed values, file blobs, references, reconciliation
```

The project format is intentionally simple: a zip archive with `project.json`
at the root and immutable file values under `files/<sha256>`. See
[the architecture decisions](docs/adr.md) for the reasoning behind the archive
format, safe expressions, subflows, concurrent runs, secret storage, and the
Linux browser decision.

## Contributing

Issues and pull requests are welcome. Before opening a change:

1. Keep platform-specific behavior in its platform layer. Linux uses
   WebKitGTK; Windows uses CEF.
2. Add or update a headless test for behavior that does not need a display.
3. Run the relevant tests, and check the
   [architecture notes](docs/adr.md) before changing the project format,
   execution model, or graph wiring.
