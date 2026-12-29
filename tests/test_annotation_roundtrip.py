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

    # --- identity: deterministic uuid, no duplicate on rejoin ---------------
    first = BA.annotation_uuid("Notes")
    checks["uuid is deterministic"] = first == BA.annotation_uuid("Notes")
    checks["uuid differs per name"] = first != BA.annotation_uuid("Notes.001")

    peer = bpy.data.annotations.new("PeerNotes")
    peer_layer = peer.layers.new("Layer1")
    peer_layer.frames.new(1)
    payload = {"name": "PeerNotes", "layers": [{"info": "Layer1", "frames": []}]}

    # a peer that joins with an annotation of the same name resolves to that
    # datablock instead of building "PeerNotes.001"
    resolved = BA.BlAnnotation.resolve({"uuid": BA.annotation_uuid("PeerNotes"),
                                        "name": "PeerNotes"})
    checks["resolve falls back to name"] = resolved is not None and resolved.name == peer.name

    before = len(bpy.data.annotations)
    constructed = BA.BlAnnotation.construct(payload)
    checks["construct reuses same name"] = constructed is bpy.data.annotations.get("PeerNotes")
    checks["construct adds nothing"] = len(bpy.data.annotations) == before

    # --- graph node identity across sessions --------------------------------
    try:
        from replication.repository import Repository
        BT = __import__(f"{package}.bl_types", fromlist=["get_data_translation_protocol"])

        protocol = BT.get_data_translation_protocol()

        def make_repo():
            return Repository(rdp=protocol, username="tester")

        repo_one = make_repo()
        node = BA.ensure_annotation_node(repo_one, src)
        checks["node uuid is name derived"] = node.uuid == BA.annotation_uuid(src.name)
        again = BA.ensure_annotation_node(repo_one, src)
        checks["ensure is idempotent"] = again.uuid == node.uuid

        # simulate reconnecting: a brand new repository must produce the same
        # node id for the same annotation, which is what stops the duplicates
        repo_two = make_repo()
        reconnect = BA.ensure_annotation_node(repo_two, src)
        checks["reconnect keeps node uuid"] = reconnect.uuid == node.uuid
    except Exception as e:
        checks["node uuid is name derived"] = False
        print(f"[fail] repository identity probe raised {type(e).__name__}: {e}")

    # --- scene binding: the annotation the viewport actually draws ---------
    scene = bpy.context.scene
    scene.annotation = src
    bound_dump = BA.BlAnnotation.dump(src)
    checks["dump carries scene binding"] = scene.name in bound_dump["scenes"]

    scene.annotation = None
    receiver = bpy.data.annotations.new("BoundTarget")
    BA.BlAnnotation.load(bound_dump, receiver)
    checks["load binds the scene"] = scene.annotation is receiver
    checks["bound dump roundtrips"] = BA.BlAnnotation.dump(receiver)["layers"] == bound_dump["layers"]
    scene.annotation = None

    # --- cleanup operator ---------------------------------------------------
    try:
        empty = bpy.data.annotations.new("EmptyNotes")
        duplicate = bpy.data.annotations.new("DupNotes")
        BA.BlAnnotation.load(BA.BlAnnotation.dump(src), duplicate)
        before = len(bpy.data.annotations)
        bpy.ops.wm.session_cleanup_annotations()
        after = len(bpy.data.annotations)
        checks["cleanup removes junk"] = after < before
        print(f"[info] cleanup: {before} -> {after} annotations")
    except Exception as e:
        checks["cleanup removes junk"] = False
        print(f"[fail] cleanup probe raised {type(e).__name__}: {e}")

    failed = [name for name, ok in checks.items() if not ok]
    for name, ok in checks.items():
        print(f"[{'ok' if ok else 'FAIL'}] {name}")

    print(f"\n{'FAILED: ' + ', '.join(failed) if failed else 'ALL PASS'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
