# -*- coding: utf-8 -*-
"""UX-13: variable settings offer both a picker and an expression field."""

import unittest

from tests.support import require_gtk


@require_gtk
class VariableExpressionWidgetTest(unittest.TestCase):
    def test_variable_view_has_picker_and_expression(self):
        from webstudio.actions.registry import get_spec
        from webstudio.actions.ui.dialog_views import VariableView

        param = get_spec("Copy_Variable").param("destination")
        view = VariableView(None, param, "")
        self.assertIsNotNone(view.entry)
        self.assertIsNotNone(view.button)
        self.assertIsNone(view.button.get_label())
        self.assertIsNotNone(view.picker)
        self.assertIn("linked", view.picker.get_css_classes())
        self.assertIs(view.picker.get_first_child(), view.entry)
        view.entry.set_text('= "item_" + @index')
        self.assertEqual(view.get(), '= "item_" + @index')

    def test_every_variable_setting_uses_the_expression_widget(self):
        from webstudio.actions.registry import ACTION_SPECS
        from webstudio.actions.spec import ParamType
        from webstudio.actions.ui.dialog_views import VariableView

        for spec in ACTION_SPECS:
            for param in spec.params_with_retry:
                if param.type is not ParamType.VARIABLE:
                    continue
                view = VariableView(None, param, "")
                self.addCleanup(view.row.destroy)
                self.assertIsNotNone(
                    view.entry, f"{spec.name}.{param.key}")


if __name__ == "__main__":
    unittest.main()
