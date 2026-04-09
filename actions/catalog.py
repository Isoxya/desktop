# -*- coding: utf-8 -*-
ACTION_CATALOG = {
    "Variables & Data Handling": [
        ("Set Variable", "Define or modify a workflow variable"),
        ("Delete Variable", "Delete an existing workflow variable"),
        ("Get List Item by Index", "Retrieve an item from a list by index into a variable"),
        ("Update List Item by Index", "Update a specific list index with a new value"),
        ("Get Folder Item by Index", "Retrieve a file or folder from a directory by index with custom sorting"),
        ("Get Dictionary Item", "Retrieve a value from a dictionary by key into a variable"),
        ("Update Dictionary Item", "Update or add a key-value pair in a dictionary"),
        ("Save Dictionary as JSON", "Export dictionary or list variable to a JSON file on disk")
    ],
    "Scripting & Automation": [
        ("Run Python Code", "Execute custom inline Python code with access to workflow variables"),
        ("Run Shell Command / Script", "Execute local shell command or script and capture output"),
        ("API Call", "Send HTTP/REST request and save response into a variable"),
        ("RegEx Match / Extract", "Test string against regular expression pattern and extract matches"),
        ("Math Operation", "Add, subtract, or multiply numbers and strings"),
        ("User Prompt / Ask for User Input", "Pause execution and prompt user for input value"),
        ("Comment / Note", "Add a non-executable documentation note")
    ],
    "AI": [
        ("Prompt AI", "Send a prompt to an AI provider and save the answer in a variable"),
        ("Extract Fields with AI", "Read a page and pull the fields you name into a dictionary")
    ],
    "Logic & Control Flow": [
        ("Wait", "Pause workflow execution for a duration"),
        ("If Condition", "Conditional branch evaluation block"),
        ("Else Block", "Fallback branch block"),
        ("Repeat Loop", "Repeat nested actions a fixed number of times"),
        ("While Loop", "Repeat nested actions while condition is true"),
        ("Try / Catch", "Try-catch block for error handling and recovery"),
        ("Catch Block", "Fallback error handler block"),
        ("Finally Block", "Always executed final block"),
        ("Break", "Break out of current loop or exit block")
    ],
    "Browser - Navigation & Sessions": [
        ("Open URL", "Navigate browser to target website URL"),
        ("Go Back", "Navigate back in browser history"),
        ("Go Forward", "Navigate forward in browser history"),
        ("Refresh Page", "Reload current webpage"),
        ("Open New Tab", "Open and switch focus to a new blank browser tab"),
        ("Open New Window", "Open and switch focus to a new browser window"),
        ("Switch Tab", "Switch focus to target window tab index"),
        ("Close Tab", "Close current active browser tab"),
        ("Close Browser", "Close entire browser session and quit"),
        ("Switch to Frame", "Target embedded iframe context"),
        ("Switch to Parent Frame", "Return focus from iframe to parent context"),
        ("Maximize Window", "Expand browser window to maximum screen size"),
        ("Minimize Window", "Minimize browser window"),
        ("Fullscreen Window", "Put browser window into full screen mode"),
        ("Set Window Size", "Resize browser window dimensions (Width, Height)"),
        ("Add Cookie", "Inject session/auth cookie into browser store"),
        ("Delete Cookie", "Remove specific named cookie"),
        ("Delete All Cookies", "Clear browser session cookies entirely"),
        ("Take Screenshot", "Capture visual page snapshot to disk")
    ],
    "Browser - Page Interactions": [
        ("Type Text", "Send keyboard input into input field"),
        ("Press Key", "Send special keyboard keys (Enter, Tab, Esc)"),
        ("Press Element", "Click element matching selector"),
        ("Double Click Element", "Perform double-click action"),
        ("Right Click Element", "Open context menu on element"),
        ("Hover Over Element", "Simulate mouse hover"),
        ("Drag and Drop Element", "Drag source element onto target element"),
        ("Select Dropdown Option", "Pick dropdown choice"),
        ("Check Box", "Check a checkbox or select a radio element (skipped if already selected)"),
        ("Upload File", "Send local file path to file input"),
        ("Scroll to Element", "Smoothly scroll element into view"),
        ("Scroll by Pixels", "Scroll viewport by X, Y pixel offsets")
    ],
    "Browser - Data Extraction & Waits": [
        ("Get Element Text", "Extract element text into variable"),
        ("Get Element Attribute", "Extract HTML attribute into variable"),
        ("Save Element to Disk", "Download element source URL/image into downloads folder"),
        ("Get Page Title", "Capture current page title metadata"),
        ("Get Current URL", "Capture active browser URL address"),
        ("Extract Table Data", "Scrape tabular data structures"),
        ("Wait for Page to Load", "Wait until DOM document ready state is complete"),
        ("Wait for URL to Contain", "Pause until URL includes expected text"),
        ("Wait for Page Title", "Pause until page title includes expected text"),
        ("Wait for Element Visible", "Pause until element appears in DOM"),
        ("Wait for Element Clickable", "Pause until element is interactive/clickable"),
        ("Wait for Element Invisible", "Pause until element vanishes from viewport"),
        ("Wait for Element Stale", "Wait until element is detached from DOM"),
        ("Execute JavaScript", "Run raw JS code snippet"),
        ("Accept Alert", "Accept browser JavaScript popup alert"),
        ("Dismiss Alert", "Dismiss browser JavaScript popup alert"),
        ("Assert Element Exists", "Validate element presence condition")
    ]
}

# Actions that target exactly one element (By + locator). Shared by the editor,
# the actions list and the executor so they never drift apart.
SINGLE_ELEMENT_ACTIONS = [
    "Type Text", "Press Element", "Double Click Element", "Right Click Element",
    "Hover Over Element", "Select Dropdown Option", "Check Box", "Upload File",
    "Scroll to Element", "Get Element Text", "Get Element Attribute",
    "Wait for Element Visible", "Wait for Element Clickable", "Wait for Element Invisible",
    "Wait for Element Stale", "Press Key", "Save Element to Disk",
    "Extract Table Data", "Assert Element Exists",
]
