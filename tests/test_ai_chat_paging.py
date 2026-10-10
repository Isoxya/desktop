# -*- coding: utf-8 -*-
"""A long AI conversation builds its newest messages and the rest on demand."""

import unittest

from tests.support import require_gtk


def conversation(count):
    chat = []
    for index in range(count):
        if index % 3 == 1:
            chat.append({
                "role": "tool", "name": "get_action", "status": "done",
                "content": f"result {index}", "arguments": {"id": index},
                "id": f"m{index}"})
        else:
            chat.append({
                "role": "user" if index % 3 == 0 else "assistant",
                "content": f"message {index}", "id": f"m{index}"})
    return chat


@require_gtk
class ChatPagingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Adw", "1")
        from gi.repository import Adw

        Adw.init()

    def window(self, count):
        """The AI panel on its own: a real chat view without the editor."""
        from gi.repository import Adw, Gtk

        from webstudio.ai.ui.panel import AIPanelMixin

        class Host(Adw.Window, AIPanelMixin):
            def _ai_mode(self):
                return "build"

            def _ai_has_active_run(self):
                return False

            def save_ai_chat(self):
                pass

            def request_save(self, *_args, **_kwargs):
                pass

        window = Host()
        self.addCleanup(window.destroy)
        window.ai_chat = []
        window.ai_run = None
        window.ai_mode = "build"
        window.ai_config = {}
        window.ai_auto_approve_edits = False
        window._ai_approval_waiters = {}
        window._ai_answer_waiters = {}
        window._ai_run_id = 0
        window.ai_clear_btn = Gtk.Button()
        window.set_content(window._build_ai_view())
        window.ai_panel_ready = True
        window.set_ai_chat(conversation(count))
        return window

    def built_messages(self, window):
        return [parts["message"] for parts in window.ai_rows.values()]

    def test_only_the_newest_messages_are_built(self):
        from webstudio.ai.ui.chat_pages import CHAT_PAGE

        window = self.window(200)
        built = self.built_messages(window)
        self.assertEqual(len(built), CHAT_PAGE)
        self.assertIs(built[-1], window.ai_chat[-1])
        self.assertIs(built[0], window.ai_chat[200 - CHAT_PAGE])
        self.assertEqual(window._ai_first_built, 200 - CHAT_PAGE)
        self.assertTrue(window.ai_earlier_list.get_visible())
        label = window.ai_earlier_row.get_child().get_label()
        self.assertIn(f"{200 - CHAT_PAGE:,} hidden", label)

    def test_a_short_conversation_has_no_earlier_row(self):
        window = self.window(5)
        self.assertEqual(len(self.built_messages(window)), 5)
        self.assertFalse(window.ai_earlier_list.get_visible())
        self.assertIsNone(window.ai_earlier_row)

    def test_loading_earlier_messages_builds_them_in_order(self):
        from webstudio.ai.ui import chat_pages

        window = self.window(200)
        before = window._ai_first_built
        built = chat_pages.load_earlier(window, 30, immediate=True)
        self.assertEqual(built, 30)
        self.assertEqual(window._ai_first_built, before - 30)
        messages = {id(parts["message"]) for parts in window.ai_rows.values()}
        for message in window.ai_chat[before - 30:before]:
            self.assertIn(id(message), messages)
        # Document order, top to bottom, follows the conversation.
        order = []
        child = window.ai_history.get_first_child()
        while child is not None:
            row = child.get_first_child()
            while row is not None:
                parts = window.ai_rows.get(row)
                if parts is not None:
                    order.append(window.ai_chat.index(parts["message"]))
                row = row.get_next_sibling()
            child = child.get_next_sibling()
        self.assertEqual(order, sorted(order))
        self.assertEqual(order, list(range(before - 30, before)))

    def test_history_is_split_into_small_lists(self):
        from webstudio.ai.ui import chat_pages

        window = self.window(200)
        chat_pages.load_earlier(window, 40, immediate=True)
        lists = []
        child = window.ai_history.get_first_child()
        while child is not None:
            if child is not window.ai_earlier_list:
                count = 0
                row = child.get_first_child()
                while row is not None:
                    count += 1
                    row = row.get_next_sibling()
                lists.append(count)
            child = child.get_next_sibling()
        self.assertTrue(all(count <= chat_pages.CHUNK_ROWS for count in lists))
        self.assertEqual(sum(lists), 40)

    def test_loading_everything_removes_the_earlier_row(self):
        from webstudio.ai.ui import chat_pages

        window = self.window(60)
        chat_pages.load_earlier(window, 1000, immediate=True)
        self.assertEqual(window._ai_first_built, 0)
        self.assertEqual(len(self.built_messages(window)), 60)
        self.assertIsNone(window.ai_earlier_row)
        self.assertFalse(window.ai_earlier_list.get_visible())

    def test_a_rebuild_keeps_what_was_revealed_and_a_new_chat_resets(self):
        from webstudio.ai.ui import chat_pages

        window = self.window(200)
        chat_pages.load_earlier(window, 24, immediate=True)
        shown = len(self.built_messages(window))
        window.render_ai_chat()
        self.assertEqual(len(self.built_messages(window)), shown)
        window.set_ai_chat(conversation(200))
        self.assertEqual(len(self.built_messages(window)),
                         chat_pages.CHAT_PAGE)

    def test_a_new_message_goes_to_the_end(self):
        window = self.window(200)
        message = {"role": "user", "content": "newest", "id": "new"}
        window.ai_chat.append(message)
        window._add_ai_message("user", "newest", "", message=message)
        self.assertIs(self.built_messages(window)[-1], message)
        self.assertIs(window.ai_log.get_last_child().get_parent(), window.ai_log)

    def test_clearing_the_chat_clears_the_history(self):
        from webstudio.ai.ui import chat_pages

        window = self.window(200)
        chat_pages.load_earlier(window, 24, immediate=True)
        window.set_ai_chat([])
        self.assertEqual(window.ai_rows, {})
        self.assertFalse(window.ai_earlier_list.get_visible())
        count = 0
        child = window.ai_history.get_first_child()
        while child is not None:
            count += 1
            child = child.get_next_sibling()
        self.assertEqual(count, 1)

    def test_loading_in_the_background_adds_rows_a_frame_at_a_time(self):
        from gi.repository import GLib

        from webstudio.ai.ui import chat_pages

        window = self.window(200)
        window.present()
        before = len(self.built_messages(window))
        chat_pages.load_earlier(window, 6)
        self.assertEqual(len(self.built_messages(window)), before)
        context = GLib.MainContext.default()
        for _ in range(400):
            while context.pending():
                context.iteration(False)
            if len(self.built_messages(window)) >= before + 6:
                break
            GLib.usleep(5000)
        self.assertEqual(len(self.built_messages(window)), before + 6)


if __name__ == "__main__":
    unittest.main()
