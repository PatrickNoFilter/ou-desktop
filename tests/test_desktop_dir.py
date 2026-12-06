"""Display-free tests for the validated XDG user-dir helpers.

The bug: a fresh image leaves XDG_DESKTOP_DIR="$HOME/" in ~/.config/user-dirs.dirs,
and GLib hands that straight back -- so the desktop shows the whole home folder
as icons.  user_dir() must reject $HOME and use the conventional fallback.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib  # noqa: E402

from oudesktop import util  # noqa: E402


class UserDirTests(unittest.TestCase):
    def _resolve(self, kind, glib_value, fallback):
        with mock.patch.object(util.GLib, "get_user_special_dir", return_value=glib_value):
            return util.user_dir(kind, fallback)

    def test_home_as_desktop_falls_back(self):
        home = os.path.expanduser("~")
        self.assertEqual(self._resolve("DESKTOP", home, "~/Desktop"),
                         os.path.expanduser("~/Desktop"))

    def test_valid_desktop_is_kept(self):
        p = os.path.expanduser("~/Desktop")
        self.assertEqual(self._resolve("DESKTOP", p, "~/Desktop"), p)

    def test_none_falls_back(self):
        self.assertEqual(self._resolve("DESKTOP", None, "~/Desktop"),
                         os.path.expanduser("~/Desktop"))

    def test_relative_path_falls_back(self):
        self.assertEqual(self._resolve("DESKTOP", "Desktop", "~/Desktop"),
                         os.path.expanduser("~/Desktop"))

    def test_pictures_uses_xdg_value(self):
        p = "/srv/media/pictures"
        self.assertEqual(self._resolve("PICTURES", p, "~/Pictures"), p)


if __name__ == "__main__":
    unittest.main()
