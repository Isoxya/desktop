# -*- coding: utf-8 -*-
import os
import json
import copy

def save_app_state(state_file_path, actions, variables, webdriver_config):
    try:
        os.makedirs(os.path.dirname(state_file_path), exist_ok=True)
        state_data = {
            "actions": actions,
            "variables": variables,
            "webdriver_config": webdriver_config
        }
        with open(state_file_path, "w", encoding="utf-8") as f:
            json.dump(state_data, f, indent=4)
    except Exception as e:
        print(f"Error saving app state: {e}")

def load_app_state(state_file_path, default_variables, default_webdriver_config):
    actions = []
    variables = dict(default_variables)
    webdriver_config = dict(default_webdriver_config)

    if os.path.exists(state_file_path):
        try:
            with open(state_file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                actions = data.get("actions", [])
                variables = data.get("variables", dict(default_variables))
                webdriver_config = data.get("webdriver_config", dict(default_webdriver_config))
        except Exception as e:
            print(f"Error loading app state: {e}")
            
    return actions, variables, webdriver_config
