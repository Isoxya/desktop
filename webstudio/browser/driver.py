# -*- coding: utf-8 -*-
import os
import traceback
import subprocess
from webstudio.utils.helpers import find_executable, create_host_browser_wrapper

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service as ChromeService
    from selenium.webdriver.firefox.service import Service as FirefoxService
    HAS_SELENIUM = True
except ImportError:
    HAS_SELENIUM = False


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

            driver_path = find_executable(["chromedriver"])
            if driver_path:
                service = ChromeService(executable_path=driver_path)
                return webdriver.Chrome(service=service, options=options)
            else:
                return webdriver.Chrome(options=options)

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

    except Exception as e:
        print("=== SELENIUM DRIVER INITIALIZATION EXCEPTION ===")
        traceback.print_exc()
        print("================================================")
        return None

    return None
