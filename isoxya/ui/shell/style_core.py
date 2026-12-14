# -*- coding: utf-8 -*-
"""Core window, chat and editor styles."""

WINDOW_CSS_CORE = """
            list row, list row:selected, list row:hover, list row:active,
            .boxed-list row, .boxed-list row:selected, .boxed-list row:hover, .boxed-list row:active {
                background-color: transparent;
                background-image: none;
                color: inherit;
            }

            /* Project-manager cards are activatable, so hovering one must
               say so.  The global flat-list rule above intentionally wipes
               the platform hover for lists that draw their own surfaces;
               this opt-in class puts the feedback back for project rows. */
            .boxed-list.project-list > row {
                transition: background-color 140ms ease, box-shadow 140ms ease;
            }
            .boxed-list.project-list > row:hover {
                background-color: alpha(@accent_color, 0.10);
                box-shadow: inset 0 0 0 1px alpha(@accent_color, 0.24);
            }
            .boxed-list.project-list > row:active {
                background-color: alpha(@accent_color, 0.16);
            }

            /* The Settings sidebar is a real navigation list, so it keeps the
               platform hover/selection treatment; the flat rule above must not
               win there.  GNOME Settings selects with a neutral grey pill and
               rounded corners, not the accent colour, so match that. */
            .navigation-sidebar row {
                border-radius: 9px;
            }
            .navigation-sidebar row:hover {
                background-color: alpha(currentColor, 0.08);
                color: inherit;
            }
            .navigation-sidebar row:selected {
                background-color: alpha(currentColor, 0.10);
                color: inherit;
            }
            .navigation-sidebar row:selected:hover {
                background-color: alpha(currentColor, 0.13);
                color: inherit;
            }

            /* The button that leaves an overlaying panel and returns to the
               actions editor.  A light shade sets it apart from the flat
               toolbar buttons around it, so it reads as the panel-level way
               out rather than another browser control. */
            .panel-exit {
                background-color: alpha(currentColor, 0.10);
                border-radius: 8px;
                min-width: 24px;
                min-height: 24px;
                padding: 3px;
            }
            .panel-exit:hover {
                background-color: alpha(currentColor, 0.16);
            }
            .panel-exit:active {
                background-color: alpha(currentColor, 0.22);
            }

            /* The Configure/Edit/Prompt selector in the header bar: a quiet
               rounded track with a raised pill for the view that is open. */
            .view-switcher {
                background-color: alpha(currentColor, 0.07);
                border-radius: 11px;
                padding: 3px;
            }
            .view-switcher button {
                background-color: transparent;
                background-image: none;
                border: none;
                box-shadow: none;
                border-radius: 8px;
                min-height: 24px;
                padding: 3px 14px;
                font-weight: 600;
                color: alpha(currentColor, 0.70);
                transition: background-color 150ms ease, color 150ms ease;
            }
            .view-switcher button:hover {
                color: currentColor;
                background-color: alpha(currentColor, 0.05);
            }
            .view-switcher button:checked {
                color: currentColor;
                background-color: alpha(currentColor, 0.14);
                box-shadow: 0 1px 2px alpha(black, 0.10);
            }
            .count-badge {
                background-color: alpha(currentColor, 0.18);
                border-radius: 999px;
                min-width: 13px;
                min-height: 13px;
                padding: 0 3px;
                font-size: 9px;
                font-weight: 700;
            }

            button.action-id {
                font-family: monospace;
                font-size: 11px;
                font-weight: bold;
                min-height: 0;
                min-width: 0;
                padding: 1px 7px;
                border-radius: 6px;
                color: @accent_color;
                background-color: alpha(@accent_color, 0.14);
            }
            button.action-id:hover { background-color: alpha(@accent_color, 0.24); }

            .code-editor-frame {
                background-color: alpha(currentColor, 0.03);
                border: 1px solid alpha(currentColor, 0.12);
                border-radius: 8px;
                padding: 6px;
            }            .code-editor-frame textview {
                background-color: transparent;
                font-family: monospace;
                font-size: 13px;
            }

            /* The AI chat.  It follows the look of a GNOME chat room: an
               avatar beside every message, the name of the sender in bold
               above the text, and the text itself plain and quiet. */
            .ai-chat {
                background-color: transparent;
                padding: 8px 0;
            }
            .ai-chat-chunk {
                background-color: transparent;
            }
            .ai-row {
                background-color: transparent;
                border: none;
            }
            .ai-row:hover {
                background-color: alpha(currentColor, 0.04);
            }
            .ai-time {
                font-size: 11px;
                opacity: 0.55;
            }
            .ai-text {
                font-size: 13px;
            }
            /* Markdown tables are real grids, not monospace text, so columns
               stay readable and a wide table scrolls inside the bubble. */
            .ai-table-scroll {
                background-color: transparent;
                border: none;
            }
            .ai-table {
                background-color: alpha(currentColor, 0.045);
                border: 1px solid alpha(currentColor, 0.10);
                border-radius: 8px;
                padding: 4px;
            }
            .ai-table-cell {
                padding: 2px 6px;
            }
            .ai-table-header {
                font-weight: bold;
            }
            .ai-table-rule {
                background-color: alpha(currentColor, 0.16);
                min-height: 1px;
            }
            .ai-bubble {
                border-radius: 10px;
                padding: 6px 10px;
            }
            /* What the user wrote, and what the model answered: two
               bubbles, one on each side of the conversation. */
            .ai-bubble-mine {
                background-color: alpha(@accent_color, 0.22);
            }
            .ai-bubble-theirs {
                background-color: alpha(currentColor, 0.08);
            }
            /* A message that is still being written has no bubble yet. */
            .ai-bubble-empty {
                background-color: transparent;
                padding: 0;
            }
            /* The field a message is written again in.  While it is being
               written the bubble gives up its own frame. */
            .ai-bubble-editing {
                background-color: transparent;
                padding: 0;
            }
            .ai-editor {
                background-color: alpha(currentColor, 0.06);
                border: 1px solid alpha(@accent_color, 0.55);
                border-radius: 10px;
            }
            .ai-editor textview {
                background-color: transparent;
            }
            .ai-note {
                font-size: 12px;
                opacity: 0.65;
            }
            /* A tool call is a message bubble too: the avatar and name sit
               outside, and the summary opens to the request and result. */
            .ai-tool-bubble {
                padding: 6px 10px;
            }
            .ai-tool-bubble > expander {
                background-color: transparent;
                padding: 0;
            }
            /* Several read-only calls from one model reply share a bubble. */
            .ai-tool-batch-entries {
                margin-top: 2px;
            }
            .ai-tool-batch-entry {
                background-color: transparent;
                padding: 0;
            }
            .ai-tool-section-title {
                font-size: 11px;
                font-weight: bold;
                opacity: 0.6;
            }
            .ai-tool-thought-text {
                font-weight: normal;
                font-style: italic;
                opacity: 0.9;
            }
            .ai-tool-status {
                font-size: 11px;
                opacity: 0.7;
            }
            .ai-tool-status-awaiting_approval,
            .ai-tool-status-awaiting_answer {
                color: @accent_color;
                opacity: 1;
            }
            .ai-tool-question {
                border-color: alpha(@accent_color, 0.55);
            }
            .ai-tool-thought {
                border-style: dashed;
                opacity: 0.9;
            }
            .ai-tool-answer {
                margin-top: 2px;
            }
            .ai-tool-answer-hint {
                font-size: 12px;
                opacity: 0.7;
            }
            .ai-tool-choice {
                padding: 5px 8px;
            }
            .ai-tool-status-running {
                color: @accent_color;
                opacity: 1;
            }
            .ai-tool-status-done {
                color: @success_color;
                opacity: 1;
            }
            .ai-tool-status-error {
                color: @error_color;
                opacity: 1;
            }
            .ai-tool-status-denied {
                color: @error_color;
                opacity: 1;
            }
            .ai-tool-status-cancelled {
                opacity: 0.6;
            }
            .ai-tool-summary {
                font-size: 13px;
                font-weight: bold;
            }
            .ai-tool-detail {
                font-family: monospace;
                font-size: 11px;
                opacity: 0.75;
                background-color: alpha(currentColor, 0.04);
                border-radius: 6px;
                padding: 4px 6px;
            }
            .ai-tool-warning {
                font-size: 12px;
                color: @warning_color;
            }
            .ai-tool-result {
                font-size: 12px;
                opacity: 0.85;
            }
            .ai-tool-actions {
                margin-top: 2px;
            }
            /* The ways out of a message: writing it again and taking it
               back sit together under one button, and the button is only
               there while the message is looked at. */
            .ai-more {
                background-color: transparent;
                border: none;
                box-shadow: none;
                padding: 2px;
                min-width: 24px;
                min-height: 24px;
                opacity: 0;
            }
            .ai-more-shown {
                opacity: 0.75;
            }
            .ai-row:hover .ai-more {
                opacity: 0.85;
            }
            .ai-more-shown:hover {
                opacity: 1;
                background-color: alpha(currentColor, 0.10);
            }
            .ai-delete, .ai-edit {
                background-color: transparent;
                border: none;
                box-shadow: none;
                padding: 2px;
                min-width: 24px;
                min-height: 24px;
                opacity: 0.45;
            }
            .ai-row:hover .ai-delete,
            .ai-row:hover .ai-edit {
                opacity: 0.85;
            }
            .ai-delete:hover,
            .ai-edit:hover {
                opacity: 1;
                background-color: alpha(currentColor, 0.10);
            }
            .ai-edit:disabled {
                opacity: 0.2;
            }

            /* Menus opened from a graph card sit over the canvas beside a
               compact card.  Use dense rows and trim the popover padding so
               the menu stays visually attached to the card instead of
               reading as a full dialog. */
            popover.graph-menu-popover > contents {
                padding: 2px;
                border-radius: 9px;
            }
            button.graph-menu-item {
                min-height: 0;
                min-width: 0;
                padding: 3px 9px;
                border-radius: 6px;
                font-size: 13px;
                font-weight: 400;
            }
            button.graph-menu-item label {
                font-size: 13px;
                font-weight: 400;
            }
            .graph-menu separator {
                margin: 2px 4px;
            }

"""
