"""Check the material contract without a graphics device or image files."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Agent.Studio.materials import PRESETS, resolve


class MaterialTests(unittest.TestCase):
    def test_complete_roundtrip(self):
        keys = {"color", "metallic", "roughness", "ior", "transmission", "emission",
                "pattern", "scale", "variation", "coat", "texture", "normal_map","metallic_map","roughness_map","ao_map"}
        names = "metal gold copper brass steel aluminum glass ceramic porcelain paint concrete stone wood walnut fabric rubber plastic chalk matte carbon obsidian"
        self.assertTrue(set(names.split()).issubset(PRESETS))
        for name, preset in PRESETS.items():
            with self.subTest(name=name):
                record = resolve(name)
                self.assertEqual(set(record), keys)
                self.assertEqual(record, preset)
                self.assertEqual(resolve(json.loads(json.dumps(record, allow_nan=False))), record)
                self.assertEqual(record["emission"], [0, 0, 0])
                self.assertLess(record["variation"], .4)
        self.assertEqual(resolve({}), resolve("matte"))

    def test_color(self):
        r, g, b = resolve({"color": "#0080fF"})["color"]
        self.assertEqual(r, 0.)
        self.assertAlmostEqual(g, .21586050011389926)
        self.assertEqual(b, 1.)
        self.assertAlmostEqual(resolve({"color": "#0A0000"})["color"][0], 10 / 255 / 12.92)
        self.assertEqual(resolve({"color": [0, .5, 1]})["color"], [0., .5, 1.])
        self.assertEqual(resolve({"emission": [40, 22.5, 1]})["emission"], [40., 22.5, 1.])

    def test_overrides_and_isolation(self):
        old = resolve("steel")
        values = [0., .3, .2]
        new = resolve({"preset": "steel", "roughness": .25, "color": values})
        self.assertEqual(new, {**old, "roughness": .25, "color": values})
        new["color"][0] = .75
        new["emission"][1] = 1
        self.assertEqual(values[0], 0.)
        self.assertEqual(old, resolve("steel"))

    def test_patterns(self):
        for i, pattern in enumerate(("none", "brushed", "stone", "wood", "fabric", "porcelain", "concrete", "leather")):
            with self.subTest(pattern=pattern):
                self.assertEqual(resolve({"pattern": pattern})["pattern"], i)
                self.assertEqual(resolve({"pattern": i})["pattern"], i)

    def test_texture(self):
        self.assertEqual(resolve({"texture": r"img\brass 1.png"})["texture"], "img/brass 1.png")
        self.assertIsNone(resolve({"texture": None})["texture"])
        for path in ["", ".", "..", "../a.png", r"img\..\map.png", "C:/image.png", "D:local.png",
                     "//share/file", r"\abs", "/full", "NUL.png", "bad\x00path", "bad:stream", 0]:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "texture"):
                resolve({"texture": path})

    def test_unrecognized(self):
        for bad in ["stel", None, True, [], {"preset": None}, {"preset": []}, {"roghness": .3},
                    {"pattern": "fabricc"}, {"pattern": 8}, {"pattern": 1.0}, {"pattern": False}]:
            with self.subTest(spec=bad), self.assertRaises(ValueError):
                resolve(bad)

    def test_ranges(self):
        for key, lo, hi in (("roughness", .025, 1.), ("ior", 1., 2.5), ("coat", 0., 1.),
                            ("metallic", 0., 1.), ("variation", 0., 1.), ("transmission", 0., 1.)):
            for value in (lo, hi):
                self.assertEqual(resolve({key: value})[key], value)
            for bad in (lo-.01, hi+.01, True, None, float("nan"), float("inf"), "0.5", 10**350):
                with self.subTest(key=key, bad=bad), self.assertRaisesRegex(ValueError, key):
                    resolve({key: bad})
        for key, bad in (("scale", 0), ("scale", -1), ("scale", 1.e60), ("emission", [-1,2,3]),
                         ("color", [0,0,1.1]), ("color", "#f00"), ("color", "FF1122"),
                         ("emission", [0,0]), ("color", [0,0,False]), ("emission", [0,0,float("nan")])):
            with self.subTest(key=key, bad=bad), self.assertRaisesRegex(ValueError, key):
                resolve({key: bad})


if __name__ == "__main__":
    unittest.main()
