"""Annotation replication roundtrip test.

Runs inside Blender against an installed copy of the extension:

    blender --background --factory-startup --python tests/test_annotation_roundtrip.py

Exits 0 on pass, 1 on failure, and skips (0) when the extension is not enabled
in the current profile, so it can sit in a suite without breaking setups that
have not installed it yet.
"""

import sys

import bpy
import numpy as np


PACKAGE = "realtime_coop"


def find_package():
    for module_path in bpy.context.preferences.addons.keys():
        if module_path.endswith(PACKAGE):
            return module_path
    return None


def build_sample(BA):
    src = bpy.data.annotations.new("TestSrc")
    first = src.layers.new("Layer1")

    frame = first.frames.new(3)
    for count in (4, 7):
        stroke = frame.strokes.new()
        stroke.display_mode = '3DSPACE'
        stroke.points.add(count)
        stroke.points.foreach_set(
            'co', np.arange(count * 3, dtype=np.float32) * 1.5)

    second = src.layers.new("Layer2")
    other = second.frames.new(10)
    stroke = other.strokes.new()
    stroke.points.add(2)
    stroke.points.foreach_set('co', np.array([9, 9, 9, 8, 8, 8], dtype=np.float32))
    return src


def main():
    package = find_package()
    if package is None:
        print(f"[skip] {PACKAGE} is not enabled in this profile")
        return 0

    BA = __import__(f"{package}.bl_types.bl_annotation", fromlist=["BlAnnotation"])

    checks = {}

    src = build_sample(BA)
    dumped = BA.BlAnnotation.dump(src)
    checks["two layers dumped"] = len(dumped["layers"]) == 2
    checks["strokes dumped"] = len(dumped["layers"][0]["frames"][0]["strokes"]) == 2

    target = bpy.data.annotations.new("TestTgt")
    BA.BlAnnotation.load(dumped, target)
    checks["layers rebuilt"] = [layer.info for layer in target.layers] == ["Layer1", "Layer2"]
    checks["dump is a fixed point"] = BA.BlAnnotation.dump(target)["layers"] == dumped["layers"]

    coords = np.zeros(4 * 3, dtype=np.float32)
    target.layers[0].frames[0].strokes[0].points.foreach_get("co", coords)
    checks["coordinates survive"] = list(coords[:3]) == [0.0, 1.5, 3.0]

    BA.BlAnnotation.load(dumped, target)
    checks["reload does not duplicate"] = len(target.layers) == 2

    signature = BA.annotation_signature(src)
    checks["signature is stable"] = BA.annotation_signature(src) == signature

    extra = src.layers[0].frames[0].strokes.new()
    extra.points.add(1)
    checks["signature sees a new stroke"] = BA.annotation_signature(src) != signature
    src.layers[0].frames[0].strokes.remove(extra)
    checks["signature returns to baseline"] = BA.annotation_signature(src) == signature

    if hasattr(src, "uuid"):
        src.uuid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        resolved = BA.BlAnnotation.resolve({"uuid": src.uuid})
        checks["resolve by uuid"] = resolved is not None and resolved.name == src.name
    else:
        print("[skip] uuid property missing (extension not registered)")

    failed = [name for name, ok in checks.items() if not ok]
    for name, ok in checks.items():
        print(f"[{'ok' if ok else 'FAIL'}] {name}")

    print(f"\n{'FAILED: ' + ', '.join(failed) if failed else 'ALL PASS'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
