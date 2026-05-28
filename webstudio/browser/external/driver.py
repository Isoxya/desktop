# -*- coding: utf-8 -*-
import os
import re
import subprocess
import traceback
from webstudio.utils.host import create_host_browser_wrapper, find_executable

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service as ChromeService
    from selenium.webdriver.firefox.service import Service as FirefoxService
    HAS_SELENIUM = True
except ImportError:
    HAS_SELENIUM = False


def _binary_version(binary, timeout=20):
    """Run ``binary --version`` and return its output, or ``None``.

    Chrome, Chromium, Firefox and the drivers all answer ``--version`` with a
    single line.  A browser that cannot be run (a broken wrapper, a sandbox
    that refuses to start it) returns ``None`` rather than raising: it only
    makes the version unknown, which the caller handles.
    """
    if not binary:
        return None
    try:
        result = subprocess.run(
            [binary, "--version"],
            capture_output=True, text=True, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (result.stdout or result.stderr or "").strip()


def _major_version(text):
    """``"ChromeDriver 114.0.5735.90"`` -> ``114``; ``None`` when unreadable."""
    match = re.search(r"(\d+)\.", text or "")
    return int(match.group(1)) if match else None


def _chromedriver_major(driver_path):
    return _major_version(_binary_version(driver_path))


def _driver_resolution_failed(exc):
    """Whether Selenium Manager failed to *find* a driver (offline, no cache).

    A failure to start the browser is a different problem and must be
    reported as it is, not retried with a driver that cannot help.
    """
    message = str(exc).lower()
    return ("unable to obtain driver" in message
            or "no such driver" in message)


def _start_chrome(options, driver_path, browser_binary):
    """Start Chrome with a driver that is known to match it.

    A ChromeDriver is built for one Chrome major version and refuses any
    other with "This version of ChromeDriver only supports Chrome version N".
    No ChromeDriver is shipped with the app anymore; one found on PATH is used
    only when its version matches the browser, and otherwise Selenium Manager
    resolves (and caches) the right one.  If the manager cannot do that -- an
    offline machine, for example -- the driver from PATH is tried anyway, so
    an old Chrome can still work.
    """
    driver_major = _chromedriver_major(driver_path) if driver_path else None
    browser_major = _major_version(_binary_version(browser_binary))
    matched = (driver_path is not None and driver_major is not None
               and browser_major is not None
               and driver_major == browser_major)
    if matched:
        return webdriver.Chrome(
            service=ChromeService(executable_path=driver_path),
            options=options)
    if driver_path is None:
        return webdriver.Chrome(options=options)
    if driver_major is not None and browser_major is not None:
        print(f"Ignoring chromedriver {driver_major} for Chrome "
              f"{browser_major}; asking Selenium Manager for a match.")
    else:
        print("Could not verify the installed chromedriver against the "
              "browser; asking Selenium Manager for a match.")
    try:
        return webdriver.Chrome(options=options)
    except Exception as exc:
        if not _driver_resolution_failed(exc):
            raise
        print(f"Selenium Manager could not obtain a matching driver ({exc}); "
              f"retrying with the installed chromedriver.")
        return webdriver.Chrome(
            service=ChromeService(executable_path=driver_path),
            options=options)


def _remove_profile_locks(root, profile_directory=None, include_root=True):
    """Drop stale browser lock files so a profile copy can start cleanly.

    Chrome locks live both in the user-data-dir root (Singleton*) and inside
    the profile sub-directory; Firefox keeps them directly in the profile
    directory, which is the root itself.
    """
    bases = []
    if profile_directory:
        if include_root:
            bases.append(root)
        bases.append(os.path.join(root, profile_directory))
    else:
        bases.append(root)
    for base in bases:
        for lock_name in ("lock", "parent.lock", ".parentlock", "lockfile",
                          "SingletonLock", "SingletonSocket", "SingletonCookie"):
            lock_path = os.path.join(base, lock_name)
            if os.path.exists(lock_path) or os.path.islink(lock_path):
                try:
                    os.unlink(lock_path)
                except Exception:
                    pass


def init_selenium_driver(webdriver_config):
    if not HAS_SELENIUM:
        print("Error: Selenium library is not installed.")
        return None

    try:
        browser = webdriver_config.get("browser", "Chrome")
        browser_type = webdriver_config.get("browser_type", "system")
        app_id = webdriver_config.get("browser_app_id", "com.google.Chrome")
        profile = webdriver_config.get("profile", "Default")

        # Automations run on the managed .wsp copy of the profile, never on
        # the browser's own directory.  The first run against a legacy
        # configuration imports the browser's profile into the library once.
        resolved = None
        try:
            from webstudio.browser import profiles as profile_lib
            resolved = profile_lib.prepare_external_profile(
                browser, browser_type, app_id, profile)
        except Exception as exc:
            print(f"Could not prepare the browser profile copy: {exc}")

        if resolved and resolved.get("root"):
            _remove_profile_locks(
                resolved["root"], resolved.get("profile_directory"),
                include_root=not resolved.get("legacy"))

        if browser in ["Chrome", "Chromium"]:
            options = webdriver.ChromeOptions()
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")

            if resolved and resolved.get("root") and os.path.isdir(resolved["root"]):
                options.add_argument(f"--user-data-dir={resolved['root']}")
                options.add_argument(
                    f"--profile-directory={resolved.get('profile_directory') or profile}")

            if browser_type == "flatpak":
                binary_loc = create_host_browser_wrapper(app_id, ["google-chrome", "chrome", "chromium", "chromium-browser"])
            else:
                binary_loc = find_executable(["google-chrome", "chrome", "chromium", "chromium-browser"])
            
            if binary_loc:
                options.binary_location = binary_loc

            return _start_chrome(options, find_executable(["chromedriver"]),
                                 binary_loc)

        elif browser == "Firefox":
            options = webdriver.FirefoxOptions()
            options.set_preference("intl.accept_languages", "en-US,en")

            if resolved and resolved.get("root") and os.path.isdir(resolved["root"]):
                final_profile_path = resolved["root"]
                # A legacy fallback can point inside .var/app; flatpak
                # Firefox sees that tree at /var/app.  Managed copies live in
                # the WebStudio config directory, which the sandbox can
                # access directly.
                if browser_type == "flatpak" and ".var/app/" in final_profile_path:
                    rel_suffix = final_profile_path.split(f".var/app/{app_id}/")[-1]
                    container_base = f"/var/app/{app_id}"
                    if os.path.exists(container_base):
                        final_profile_path = os.path.join(container_base, rel_suffix)

                options.profile = final_profile_path

            if browser_type == "flatpak":
                binary_loc = create_host_browser_wrapper(app_id, ["firefox", "firefox-esr"])
            else:
                binary_loc = find_executable(["firefox", "firefox-esr"])

            if binary_loc:
                options.binary_location = binary_loc

            custom_tmp = os.path.expanduser("~/.config/webstudio/tmp")
            os.makedirs(custom_tmp, exist_ok=True)
            os.environ["TMPDIR"] = custom_tmp

            driver_path = find_executable(["geckodriver"])
            if driver_path:
                service = FirefoxService(executable_path=driver_path)
                return webdriver.Firefox(service=service, options=options)
            else:
                return webdriver.Firefox(options=options)

    except Exception:
        print("=== SELENIUM DRIVER INITIALIZATION EXCEPTION ===")
        traceback.print_exc()
        print("================================================")
        return None

    return None
