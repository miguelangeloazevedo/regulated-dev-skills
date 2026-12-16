"""The plugin manifest's icon and install lines are well formed and agree with the pinned tag.

Run: python3 -m unittest discover -s tests
"""
import json
import re
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def png_size(path):
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


class PluginIcon(unittest.TestCase):
    def test_icon_is_a_square_png_the_plugin_directory_accepts(self):
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
        self.assertIn("icon", plugin)
        icon = (ROOT / plugin["icon"]).resolve()
        self.assertTrue(icon.is_file(), plugin["icon"])
        self.assertTrue(str(icon).startswith(str(ROOT)), "icon must ship inside the plugin")
        size = png_size(icon)
        self.assertIsNotNone(size, "icon must be a PNG")
        width, height = size
        self.assertEqual(width, height, "icon must be square")
        self.assertTrue(512 <= width <= 2048, width)
        self.assertLess(icon.stat().st_size, 2 * 1024 * 1024)


class InstallLines(unittest.TestCase):
    def test_every_install_line_pins_the_same_tag(self):
        readme = (ROOT / "README.md").read_text()
        clone = re.findall(r"git clone --branch (v[0-9][^ ]*) ", readme)
        one_step = re.findall(
            r"claude plugin install regulated-dev-skills --marketplace "
            r"miguelangeloazevedo/regulated-dev-skills#(v\S+)", readme)
        self.assertEqual(len(clone), 1, clone)
        self.assertEqual(len(one_step), 1, "README needs the one-step marketplace install line")
        self.assertEqual(one_step, clone)
        self.assertNotRegex(readme, r"--marketplace miguelangeloazevedo/regulated-dev-skills(\s|$)",
                            "an unpinned marketplace install follows the moving branch")


if __name__ == "__main__":
    unittest.main()
