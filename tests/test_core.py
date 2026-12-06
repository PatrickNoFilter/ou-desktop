"""Display-free tests.  Run:  python3 -m unittest discover -s tests -v"""
import json
import os
import pwd
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
from gi.repository import GLib  # noqa: E402

from oudesktop import autologin, theme, util  # noqa: E402
from oudesktop.backends import audio, bluetooth, network  # noqa: E402
from oudesktop.config import DEFAULTS, Config  # noqa: E402
from oudesktop.notifyd import NotificationCenter, sanitize_markup  # noqa: E402
from oudesktop.services import Latest  # noqa: E402
from oudesktop.sni import SNIItem  # noqa: E402


def pump(ms=50):
    ctx = GLib.MainContext.default()
    end = time.time() + ms / 1000
    while time.time() < end:
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.005)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "config.json")

    def test_defaults_when_missing(self):
        c = Config(self.path, watch=False)
        self.assertEqual(c.get("panel.height"), DEFAULTS["panel"]["height"])

    def test_partial_file_is_merged_with_defaults(self):
        json.dump({"panel": {"height": 50}}, open(self.path, "w"))
        c = Config(self.path, watch=False)
        self.assertEqual(c.get("panel.height"), 50)
        self.assertEqual(c.get("panel.position"), "top")          # untouched default survives
        self.assertIn("quick", c.data)

    def test_corrupt_file_falls_back_to_defaults(self):
        open(self.path, "w").write("{not json")
        c = Config(self.path, watch=False)
        self.assertEqual(c.get("dock.icon_size"), 44)

    def test_set_emits_changed_and_saves_atomically(self):
        c = Config(self.path, watch=False)
        seen = []
        c.connect("changed", lambda _c, s: seen.append(s))
        c.set("dock.icon_size", 60)
        c.set("dock.icon_size", 60)                                # no-op: same value
        pump(400)
        self.assertEqual(seen, ["dock"])
        self.assertEqual(json.load(open(self.path))["dock"]["icon_size"], 60)
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_external_edit_is_picked_up(self):
        c = Config(self.path, watch=True)
        seen = []
        c.connect("changed", lambda _c, s: seen.append(s))
        d = json.loads(json.dumps(DEFAULTS)); d["appearance"]["mode"] = "night"
        tmp = self.path + ".x"; json.dump(d, open(tmp, "w")); os.replace(tmp, self.path)
        pump(800)
        self.assertEqual(c.get("appearance.mode"), "night")
        self.assertIn("appearance", seen)


class NetworkParsing(unittest.TestCase):
    def test_split_handles_escaped_colons(self):
        self.assertEqual(network._split(r"*:My\:SSID:77:WPA2"), ["*", "My:SSID", "77", "WPA2"])
        self.assertEqual(network._split("a::c"), ["a", "", "c"])
        self.assertEqual(network._split(r"back\\slash:x"), ["back\\slash", "x"])

    def test_wifi_list_dedupes_sorts_and_flags(self):
        fake = {
            "connection": "OU-Home:802-11-wireless\nWired:802-3-ethernet",
            "wifi": "  :Cafe:40:WPA2\n*:OU-Home:88:WPA2\n  :Cafe:71:WPA2\n  ::55:WPA2\n  :Open:20:--",
        }
        def fake_out(argv, timeout=4.0):
            return fake["connection"] if "connection" in argv else fake["wifi"]
        with mock.patch.object(util, "DEMO", False), mock.patch.object(util, "out", fake_out):
            nets = network.wifi_list()
        self.assertEqual([n["ssid"] for n in nets], ["OU-Home", "Cafe", "Open"])   # hidden SSID dropped, in-use first
        self.assertTrue(nets[0]["in_use"] and nets[0]["known"])
        cafe = nets[1]
        self.assertEqual(cafe["signal"], 71)                                         # strongest duplicate wins
        self.assertTrue(cafe["secure"] and not cafe["known"])
        self.assertFalse(nets[2]["secure"])


