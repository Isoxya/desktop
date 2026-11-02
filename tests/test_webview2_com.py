# -*- coding: utf-8 -*-
"""COM callback and pointer helpers used by the WebView2 binding."""

import ctypes
import unittest
from unittest import mock

from webstudio.browser.chromium import com


class _RecordingCallback(com.ComCallback):
    IID = com.IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler

    def __init__(self):
        self.seen = []
        super().__init__()

    def handle(self, result, pointer):
        self.seen.append((result, pointer))


class GuidTest(unittest.TestCase):
    def test_guid_equality(self):
        first = com.guid(1, 2, 3, (4, 5, 6, 7, 8, 9, 10, 11))
        second = com.guid(1, 2, 3, (4, 5, 6, 7, 8, 9, 10, 11))
        third = com.guid(1, 2, 3, (4, 5, 6, 7, 8, 9, 10, 12))
        self.assertTrue(com.guid_equal(first, second))
        self.assertFalse(com.guid_equal(first, third))


class HResultTest(unittest.TestCase):
    def test_success_and_failure(self):
        self.assertEqual(com.check_hresult(0), 0)
        with self.assertRaises(com.ComError) as caught:
            com.check_hresult(com.E_FAIL, "test")
        self.assertEqual(caught.exception.result, com.E_FAIL)
        self.assertIn("80004005", str(caught.exception))


class CallbackTest(unittest.TestCase):
    def test_query_interface_accepts_unknown_and_its_iid(self):
        callback = _RecordingCallback()
        out = ctypes.c_void_p()
        result = callback._vtable.QueryInterface(
            callback.pointer,
            ctypes.byref(com.IID_IUnknown),
            ctypes.byref(out),
        )
        self.assertEqual(result, com.S_OK)
        self.assertEqual(out.value, callback.pointer.value)

        out = ctypes.c_void_p()
        result = callback._vtable.QueryInterface(
            callback.pointer,
            ctypes.byref(callback.IID),
            ctypes.byref(out),
        )
        self.assertEqual(result, com.S_OK)
        self.assertEqual(out.value, callback.pointer.value)

    def test_query_interface_rejects_other_iids(self):
        callback = _RecordingCallback()
        out = ctypes.c_void_p()
        other = com.guid(9, 9, 9, (9, 9, 9, 9, 9, 9, 9, 9))
        result = callback._vtable.QueryInterface(
            callback.pointer, ctypes.byref(other), ctypes.byref(out))
        self.assertEqual(result, com.E_NOINTERFACE)
        self.assertFalse(out.value)

    def test_add_ref_release_and_invoke(self):
        callback = _RecordingCallback()
        self.assertEqual(callback._vtable.AddRef(callback.pointer), 2)
        self.assertEqual(callback._vtable.Release(callback.pointer), 1)
        result = callback._vtable.Invoke(callback.pointer, 0, None)
        self.assertEqual(result, com.S_OK)
        self.assertEqual(callback.seen, [(0, None)])


class EventHandlerTest(unittest.TestCase):
    def test_event_callback_dispatches_sender_and_args(self):
        class RecordingEvent(com.ComEventHandler):
            IID = com.IID_ICoreWebView2DocumentTitleChangedEventHandler

            def __init__(self):
                self.seen = []
                super().__init__()

            def handle(self, sender, args):
                self.seen.append((sender, args))

        callback = RecordingEvent()
        result = callback._vtable.Invoke(callback.pointer, 123, 456)
        self.assertEqual(result, com.S_OK)
        self.assertEqual(callback.seen, [(123, 456)])


class ComPtrTest(unittest.TestCase):
    def test_vtable_dispatch(self):
        def add_one(_this, value):
            return value + 1

        function = com.CALLBACK(ctypes.c_int32, ctypes.c_void_p,
                                ctypes.c_int)(add_one)
        table = (ctypes.c_void_p * 1)(ctypes.cast(function, ctypes.c_void_p))

        class FakeObject(ctypes.Structure):
            _fields_ = [("lpVtbl", ctypes.POINTER(ctypes.c_void_p))]

        fake = FakeObject(ctypes.cast(table, ctypes.POINTER(ctypes.c_void_p)))
        pointer = com.ComPtr(ctypes.cast(ctypes.pointer(fake), ctypes.c_void_p))
        self.assertEqual(
            pointer.invoke(0, ctypes.c_int32, [ctypes.c_int], [41]), 42)

    def test_add_ref_uses_the_iunknown_slot(self):
        calls = []

        def add_ref(_this):
            calls.append(1)
            return 2

        function = com.CALLBACK(com.ULONG, ctypes.c_void_p)(add_ref)
        table = (ctypes.c_void_p * 3)(
            None, ctypes.cast(function, ctypes.c_void_p), None)

        class FakeObject(ctypes.Structure):
            _fields_ = [("lpVtbl", ctypes.POINTER(ctypes.c_void_p))]

        fake = FakeObject(ctypes.cast(table, ctypes.POINTER(ctypes.c_void_p)))
        pointer = com.ComPtr(ctypes.cast(ctypes.pointer(fake), ctypes.c_void_p))
        self.assertEqual(pointer.add_ref(), 2)
        self.assertEqual(calls, [1])


class StringTest(unittest.TestCase):
    def test_read_string_does_not_free_caller_owned_text(self):
        value = ctypes.c_wchar_p("owned by WebView2")
        with mock.patch.object(com, "co_task_mem_free") as free:
            self.assertEqual(com.read_string(value), "owned by WebView2")
        free.assert_not_called()

    def test_take_string_frees_output_parameter_text(self):
        value = ctypes.c_wchar_p("owned by the caller")
        with mock.patch.object(com, "co_task_mem_free") as free:
            self.assertEqual(com.take_string(value), "owned by the caller")
        free.assert_called_once_with(value)


if __name__ == "__main__":
    unittest.main()
