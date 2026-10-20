# -*- coding: utf-8 -*-
"""Opt-in graph benchmarks; no wall-clock assertions in CI."""

import os
import time
import unittest

from webstudio.graph.index import build_index
from webstudio.graph.scene import build_scene


def tree(size):
    return [{"id": f"a{index}", "name": "Set_Variable",
             "assignment": f"v{index} = {index}"} for index in range(size)]


@unittest.skipUnless(os.environ.get("WEBSTUDIO_GRAPH_BENCH"),
                     "set WEBSTUDIO_GRAPH_BENCH=1 to run")
class GraphPerformanceTest(unittest.TestCase):
    def test_report_build_and_index_times(self):
        for size in (500, 1000, 2000, 5000):
            actions = tree(size)
            started = time.perf_counter()
            scene = build_scene(actions, {})
            built = time.perf_counter()
            build_index(scene.level, scene.layout)
            indexed = time.perf_counter()
            print(f"{size}: build {built - started:.3f}s "
                  f"index {indexed - built:.3f}s")
            self.assertEqual(len(scene.layout.boxes), len(actions) + 1)


if __name__ == "__main__":
    unittest.main()
