# -*- coding: utf-8 -*-
"""Command palette, action list and variable nesting styles."""

WINDOW_CSS_PANELS = """
            /* The command palette: a panel that lies over the window with
               a field to write in.  The sheet under it takes the clicks
               that are not meant for the palette. */
            .command-sheet {
                background-color: alpha(black, 0.22);
            }
            .command-palette {
                background-color: @theme_bg_color;
                border: 1px solid alpha(currentColor, 0.14);
                border-radius: 12px;
                box-shadow: 0 2px 14px alpha(black, 0.28);
                padding: 6px;
            }
            .command-list {
                background-color: transparent;
            }
            .command-row {
                background-color: transparent;
                border: none;
                padding: 6px 8px;
            }
            .command-row:hover {
                background-color: alpha(currentColor, 0.06);
            }
            .command-row-run {
                background-color: alpha(@accent_color, 0.12);
                border-radius: 8px;
            }
            .command-syntax {
                font-size: 12px;
                font-family: monospace;
                opacity: 0.75;
            }
            .command-note {
                font-size: 13px;
                opacity: 0.6;
                padding: 10px 8px;
            }

            /* The composer is a normal text field at the foot of the panel.
               The button that sends stands outside of it. */
            .composer-field {
                background-color: alpha(currentColor, 0.05);
                border: 1px solid alpha(currentColor, 0.12);
                border-radius: 10px;
                min-height: 38px;
            }
            /* The hint lies over the field: it wears the cursor of the
               field, so that where one writes, the cursor says so. */
            .composer-hint {
                background-color: transparent;
            }
            .composer-field textview {
                background-color: transparent;
                font-size: 13px;
            }
            /* The mode control is a square icon button beside the prompt. */
            .ai-mode-button {
                background-color: alpha(currentColor, 0.08);
                border: 1px solid alpha(currentColor, 0.16);
                border-radius: 10px;
                min-width: 38px;
                min-height: 38px;
                padding: 0;
            }
            .ai-mode-button:hover {
                background-color: alpha(currentColor, 0.12);
            }
            /* The send button carries the context ring in the margin kept
               free around it.  Keep the meter the same height as the mode
               control beside the composer. */
            .ai-send-button {
                min-width: 30px;
                min-height: 30px;
                padding: 0;
            }
            .ai-context-ring {
                color: @accent_color;
            }
            .ai-context-ring.warning {
                color: @warning_color;
            }
            .ai-context-ring.full {
                color: @error_color;
            }
            /* The first-run interface tour: a dark dim with a cut-out
               around the controls it explains, and high-contrast white
               text floating directly on the dim. No accent color, no card. */
            .tour-overlay {
                color: #ffffff;
            }
            .tour-floating,
            .tour-floating label {
                color: #ffffff;
                text-shadow:
                    0 1px 3px rgba(0, 0, 0, 1),
                    0 3px 12px rgba(0, 0, 0, 1),
                    0 0 5px rgba(0, 0, 0, 1),
                    0 0 50px rgba(0, 0, 0, 0.95);
            }
            /* Icons are not text, so text-shadow leaves them without the
               same halo.  Two drop shadows keep them readable over the
               dimmed screen without looking like a second outline. */
            .tour-floating image {
                filter: drop-shadow(0 1px 3px rgba(0, 0, 0, 1))
                        drop-shadow(0 0 50px rgba(0, 0, 0, 0.95));
            }
            .tour-title {
                font-size: 24px;
                font-weight: 800;
            }
            .tour-body {
                font-size: 15px;
                color: alpha(#ffffff, 0.9);
            }
            .tour-row-title {
                font-weight: 700;
                min-width: 92px;
            }
            .tour-row-body {
                color: alpha(#ffffff, 0.78);
            }
            .tour-next {
                color: #111111;
                background-color: #ffffff;
                background-image: none;
                text-shadow: none;
                border: none;
                border-radius: 999px;
                font-weight: 700;
                padding: 6px 20px;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.5);
            }
            .tour-floating .tour-next label {
                color: #111111;
                text-shadow: none;
            }
            .tour-next:hover {
                background-color: alpha(#ffffff, 0.86);
            }
            .tour-flat {
                color: alpha(#ffffff, 0.85);
                border-radius: 999px;
            }
            .tour-dot {
                min-width: 6px;
                min-height: 6px;
                border-radius: 999px;
                background-color: alpha(#ffffff, 0.35);
                box-shadow: 0 1px 3px rgba(0, 0, 0, 0.7);
            }
            .tour-dot-active {
                min-width: 18px;
                background-color: #ffffff;
            }
            .ai-mode-option {
                border-radius: 8px;
                min-width: 220px;
                padding: 7px 9px;
            }
            .ai-mode-option-title {
                font-weight: 600;
            }

            .chip-blue {
                background-color: alpha(@accent_color, 0.18);
                color: @accent_color;
                border: 1px solid alpha(@accent_color, 0.4);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                box-shadow: 0 1px 2px rgba(0,0,0,0.05);
            }
            .chip-green {
                background-color: alpha(@success_color, 0.18);
                color: @success_color;
                border: 1px solid alpha(@success_color, 0.4);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                box-shadow: 0 1px 2px rgba(0,0,0,0.05);
            }
            .chip-red {
                background-color: alpha(@error_color, 0.18);
                color: @error_color;
                border: 1px solid alpha(@error_color, 0.4);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                box-shadow: 0 1px 2px rgba(0,0,0,0.05);
            }
            .chip-yellow {
                background-color: alpha(@warning_color, 0.18);
                color: @warning_color;
                border: 1px solid alpha(@warning_color, 0.4);
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: bold;
                box-shadow: 0 1px 2px rgba(0,0,0,0.05);
            }
            .status-bar {
                background-color: rgba(0, 0, 0, 0.06);
                border-top: 1px solid rgba(0, 0, 0, 0.12);
                padding: 10px 16px;
                font-size: 12px;
            }
            /* The browser header and its vertical tool rail share one flat
               surface.  Both stay transparent so they inherit the sidebar
               colour when attached and the window colour when detached, in
               active and backdrop states alike. */
            .browser-chrome {
                background-color: transparent;
            }
            .browser-status-bar {
                padding: 8px 6px;
                font-size: 12px;
            }
            .browser-tool-dropdown {
                min-height: 20px;
                padding: 0 4px;
            }
            .status-bar.run-running {
                /* Running is ordinary activity, not a warning or a result. */
                background-color: rgba(0, 0, 0, 0.06);
                border-top-color: rgba(0, 0, 0, 0.12);
            }
            .status-bar.run-success {
                background-color: alpha(@success_color, 0.16);
                border-top-color: alpha(@success_color, 0.55);
                color: @success_color;
            }
            .status-bar.run-failed {
                background-color: alpha(@error_color, 0.16);
                border-top-color: alpha(@error_color, 0.55);
                color: @error_color;
            }
            .status-bar.run-stopped {
                background-color: alpha(@warning_color, 0.16);
                border-top-color: alpha(@warning_color, 0.55);
                color: @warning_color;
            }
            /* The project card's last-run timestamp: click it for the
               journal.  The colour is the same signal as the status bar.
               GtkMenuButton supplies its own internal button, so the badge
               owns the surface and the inner button stays invisible. */
            .last-run-badge {
                min-height: 32px;
                padding: 0 9px;
                border-radius: 8px;
                border: 1px solid alpha(currentColor, 0.28);
                background-color: alpha(currentColor, 0.14);
                background-image: none;
                box-shadow: none;
                font-size: 11px;
                font-weight: 600;
            }
            .last-run-badge button {
                min-width: 0;
                min-height: 0;
                padding: 0;
                border: none;
                background-color: transparent;
                background-image: none;
                box-shadow: none;
                color: inherit;
            }
            .last-run-badge:hover {
                background-color: alpha(currentColor, 0.24);
            }
            .last-run-badge:active {
                background-color: alpha(currentColor, 0.30);
            }
            .last-run-badge.run-success {
                color: @success_color;
            }
            .last-run-badge.run-failed {
                color: @error_color;
            }
            .last-run-badge.run-stopped {
                color: @warning_color;
            }
            .command-status {
                font-family: monospace;
                font-size: 11px;
            }
            /* The status text is clipped, not wrapped.  When it is wider
               than the bar the tick callback in status_bar.py scrolls it. */
            .status-marquee {
                background-color: transparent;
                border: none;
                padding: 0;
                min-height: 0;
            }
            .status-marquee label {
                margin: 0;
            }
            /* Pause, Retry, and Skip are neutral circular actions with an
               exact square hit area, regardless of the theme's button
               padding or minimum width. */
            .status-square-button {
                min-width: 30px;
                min-height: 30px;
                padding: 0;
                border-radius: 9999px;
                background-color: transparent;
                background-image: none;
                box-shadow: none;
                color: inherit;
            }
            .status-square-button:hover {
                background-color: alpha(currentColor, 0.10);
            }
            .status-square-button:active {
                background-color: alpha(currentColor, 0.16);
            }
            /* The debug toolbar only appears while the run is paused. */
            .debug-box {
                background-color: alpha(@warning_color, 0.16);
                border-radius: 12px;
                padding: 1px 4px;
            }
            .breakpoint-toggle {
                color: alpha(currentColor, 0.35);
                min-width: 22px;
                min-height: 22px;
                padding: 1px;
            }
            .breakpoint-toggle:checked {
                color: @error_color;
                background-color: alpha(@error_color, 0.16);
            }
            .breakpoint-toggle:checked:hover {
                background-color: alpha(@error_color, 0.24);
            }
            /* The run journal, command history and browser log share one
               bottom-panel surface. */
            .journal-panel,
            .command-history-panel,
            .browser-log-panel {
                background-color: rgba(0, 0, 0, 0.04);
                border-top: 1px solid rgba(0, 0, 0, 0.1);
            }
            .journal-title,
            .command-history-title,
            .browser-log-title {
                font-weight: bold;
            }
            .journal-status,
            .command-history-status,
            .browser-log-status {
                font-size: 11px;
                font-weight: bold;
            }
            .journal-scroll,
            .browser-log-scroll {
                background: transparent;
            }
            .journal-timeline row {
                padding: 0;
                border-radius: 6px;
            }
            .journal-row-content,
            .journal-status-content {
                padding: 2px 8px;
            }
            .journal-row-title {
                font-size: 12px;
            }
            .journal-row-subtitle {
                font-size: 10px;
                color: alpha(currentColor, 0.65);
            }
            .journal-entry-completed image {
                color: @success_color;
            }
            .journal-entry-skipped image {
                color: @warning_color;
            }
            .journal-entry-running image {
                color: @accent_color;
            }
            .journal-entry-failed image {
                color: @error_color;
            }
            .journal-entry-stopped image {
                color: @warning_color;
            }
            .journal-status-row {
                background-color: alpha(currentColor, 0.04);
            }
            .journal-status-text {
                font-size: 11px;
                font-weight: bold;
            }
            .journal-status-running image {
                color: @accent_color;
            }
            .journal-status-success image {
                color: @success_color;
            }
            .journal-status-failed image {
                color: @error_color;
            }
            .journal-status-stopped image {
                color: @warning_color;
            }
            /* The command history shares the journal's compact styling. */
            .command-history-panel {
                background-color: rgba(0, 0, 0, 0.04);
                border-top: 1px solid rgba(0, 0, 0, 0.1);
            }
            .command-history-scroll {
                background: transparent;
            }
            .command-history-list row,
            .browser-log-list row {
                padding: 0;
                border-radius: 6px;
            }
            .command-history-content {
                padding: 2px 8px;
            }
            .command-history-time {
                font-family: monospace;
                font-size: 10px;
                color: alpha(currentColor, 0.55);
            }
            .command-history-text {
                font-family: monospace;
                font-size: 11px;
            }
            .command-history-message {
                font-size: 10px;
                color: alpha(currentColor, 0.65);
            }
            /* The run-report dialog: compact rows and a quiet summary. */
            .report-status-success {
                color: @success_color;
                font-size: 14px;
                font-weight: bold;
            }
            .report-status-failed {
                color: @error_color;
                font-size: 14px;
                font-weight: bold;
            }
            .report-status-stopped {
                color: @warning_color;
                font-size: 14px;
                font-weight: bold;
            }
            .report-status-running {
                color: @accent_color;
                font-size: 14px;
                font-weight: bold;
            }
            .report-summary {
                font-size: 12px;
            }
            .report-section-title {
                font-size: 11px;
                font-weight: bold;
                color: alpha(currentColor, 0.7);
            }
            .report-stats {
                font-size: 11px;
            }
            .report-stat-label {
                color: alpha(currentColor, 0.65);
            }
            .report-stat-value {
                font-weight: bold;
            }
            .report-error {
                color: @error_color;
                font-size: 12px;
            }
            .report-scroll {
                background: transparent;
            }
            .report-actions row {
                padding: 0;
                border-radius: 6px;
            }
            .report-action-content {
                padding: 2px 8px;
            }
            .report-action-title {
                font-size: 12px;
            }
            .report-action-subtitle {
                font-size: 10px;
                color: alpha(currentColor, 0.65);
            }
            .report-entry-success image {
                color: @success_color;
            }
            .report-entry-failed image {
                color: @error_color;
            }
            .report-entry-skipped image {
                color: @warning_color;
            }
            .report-entry-stopped image {
                color: @warning_color;
            }
            .report-entry-running image {
                color: @accent_color;
            }
            .browser-sidebar {
                padding: 0px;
            }
            /* Inset the page and DevTools slightly so their rounded corners
               and subtle shadow stay visible in both fitted and fixed modes. */
            .browser-viewport-host,
            .browser-devtools {
                margin: 8px;
            }
            .browser-viewport,
            .browser-devtools {
                border-radius: 10px;
                background-color: @theme_base_color;
                box-shadow: 0 1px 4px alpha(black, 0.18),
                            0 0 0 1px alpha(black, 0.06);
            }
            /* Keep the split between the page and DevTools draggable, but
               don't draw a divider line between their inset viewports. */
            .browser-devtools-pane > separator {
                background-color: transparent;
                background-image: none;
                border: none;
                box-shadow: none;
                min-height: 2px;
            }
            /* A narrow grab strip over the browser panel's leading edge. */
            .browser-resize-handle {
                background-color: transparent;
                border-left: 1px solid transparent;
            }
            .browser-resize-handle:hover {
                background-color: alpha(@accent_color, 0.16);
                border-left-color: alpha(@accent_color, 0.55);
            }
            /* The drag guide is a two-pixel accent line drawn over the window. */
            .browser-resize-preview {
                color: @accent_color;
            }
            /* Native pointer-location-style coordinate overlay: a segmented
               data strip across the top of the page and a drawing layer for
               the crosshair axes. */
            .coordinate-picker-overlay-bar {
                background-color: rgba(226, 226, 226, 0.90);
                border-bottom: 1px solid rgba(0, 0, 0, 0.42);
            }
            .coordinate-picker-overlay-cell {
                color: #1b1b1b;
                border-right: 1px solid rgba(0, 0, 0, 0.38);
                border-left: 1px solid rgba(255, 255, 255, 0.28);
                padding: 4px 8px;
                font-family: monospace;
                font-size: 12px;
                font-weight: 700;
            }
            .coordinate-picker-overlay-cell-active {
                background-color: #3584e4;
                color: #ffffff;
            }
            .coordinate-picker-overlay-canvas {
                background-color: transparent;
            }
            .variables-sidebar {
                padding: 6px;
            }
            /* The boxed list's drop shadow reads as a stray vertical line at
               the left of the list in the narrow variables sidebar. */
            .variables-sidebar .boxed-list {
                box-shadow: none;
            }
            /* Variables, subflows and actions outside the flow are all
               library cards: one raised surface, one hover treatment.  The
               surrounding list stays flat so the cards cast the shadow. */
            .library-list {
                background-color: transparent;
                box-shadow: none;
            }
            .library-list .library-card {
                margin: 2px 0;
                border-radius: 12px;
                background-color: alpha(currentColor, 0.035);
                border: 1px solid alpha(currentColor, 0.09);
                box-shadow: 0 1px 4px alpha(black, 0.16);
            }
            .library-list .library-card:hover {
                background-color: alpha(currentColor, 0.075);
                box-shadow: 0 2px 8px alpha(black, 0.22);
            }
            /* A failed save: the message sits in a banner that uses the
               theme's error colors. */
            banner.action-dialog-error * {
                background-color: @error_bg_color;
                color: @error_fg_color;
            }

            .large-pill-btn {
                padding: 12px 28px;
                font-size: 15px;
                font-weight: bold;
                border-radius: 24px;
            }

            /* ---------------- Motion design ---------------- */
            @keyframes ws-running-icon-pulse {
                0%, 100% { opacity: 0.45; }
                50%      { opacity: 1.00; }
            }
            @keyframes ws-flash {
                0%   { opacity: 0.0; background-color: alpha(@accent_color, 0.32); }
                35%  { opacity: 1.0; background-color: alpha(@accent_color, 0.32); }
                100% { opacity: 1.0; background-color: transparent; }
            }
            @keyframes ws-soft-flash {
                0%   { background-color: alpha(@accent_color, 0.22); }
                100% { background-color: transparent; }
            }

            /* Nested action rows use one fixed class per depth.  Building a
               CSS provider per row made large workflows pay a style compile
               cost on every rebuild. */
            .action-depth-1 {
                border-left: 4px solid alpha(@accent_color, 0.50);
                background-color: alpha(@accent_color, 0.08);
                border-radius: 6px;
            }
            .action-depth-2 {
                border-left: 5px solid alpha(@accent_color, 0.60);
                background-color: alpha(@accent_color, 0.12);
                border-radius: 6px;
            }
            .action-depth-3 {
                border-left: 6px solid alpha(@accent_color, 0.70);
                background-color: alpha(@accent_color, 0.16);
                border-radius: 6px;
            }
            .action-depth-4 {
                border-left: 7px solid alpha(@accent_color, 0.80);
                background-color: alpha(@accent_color, 0.20);
                border-radius: 6px;
            }
            .action-depth-5 {
                border-left: 7px solid alpha(@accent_color, 0.90);
                background-color: alpha(@accent_color, 0.24);
                border-radius: 6px;
            }
            .action-depth-6, .action-depth-7 {
                border-left: 7px solid @accent_color;
                background-color: alpha(@accent_color, 0.25);
                border-radius: 6px;
            }
            .action-row, .var-row {
                transition: background-color 160ms ease, box-shadow 160ms ease,
                            opacity 160ms ease, border-color 160ms ease;
                border-radius: 10px;
            }
            /* An entry list is only a structural wrapper; the card or the
               tinted nested frame behind it supplies the surface.  Rows stay
               transparent so they cannot paint square blocks over the card's
               rounded corners. */
            .var-entry,
            .var-entry > row,
            .var-entry .var-row {
                background-color: transparent;
            }
            /* Keep the row content inset without shrinking the row itself, so
               the hover and drop feedback fills the list row instead of
               looking like a smaller box inside it. */
            .action-row {
                padding: 8px 10px;
            }
            .action-row:hover {
                background-color: alpha(currentColor, 0.05);
            }
            /* A Call_Subflow whose subflow is missing keeps its input/output
               settings, but says clearly that it cannot run until the
               subflow is added back to the project. */
            .action-row.missing-subflow {
                background-color: alpha(@error_color, 0.10);
                border: 1px solid alpha(@error_color, 0.45);
            }
            .action-row.missing-subflow:hover {
                background-color: alpha(@error_color, 0.16);
            }
            .missing-subflow {
                color: @error_color;
            }
            /* Action groups look like an oversized version of the small
               value chips, with the same tint, border and shadow recipe.
               The group color only paints the surface; text and controls keep
               the normal foreground so they stay readable on top of it. */
            .action-row.action-group-row {
                padding: 10px 14px;
                border-radius: 12px;
                border: 1px solid alpha(currentColor, 0.4);
                background-color: alpha(currentColor, 0.18);
                box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08);
                color: @window_fg_color;
            }
            .action-row.action-group-row:hover {
                background-color: alpha(currentColor, 0.24);
            }
            .action-row.action-group-row .heading {
                font-size: 13px;
                font-weight: bold;
            }
            .action-row.action-group-row button.action-id {
                color: @window_fg_color;
                background-color: alpha(currentColor, 0.14);
            }
            .action-row.action-group-row button.action-id:hover {
                background-color: alpha(currentColor, 0.24);
            }
            .action-row.action-group-row.action-group-blue {
                border-color: alpha(@accent_color, 0.4);
                background-color: alpha(@accent_color, 0.18);
            }
            .action-row.action-group-row.action-group-blue:hover {
                background-color: alpha(@accent_color, 0.24);
            }
            .action-row.action-group-row.action-group-green {
                border-color: alpha(@success_color, 0.4);
                background-color: alpha(@success_color, 0.18);
            }
            .action-row.action-group-row.action-group-green:hover {
                background-color: alpha(@success_color, 0.24);
            }
            .action-row.action-group-row.action-group-red {
                border-color: alpha(@error_color, 0.4);
                background-color: alpha(@error_color, 0.18);
            }
            .action-row.action-group-row.action-group-red:hover {
                background-color: alpha(@error_color, 0.24);
            }
            .action-row.action-group-row.action-group-yellow {
                border-color: alpha(@warning_color, 0.4);
                background-color: alpha(@warning_color, 0.18);
            }
            .action-row.action-group-row.action-group-yellow:hover {
                background-color: alpha(@warning_color, 0.24);
            }
            .action-row.action-group-row.action-group-purple {
                border-color: alpha(@purple_3, 0.4);
                background-color: alpha(@purple_3, 0.18);
            }
            .action-row.action-group-row.action-group-purple:hover {
                background-color: alpha(@purple_3, 0.24);
            }
            .action-row.action-group-row.action-group-orange {
                border-color: alpha(@orange_3, 0.4);
                background-color: alpha(@orange_3, 0.18);
            }
            .action-row.action-group-row.action-group-orange:hover {
                background-color: alpha(@orange_3, 0.24);
            }
            .action-row.action-group-row.action-group-pink {
                border-color: alpha(#d56199, 0.4);
                background-color: alpha(#d56199, 0.18);
            }
            .action-row.action-group-row.action-group-pink:hover {
                background-color: alpha(#d56199, 0.24);
            }
            .action-row.action-group-row.action-group-teal {
                border-color: alpha(#2190a4, 0.4);
                background-color: alpha(#2190a4, 0.18);
            }
            .action-row.action-group-row.action-group-teal:hover {
                background-color: alpha(#2190a4, 0.24);
            }
            @media (prefers-color-scheme: dark) {
                .action-row.action-group-row.action-group-purple {
                    border-color: alpha(@purple_2, 0.4);
                    background-color: alpha(@purple_2, 0.18);
                }
                .action-row.action-group-row.action-group-purple:hover {
                    background-color: alpha(@purple_2, 0.24);
                }
                .action-row.action-group-row.action-group-orange {
                    border-color: alpha(@orange_2, 0.4);
                    background-color: alpha(@orange_2, 0.18);
                }
                .action-row.action-group-row.action-group-orange:hover {
                    background-color: alpha(@orange_2, 0.24);
                }
                .action-row.action-group-row.action-group-pink {
                    border-color: alpha(#f0a6c8, 0.4);
                    background-color: alpha(#f0a6c8, 0.18);
                }
                .action-row.action-group-row.action-group-pink:hover {
                    background-color: alpha(#f0a6c8, 0.24);
                }
                .action-row.action-group-row.action-group-teal {
                    border-color: alpha(#6fd3e5, 0.4);
                    background-color: alpha(#6fd3e5, 0.18);
                }
                .action-row.action-group-row.action-group-teal:hover {
                    background-color: alpha(#6fd3e5, 0.24);
                }
            }
            .var-row:hover {
                background-color: alpha(currentColor, 0.05);
            }
            .action-row.dragging, .var-row.dragging {
                opacity: 0.40;
            }
            .action-row:drop(active), .var-row:drop(active) {
                background-color: alpha(@accent_color, 0.18);
                box-shadow: inset 0 0 0 2px alpha(@accent_color, 0.65);
            }
            .var-drop-area:drop(active) {
                background-color: alpha(@accent_color, 0.08);
                box-shadow: inset 0 0 0 2px alpha(@accent_color, 0.40);
                border-radius: 12px;
            }
            /* Both lists carry the above/below lines on the row itself.  The
               middle zone keeps the normal full-row highlight for nesting.
               The lines are border-box background bands, so they follow the
               row's rounded corners instead of sitting inside its padding. */
            .boxed-list .action-row.drop-above,
            .boxed-list .var-row.drop-above {
                background-color: transparent;
                background-image: linear-gradient(@accent_color, @accent_color);
                background-size: 100% 3px;
                background-repeat: no-repeat;
                background-position: top;
                background-origin: border-box;
                background-clip: border-box;
                box-shadow: none;
            }
            .boxed-list .action-row.drop-under,
            .boxed-list .var-row.drop-under {
                background-color: transparent;
                background-image: linear-gradient(@accent_color, @accent_color);
                background-size: 100% 3px;
                background-repeat: no-repeat;
                background-position: bottom;
                background-origin: border-box;
                background-clip: border-box;
                box-shadow: none;
            }
            .boxed-list .action-row.drop-inside,
            .boxed-list .var-row.drop-inside {
                background-color: alpha(@accent_color, 0.18);
                box-shadow: inset 0 0 0 2px alpha(@accent_color, 0.65);
            }
            /* The action row sits inside the boxed-list row, so match the
               card's larger first/last corner radius as well. */
            list.boxed-list > row:first-child > box > box > .action-row {
                border-top-left-radius: 12px;
                border-top-right-radius: 12px;
            }
            list.boxed-list > row:last-child > box > box > .action-row {
                border-bottom-left-radius: 12px;
                border-bottom-right-radius: 12px;
            }

            /* The executing row keeps a steady accent surface; only its
               status icon pulses, so the list stays readable while a run is
               active.  The two-class selector also wins over the tinted
               action-group and nested-depth backgrounds above. */
            .action-row.running-action {
                background-color: alpha(@accent_color, 0.16);
                box-shadow: inset 0 0 0 2px alpha(@accent_color, 0.55);
            }
            .action-row.running-action:hover {
                background-color: alpha(@accent_color, 0.20);
            }
            .running-action-icon {
                color: @accent_color;
                animation: ws-running-icon-pulse 1.1s ease-in-out infinite;
            }
            .ws-loading-layer {
                background-color: alpha(@window_bg_color, 0.72);
            }
            .ws-loading-card {
                padding: 24px 32px;
                border-radius: 14px;
                background-color: @window_bg_color;
                box-shadow: 0 6px 24px alpha(black, 0.25);
            }
            .ws-flash { animation: ws-flash 620ms ease-out 1; }
            .ws-soft-flash { animation: ws-soft-flash 640ms ease-out 1; }

            .drag-handle {
                opacity: 0.5;
                transition: opacity 160ms ease;
            }
            .action-row:hover .drag-handle,
            .var-row:hover .drag-handle {
                opacity: 1.0;
            }

            /* Variable nesting mirrors the accent-tinted nesting of the actions
               list.  Each level uses its own class so an outer provider never
               bleeds its border/tint onto deeper levels. */
            .var-nested { border-radius: 8px; }
            .var-nested-l1 { border-left: 4px solid alpha(@accent_color, 0.45); background-color: alpha(@accent_color, 0.05); }
            .var-nested-l2 { border-left: 5px solid alpha(@accent_color, 0.55); background-color: alpha(@accent_color, 0.09); }
            .var-nested-l3 { border-left: 6px solid alpha(@accent_color, 0.65); background-color: alpha(@accent_color, 0.13); }
            .var-nested-l4 { border-left: 7px solid alpha(@accent_color, 0.75); background-color: alpha(@accent_color, 0.17); }
            .var-nested-l5 { border-left: 7px solid alpha(@accent_color, 0.85); background-color: alpha(@accent_color, 0.21); }
            .var-nested-l6 { border-left: 7px solid alpha(@accent_color, 0.95); background-color: alpha(@accent_color, 0.25); }
"""
