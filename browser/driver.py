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

def init_selenium_driver(webdriver_config):
    if not HAS_SELENIUM:
        print("Error: Selenium library is not installed.")
        return None

    try:
        browser = webdriver_config.get("browser", "Chrome")
        browser_type = webdriver_config.get("browser_type", "system")
        app_id = webdriver_config.get("browser_app_id", "com.google.Chrome")
        profile = webdriver_config.get("profile", "Default")

        real_home = os.environ.get("HOME", os.path.expanduser("~"))
        user_name = os.environ.get("USER") or os.environ.get("LOGNAME") or "user"
        candidate_homes = [real_home, f"/home/{user_name}", f"/var/home/{user_name}", f"/run/host/home/{user_name}"]

        target_profile_dir = None
        if browser_type == "flatpak":
            flatpak_home_rel = f".var/app/{app_id}"
            for h_dir in candidate_homes:
                base_app_dir = os.path.join(h_dir, flatpak_home_rel)
                if browser in ["Chrome", "Chromium"]:
                    conf_sub = "config/google-chrome" if browser == "Chrome" else "config/chromium"
                    p_dir = os.path.join(base_app_dir, conf_sub, profile)
                    if os.path.isdir(p_dir):
                        target_profile_dir = p_dir
                        break
                elif browser == "Firefox":
                    f_dir = os.path.join(base_app_dir, ".mozilla/firefox")
                    p_dir = os.path.join(f_dir, profile)
                    if os.path.isdir(p_dir):
                        target_profile_dir = p_dir
                        break
        else:
            if browser in ["Chrome", "Chromium"]:
                sub = "google-chrome" if browser == "Chrome" else "chromium"
                for h_dir in candidate_homes:
                    p_dir = os.path.join(h_dir, f".config/{sub}", profile)
                    if os.path.isdir(p_dir):
                        target_profile_dir = p_dir
                        break
            elif browser == "Firefox":
                for h_dir in candidate_homes:
                    f_dir = os.path.join(h_dir, ".mozilla/firefox")
                    p_dir = os.path.join(f_dir, profile)
                    if os.path.isdir(p_dir):
                        target_profile_dir = p_dir
                        break

        if target_profile_dir and os.path.isdir(target_profile_dir):
            for lock_name in ["lock", "parent.lock", "lockfile", "SingletonLock", "SingletonSocket", "SingletonCookie"]:
                lock_path = os.path.join(target_profile_dir, lock_name)
                if os.path.exists(lock_path) or os.path.islink(lock_path):
                    try:
                        os.unlink(lock_path)
                    except Exception:
                        pass

        if browser in ["Chrome", "Chromium"]:
            options = webdriver.ChromeOptions()
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")

            if target_profile_dir and os.path.isdir(target_profile_dir):
                parent_data_dir = os.path.dirname(target_profile_dir)
                options.add_argument(f"--user-data-dir={parent_data_dir}")
                options.add_argument(f"--profile-directory={profile}")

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

            if target_profile_dir and os.path.isdir(target_profile_dir):
                final_profile_path = target_profile_dir
                if browser_type == "flatpak":
                    rel_suffix = target_profile_dir.split(f".var/app/{app_id}/")[-1]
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
