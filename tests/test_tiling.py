"""Display-free tests for the tiling geometry.  Run:  python3 -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")

from oudesktop import tiling  # noqa: E402
from oudesktop.config import Config  # noqa: E402


class FakeConfig:
    def __init__(self, **values):
        self.values = values

    def get(self, path, default=None):
        return self.values.get(path, default)


class FakeRect:
    def __init__(self, x, y, width, height):
        self.x, self.y, self.width, self.height = x, y, width, height


class FakeMonitor:
    def __init__(self, width=1920, height=1080, workarea=None):
        self.geometry = FakeRect(0, 0, width, height)
        self.workarea = workarea or FakeRect(0, 0, width, height)

    def get_geometry(self):
        return self.geometry

    def get_workarea(self):
        return self.workarea


class SplitTest(unittest.TestCase):
    def test_two_columns_leave_a_gap_around_and_between(self):
        spans = tiling.split(0, 1920, 2, 8)
        self.assertEqual(spans, [(8, 948), (964, 948)])
        self.assertEqual(spans[0][0] + spans[0][1] + 8, spans[1][0])
        self.assertEqual(spans[1][0] + spans[1][1] + 8, 1920)

    def test_last_span_takes_the_rounding_leftover(self):
        spans = tiling.split(0, 1000, 3, 0)
        self.assertEqual(spans[-1][0] + spans[-1][1], 1000)
        self.assertEqual(sum(size for _pos, size in spans), 1000)

    def test_single_cell_is_inset_by_the_gap(self):
        self.assertEqual(tiling.split(10, 100, 1, 5), [(15, 90)])

    def test_zero_gap_fills_the_length(self):
        spans = tiling.split(0, 900, 3, 0)
        self.assertEqual([size for _pos, size in spans], [300, 300, 300])


class CellTest(unittest.TestCase):
    def setUp(self):
        self.area = tiling.Area(0, 0, 1920, 1080)

    def test_cell_box_is_row_major(self):
        first = tiling.cell_box(self.area, 2, 2, 0, 0, 8)
        last = tiling.cell_box(self.area, 2, 2, 1, 1, 8)
        self.assertEqual((first.x, first.y), (8, 8))
        self.assertEqual(last.x + last.width + 8, 1920)
        self.assertEqual(last.y + last.height + 8, 1080)

    def test_layout_cells_lists_reading_order(self):
        cells = tiling.layout_cells(self.area, 3, 2, 4)
        self.assertEqual(len(cells), 6)
        self.assertEqual(cells[0].x, 4)
        self.assertEqual(cells[1].x, cells[0].x + cells[0].width + 4)
        self.assertEqual(cells[3].y, cells[0].y + cells[0].height + 4)

    def test_cell_at_clamps_outside_points(self):
        self.assertEqual(tiling.cell_at(self.area, 2, 2, -50, -50), (0, 0))
        self.assertEqual(tiling.cell_at(self.area, 2, 2, 5000, 5000), (1, 1))
        self.assertEqual(tiling.cell_at(self.area, 2, 2, 1900, 100), (1, 0))


class ResolveTest(unittest.TestCase):
    def test_named_layouts(self):
        cfg = FakeConfig()
        monitor = FakeMonitor()
        self.assertEqual(tiling.resolve("2", monitor, cfg), (2, 1))
        self.assertEqual(tiling.resolve("3", monitor, cfg), (3, 1))
        self.assertEqual(tiling.resolve("rows-3", monitor, cfg), (1, 3))
        self.assertEqual(tiling.resolve("grid-2x2", monitor, cfg), (2, 2))
        self.assertEqual(tiling.resolve("4x2", monitor, cfg), (4, 2))

    def test_auto_follows_the_screen_width(self):
        cfg = FakeConfig(**{"tiling.normal_columns": 2, "tiling.wide_columns": 3, "tiling.wide_min_width": 2560})
        self.assertEqual(tiling.resolve("auto", FakeMonitor(1920), cfg), (2, 1))
        self.assertEqual(tiling.resolve("auto", FakeMonitor(3840), cfg), (3, 1))

    def test_counts_are_clamped(self):
        self.assertEqual(tiling.resolve("0", FakeMonitor(), FakeConfig()), (1, 1))
        self.assertEqual(tiling.resolve("99", FakeMonitor(), FakeConfig()), (6, 1))

    def test_unknown_layout_raises(self):
        with self.assertRaises(ValueError):
            tiling.resolve("diagonal", FakeMonitor(), FakeConfig())


class FitCellsTest(unittest.TestCase):
    """A window that cannot be narrower than its minimum size must not overlap."""

    def setUp(self):
        self.area = tiling.Area(0, 34, 1920, 1046)

    def test_four_columns_fall_back_to_two_for_a_632_px_window(self):
        self.assertEqual(tiling.fit_cells(self.area, 4, 1, 8, 632, 0), (2, 1))

    def test_columns_that_fit_are_kept(self):
        self.assertEqual(tiling.fit_cells(self.area, 4, 1, 8, 470, 0), (4, 1))
        self.assertEqual(tiling.fit_cells(self.area, 3, 1, 8, 620, 0), (3, 1))

    def test_rows_are_clamped_by_the_minimum_height(self):
        self.assertEqual(tiling.fit_cells(self.area, 1, 3, 8, 0, 442), (1, 2))

    def test_a_single_column_is_never_given_up(self):
        self.assertEqual(tiling.fit_cells(self.area, 4, 1, 8, 4000, 4000), (1, 1))

    def test_without_a_minimum_size_nothing_changes(self):
        self.assertEqual(tiling.fit_cells(self.area, 4, 2, 8, 0, 0), (4, 2))

    def test_rows_are_added_so_every_window_gets_a_cell(self):
        self.assertEqual(tiling.fit_cells(self.area, 2, 1, 8, 640, 442, 4), (2, 2))

    def test_rows_added_for_the_count_are_still_clamped_by_the_minimum_height(self):
        self.assertEqual(tiling.fit_cells(self.area, 2, 1, 8, 640, 442, 8), (2, 2))

    def test_enough_cells_means_no_extra_rows(self):
        self.assertEqual(tiling.fit_cells(self.area, 2, 2, 8, 640, 442, 4), (2, 2))


class UsableTest(unittest.TestCase):
    def test_panel_space_is_removed(self):
        monitor = FakeMonitor(workarea=FakeRect(0, 34, 1920, 1046))
        area = tiling.usable(monitor)
        self.assertEqual((area.x, area.y, area.width, area.height), (0, 34, 1920, 1046))

    def test_unreported_workarea_falls_back_to_the_geometry(self):
        monitor = FakeMonitor(workarea=FakeRect(0, 0, 0, 0))
        area = tiling.usable(monitor)
        self.assertEqual((area.width, area.height), (1920, 1080))

    def test_workarea_larger_than_the_monitor_is_clipped(self):
        monitor = FakeMonitor(1920, 1080, workarea=FakeRect(-10, -10, 4000, 4000))
        area = tiling.usable(monitor)
        self.assertEqual((area.x, area.y, area.width, area.height), (0, 0, 1920, 1080))


class WorkspaceLayoutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = Config(os.path.join(self.tmp, "config.json"), watch=False)

    def test_unset_workspace_uses_auto(self):
        self.assertEqual(tiling.workspace_layout(self.cfg, 0), "auto")

    def test_layout_is_kept_per_workspace(self):
        tiling.set_workspace_layout(self.cfg, 1, "grid-2x2")
        self.assertEqual(tiling.workspace_layout(self.cfg, 1), "grid-2x2")
        self.assertEqual(tiling.workspace_layout(self.cfg, 0), "auto")

    def test_auto_clears_the_workspace(self):
        tiling.set_workspace_layout(self.cfg, 2, "3")
        tiling.set_workspace_layout(self.cfg, 2, "auto")
        self.assertEqual(tiling.workspace_layout(self.cfg, 2), "auto")
        self.assertNotIn("2", self.cfg.get("tiling.workspaces", {}))

    def test_layout_label(self):
        self.assertEqual(tiling.layout_label("grid-2x2"), "Grid 2 × 2")
        self.assertEqual(tiling.layout_label("custom"), "custom")


if __name__ == "__main__":
    unittest.main()
