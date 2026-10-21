# -*- coding: utf-8 -*-
"""The Windows single-instance guard does not start a second editor."""

import unittest
import uuid
from unittest import mock

from webstudio.icon_names import APP_ID
from webstudio.platform import single_instance


class SingleInstanceTest(unittest.TestCase):
    def test_default_name_is_local_and_app_specific(self):
        self.assertTrue(single_instance.DEFAULT_NAME.startswith("Local\\"))
        self.assertIn(APP_ID, single_instance.DEFAULT_NAME)

    def test_non_windows_is_a_no_op(self):
        with mock.patch.object(single_instance, "IS_WINDOWS", False), \
                mock.patch.object(
                    single_instance, "_create_mutex") as create:
            lock = single_instance.SingleInstance("test")
            self.assertTrue(lock.acquire())
            self.assertTrue(lock.acquire())
            lock.release()
            create.assert_not_called()

    def test_an_existing_mutex_is_closed_and_rejected(self):
        with mock.patch.object(single_instance, "IS_WINDOWS", True), \
                mock.patch.object(
                    single_instance, "_create_mutex",
                    return_value=(123, single_instance.ERROR_ALREADY_EXISTS)
                ), mock.patch.object(
                    single_instance, "_close_handle") as close:
            lock = single_instance.SingleInstance("test")
            self.assertFalse(lock.acquire())
            close.assert_called_once_with(123)

    def test_a_mutex_failure_still_lets_the_app_start(self):
        with mock.patch.object(single_instance, "IS_WINDOWS", True), \
                mock.patch.object(
                    single_instance, "_create_mutex",
                    side_effect=OSError("mutex unavailable")):
            lock = single_instance.SingleInstance("test")
            self.assertTrue(lock.acquire())
            lock.release()

    def test_release_closes_the_handle_once(self):
        with mock.patch.object(single_instance, "IS_WINDOWS", True), \
                mock.patch.object(
                    single_instance, "_create_mutex",
                    return_value=(55, 0)), \
                mock.patch.object(
                    single_instance, "_close_handle") as close:
            lock = single_instance.SingleInstance("test")
            self.assertTrue(lock.acquire())
            lock.release()
            lock.release()
            close.assert_called_once_with(55)

    @unittest.skipUnless(single_instance.IS_WINDOWS, "Windows named mutex")
    def test_a_named_mutex_is_exclusive_and_reusable(self):
        name = "Local\\WebStudio-test-" + uuid.uuid4().hex
        first = single_instance.SingleInstance(name)
        second = single_instance.SingleInstance(name)
        try:
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
        finally:
            first.release()
            second.release()
        third = single_instance.SingleInstance(name)
        try:
            self.assertTrue(third.acquire())
        finally:
            third.release()


if __name__ == "__main__":
    unittest.main()
