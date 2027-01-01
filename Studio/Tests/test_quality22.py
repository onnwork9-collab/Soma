"""CPU-only regression tests for the Studio frame checks."""
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Agent.Studio.quality import compare_frames, inspect_frame


class FrameCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=ROOT / 'Tests')
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def save(self, array, name='render'):
        file = self.folder / (name + '.png')
        Image.fromarray(np.asarray(array, dtype=np.uint8)).save(file)
        return file

    def inspect(self, array):
        path = self.save(array)
        before = path.read_bytes()
        result = inspect_frame(path)
        self.assertEqual(path.read_bytes(), before)
        json.dumps(result, allow_nan=False)
        return result

    def test_constant_and_flat(self):
        for values in ([[0, 0]], [[255, 255]], [[[255, 14, 36]] * 2], [[12, 15]]):
            r = self.inspect(values)
            self.assertFalse(r['ok'])
            self.assertTrue(r['issues'])
            self.assertEqual(r['exposure_delta_ev'], 0)

    def test_monochrome(self):
        r = self.inspect([list(range(256))])
        self.assertTrue(r['ok'])
        self.assertTrue(r['metrics']['grayscale'])
        self.assertEqual(r['metrics']['mean_luma'], 127.5)
        self.assertEqual(r['exposure_delta_ev'], 0)

    def test_equal_luma_colours(self):
        r = self.inspect([[[255, 0, 0], [0, 76, 0]]])
        self.assertTrue(r['ok'])
        self.assertFalse(r['metrics']['grayscale'])
        self.assertEqual(r['metrics']['std_luma'], 0)
        self.assertEqual(r['exposure_delta_ev'], 0)

    def test_exposure_limits(self):
        dim = self.inspect([list(range(31))])
        bright = self.inspect([list(range(225, 256))])
        self.assertGreater(dim['exposure_delta_ev'], 0)
        self.assertLessEqual(dim['exposure_delta_ev'], 1)
        self.assertLess(bright['exposure_delta_ev'], 0)
        self.assertGreaterEqual(bright['exposure_delta_ev'], -1)

    def test_isolated_glint(self):
        img = np.full((100,100,3),12,dtype=np.uint8)
        img[13,42,:] = 130
        self.assertGreater(self.inspect(img)['exposure_delta_ev'],0)
        img[13,42,:] = 234
        self.assertEqual(self.inspect(img)['exposure_delta_ev'],0)

    def test_preserve_intentional_dark_background(self):
        image = np.zeros((100, 100, 3), dtype=np.uint8)
        image[40, 40, 2] = 160
        r = self.inspect(image)
        self.assertTrue(r['ok'])
        self.assertEqual(r['exposure_delta_ev'], 0)
        self.assertEqual(r['metrics']['near_black_fraction'], .9999)

    def test_clipped_silhouette(self):
        r = self.inspect([[0, 2, 253, 255]])
        self.assertEqual(r['metrics']['near_black_fraction'], .5)
        self.assertEqual(r['metrics']['near_white_fraction'], .5)
        self.assertGreaterEqual(len(r['warnings']), 2)
        self.assertEqual(r['exposure_delta_ev'], 0)

    def test_known_difference_and_alpha(self):
        a = self.save([[[0, 0, 0, 255], [0, 3, 0, 128]]], 'a')
        b = self.save([[[255, 0, 0, 0], [0, 3, 0, 255]]], 'b')
        result = compare_frames(a, b)
        json.dumps(result, allow_nan=False)
        self.assertEqual(result['mae'], 255 / 6)
        self.assertAlmostEqual(result['rmse'], math.sqrt(255 ** 2 / 6))
        self.assertEqual(result['max_abs'], 255)
        self.assertEqual(result['changed_pixels'], 1)
        self.assertEqual(compare_frames(b, a), result)
        self.assertEqual(compare_frames(a, a)['rmse'], 0)

    def test_mismatch(self):
        with self.assertRaisesRegex(ValueError, 'sizes differ'):
            compare_frames(self.save([[0]], 'a'), self.save([[0, 1]], 'b'))

    def test_accumulate_across_strips(self):
        black = np.zeros((541, 1024), dtype=np.uint8)
        white = 255 - black
        comparison = compare_frames(self.save(black, 'a'), self.save(white, 'b'))
        self.assertEqual(comparison['changed_pixels'], black.size)
        self.assertEqual(comparison['rmse'], 255)
        white[-1] = 0
        self.assertAlmostEqual(self.inspect(white)['metrics']['near_black_fraction'], 1 / 541)


if __name__ == '__main__':
    unittest.main()
