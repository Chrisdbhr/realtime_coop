"""Pixel comparison of two PNGs, run inside Blender.

Usage::

    blender --background --python tests/harness/compare_images.py -- <a.png> <b.png>
"""
import sys

import bpy
import numpy as np


def load_pixels(path):
    image = bpy.data.images.load(path, check_existing=False)
    count = image.size[0] * image.size[1] * 4
    pixels = np.zeros(count, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    return pixels


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    left_path, right_path = argv
    left = load_pixels(left_path)
    right = load_pixels(right_path)

    if left.shape != right.shape:
        print(f"IMAGE_DIFF size {left.shape} != {right.shape}")
        return 1

    diff = np.abs(left - right)
    rmse = float(np.sqrt(np.mean(diff ** 2)))
    maximum = float(diff.max())
    changed = float(np.mean(diff > 0.02))

    print(f"IMAGE comp rmse={rmse:.6f} max={maximum:.4f} "
          f"changed={changed * 100:.3f}%")
    if rmse <= 1e-3 and changed <= 1e-4:
        print("IMAGE MATCH")
        return 0
    print("IMAGE DIFF")
    return 1


if __name__ == "__main__":
    sys.exit(main())