class AudioBluetooth(unittest.TestCase):
    def test_sink_kind_detection(self):
        self.assertEqual(audio._kind({"name": "bluez_output.AA_BB.1"}), "bluetooth")
        self.assertEqual(audio._kind({"name": "alsa_output.pci.hdmi-stereo"}), "hdmi")
        self.assertEqual(audio._kind({"name": "alsa_output.pci.analog", "active_port": "analog-output-headphones"}), "headphones")
        self.assertEqual(audio._kind({"name": "alsa_output.pci.analog"}), "speaker")

    def test_sinks_parse_pactl_json(self):
        data = [{"name": "a", "description": "Speakers", "mute": False, "index": 1, "properties": {},
                 "volume": {"front-left": {"value_percent": "45%"}, "front-right": {"value_percent": "50%"}}},
                {"name": "b", "description": "HDMI", "mute": True, "index": 2, "properties": {}, "volume": {}}]
        def fake_out(argv, timeout=4.0):
            return json.dumps(data) if "list" in argv else "a"
        with mock.patch.object(util, "DEMO", False), mock.patch.object(util, "out", fake_out):
            s = audio.sinks()
        self.assertEqual(s[0]["vol"], 50)                                            # loudest channel
        self.assertTrue(s[0]["is_default"] and not s[1]["is_default"])
        self.assertTrue(s[1]["mute"])

    def test_bluetooth_device_info(self):
        text = "Device AA:BB\n\tAlias: Buds\n\tName: Buds raw\n\tIcon: audio-headphones\n\tPaired: yes\n\tConnected: yes\n\tBattery Percentage: 0x50 (80)"
        with mock.patch.object(util, "out", lambda argv, timeout=4.0: text):
            d = bluetooth._device_info("AA:BB")
        self.assertEqual((d["name"], d["paired"], d["connected"], d["battery"]), ("Buds", True, True, 80))


class Markup(unittest.TestCase):
    def test_sanitize(self):
        self.assertEqual(sanitize_markup("5 < 6 &amp; ok"), "5 &lt; 6 &amp; ok")
        self.assertEqual(sanitize_markup("a<br/>b"), "a\nb")
        self.assertNotIn("<script", sanitize_markup("<script>x</script>hi"))
        out = sanitize_markup("<b>bold <i>never closed")
        self.assertEqual(out.count("<b>"), out.count("</b>"))
        self.assertEqual(out.count("<i>"), out.count("</i>"))
        self.assertEqual(sanitize_markup("<img src=x>text"), "text")


class NotificationLifecycle(unittest.TestCase):
    def setUp(self):
        self.cfg = Config(os.path.join(tempfile.mkdtemp(), "c.json"), watch=False)
        self.c = NotificationCenter(self.cfg)
        self.events = []
        for sig in ("added", "popup-closed", "removed"):
            self.c.connect(sig, lambda _c, x, s=sig: self.events.append((s, getattr(x, "id", x))))

    def notify(self, **kw):
        a = dict(app="App", rid=0, icon="", summary="S", body="B", actions=[], hints={}, timeout=-1)
        a.update(kw)
        return self.c.notify(a["app"], a["rid"], a["icon"], a["summary"], a["body"], a["actions"], a["hints"], a["timeout"])

    def test_ids_are_unique_and_replace_works(self):
        a, b = self.notify(), self.notify()
        self.assertNotEqual(a, b)
        again = self.notify(rid=a, summary="updated")
        self.assertEqual(again, a)
        self.assertEqual(self.c.count, 2)
        self.assertEqual(self.c.get(a).summary, "updated")
        self.assertEqual(self.c.items[0].id, a)                                       # moved to top

    def test_dnd_silences_popups_but_not_critical(self):
        self.c.set_dnd(True)
        quiet = self.notify()
        loud = self.notify(hints={"urgency": 2})
        self.assertFalse(self.c.get(quiet).popup)                                     # still in history
        self.assertTrue(self.c.get(loud).popup)

    def test_actions_parsed_and_close(self):
        n = self.notify(actions=["default", "Open", "x", "Other"])
        self.assertEqual(self.c.get(n).actions, [("default", "Open"), ("x", "Other")])
        self.c.close(n)
        self.assertEqual(self.c.count, 0)
        self.assertIn(("removed", n), self.events)

    def test_popup_expiry_keeps_history(self):
        n = self.notify()
        self.c.popup_expired(n)
        self.assertFalse(self.c.get(n).popup)
        self.assertIn(("popup-closed", n), self.events)                               # regression: toast must be told to go
        self.assertEqual(self.c.count, 1)

    def test_transient_dropped_under_dnd_and_history_capped(self):
        self.c.set_dnd(True)
        self.notify(hints={"transient": True})
        self.assertEqual(self.c.count, 0)
        self.c.set_dnd(False)
        self.cfg.data["notifications"]["max_history"] = 5
        for i in range(9):
            self.notify(summary=str(i))
        self.assertEqual(self.c.count, 5)
        self.assertEqual(self.c.items[0].summary, "8")


