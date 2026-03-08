# -*- coding: utf-8 -*-
import os
import sys
import json
import time
import re
import subprocess
import urllib.request
import urllib.error
import urllib.parse
import datetime
import hashlib
import random
import pathlib
import glob
import shutil
import queue

from webstudio.browser.driver import init_selenium_driver

try:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.support.ui import WebDriverWait, Select
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.common.action_chains import ActionChains
    HAS_SELENIUM = True
except ImportError:
    HAS_SELENIUM = False

def get_selenium_locator(by_str, value):
    mapping = {
        "CSS Selector": By.CSS_SELECTOR,
        "XPath": By.XPATH,
        "ID": By.ID,
        "Class Name": By.CLASS_NAME,
        "Name": By.NAME,
        "Tag Name": By.TAG_NAME,
        "Link Text": By.LINK_TEXT,
        "Partial Link Text": By.PARTIAL_LINK_TEXT
    }
    return (mapping.get(by_str, By.XPATH), value)

def log_verbose(parent_window, msg):
    """Log message only if verbose logging is enabled in settings or if it's an error."""
    config = getattr(parent_window, "webdriver_config", {})
    if config.get("verbose_logging", False) or "ERROR" in msg:
        parent_window.log_message(msg)

def resolve_val(val_str, runtime_vars, parent_window=None):
    if not isinstance(val_str, str):
        return val_str
        
    clean_val = val_str.strip()
    var_expr = clean_val.lstrip("@")

    # Explicitly check for list/dict indexing: e.g. tags[1] or user_profile['role']
    if "[" in var_expr and var_expr.endswith("]"):
        vname = var_expr.split("[", 1)[0].strip()
        sub_accessor = var_expr[len(vname):]
        
        if vname in runtime_vars:
            try:
                base_obj = runtime_vars[vname]
                resolved = eval(f"base_obj{sub_accessor}", {"__builtins__": {}}, {"base_obj": base_obj})
                if parent_window:
                    log_verbose(parent_window, f"[VERBOSE RESOLVE] Lookup subscript '{val_str}' (base: @{vname}, accessor: {sub_accessor}) -> Value: {repr(resolved)} [Type: {type(resolved).__name__}]")
                return resolved
            except Exception as e:
                if parent_window:
                    log_verbose(parent_window, f"[VERBOSE RESOLVE ERROR] Failed to evaluate subscript '{val_str}': {e}")
                return val_str
    
    # Direct variable lookup (e.g. @count or count)
    if var_expr in runtime_vars:
        resolved = runtime_vars[var_expr]
        if parent_window:
            log_verbose(parent_window, f"[VERBOSE RESOLVE] Lookup variable '@{var_expr}' -> Value: {repr(resolved)} [Type: {type(resolved).__name__}]")
        return resolved
            
    # Handle quoted literal strings on right-hand side
    if (val_str.startswith("'") and val_str.endswith("'")) or (val_str.startswith('"') and val_str.endswith('"')):
        lit_val = val_str[1:-1]
        if parent_window:
            log_verbose(parent_window, f"[VERBOSE RESOLVE] Literal string '{val_str}' -> Value: {repr(lit_val)}")
        return lit_val
            
    if parent_window:
        log_verbose(parent_window, f"[VERBOSE RESOLVE] Unresolved literal/value '{val_str}'")
    return val_str

