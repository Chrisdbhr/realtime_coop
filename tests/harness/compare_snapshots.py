"""Compare two world_snapshot() JSON files and report the differences.

Run with any Python 3 (no bpy needed)::

    python tests/harness/compare_snapshots.py host-final.json client-final.json
"""
import json
import sys


IGNORED_KEYS = {"session"}


def walk(path, left, right, out, limit=40):
    if len(out) >= limit:
        return
    # Presence widgets link helper objects (user bounding boxes) to the scene;
    # whether they exist on a side is not a replication difference.
    if path.startswith("$.scenes.") and path.endswith(".objects"):
        return
    if type(left) is not type(right):
        out.append(f"{path}: type {type(left).__name__} != {type(right).__name__}")
        return
    if isinstance(left, dict):
        for key in sorted(set(left) | set(right)):
            if key in IGNORED_KEYS:
                continue
            if key not in left:
                out.append(f"{path}.{key}: missing on left")
            elif key not in right:
                out.append(f"{path}.{key}: missing on right")
            else:
                walk(f"{path}.{key}", left[key], right[key], out, limit)
        return
    if isinstance(left, list):
        if len(left) != len(right):
            out.append(f"{path}: length {len(left)} != {len(right)}")
            return
        for index, (a, b) in enumerate(zip(left, right)):
            walk(f"{path}[{index}]", a, b, out, limit)
        return
    if left != right:
        out.append(f"{path}: {left!r} != {right!r}")


def main(argv):
    if len(argv) != 3:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as f:
        left = json.load(f)
    with open(argv[2], encoding="utf-8") as f:
        right = json.load(f)

    diffs = []
    walk("$", left, right, diffs)
    if diffs:
        print(f"DIFFERENCES: {len(diffs)}")
        for line in diffs:
            print(" ", line)
        return 1

    print("SNAPSHOTS MATCH")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