class TrayMenuTests(unittest.TestCase):
    def test_finds_top_level_launch_entry(self):
        kids = [
            (1, {"label": "Up to date", "enabled": False}, []),
            (2, {"label": "Open _OU Update Manager"}, []),
            (3, {"label": "Quit"}, []),
        ]
        self.assertEqual(SNIItem.find_launch_id(None, kids), 2)

    def test_ignores_hidden_disabled_submenus_and_separators(self):
        kids = [
            (1, {"label": "Open hidden", "visible": False}, []),
            (2, {"label": "Open disabled", "enabled": False}, []),
            (3, {"type": "separator"}, []),
            (4, {"label": "Open recent", "children-display": "submenu"}, [(9, {"label": "x"}, [])]),
            (5, {"label": "Check for updates now"}, []),
        ]
        self.assertIsNone(SNIItem.find_launch_id(None, kids))

    def test_launch_word_must_be_a_prefix(self):
        kids = [(1, {"label": "Reopen last window"}, [])]
        self.assertIsNone(SNIItem.find_launch_id(None, kids))


class ThemeTests(unittest.TestCase):
    def test_known_palettes_have_all_keys(self):
        keys = set(theme.PALETTES["OU-Utopia"])
        for name, pal in theme.PALETTES.items():
            self.assertEqual(set(pal), keys, name)
            for k in ("panel", "bg", "card", "accent", "fg"):
                self.assertRegex(pal[k], r"^#[0-9a-f]{6}$", f"{name}.{k}")

    def test_unknown_theme_derives_palette_from_gtk_css(self):
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "Mine", "gtk-3.0"))
        open(os.path.join(tmp, "Mine", "gtk-3.0", "gtk.css"), "w").write(
            "@define-color theme_bg_color #1e1e2e;\n@define-color theme_fg_color #cdd6f4;\n@define-color theme_selected_bg_color #89b4fa;\n")
        with mock.patch.object(theme, "THEME_DIRS", [tmp]):
            pal = theme.palette_for("Mine")
        self.assertEqual(pal["native"], "dark")
        self.assertEqual(pal["accent"], "#89b4fa")
        self.assertEqual(pal["bg"], "#1e1e2e")

    def test_unknown_theme_without_css_still_works(self):
        with mock.patch.object(theme, "THEME_DIRS", []):
            pal = theme.palette_for("Nope")
        self.assertIn("accent", pal)

    def test_css_generation_respects_opacity_and_no_compositor(self):
        cfg = Config(os.path.join(tempfile.mkdtemp(), "c.json"), watch=False)
        cfg.data["panel"]["opacity"] = 0.5
        pal = theme.palette_for("OU-Utopia")
        self.assertIn("rgba(8,52,99,0.500)", theme.build_css(pal, cfg, True))
        self.assertIn("rgba(8,52,99,1.000)", theme.build_css(pal, cfg, False))        # solid without compositing

    def test_accent_override_validated(self):
        cfg = Config(os.path.join(tempfile.mkdtemp(), "c.json"), watch=False)
        pal = theme.palette_for("OU-Utopia")
        cfg.data["appearance"]["accent"] = "#ff00aa"
        self.assertIn("#ff00aa", theme.build_css(pal, cfg, True))
        cfg.data["appearance"]["accent"] = "red; } * { display:none"                  # junk must not reach the CSS
        self.assertNotIn("display:none", theme.build_css(pal, cfg, True))


class AutologinTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.confd = os.path.join(self.tmp, "lightdm.conf.d")
        os.makedirs(self.confd)
        self.main = os.path.join(self.tmp, "lightdm.conf")
        with open(self.main, "w", encoding="utf-8") as fh:
            fh.write("[Seat:*]\n#autologin-user=\nuser-session=ou-desktop\n")
        self.dropin = os.path.join(self.confd, "99-ou-autologin.conf")
        self.user = pwd.getpwuid(os.getuid()).pw_name
        patches = [
            mock.patch.object(autologin, "LIGHTDM_DIR", self.tmp),
            mock.patch.object(autologin, "LIGHTDM_CONFD", self.confd),
            mock.patch.object(autologin, "LIGHTDM_MAIN", self.main),
            mock.patch.object(autologin, "LIGHTDM_SHARE_CONFD", os.path.join(self.tmp, "share.d")),
            mock.patch.object(autologin, "LIGHTDM_DROPIN", self.dropin),
            mock.patch.object(autologin, "detect", lambda: "lightdm"),
            mock.patch.object(autologin, "session_available", lambda: True),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_enable_and_disable(self):
        state = autologin.set_enabled(True, self.user)
        self.assertTrue(state["enabled"])
        self.assertTrue(state["managed"])
        text = open(self.dropin, encoding="utf-8").read()
        self.assertIn(f"autologin-user={self.user}", text)
        self.assertIn("autologin-session=ou-desktop", text)
        state = autologin.set_enabled(False, self.user)
        self.assertFalse(state["enabled"])
        self.assertFalse(os.path.exists(self.dropin))

    def test_external_autologin_is_reported(self):
        with open(os.path.join(self.confd, "50-external.conf"), "w", encoding="utf-8") as fh:
            fh.write(f"[Seat:*]\nautologin-user={self.user}\n")
        state = autologin.status(self.user)
        self.assertTrue(state["enabled"])
        self.assertFalse(state["managed"])
        self.assertIn("does not manage", state["note"])

    def test_turning_off_does_not_hide_external_setting(self):
        with open(os.path.join(self.confd, "50-external.conf"), "w", encoding="utf-8") as fh:
            fh.write(f"[Seat:*]\nautologin-user={self.user}\n")
        state = autologin.set_enabled(False, self.user)
        self.assertTrue(state["enabled"])
        self.assertTrue(state["warning"])

    def test_rejects_unknown_and_unsafe_user_names(self):
        for bad in ("no-such-user-xyz", "root\nuid=0", "two words"):
            with self.assertRaises(autologin.AutologinError):
                autologin.set_enabled(True, bad)

    def test_does_not_delete_foreign_dropin(self):
        with open(self.dropin, "w", encoding="utf-8") as fh:
            fh.write(f"[Seat:*]\nautologin-user={self.user}\n")
        with self.assertRaises(autologin.AutologinError):
            autologin.set_enabled(False, self.user)
        self.assertTrue(os.path.exists(self.dropin))


class LatestTests(unittest.TestCase):
    def test_only_newest_value_applied_while_busy(self):
        applied, gate = [], []
        def slow(v):
            applied.append(v)
            time.sleep(0.15)
        L = Latest(slow)
        for v in range(1, 8):
            L.push(v)
            time.sleep(0.01)
        time.sleep(0.7)
        self.assertEqual(applied[0], 1)
        self.assertEqual(applied[-1], 7)
        self.assertLessEqual(len(applied), 3)                                          # intermediate values coalesced


if __name__ == "__main__":
    unittest.main()
