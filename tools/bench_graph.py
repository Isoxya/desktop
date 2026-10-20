#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Report graph build/scene/index/layout timings for generated trees.

Run with ``python3 tools/bench_graph.py [sizes...]``.  This never loads a real
user project; it only builds synthetic action lists in memory.
"""

import sys
import time

from webstudio.graph.index import build_index
from webstudio.graph.scene import build_scene


def make_actions(size):
    return [{"id": f"a{index}", "name": "Set_Variable",
             "assignment": f"v{index} = {index}"} for index in range(size)]


def bench(size):
    actions = make_actions(size)
    started = time.perf_counter()
    scene = build_scene(actions, {})
    built = time.perf_counter()
    index = build_index(scene.level, scene.layout)
    indexed = time.perf_counter()
    print(f"{size:>6} actions: scene {built - started:.4f}s "
          f"index {indexed - built:.4f}s "
          f"cards {len(scene.layout.boxes)} "
          f"indexed {len(index.order)}")


def main():
    sizes = [int(arg) for arg in sys.argv[1:]] or [500, 1000, 2000, 5000]
    for size in sizes:
        bench(size)


if __name__ == "__main__":
    main()