def execute_actions(parent_window, actions_list, runtime_vars, driver=None):
    i = 0
    while i < len(actions_list):
        if parent_window.check_pause_and_stop():
            log_verbose(parent_window, "[VERBOSE] Execution paused or stopped by user.")
            return driver, False

        action = actions_list[i]
        name = action["name"]
        parent_window.ui_queue.put(("highlight", action))
        log_verbose(parent_window, f"[VERBOSE] >>> Starting Action [{i+1}/{len(actions_list)}]: '{name}' | Details: {action}")

        try:
            if name == "Comment / Note":
                log_verbose(parent_window, f"[VERBOSE] Comment: {action.get('param', '')}")

            elif name == "Open URL":
                url = resolve_val(action.get("param", ""), runtime_vars, parent_window)
                log_verbose(parent_window, f"[VERBOSE] Resolved URL: {url}")
                if not driver:
                    log_verbose(parent_window, "[VERBOSE] Initializing Selenium WebDriver...")
                    driver = init_selenium_driver(parent_window.webdriver_config)
                    if not driver:
                        raise Exception("Failed to initialize Selenium WebDriver. Check browser and driver installation.")
                driver.get(str(url))
                log_verbose(parent_window, f"[VERBOSE] Successfully opened URL: {url}")

            elif name == "Go Back":
                if driver:
                    driver.back()
                    log_verbose(parent_window, "[VERBOSE] Executed browser back.")

            elif name == "Go Forward":
                if driver:
                    driver.forward()
                    log_verbose(parent_window, "[VERBOSE] Executed browser forward.")

            elif name == "Refresh Page":
                if driver:
                    driver.refresh()
                    log_verbose(parent_window, "[VERBOSE] Refreshed browser page.")

            elif name == "Close Tab":
                if driver:
                    driver.close()
                    log_verbose(parent_window, "[VERBOSE] Closed current browser tab.")

            elif name == "Close Browser":
                if driver:
                    driver.quit()
                    driver = None
                    log_verbose(parent_window, "[VERBOSE] Closed browser session completely.")

            elif name == "Wait":
                dur_raw = action.get("param", "1")
                dur = float(resolve_val(dur_raw, runtime_vars, parent_window))
                log_verbose(parent_window, f"[VERBOSE] Waiting for {dur} seconds (raw param: {dur_raw})...")
                time.sleep(dur)
                log_verbose(parent_window, "[VERBOSE] Wait complete.")

            elif name == "Set Variable":
                param = action.get("param", "")
                log_verbose(parent_window, f"[VERBOSE] Setting variable with assignment string: '{param}'")
                if "=" in param:
                    parts = [p.strip() for p in param.split("=", 1)]
                    vname = parts[0]
                    vval_raw = resolve_val(parts[1], runtime_vars, parent_window)
                    
                    if isinstance(vval_raw, str):
                        if vval_raw.lower() == "true":
                            vval = True
                        elif vval_raw.lower() == "false":
                            vval = False
                        else:
                            try:
                                if "." in vval_raw:
                                    vval = float(vval_raw)
                                else:
                                    vval = int(vval_raw)
                            except ValueError:
                                vval = vval_raw
                    else:
                        vval = vval_raw

                    runtime_vars[vname] = vval
                    parent_window.ui_queue.put(("vars_updated", None))
                    log_verbose(parent_window, f"[VERBOSE] Variable set successfully -> @{vname} = {vval} (Type: {type(vval).__name__})")

            elif name == "Delete Variable":
                vname = resolve_val(action.get("param", ""), runtime_vars, parent_window).lstrip("@")
                log_verbose(parent_window, f"[VERBOSE] Deleting variable '@{vname}'")
                if vname in runtime_vars:
                    del runtime_vars[vname]
                    parent_window.ui_queue.put(("vars_updated", None))
                    log_verbose(parent_window, f"[VERBOSE] Variable '@{vname}' deleted.")

            elif name == "Math Operation":
                param = action.get("param", "")
                log_verbose(parent_window, f"[VERBOSE] Evaluating Math Expression: '{param}'")
                if "=" in param:
                    parts = [p.strip() for p in param.split("=", 1)]
                    tvar = parts[0].lstrip("@")
                    expr = parts[1]
                    
                    matched_op = None
                    for op in ["+", "-", "*"]:
                        if f" {op} " in expr:
                            matched_op = op
                            sub = [x.strip() for x in expr.split(op, 1)]
                            break
                    
                    if matched_op:
                        val1_raw = resolve_val(sub[0], runtime_vars, parent_window)
                        val2_raw = resolve_val(sub[1], runtime_vars, parent_window)
                        
                        def to_num(x):
                            try:
                                return float(x) if "." in str(x) else int(x)
                            except ValueError:
                                return str(x)

                        v1 = to_num(val1_raw)
                        v2 = to_num(val2_raw)

                        if matched_op == "+":
                            res = v1 + v2 if type(v1) == type(v2) else str(v1) + str(v2)
                        elif matched_op == "-":
                            res = v1 - v2
                        elif matched_op == "*":
                            res = v1 * v2

                        runtime_vars[tvar] = res
                        parent_window.ui_queue.put(("vars_updated", None))
                        log_verbose(parent_window, f"[VERBOSE] Math result -> @{tvar} = {res}")

            elif name == "RegEx Match / Extract":
                pattern = str(resolve_val(action.get("param", ""), runtime_vars, parent_window))
                text_input = str(resolve_val(action.get("selector", ""), runtime_vars, parent_window))
                dest_var = action.get("attr", "regex_match")
                group_idx = int(resolve_val(action.get("extra", "1"), runtime_vars, parent_window))
                log_verbose(parent_window, f"[VERBOSE] Running RegEx pattern '{pattern}' on text '{text_input}'")

                match = re.search(pattern, text_input)
                if match:
                    res = match.group(group_idx) if group_idx < len(match.groups()) + 1 else match.group(0)
                else:
                    res = ""
                runtime_vars[dest_var] = res
                parent_window.ui_queue.put(("vars_updated", None))
                log_verbose(parent_window, f"[VERBOSE] RegEx extracted -> @{dest_var} = '{res}'")

            elif name == "Get List Item by Index":
                lst_var = resolve_val(action.get("param", ""), runtime_vars, parent_window)
                idx_val = int(resolve_val(action.get("selector", "0"), runtime_vars, parent_window))
                dest_var = action.get("attr", "list_item")
                
                lst_obj = runtime_vars.get(str(lst_var).lstrip("@"), [])
                log_verbose(parent_window, f"[VERBOSE] Getting list item from @{lst_var} at index {idx_val}. List object: {lst_obj}")
                if isinstance(lst_obj, list) and -len(lst_obj) <= idx_val < len(lst_obj):
                    runtime_vars[dest_var] = lst_obj[idx_val]
                    parent_window.ui_queue.put(("vars_updated", None))
                    log_verbose(parent_window, f"[VERBOSE] Got list item -> @{dest_var} = {lst_obj[idx_val]}")

            elif name == "Get Folder Item by Index":
                folder_var = resolve_val(action.get("param", ""), runtime_vars, parent_window)
                sort_by = action.get("by", "Name")
                order_mode = action.get("extra", "Ascending (Not Reversed)")
                idx_val = int(resolve_val(action.get("selector", "0"), runtime_vars, parent_window))
                dest_var = action.get("attr", "folder_item")

                folder_path = str(folder_var).lstrip("@")
                resolved_folder_path = resolve_val(folder_var, runtime_vars, parent_window)
                if not isinstance(resolved_folder_path, str) or not os.path.exists(resolved_folder_path) or not os.path.isdir(resolved_folder_path):
                    if folder_path in runtime_vars:
                        resolved_folder_path = runtime_vars[folder_path]

                log_verbose(parent_window, f"[VERBOSE] Getting folder item from path: '{resolved_folder_path}', sorted by {sort_by}, order: {order_mode}, index: {idx_val}")

                if isinstance(resolved_folder_path, str) and os.path.exists(resolved_folder_path) and os.path.isdir(resolved_folder_path):
                    try:
                        entries = sorted(os.listdir(resolved_folder_path))
                        full_paths = [os.path.join(resolved_folder_path, e) for e in entries]

                        reverse_sort = "Descending" in order_mode

                        if sort_by == "Size":
                            full_paths.sort(key=lambda x: os.path.getsize(x) if os.path.isfile(x) else 0, reverse=reverse_sort)
                        elif sort_by == "Modification Time":
                            full_paths.sort(key=lambda x: os.path.getmtime(x), reverse=reverse_sort)
                        else:  # Name
                            full_paths.sort(key=lambda x: os.path.basename(x).lower(), reverse=reverse_sort)

                        if -len(full_paths) <= idx_val < len(full_paths):
                            runtime_vars[dest_var] = full_paths[idx_val]
                            parent_window.ui_queue.put(("vars_updated", None))
                            log_verbose(parent_window, f"[VERBOSE] Got folder item -> @{dest_var} = {full_paths[idx_val]}")
                        else:
                            log_verbose(parent_window, f"[VERBOSE ERROR] Index {idx_val} out of range for folder contents (length: {len(full_paths)})")
                    except Exception as ex:
                        log_verbose(parent_window, f"[VERBOSE ERROR] Failed to read folder contents: {ex}")
                else:
                    log_verbose(parent_window, f"[VERBOSE ERROR] Path '{resolved_folder_path}' is not a valid directory.")

            elif name == "Get Dictionary Item":
                dict_var = resolve_val(action.get("param", ""), runtime_vars, parent_window)
                key_val = str(resolve_val(action.get("selector", ""), runtime_vars, parent_window))
                dest_var = action.get("attr", "dict_val")
                
                dict_obj = runtime_vars.get(str(dict_var).lstrip("@"), {})
                log_verbose(parent_window, f"[VERBOSE] Getting dict item from @{dict_var} with key '{key_val}'. Dict object: {dict_obj}")
                if isinstance(dict_obj, dict) and key_val in dict_obj:
                    runtime_vars[dest_var] = dict_obj[key_val]
                    parent_window.ui_queue.put(("vars_updated", None))
                    log_verbose(parent_window, f"[VERBOSE] Got dict item -> @{dest_var} = {dict_obj[key_val]}")

            elif name == "Update List Item by Index":
                lst_var = resolve_val(action.get("param", ""), runtime_vars, parent_window)
                idx_val = int(resolve_val(action.get("selector", "0"), runtime_vars, parent_window))
                new_val = resolve_val(action.get("extra", ""), runtime_vars, parent_window)
                
                lst_obj = runtime_vars.get(str(lst_var).lstrip("@"), [])
                if isinstance(lst_obj, list) and -len(lst_obj) <= idx_val < len(lst_obj):
                    lst_obj[idx_val] = new_val
                    parent_window.ui_queue.put(("vars_updated", None))
                    log_verbose(parent_window, f"[VERBOSE] Updated list index {idx_val} to {new_val}")

            elif name == "Update Dictionary Item":
                dict_var = resolve_val(action.get("param", ""), runtime_vars, parent_window)
                key_val = str(resolve_val(action.get("selector", ""), runtime_vars, parent_window))
                new_val = resolve_val(action.get("extra", ""), runtime_vars, parent_window)
                
                dict_obj = runtime_vars.get(str(dict_var).lstrip("@"), {})
                if isinstance(dict_obj, dict):
                    dict_obj[key_val] = new_val
                    parent_window.ui_queue.put(("vars_updated", None))
                    log_verbose(parent_window, f"[VERBOSE] Updated dict key '{key_val}' to {new_val}")

            elif name == "Save Dictionary as JSON":
                dict_var = resolve_val(action.get("param", ""), runtime_vars, parent_window)
                file_path = str(resolve_val(action.get("extra", "data.json"), runtime_vars, parent_window))
                
                obj = runtime_vars.get(str(dict_var).lstrip("@"), {})
                with open(file_path, "w", encoding="utf-8") as f:
                    json.dump(obj, f, indent=4)
                log_verbose(parent_window, f"[VERBOSE] Saved dictionary to JSON file: {file_path}")

            elif name == "Run Python Code":
                code_snippet = action.get("param", "")
                log_verbose(parent_window, f"[VERBOSE] Running Python Code Snippet:\n{code_snippet}")
                local_scope = {"variables": runtime_vars, "driver": driver}
                exec(code_snippet, {"__builtins__": __builtins__}, local_scope)
                parent_window.ui_queue.put(("vars_updated", None))
                log_verbose(parent_window, "[VERBOSE] Python execution finished.")

            elif name == "Execute JavaScript":
                js_snippet = action.get("param", "")
                log_verbose(parent_window, f"[VERBOSE] Executing JS: {js_snippet}")
                if driver:
                    res_js = driver.execute_script(js_snippet)
                    log_verbose(parent_window, f"[VERBOSE] JS execution result: {res_js}")

            elif name == "Run Shell Command / Script":
                cmd = resolve_val(action.get("param", ""), runtime_vars, parent_window)
                dest_var = action.get("attr", "shell_output")
                log_verbose(parent_window, f"[VERBOSE] Running shell command: {cmd}")
                res = subprocess.run(cmd, shell=True, capture_output=True, text=True)
                runtime_vars[dest_var] = res.stdout.strip()
                parent_window.ui_queue.put(("vars_updated", None))
                log_verbose(parent_window, f"[VERBOSE] Shell command output saved to @{dest_var}")

            elif name == "User Prompt / Ask for User Input":
                title = action.get("param", "Input Required")
                dest_var = action.get("attr", "user_input")
                
                prompt_q = queue.Queue()
                def on_input_submitted(val):
                    prompt_q.put(val)

                parent_window.ui_queue.put(("user_prompt", (title, title, on_input_submitted)))
                user_val = prompt_q.get()
                runtime_vars[dest_var] = user_val
                parent_window.ui_queue.put(("vars_updated", None))
                log_verbose(parent_window, f"[VERBOSE] User input received for @{dest_var}")

            elif name == "API Call":
                method = action.get("by", "GET")
                url = str(resolve_val(action.get("param", ""), runtime_vars, parent_window))
                dest_var = action.get("attr", "api_response")
                log_verbose(parent_window, f"[VERBOSE] Making API Call [{method}] to URL: {url}")
                
                req = urllib.request.Request(url, method=method)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    resp_body = resp.read().decode("utf-8")
                    try:
                        parsed_json = json.loads(resp_body)
                        runtime_vars[dest_var] = parsed_json
                    except json.JSONDecodeError:
                        runtime_vars[dest_var] = resp_body
                parent_window.ui_queue.put(("vars_updated", None))
                log_verbose(parent_window, f"[VERBOSE] API response saved to @{dest_var}")

            elif name == "If Condition":
                param = action.get("param", "")
                log_verbose(parent_window, f"[VERBOSE] Evaluating If Condition expression: '{param}'")
                matched_op = None
                for op in ["==", "!=", ">=", "<=", ">", "<"]:
                    if f" {op} " in param or param.startswith(op):
                        matched_op = op
                        parts = [p.strip() for p in param.split(op, 1)]
                        break
                
                if matched_op:
                    left_expr = parts[0].strip()
                    right_expr = parts[1].strip()

                    log_verbose(parent_window, f"[VERBOSE] Resolving Left-hand expression: '{left_expr}'")
                    val_left = resolve_val(left_expr, runtime_vars, parent_window)
                    
                    log_verbose(parent_window, f"[VERBOSE] Resolving Right-hand expression: '{right_expr}'")
                    val_right = resolve_val(right_expr, runtime_vars, parent_window)

                    if isinstance(val_left, str):
                        val_left = val_left.strip()
                    if isinstance(val_right, str):
                        val_right = val_right.strip()

                    cond_met = False
                    if matched_op == "==":
                        cond_met = (val_left == val_right)
                    elif matched_op == "!=":
                        cond_met = (val_left != val_right)
                    elif matched_op == ">":
                        cond_met = (val_left > val_right)
                    elif matched_op == "<":
                        cond_met = (val_left < val_right)
                    elif matched_op == ">=":
                        cond_met = (val_left >= val_right)
                    elif matched_op == "<=":
                        cond_met = (val_left <= val_right)

                    log_verbose(parent_window, f"[VERBOSE] Condition Evaluation: {repr(val_left)} [{type(val_left).__name__}] {matched_op} {repr(val_right)} [{type(val_right).__name__}] -> Result: {cond_met}")

                    if cond_met and action.get("children"):
                        log_verbose(parent_window, f"[VERBOSE] Condition met. Executing {len(action['children'])} child actions inside If Condition.")
                        driver, should_break = execute_actions(parent_window, action["children"], runtime_vars, driver)
                        if should_break:
                            return driver, True
                    else:
                        log_verbose(parent_window, "[VERBOSE] Condition not met or no child actions found.")

            elif name == "Repeat Loop":
                count = int(resolve_val(action.get("param", "1"), runtime_vars, parent_window))
                log_verbose(parent_window, f"[VERBOSE] Starting Repeat Loop for {count} iterations.")
                for iteration in range(count):
                    log_verbose(parent_window, f"[VERBOSE] Repeat Loop iteration {iteration + 1}/{count}")
                    if parent_window.check_pause_and_stop():
                        return driver, True
                    if action.get("children"):
                        driver, should_break = execute_actions(parent_window, action["children"], runtime_vars, driver)
                        if should_break:
                            break

            elif name == "While Loop":
                log_verbose(parent_window, "[VERBOSE] Starting While Loop evaluation.")
                while True:
                    if parent_window.check_pause_and_stop():
                        return driver, True
                    
                    param = action.get("param", "")
                    matched_op = None
                    for op in ["==", "!=", ">=", "<=", ">", "<"]:
                        if f" {op} " in param:
                            matched_op = op
                            parts = [p.strip() for p in param.split(op, 1)]
                            break
                    
                    if not matched_op:
                        break
                    
                    left_expr = parts[0].strip()
                    right_expr = parts[1].strip()

                    val_left = resolve_val(left_expr, runtime_vars, parent_window)
                    val_right = resolve_val(right_expr, runtime_vars, parent_window)

                    if isinstance(val_left, str):
                        val_left = val_left.strip()
                    if isinstance(val_right, str):
                        val_right = val_right.strip()

                    cond_met = False
                    if matched_op == "==":
                        cond_met = (val_left == val_right)
                    elif matched_op == "!=":
                        cond_met = (val_left != val_right)
                    elif matched_op == ">":
                        cond_met = (val_left > val_right)
                    elif matched_op == "<":
                        cond_met = (val_left < val_right)
                    elif matched_op == ">=":
                        cond_met = (val_left >= val_right)
                    elif matched_op == "<=":
                        cond_met = (val_left <= val_right)

                    log_verbose(parent_window, f"[VERBOSE] While Loop Condition Check: {repr(val_left)} {matched_op} {repr(val_right)} -> {cond_met}")
                    if not cond_met:
                        break

                    if action.get("children"):
                        driver, should_break = execute_actions(parent_window, action["children"], runtime_vars, driver)
                        if should_break:
                            return driver, True

            elif name == "Try / Catch":
                log_verbose(parent_window, "[VERBOSE] Entering Try / Catch block.")
                try:
                    if action.get("children"):
                        driver, should_break = execute_actions(parent_window, action["children"], runtime_vars, driver)
                        if should_break:
                            return driver, True
                except Exception as ex:
                    err_var = action.get("attr", "error_message")
                    runtime_vars[err_var] = str(ex)
                    parent_window.ui_queue.put(("vars_updated", None))
                    log_verbose(parent_window, f"[VERBOSE] Caught exception in Try/Catch: {ex}")

            elif name == "Break":
                log_verbose(parent_window, "[VERBOSE] Break executed.")
                return driver, True

            elif name == "Type Text":
                if driver:
                    by_str = action.get("by", "XPath")
                    sel = resolve_val(action.get("selector", ""), runtime_vars, parent_window)
                    text = resolve_val(action.get("extra", ""), runtime_vars, parent_window)
                    log_verbose(parent_window, f"[VERBOSE] Typing text '{text}' into element by {by_str}: '{sel}'")
                    loc = get_selenium_locator(by_str, sel)
                    el = WebDriverWait(driver, 10).until(EC.element_to_be_clickable(loc))
                    el.send_keys(str(text))

            elif name == "Upload File":
                if driver:
                    by_str = action.get("by", "XPath")
                    sel = resolve_val(action.get("selector", ""), runtime_vars, parent_window)
                    file_path = resolve_val(action.get("extra", ""), runtime_vars, parent_window)
                    log_verbose(parent_window, f"[VERBOSE] Uploading file '{file_path}' into element by {by_str}: '{sel}'")
                    loc = get_selenium_locator(by_str, sel)
                    el = WebDriverWait(driver, 10).until(EC.presence_of_element_located(loc))
                    el.send_keys(str(file_path))
                    log_verbose(parent_window, f"[VERBOSE] Uploaded file successfully: {file_path}")

            elif name == "Press Key":
                if driver:
                    by_str = action.get("by", "XPath")
                    sel = resolve_val(action.get("selector", ""), runtime_vars, parent_window)
                    key_name = resolve_val(action.get("extra", "ENTER"), runtime_vars, parent_window).upper()
                    log_verbose(parent_window, f"[VERBOSE] Pressing key '{key_name}' on element by {by_str}: '{sel}'")
                    loc = get_selenium_locator(by_str, sel)
                    el = WebDriverWait(driver, 10).until(EC.element_to_be_clickable(loc))
                    
                    key_map = {
                        "ENTER": Keys.ENTER,
                        "TAB": Keys.TAB,
                        "ESCAPE": Keys.ESCAPE,
                        "BACKSPACE": Keys.BACKSPACE,
                        "SPACE": Keys.SPACE
                    }
                    el.send_keys(key_map.get(key_name, Keys.ENTER))

            elif name == "Press Element":
                if driver:
                    by_str = action.get("by", "XPath")
                    sel = resolve_val(action.get("selector", ""), runtime_vars, parent_window)
                    log_verbose(parent_window, f"[VERBOSE] Clicking element by {by_str}: '{sel}'")
                    loc = get_selenium_locator(by_str, sel)
                    el = WebDriverWait(driver, 10).until(EC.element_to_be_clickable(loc))
                    el.click()

            elif name == "Get Element Text":
                if driver:
                    by_str = action.get("by", "XPath")
                    sel = resolve_val(action.get("selector", ""), runtime_vars, parent_window)
                    dest_var = action.get("extra", "scraped_text")
                    log_verbose(parent_window, f"[VERBOSE] Getting text from element by {by_str}: '{sel}' into @{dest_var}")
                    loc = get_selenium_locator(by_str, sel)
                    el = WebDriverWait(driver, 10).until(EC.presence_of_element_located(loc))
                    runtime_vars[dest_var] = el.text
                    parent_window.ui_queue.put(("vars_updated", None))
                    log_verbose(parent_window, f"[VERBOSE] Scraped text: '{el.text}'")

            elif name == "Get Element Attribute":
                if driver:
                    by_str = action.get("by", "XPath")
                    sel = resolve_val(action.get("selector", ""), runtime_vars, parent_window)
                    attr_name = action.get("attr", "href")
                    dest_var = action.get("extra", "scraped_attr")
                    log_verbose(parent_window, f"[VERBOSE] Getting attribute '{attr_name}' from element by {by_str}: '{sel}' into @{dest_var}")
                    loc = get_selenium_locator(by_str, sel)
                    el = WebDriverWait(driver, 10).until(EC.presence_of_element_located(loc))
                    runtime_vars[dest_var] = el.get_attribute(attr_name)
                    parent_window.ui_queue.put(("vars_updated", None))

            elif name == "Save Element to Disk":
                if driver:
                    by_str = action.get("by", "XPath")
                    sel = resolve_val(action.get("selector", ""), runtime_vars, parent_window)
                    attr_name = action.get("attr", "src")
                    filename = resolve_val(action.get("extra", "downloaded_file.jpg"), runtime_vars, parent_window)
                    loc = get_selenium_locator(by_str, sel)
                    el = WebDriverWait(driver, 10).until(EC.presence_of_element_located(loc))
                    file_url = el.get_attribute(attr_name)
                    if file_url:
                        dest_path = str(filename)
                        if os.path.isdir(dest_path):
                            parsed_url_path = urllib.parse.urlparse(file_url).path
                            base_filename = os.path.basename(parsed_url_path)
                            if not base_filename or base_filename == "":
                                base_filename = "downloaded_file.jpg"
                            dest_path = os.path.join(dest_path, base_filename)
                        urllib.request.urlretrieve(file_url, dest_path)
                        log_verbose(parent_window, f"[VERBOSE] Saved element file from {file_url} to {dest_path}")

            elif name == "Take Screenshot":
                if driver:
                    path = resolve_val(action.get("param", "screenshot.png"), runtime_vars, parent_window)
                    driver.save_screenshot(str(path))
                    log_verbose(parent_window, f"[VERBOSE] Screenshot saved to {path}")

        except Exception as e:
            log_verbose(parent_window, f"[VERBOSE ERROR] Error executing action '{name}': {e}")
            raise e

        i += 1

    return driver, False
