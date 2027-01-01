"""CPU checks for native Studio mesh inputs. No device or renderer required."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Agent.Studio import geometry


def areas(m):
    p = m[:, :, :3].astype(np.float64)
    return np.cross(p[:, 1]-p[:, 0], p[:, 2]-p[:, 0])


class Solids(unittest.TestCase):
    def check_mesh(self, obj, closed=True):
        m = geometry.make(obj, ROOT)
        self.assertEqual(m.shape[1:], (3, 8))
        self.assertEqual(m.dtype, np.float32)
        self.assertTrue(m.flags.c_contiguous)
        self.assertTrue(np.isfinite(m).all())
        self.assertTrue(((0 <= m[..., 6:]) & (m[..., 6:] <= 1)).all())
        np.testing.assert_allclose(np.linalg.norm(m[..., 3:6], axis=2), 1, atol=2e-6)
        # A positive dot product checks both winding and nonzero triangle area.
        self.assertTrue(((areas(m)*m[..., 3:6].mean(axis=1)).sum(axis=1) > 0).all())
        if closed:
            # After welding coincident positions every edge must have a single
            # opposite edge, including UV boundaries and all bevel seams.
            corners = np.unique(m[..., :3].reshape(-1, 3), axis=0,
                                return_inverse=True)[1].reshape(-1, 3)
            e = np.stack((corners, np.roll(corners, -1, axis=1)), axis=2).reshape(-1, 2)
            pairs = np.unique(e, axis=0)
            self.assertEqual(len(pairs), len(e))
            self.assertTrue(np.array_equal(pairs, np.unique(e[:, ::-1], axis=0)))
        return m

    def test_local_geometry(self):
        for obj, bounds in [
                (dict(shape="torus", radius=.8, tube=.2), [1, .2, 1]),
                (dict(shape="sphere", radius=3, position=[1, 2, 3]), [3]*3),
                (dict(shape="cylinder", radius=2, height=1), [2, .5, 2]),
                (dict(shape="box", size=[5, 6, 7]), [2.5, 3, 3.5])]:
            with self.subTest(shape=obj["shape"]):
                m = self.check_mesh(obj)
                np.testing.assert_allclose(m[..., :3].max(axis=(0, 1)), bounds)
                np.testing.assert_allclose(m[..., :3].min(axis=(0, 1)), -np.array(bounds))

    def test_plane(self):
        m = self.check_mesh(dict(shape="plane", size=[5, 9]), closed=False)
        self.assertEqual(len(m), 2)
        np.testing.assert_allclose(m[..., 1], 0)
        np.testing.assert_allclose(m[..., 4], 1)
        self.assertAlmostEqual(areas(m).sum(axis=0)[1] / 2, 45)

    def test_rounded_box(self):
        half = np.array([.5, .8, 1.2])
        for bevel in [.12, .5]:
            m = self.check_mesh(dict(shape="box", bevel=bevel, size=(half*2).tolist()))
            # Positions are a constant distance from a smaller box.
            inner = half - bevel
            delta = m[..., :3] - np.clip(m[..., :3], -inner, inner)
            np.testing.assert_allclose(delta, m[..., 3:6]*bevel, atol=2e-7)

    def test_cylinder_caps_and_poles(self):
        for b in [0, .07, .5]:
            with self.subTest(bevel=b):
                m = self.check_mesh(dict(shape="cylinder", radius=.5, height=2, bevel=b))
                self.assertAlmostEqual(float(m[..., 1].max()), 1)
                self.assertAlmostEqual(float(m[..., 1].min()), -1)

    def test_lathe(self):
        m = self.check_mesh(dict(shape="lathe", profile=[[0, -.3], [.4, -.3], [.4, .5],
                                                          [.25, .5], [.25, -.1], [0, -.1]]))
        inside = m[np.isclose(m[..., 1], .5).any(axis=1) &
                   np.isclose(m[..., 1], -.1).any(axis=1)]
        self.assertGreater(len(inside), 0)
        self.assertTrue((np.sum(inside[..., [0,2]]*inside[..., [3,5]], axis=2) < 0).all())
        self.check_mesh(dict(shape="lathe", profile=[[1, 0], [1, .1], [.5, .1], [.5, 0], [1, 0]]))

    def test_invalid_shapes(self):
        for obj in [{}, {"shape": "other"}, dict(shape="box", size=[1, 2]),
                    dict(shape="box", size=[1, 1, False]), dict(shape="box", bevel=.501),
                    dict(shape="plane", size=[1, -1]), dict(shape="cylinder", bevel=-.2),
                    dict(shape="torus", tube=.5), dict(shape="sphere", segments=513),
                    dict(shape="sphere", segments=3.2), dict(shape="sphere", radius=0),
                    dict(shape="sphere", radius=float("nan")),
                    dict(shape="lathe", profile=[[1, 1], [1, 1]]),
                    dict(shape="lathe", profile=[[0, 0], [0, 1]]),
                    dict(shape="lathe", profile=[[-1, 0], [.5, 1]])]:
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                geometry.make(obj, ROOT)
        with patch.object(geometry, "MAX_TRIANGLES", 7), self.assertRaises(ValueError):
            geometry.make(dict(shape="sphere"), ROOT)


TRI = "v 0 0 0\nv 0 0 1\nv 1 0 1\n"


class Imported(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / "Tests")
        self.addCleanup(temp.cleanup)
        self.local = Path(temp.name) / "project"
        self.local.mkdir()

    def load(self, source):
        (self.local / "test.obj").write_text(source, encoding="utf-8")
        return geometry.make(dict(shape="mesh", file="test.obj"), self.local)

    def test_face_attributes(self):
        m = self.load("mtllib ../missing.mtl\n"+TRI+
                      "vt .1 .25\nvt .5 .9\nvn 0 2 0\nvn 0 0 3\n"
                      "f -3/-2/-1 -2/-1/-2 -1//1 # corner data\n")
        np.testing.assert_allclose(m[0, :, 3:6], [[0, 0, 1], [0, 1, 0], [0, 1, 0]])
        np.testing.assert_allclose(m[0, :, 6:], [[.1, .25], [.5, .9], [0, 0]])

    def test_concave_polygon(self):
        m = self.load("v 0 0 0\nv 2 0 0\nv 2 2 0\nv 1 .5 0\nv 0 2 0\nf 1 2 3 4 5\n")
        self.assertEqual(len(m), 3)
        self.assertTrue((areas(m)[:, 2] > 0).all())
        self.assertAlmostEqual(areas(m).sum(axis=0)[2] / 2, 2.5)

    def test_smoothing_groups(self):
        source = TRI+"v 0 1 0\ns 1\nf 1 2 3\n"
        m = self.load(source+"f 2 1 4\n")
        np.testing.assert_allclose(m[0, 0, 3:6], np.array([1, 1, 0])/np.sqrt(2))
        m = self.load(source+"s 2\nf 2 1 4\n")
        np.testing.assert_allclose(m[0, 0, 3:6], [0, 1, 0])

    def test_bad_files(self):
        for face in ["f 0 2 3", "f 1 2 4", "f 1 2 -4", "f 1 1 1",
                     "f 1//1 2 3", "f 1 2/1 3", "v inf 0 1", ""]:
            with self.subTest(face=face), self.assertRaises(ValueError):
                self.load(TRI + face)
        external = self.local.parent / "elsewhere.obj"
        external.write_text(TRI + "f 1 2 3\n")
        for path in ["../elsewhere.obj", r"..\elsewhere.obj", str(external),
                     "test.obj:other.obj", "missing.obj", "test.txt", None]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                geometry.make(dict(shape="mesh", file=path), self.local)
        with patch.object(geometry, "MAX_TRIANGLES", 1), self.assertRaises(ValueError):
            self.load(TRI + "f 1 2 3\nf 1 2 3\n")


if __name__ == "__main__":
    unittest.main()
