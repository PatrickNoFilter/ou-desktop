"""Display-free tests for the workspace switcher helpers.  Run:  python3 -m unittest discover -s tests -v"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from oudesktop.shell.workspaces import dot_count, workspace_label  # noqa: E402


class WorkspaceLabelTests(unittest.TestCase):
    def test_name_is_used(self):
        self.assertEqual(workspace_label("Work", 2), "Work")
        self.assertEqual(workspace_label("  Chat  ", 0), "Chat")

    def test_blank_or_missing_name_falls_back_to_number(self):
        self.assertEqual(workspace_label(None, 0), "1")
        self.assertEqual(workspace_label("", 2), "3")
        self.assertEqual(workspace_label("   ", 4), "5")

    def test_default_wm_name_is_replaced_by_the_number(self):
        self.assertEqual(workspace_label("Workspace 3", 2), "3")

    def test_custom_name_that_looks_default_is_kept_on_another_workspace(self):
        self.assertEqual(workspace_label("Workspace 3", 3), "Workspace 3")


class DotCountTests(unittest.TestCase):
    def test_counts(self):
        self.assertEqual(dot_count(0), 0)
        self.assertEqual(dot_count(1), 1)
        self.assertEqual(dot_count(3), 3)

    def test_capped(self):
        self.assertEqual(dot_count(4), 3)
        self.assertEqual(dot_count(50), 3)
        self.assertEqual(dot_count(50, limit=5), 5)

    def test_negative(self):
        self.assertEqual(dot_count(-1), 0)


if __name__ == "__main__":
    unittest.main()
