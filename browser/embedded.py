# -*- coding: utf-8 -*-
import os
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

try:
    gi.require_version("WebKit", "6.0")
    from gi.repository import WebKit
    HAS_WEBKIT = True
except (ValueError, ImportError):
    HAS_WEBKIT = False

from gi.repository import Gtk, Adw, Gdk

def create_browser_sidebar_widget(parent_window):
    browser_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    browser_box.add_css_class("browser-sidebar")

    nav_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    nav_bar.set_margin_top(6)
    nav_bar.set_margin_bottom(6)
    nav_bar.set_margin_start(6)
    nav_bar.set_margin_end(6)

    parent_window.back_btn = Gtk.Button(icon_name="go-previous-symbolic")
    parent_window.back_btn.set_tooltip_text("Go Back")
    parent_window.back_btn.connect("clicked", parent_window.on_browser_back)
    nav_bar.append(parent_window.back_btn)

    parent_window.forward_btn = Gtk.Button(icon_name="go-next-symbolic")
    parent_window.forward_btn.set_tooltip_text("Go Forward")
    parent_window.forward_btn.connect("clicked", parent_window.on_browser_forward)
    nav_bar.append(parent_window.forward_btn)

    parent_window.url_entry = Gtk.Entry()
    parent_window.url_entry.set_placeholder_text("Enter URL and press Enter...")
    parent_window.url_entry.set_hexpand(True)
    parent_window.url_entry.connect("activate", parent_window.on_url_activated)
    nav_bar.append(parent_window.url_entry)

    parent_window.eyedropper_btn = Gtk.Button(icon_name="color-select-symbolic")
    parent_window.eyedropper_btn.set_tooltip_text("Eyedropper: Click an element to copy its locator")
    parent_window.eyedropper_btn.connect("clicked", parent_window.on_eyedropper_clicked)
    nav_bar.append(parent_window.eyedropper_btn)

    parent_window.detach_btn = Gtk.Button(icon_name="view-restore-symbolic")
    parent_window.detach_btn.set_tooltip_text("Detach Panel into Separate Window")
    parent_window.detach_btn.connect("clicked", parent_window.on_detach_toggle_clicked)
    nav_bar.append(parent_window.detach_btn)

    browser_box.append(nav_bar)

    if HAS_WEBKIT:
        parent_window.web_view = WebKit.WebView()
        parent_window.web_view.set_vexpand(True)
        parent_window.web_view.connect("notify::uri", parent_window.on_web_uri_changed)
        parent_window.web_view.connect("load-changed", parent_window.on_web_load_changed)
        
        try:
            content_manager = parent_window.web_view.get_user_content_manager()
            content_manager.register_script_message_handler("xpathHandler")
            content_manager.connect("script-message-received::xpathHandler", parent_window.on_xpath_received)
            
            content_manager.register_script_message_handler("recorderHandler")
            content_manager.connect("script-message-received::recorderHandler", parent_window.on_recorded_event_received)
        except Exception:
            pass

        parent_window.web_view.load_uri("https://duckduckgo.com")
        browser_box.append(parent_window.web_view)
    else:
        fallback_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        fallback_box.set_valign(Gtk.Align.CENTER)
        fallback_box.set_halign(Gtk.Align.CENTER)
        fallback_box.set_vexpand(True)
        
        lbl = Gtk.Label(label="WebKitGTK (WebKit 6.0) is not available.\nEmbedded browser preview requires python3-webkit6.")
        lbl.set_justify(Gtk.Justification.CENTER)
        fallback_box.append(lbl)
        browser_box.append(fallback_box)

    parent_window.browser_log_buffer = Gtk.TextBuffer()
    parent_window.browser_log_text_view = Gtk.TextView(buffer=parent_window.browser_log_buffer)
    parent_window.browser_log_text_view.set_editable(False)
    parent_window.browser_log_text_view.set_monospace(True)
    parent_window.browser_log_text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)

    parent_window.browser_log_scrolled = Gtk.ScrolledWindow()
    parent_window.browser_log_scrolled.set_child(parent_window.browser_log_text_view)
    parent_window.browser_log_scrolled.set_size_request(-1, 140)
    parent_window.browser_log_scrolled.set_visible(False)
    parent_window.browser_log_scrolled.add_css_class("log-console")
    browser_box.append(parent_window.browser_log_scrolled)

    browser_status_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    browser_status_bar.add_css_class("status-bar")

    parent_window.record_btn = Gtk.Button(label="Record Actions")
    parent_window.record_btn.set_icon_name("media-record-symbolic")
    parent_window.record_btn.add_css_class("pill")
    parent_window.record_btn.connect("clicked", parent_window.on_record_clicked)
    browser_status_bar.append(parent_window.record_btn)

    parent_window.browser_status_lbl = Gtk.Label(label="Recorder idle")
    parent_window.browser_status_lbl.set_halign(Gtk.Align.START)
    parent_window.browser_status_lbl.set_hexpand(True)
    parent_window.browser_status_lbl.set_ellipsize(3)
    browser_status_bar.append(parent_window.browser_status_lbl)

    parent_window.browser_expand_log_btn = Gtk.Button(label="Expand Log")
    parent_window.browser_expand_log_btn.add_css_class("flat")
    parent_window.browser_expand_log_btn.connect("clicked", parent_window.on_browser_expand_log_clicked)
    browser_status_bar.append(parent_window.browser_expand_log_btn)

    browser_box.append(browser_status_bar)
    return browser_box
