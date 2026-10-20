# -*- coding: utf-8 -*-
"""The editor asks the application to close it."""

import unittest


class EditorCloseRequestTest(unittest.TestCase):
    def test_the_editor_asks_the_application_to_close_it(self):
        from types import SimpleNamespace
        from webstudio.ui.shell.closing import WindowClosingMixin
        from webstudio.ui.shell.session import WindowSessionMixin

        asked = []
        application = SimpleNamespace(
            close_editor=lambda editor: asked.append("close"),
            return_to_project_manager=lambda editor: asked.append("manager"))

        class Editor(WindowSessionMixin, WindowClosingMixin):
            def get_application(self):
                return application

            def destroy(self):
                asked.append("destroy")

        Editor()._return_to_project_manager()
        self.assertEqual(asked, ["close"])
        application.close_editor = None
        Editor()._return_to_project_manager()
        self.assertEqual(asked, ["close", "manager"])
        application.return_to_project_manager = None
        Editor()._return_to_project_manager()
        self.assertEqual(asked[-1], "destroy")


if __name__ == "__main__":
    unittest.main()
