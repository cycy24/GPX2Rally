import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from gpx2rally import point_cloud


class Tests(unittest.TestCase):
    def test_first_read_equals_cached_read(self):
        p = np.column_stack([np.linspace(652100.0, 652200.0, 50), np.full(50, 6862500.0)])
        points = np.column_stack([p + 1 / 3, np.full(50, 100.1), np.full(50, 2.0), np.full(50, 777.0)])
        with tempfile.TemporaryDirectory() as t, mock.patch.object(
            point_cloud, "tile_urls", return_value={(652, 6862): "url"}
        ), mock.patch.object(point_cloud, "_read", return_value=(points, 1)) as read:
            first, second = (point_cloud.corridor(p, Path(t), lambda _: None) for _ in range(2))
        self.assertEqual(read.call_count, 1)
        np.testing.assert_array_equal(first, second)
        np.testing.assert_allclose(first, points, atol=1e-4)


if __name__ == "__main__":
    unittest.main()
