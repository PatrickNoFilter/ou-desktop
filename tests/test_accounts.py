"""Display-free tests for Settings -> Account.  Run: python3 -m unittest discover -s tests"""
import os
import pwd
import struct
import sys
import tempfile
import time
import unittest
import zlib
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from oudesktop import account_actions, accounts  # noqa: E402


def png_bytes(width=8, height=8):
    raw = b"".join(b"\x00" + b"\x00\x00\x00\xff" * width for _ in range(height))

    def chunk(kind, payload):
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


class HelperTests(unittest.TestCase):
    def test_png_check_accepts_a_real_png(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
        tmp.write(png_bytes())
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        account_actions._png_ok(tmp.name)

    def test_png_check_rejects_other_formats(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        tmp.write(b"\xff\xd8\xff\xe0" + b"\x00" * 60)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        with self.assertRaises(accounts.AccountError):
            account_actions._png_ok(tmp.name)

    def test_image_format_sniffs(self):
        cases = {b"\x89PNG\r\n\x1a\n": "png", b"\xff\xd8\xff\xdb": "jpeg",
                 b"GIF89a": "gif", b"RIFF0000WEBPVP8 ": "webp", b"BM000000": "bmp",
                 b"plain text..": ""}
        for data, expected in cases.items():
            tmp = tempfile.NamedTemporaryFile(delete=False)
            tmp.write(data + b"\x00" * 24)
            tmp.close()
            self.addCleanup(os.unlink, tmp.name)
            self.assertEqual(accounts.image_format(tmp.name), expected)

    def test_display_name_validation(self):
        with self.assertRaises(accounts.AccountError):
            account_actions.set_display_name("")
        for bad in ("a" * 200, "Name{", "Name;", "Name\x00"):
            with self.assertRaises(accounts.AccountError):
                account_actions.set_display_name(bad)

    def test_face_is_copied_with_backup_and_removed(self):
        tmp = tempfile.mkdtemp()
        icons, home = os.path.join(tmp, "icons"), os.path.join(tmp, "home")
        os.makedirs(home)
        user = pwd.getpwuid(os.getuid()).pw_name
        source = os.path.join(tmp, "new.png")
        with open(source, "wb") as fh:
            fh.write(png_bytes())
        with open(os.path.join(home, ".face"), "wb") as fh:
            fh.write(b"old face")
        real = pwd.getpwnam

        def fake_passwd(name):
            pw = real(name)
            return pwd.struct_passwd((pw.pw_name, pw.pw_passwd, pw.pw_uid, pw.pw_gid,
                                      pw.pw_gecos, home, pw.pw_shell))

        with mock.patch.object(accounts, "ACCOUNTS_ICONS", icons), \
             mock.patch.object(pwd, "getpwnam", fake_passwd):
            account_actions.set_face(source)
            with open(os.path.join(icons, user), "rb") as fh:
                self.assertEqual(fh.read(), open(source, "rb").read())
            with open(os.path.join(home, ".face"), "rb") as fh:
                self.assertEqual(fh.read(), open(source, "rb").read())
            self.assertTrue(os.path.exists(os.path.join(home, ".face.ou-account.bak")))
            account_actions.clear_face()
            self.assertFalse(os.path.exists(os.path.join(icons, user)))

    def test_face_rejects_a_jpeg(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        tmp.write(b"\xff\xd8\xff\xe0" + b"\x00" * 64)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        with self.assertRaises(accounts.AccountError):
            account_actions.set_face(tmp.name)

    def test_switch_writes_accounts_service_without_losing_other_keys(self):
        tmp = tempfile.mkdtemp()
        user = pwd.getpwuid(os.getuid()).pw_name
        path = os.path.join(tmp, user)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("[User]\nLanguage=en_GB.UTF-8\nXSession=ou-desktop\n")
        with mock.patch.object(accounts, "ACCOUNTS_DIR", tmp):     # path only; no backup of /etc here
            account_actions._write_accounts_service(user, {"Name": "Ada Lovelace"})
            text = open(path, encoding="utf-8").read()
            self.assertIn("Name=Ada Lovelace", text)
            self.assertIn("XSession=ou-desktop", text)
            self.assertIn("Language=en_GB.UTF-8", text)
            account_actions._write_accounts_service(user, {"Name": "Grace Hopper"})
            text = open(path, encoding="utf-8").read()
            self.assertEqual(text.count("Name="), 1)
            self.assertIn("Name=Grace Hopper", text)
            self.assertTrue(os.path.exists(path + ".ou-account.bak"))


class ReadingTests(unittest.TestCase):
    def test_info_for_the_current_user(self):
        info = accounts.info()
        user = pwd.getpwuid(os.getuid()).pw_name
        self.assertEqual(info["user"], user)
        self.assertTrue(info["readable"])
        self.assertIn(info["pw"], ("set", "locked", "locked (disabled)", "unreadable", "empty"))
        self.assertIn("faces", info)
        self.assertIsInstance(info["last"], list)
        self.assertIsInstance(info["admin"], bool)

    def test_info_never_raises_for_unknown_user(self):
        info = accounts.info("no-such-user-xyz")
        self.assertEqual(info["name"], "")
        self.assertFalse(info["readable"])

    def test_last_logins_is_best_effort(self):
        self.assertIsInstance(accounts.last_logins("no-such-user-xyz"), list)
        self.assertEqual(accounts.last_logins("x", path="/nonexistent/file"), [])

    def test_last_logins_decodes_a_real_layout(self):
        tmp = tempfile.NamedTemporaryFile(delete=False)
        now = int(time.time())
        data = bytearray()
        for user, line, when in ((b"smoketest", b"pts/1", now), (b"smoketest", b"tty1", now - 60),
                                 (b"other", b"pts/2", now)):
            record = bytearray(384)
            for key, value in ((0, b"\x07\x00"), (12, user.ljust(32, b"\x00")),
                               (44, line), (76, b"localhost"),
                               (368, when.to_bytes(4, "little"))):
                record[key:key + len(value)] = value
            data += record
        tmp.write(bytes(data))
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        entries = accounts.last_logins("smoketest", path=tmp.name)
        self.assertEqual([e["line"] for e in entries], ["tty1", "pts/1"])
        self.assertTrue(all(e["host"] == "localhost" for e in entries))

    def test_shadow_age_is_parsed(self):
        text = "fake:" + "x" * 20 + ":19000:0:90:7:::\n"
        tmp = tempfile.NamedTemporaryFile("w", delete=False)
        tmp.write(text)
        tmp.close()
        self.addCleanup(os.unlink, tmp.name)
        real_open = open

        def fake_open(path, *a, **kw):
            return real_open(tmp.name if path == "/etc/shadow" else path, *a, **kw)

        with mock.patch("builtins.open", fake_open):
            age = accounts._age("fake")
        self.assertEqual(age["changed_days"], 19000)
        self.assertEqual(age["expires_days"], 90)
        self.assertEqual(age["warn_days"], 7)
        self.assertTrue(age["changed_on"])


if __name__ == "__main__":
    unittest.main()
