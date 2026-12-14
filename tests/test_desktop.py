"""Display-free tests for the desktop folder opener.  Run:  python3 -m unittest discover -s tests -v"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class OpenPathTests(unittest.TestCase):
    """Desktop._open_path picks file manager -> MIME handler -> terminal."""

    def _desktop(self):
        from oudesktop.shell.desktop import Desktop
        return Desktop.__new__(Desktop)

    def test_prefers_the_ou_file_manager(self):
        d = self._desktop()
        with mock.patch("oudesktop.shell.desktop.shutil.which", return_value="/usr/bin/ou-file-manager"), \
             mock.patch("oudesktop.shell.desktop.util.spawn") as spawn, \
             mock.patch("oudesktop.shell.desktop.util.spawn_shell") as sh:
            d._open_path("/tmp")
        spawn.assert_called_once_with(["/usr/bin/ou-file-manager", "/tmp"])
        sh.assert_not_called()

    def test_uses_the_mime_handler_when_available(self):
        d = self._desktop()
        with mock.patch("oudesktop.shell.desktop.shutil.which", return_value=None), \
             mock.patch("oudesktop.shell.desktop.util.out", return_value="some-file-manager.desktop"), \
             mock.patch("oudesktop.shell.desktop.util.spawn") as spawn, \
             mock.patch("oudesktop.shell.desktop.util.spawn_shell") as sh:
            d._open_path("/tmp")
        spawn.assert_called_once_with(["xdg-open", "/tmp"])
        sh.assert_not_called()

    def test_falls_back_to_a_terminal(self):
        d = self._desktop()
        with mock.patch("oudesktop.shell.desktop.shutil.which", return_value=None), \
             mock.patch("oudesktop.shell.desktop.util.out", return_value=""), \
             mock.patch("oudesktop.shell.desktop.util.spawn") as spawn, \
             mock.patch("oudesktop.shell.desktop.util.spawn_shell") as sh:
            d._open_path("/tmp")
        spawn.assert_not_called()
        sh.assert_called_once()
        self.assertIn('cd "/tmp"', sh.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
