# -*- coding: utf-8 -*-
import os

DEFAULT_VARIABLES = {
    "status": "active", 
    "count": 10, 
    "is_logged_in": True,
    "target_url": "https://duckduckgo.com",
    "tags": ["web", "automation", "test"],
    "user_profile": {"name": "Alice", "role": "admin"}
}

DEFAULT_WEBDRIVER_CONFIG = {
    "browser": "Chrome",
    "browser_type": "system",
    "browser_app_id": "com.google.Chrome",
    "browser_exec": "google-chrome",
    "profile": "Default",
    "default_selector": "XPath"
}

DEFAULT_STATE_FILE_PATH = os.path.expanduser("~/.config/webstudio/projects/default_project.webstudio")
