"""Annotation replication roundtrip test.

Runs inside Blender against an installed copy of the extension:

    blender --background --factory-startup --python tests/test_annotation_roundtrip.py

Exits 0 on pass, 1 on failure, and skips (0) when the extension is not enabled
in the current profile, so it can sit in a suite without breaking setups that
have not installed it yet.
"""

import copy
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
    HANDLERS = __import__(f"{package}.handlers",
                          fromlist=["auto_cleanup_annotations",
                                    "load_post_handler"])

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

    # A second load must merge, not replace: strokes the local peer added
    # since the last commit have to survive an incoming dump.
    local_extra = target.layers[0].frames[0].strokes.new()
    local_extra.points.add(2)
    local_extra.points.foreach_set('co', np.array([7, 7, 7, 8, 8, 8], dtype=np.float32))
    before_merge = len(target.layers[0].frames[0].strokes)
    BA.BlAnnotation.load(dumped, target)
    checks["load keeps local strokes"] = (
        len(target.layers[0].frames[0].strokes) == before_merge)
    target.layers[0].frames[0].strokes.remove(local_extra)

    # Erasing on the peer: its dump stops containing a stroke it used to send,
    # so the local copy has to drop it. That is the case the merge alone could
    # never handle. Do this after the re-add above so the "peer state" is the
    # full dump again.
    BA.BlAnnotation.load(dumped, target)
    before_erase = len(target.layers[0].frames[0].strokes)
    reduced = copy.deepcopy(dumped)
    reduced["layers"][0]["frames"][0]["strokes"].pop()
    BA.BlAnnotation.load(reduced, target)
    checks["erase propagates"] = (
        len(target.layers[0].frames[0].strokes) == before_erase - 1)
    BA.BlAnnotation.load(dumped, target)
    checks["resend restores erased stroke"] = (
        len(target.layers[0].frames[0].strokes) == before_erase)

    # Dragging a point changes the digest, so the peer stops sending the old
    # stroke and sends the moved one. Both must not survive.
    moved = copy.deepcopy(dumped)
    stroke_data = moved["layers"][0]["frames"][0]["strokes"][0]
    coords = np.frombuffer(stroke_data["points"], dtype=np.float32).copy()
    coords += 1.0
    stroke_data["points"] = coords.tobytes()
    BA.BlAnnotation.load(moved, target)
    checks["moved stroke replaces the old one"] = (
        len(target.layers[0].frames[0].strokes) == before_erase)
    BA.BlAnnotation.load(dumped, target)
    checks["moving back replaces again"] = (
        len(target.layers[0].frames[0].strokes) == before_erase)

    # A fresh session knows nothing about the peer; the first commit can only
    # add, otherwise a peer joining with an older file would wipe the notes.
    BA.reset_remote_snapshots()
    empty = copy.deepcopy(dumped)
    empty["layers"][0]["frames"][0]["strokes"] = []
    BA.BlAnnotation.load(empty, target)
    checks["first commit never erases"] = (
        len(target.layers[0].frames[0].strokes) == before_erase)
    BA.reset_remote_snapshots()

    # A tombstone deletes a stroke the receiver drew itself. Set difference
    # cannot: the eraser never sent that stroke, so it is not in the "what the
    # peer used to send" set. This is the three-peer case.
    BA.BlAnnotation.load(dumped, target)
    frame = target.layers[0].frames[0]
    before_tombstone = len(frame.strokes)
    victim = BA.stroke_key(frame.strokes[0])
    tomb = copy.deepcopy(dumped)
    tomb["removed"] = [f"Layer1\t{frame.frame_number}\t{victim}"]
    BA.BlAnnotation.load(tomb, target)
    checks["tombstone deletes the stroke"] = (
        len(target.layers[0].frames[0].strokes) == before_tombstone - 1)
    BA.reset_remote_snapshots()

    signature = BA.annotation_signature(src)
    checks["signature is stable"] = BA.annotation_signature(src) == signature

    extra = src.layers[0].frames[0].strokes.new()
    extra.points.add(1)
    checks["signature sees a new stroke"] = BA.annotation_signature(src) != signature
    src.layers[0].frames[0].strokes.remove(extra)
    checks["signature returns to baseline"] = BA.annotation_signature(src) == signature

    # Moving a point keeps the point count but changes what is drawn; the old
    # size-only signature missed this and the edit was never pushed.
    point = src.layers[0].frames[0].strokes[0].points[0]
    original = tuple(point.co)
    point.co = (original[0] + 5.0, original[1], original[2])
    checks["signature sees moved point"] = BA.annotation_signature(src) != signature
    point.co = original
    checks["signature restored after move"] = BA.annotation_signature(src) == signature

    src.layers[0].thickness = max(1, min(10, int(src.layers[0].thickness) + 1))
    checks["signature sees layer property"] = BA.annotation_signature(src) != signature
    src.layers[0].thickness = max(1, int(src.layers[0].thickness) - 1)

    # Hiding a layer is local to the viewport. It used to travel with the
    # commit, so the other peer's eye toggle hid the layer here too and its
    # next dump hid it again right after it was turned back on.
    visibility = BA.annotation_signature(src)
    src.layers[0].annotation_hide = True
    checks["hiding a layer is not a commit"] = (
        BA.annotation_signature(src) == visibility)
    src.layers[0].annotation_hide = False

    src.layers[0].annotation_hide = True
    hidden_dump = BA.BlAnnotation.dump(src)
    checks["dump skips the eye toggle"] = (
        "annotation_hide" not in hidden_dump["layers"][0])
    target.layers[0].annotation_hide = False
    BA.BlAnnotation.load(hidden_dump, target)
    checks["load keeps the local eye toggle"] = (
        target.layers[0].annotation_hide is False)
    src.layers[0].annotation_hide = False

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

    # --- cleanup: empty, duplicate, binding --------------------------------
    # Drop the probes that carry the same content as src before testing the
    # dedupe, otherwise src itself is the copy that gets removed.
    for probe in (target, receiver, peer):
        if probe.name in bpy.data.annotations:
            bpy.data.annotations.remove(probe)

    scene.annotation = None
    bound_empty = bpy.data.annotations.new("BoundEmpty")
    scene.annotation = bound_empty
    loose_empty = bpy.data.annotations.new("LooseEmpty")
    stats = BA.cleanup_annotations()
    checks["cleanup keeps bound empty"] = bpy.data.annotations.get("BoundEmpty") is bound_empty
    checks["cleanup removes loose empty"] = bpy.data.annotations.get("LooseEmpty") is None
    checks["cleanup reports empty"] = stats["empty"] >= 1
    scene.annotation = None
    bpy.data.annotations.remove(bound_empty)

    # the copy that a scene points at survives, even when its name sorts last
    scene.annotation = src
    duplicate_probe = bpy.data.annotations.new("ZzzDupProbe")
    probe_payload = BA.BlAnnotation.dump(src)
    probe_payload['scenes'] = []
    BA.BlAnnotation.load(probe_payload, duplicate_probe)
    BA.cleanup_annotations()
    checks["cleanup keeps bound survivor"] = scene.annotation is src
    checks["cleanup keeps content"] = (
        scene.annotation is not None
        and BA.BlAnnotation.dump(scene.annotation)["layers"] == dumped["layers"])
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

    # --- auto cleanup hook and load handler --------------------------------
    checks["load_post handler registered"] = (
        HANDLERS.load_post_handler in bpy.app.handlers.load_post)
    prefs = bpy.context.preferences.addons[package].preferences
    prefs.auto_cleanup_annotations = True
    auto_empty = bpy.data.annotations.new("AutoEmpty")
    stats = HANDLERS.auto_cleanup_annotations("test")
    checks["auto cleanup runs"] = stats is not None
    checks["auto cleanup removes empty"] = (
        bpy.data.annotations.get("AutoEmpty") is None)
    prefs.auto_cleanup_annotations = False
    kept = bpy.data.annotations.new("AutoKept")
    stats = HANDLERS.auto_cleanup_annotations("test")
    checks["auto cleanup respects toggle"] = (
        stats is None and bpy.data.annotations.get("AutoKept") is not None)
    if bpy.data.annotations.get("AutoKept") is not None:
        bpy.data.annotations.remove(kept)
    prefs.auto_cleanup_annotations = True

    # --- one layer per user --------------------------------------------------
    layer_ann = bpy.data.annotations.new("LayerTest")
    layer_ann.layers.new("Layer1")
    own = BA.ensure_own_layer(layer_ann, "chris")
    checks["own layer created"] = (
        own is not None and [l.info for l in layer_ann.layers] == ["Layer1", "chris"])
    checks["own layer is active"] = layer_ann.layers.active_index == 1
    checks["own layer has usable thickness"] = int(own.thickness) >= 1
    BA.ensure_own_layer(layer_ann, "chris")
    checks["own layer is idempotent"] = len(layer_ann.layers) == 2
    layer_ann.layers.active_index = 0
    BA.ensure_own_layer(layer_ann, "chris")
    checks["own layer stays active"] = layer_ann.layers.active_index == 1
    checks["layer color is per user"] = (
        BA.user_layer_color("chris") != BA.user_layer_color("coala"))
    checks["layer color is stable"] = (
        BA.user_layer_color("chris") == BA.user_layer_color("chris"))
    other = BA.ensure_own_layer(layer_ann, "coala")
    checks["second user gets own layer"] = (
        other is not None
        and [l.info for l in layer_ann.layers] == ["Layer1", "chris", "coala"])

    BA.set_own_layer_only(layer_ann, "chris", True)
    checks["own layer only hides the others"] = (
        [bool(l.annotation_hide) for l in layer_ann.layers] == [True, False, True])
    checks["own layer only keeps mine visible"] = (
        layer_ann.layers[1].annotation_hide is False)
    BA.set_own_layer_only(layer_ann, "chris", False)
    checks["show every layer again"] = (
        [bool(l.annotation_hide) for l in layer_ann.layers] == [False, False, False])
    bpy.data.annotations.remove(layer_ann)
    checks["annotation commits use deltas"] = bool(BA.BlAnnotation.use_delta)

    presence = __import__(f"{package}.presence",
                          fromlist=["SessionStatusWidget"])
    checks["status dot is hidden when disconnected"] = (
        presence.SessionStatusWidget().poll() is False)

    # The extension platform requires network add-ons to respect Blender's
    # online-access switch; hosting must refuse instead of binding a socket.
    # bpy.ops raises the reported error as RuntimeError in background mode.
    system = bpy.context.preferences.system
    previous_access = system.use_online_access
    message = ""
    try:
        system.use_online_access = False
        try:
            bpy.ops.wm.session_host()
        except RuntimeError as e:
            message = str(e)
    finally:
        system.use_online_access = previous_access
    checks["host refuses without online access"] = (
        "Online access is disabled" in message)

    failed = [name for name, ok in checks.items() if not ok]
    for name, ok in checks.items():
        print(f"[{'ok' if ok else 'FAIL'}] {name}")

    print(f"\n{'FAILED: ' + ', '.join(failed) if failed else 'ALL PASS'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
