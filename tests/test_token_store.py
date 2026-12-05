"""Run with the project's Windows interpreter: python -m unittest discover -s tests."""
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import token_store


class TokenFormat(unittest.TestCase):
    def test_pywintypes_unicode_write_and_utf16_read(self):
        record = {}
        def write(item, flags):
            blob = item["CredentialBlob"]
            if not isinstance(blob, str):
                raise TypeError("Objects of type 'bytes' can not be converted to Unicode.")
            record["CredentialBlob"] = blob.encode("utf-16-le")
        cred = SimpleNamespace(CredWrite=write, CredRead=lambda *args: record,
                               CRED_TYPE_GENERIC=1, CRED_PERSIST_LOCAL_MACHINE=2)
        with patch.dict(sys.modules, win32cred=cred, pywintypes=SimpleNamespace(error=OSError)):
            token_store.write_token("123:test", "example")
            self.assertEqual(token_store.read_token(), "123:test")

    @unittest.skipUnless(sys.platform == "win32", "Requires Windows Credential Manager")
    def test_windows_save_replace_read(self):
        import win32cred
        unique_target = "TelegramPCPanel/Test/" + str(uuid4())
        with patch.object(token_store, "TARGET", unique_target):
            self.assertIsNone(token_store.read_token())
            token_store.write_token("123:test-one", "test")
            self.addCleanup(win32cred.CredDelete, unique_target, win32cred.CRED_TYPE_GENERIC, 0)
            self.assertEqual(token_store.read_token(), "123:test-one")
            token_store.write_token("123:test-two", "test")
            self.assertEqual(token_store.read_token(), "123:test-two")
