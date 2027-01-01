"""CPU checks of aligned PBR texture packing and procedural defaults."""
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Agent.Studio.mapsets import pack, TILE
from Agent.Studio.materials import resolve


class MapTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "project"
        self.root.mkdir()
        self.out = self.root / "build"

    def test_presets_work_without_images(self):
        row = resolve("leather")
        self.assertEqual(row["pattern"], 7)
        self.assertEqual(row["metallic"], 0)
        self.assertEqual(resolve("steel")["pattern"], 1)
        self.assertEqual(pack([row], self.root, self.out), [[-1., 1., 0., 0.]])
        for name, value in (("atlas.png", (255, 255, 255)),
                            ("normal.png", (128, 128, 255)),
                            ("orm.png", (255, 255, 0))):
            with Image.open(self.out/name) as im:
                self.assertEqual(im.size, (2, 2))
                self.assertEqual(im.getpixel((0, 0)), value)

    def test_slot_alignment_and_order(self):
        Image.new("RGB", (2, 3), (160, 68, 9)).save(self.root / "base.png")
        Image.new("RGB", (8, 5), (32, 120, 253)).save(self.root / "bump.png")
        for name, value in (("rough", 137), ("metal", 208), ("occlusion", 34)):
            Image.new("L", (2, 2), value).save(self.root / (name+".png"))
        spec = dict(texture="base.png", normal_map="bump.png", roughness_map="rough.png",
                    metallic_map="metal.png", ao_map="occlusion.png")
        full = resolve(spec)
        partial = resolve({"roughness_map": "rough.png"})
        flags = pack([full, partial, full, resolve("matte")], self.root, self.out)
        self.assertEqual(flags, [[0, 2, 31, 0], [1, 2, 4, 0], [0, 2, 31, 0], [-1, 2, 0, 0]])
        for name, first, second in (("atlas", (160, 68, 9), (255, 255, 255)),
                                    ("normal", (32, 120, 253), (128, 128, 255)),
                                    ("orm", (34, 137, 208), (255, 137, 0))):
            with Image.open(self.out / (name+".png")) as im:
                self.assertEqual(im.size, (2*TILE, 2*TILE))
                self.assertEqual(im.getpixel((TILE-1, 9)), first)
                self.assertEqual(im.getpixel((TILE, 9)), second)

    def test_16bit_roughness(self):
        Image.fromarray(np.full((4, 4), 32768, np.uint16)).save(self.root/"r.png")
        pack([resolve(dict(roughness_map="r.png"))], self.root, self.out)
        with Image.open(self.out/"orm.png") as im:
            self.assertEqual(im.getpixel((4, 4)), (255, 128, 0))

    def test_unsafe_paths_rejected(self):
        for key in ("texture", "normal_map", "roughness_map", "metallic_map", "ao_map"):
            for path in ("../hidden.png", "C:/private.png", "file.png:foo", "//server/remote"):
                with self.subTest(key=key, path=path), self.assertRaises(ValueError):
                    resolve({key: path})
        with self.assertRaises(FileNotFoundError):
            pack([resolve({"normal_map": "missing.png"})], self.root, self.out)

    def test_limit_checked_before_file_load(self):
        rows = [resolve(dict(normal_map=f"file{i}.png")) for i in range(17)]
        with self.assertRaisesRegex(ValueError, "16 distinct"):
            pack(rows, self.root, self.out)


if __name__ == "__main__":
    unittest.main()
