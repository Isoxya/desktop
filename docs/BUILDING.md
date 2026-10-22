# Building WebStudio releases

The release output is one directory, `dist/`, containing:

```text
WebStudio-<version>-windows-x64-setup.exe
WebStudio-<version>-windows-x64-portable.zip
WebStudio-<version>-x86_64.flatpak
WebStudio-<version>-x86_64.AppImage
SHA256SUMS
```

Build the Windows artifacts natively on Windows.  Build the Linux artifacts
on Linux.  The Linux script can then collect both sets into one directory.

## Windows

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

- The Microsoft Edge WebView2 Evergreen Runtime on the test machine.
- `WebView2Loader.dll` is downloaded automatically from the pinned
  `Microsoft.Web.WebView2` NuGet package, or pass `-WebView2Loader PATH`.

Run from the repository root in `cmd.exe`:

```bat
tools\windows\build.bat
```

Useful options:

```bat
tools\windows\build.bat -Output C:\build\dist
tools\windows\build.bat -Msys2Root D:\msys64
tools\windows\build.bat -WebView2Loader C:\path\to\WebView2Loader.dll
tools\windows\build.bat -WebView2Bootstrapper C:\path\to\MicrosoftEdgeWebView2Setup.exe
tools\windows\build.bat -SkipInstaller
tools\windows\build.bat -SkipPortable
tools\windows\build.bat -Tests
tools\windows\build.bat -KeepWork
```

The script stages the runtime in `%TEMP%`, removes it on exit, and writes the
installer, portable ZIP and `SHA256SUMS` to `dist\`.

## Linux

Requirements:

- `flatpak` and `flatpak-builder`.
- `org.gnome.Platform//51` and `org.gnome.Sdk//51` from Flathub.
- `appimagetool` (preferred) or `linuxdeploy`.  The AppImage stage copies the
  complete GNOME runtime into the AppDir, so it does not need linuxdeploy's
  dependency-deployment pass.

Build both Linux artifacts (Windows is skipped by default):

```sh
tools/build-release.sh
```

### Fedora container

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
tools/build-release.sh --output /tmp/webstudio-dist
tools/build-release.sh --keep-work
tools/build-release.sh --with-wine   # Linux Wine fallback for Windows artifacts
```

The script builds from a throw-away source snapshot, keeps Flatpak state in its
work directory, stages artifacts first, and removes the work directory on
success or failure.

## Notes

- The AppImage is assembled from the GNOME Flatpak runtime plus the app's
  Flatpak build tree.  It is self-contained, but larger than an AppImage built
  against host libraries.
- The Windows portable ZIP bundles the UCRT64 GTK/Python runtime.  WebView2
  itself is the installed Evergreen runtime; only `WebView2Loader.dll` is
  bundled.
- A portable build stores settings, profiles, cache and WebView2 data in the
  `portable/` folder beside the launcher.  The installer does not ship
  `portable.flag`, so installed copies use normal Windows AppData folders.
- The installer registers `.webstudio` files for the current user.  Opening a
  project file launches the editor and loads that project.  If WebStudio is
  already running, the second process forwards the file through a local named
  pipe and exits, so only one editor window opens.  Uninstalling removes only
  the file type and ProgID values that WebStudio added.
- The installer checks for the Evergreen WebView2 Runtime.  If it is missing
  and `MicrosoftEdgeWebView2Setup.exe` was bundled with
  `-WebView2Bootstrapper` (or `--webview2-bootstrapper` for the Wine fallback),
  it runs that bootstrapper silently; otherwise it offers Microsoft's download
  page.
- The Wine path in `tools/windows/build.sh` is kept as a fallback for Linux
  CI.  Native Windows builds should use `tools/windows/build.bat`.
