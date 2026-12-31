# ##### BEGIN GPL LICENSE BLOCK #####
#
#   This program is free software: you can redistribute it and/or modify
#   it under the terms of the GNU General Public License as published by
#   the Free Software Foundation, either version 3 of the License, or
#   (at your option) any later version.
#
#   This program is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#   GNU General Public License for more details.
#
#   You should have received a copy of the GNU General Public License
#   along with this program.  If not, see <https://www.gnu.org/licenses/>.
#
# ##### END GPL LICENSE BLOCK #####
#
#   MODIFIED BY Realtime Coop Creation (fork of multi_user).
#   Added: annotation (viewport notes) replication for Blender 5.0+, where
#   Scene.grease_pencil was removed and annotations became a stand-alone
#   datablock type (bpy.types.Annotation, bpy.data.annotations).

import colorsys
import hashlib
import json
import logging
from uuid import UUID, uuid5

import numpy as np

import bpy

from replication.constants import ADDED, RP_COMMON
from replication.objects import Node
from replication.protocol import ReplicatedDatablock
from .dump_anything import Dumper, Loader
from .bl_datablock import resolve_datablock_from_uuid


# Annotations are identified by name rather than by a random uuid: the same
# annotation has to keep the same identity across sessions, and a random uuid
# is re-stamped every time the datablock is registered again. Without this, a
# peer that rejoins constructs a second annotation with the same content, which
# in turn gets registered and pushed back, and the count grows without bound.
ANNOTATION_UUID_NAMESPACE = UUID('3f6c1b8e-1c1e-4f6b-9a2d-5d7e8c9b0a11')


def annotation_uuid(name):
    """Deterministic node uuid for an annotation name."""
    return str(uuid5(ANNOTATION_UUID_NAMESPACE, name))


def _initial_node_data(repository, datablock, uuid):
    """Minimal node data that lets a first commit produce a real diff.

    Storing the full dump here would make the next commit compare equal and
    report "Nothing to commit": the node stays ADDED and is never pushed as a
    Commit, so a peer never receives it. Only the type id is needed until then.
    """
    full = repository.rdp.dump(datablock, stamp_uuid=uuid)
    return {
        'type_id': full.get('type_id', type(datablock).__name__),
        'name': datablock.name,
    }


def ensure_annotation_node(repository, datablock):
    """Return the graph node for an annotation, creating a stable one if needed.

    ``porcelain.add`` always mints a fresh uuid, so annotations are added
    through this helper instead: the uuid is derived from the datablock name,
    which makes reconnects idempotent on both peers.
    """
    node = repository.get_node_by_datablock(datablock)
    if node is not None:
        return node

    uuid = annotation_uuid(datablock.name)
    node = repository.graph.get(uuid)
    if node is not None:
        node.instance = datablock
        if not node.data:
            node.data = _initial_node_data(repository, datablock, node.uuid)
        try:
            datablock.uuid = uuid
        except AttributeError:
            pass
        return node

    # A node may already exist under a uuid stamped by an older session.
    previous = getattr(datablock, 'uuid', None)
    if previous:
        node = repository.graph.get(previous)
        if node is not None:
            node.instance = datablock
            if not node.data:
                node.data = _initial_node_data(repository, datablock, node.uuid)
            return node

    node = Node(
        owner=RP_COMMON,
        instance=datablock,
        uuid=uuid,
        dependencies=[],
        state=ADDED,
    )
    try:
        datablock.uuid = uuid
    except AttributeError:
        pass
    # A Node created by hand has no data until it is committed; repository
    # code (heads/index_sorted) reads data["type_id"], so populate the type id
    # but keep the payload minimal so the first commit still has a diff.
    node.data = _initial_node_data(repository, datablock, uuid)
    repository.do_commit(node)
    logging.debug(f"Registering annotation {datablock.name} as {uuid}")
    return node


# Scalars kept for a layer. 'frames' is handled by hand below because it is a
# frame-number keyed collection, not a plain property.
LAYER_PROPERTIES = [
    'annotation_opacity',
    'color',
    'thickness',
    'use_annotation_onion_skinning',
    'annotation_onion_before_range',
    'annotation_onion_after_range',
    'annotation_onion_before_color',
    'annotation_onion_after_color',
    'annotation_onion_use_custom_color',
    'is_ruler',
    'show_in_front',
]

# Per-view state, deliberately not replicated. The eye toggle, the lock and the
# selection belong to whoever is looking at the annotation: sending them meant
# that hiding the other peer's layer in your own viewport travelled back and
# hid it for them, and their dump hid it again right after they turned it on.
LOCAL_LAYER_STATE = ('annotation_hide', 'lock', 'lock_frame', 'select')


def dump_points(stroke):
    """Points of a stroke as a flat float32 byte buffer (3 floats per point).

    AnnotationStrokePoint only carries 'co', so a single buffer is enough.
    """
    count = len(stroke.points)
    if count == 0:
        return 0, b''

    buffer = np.zeros(count * 3, dtype=np.float32)
    stroke.points.foreach_get('co', buffer)
    return count, buffer.tobytes()


def load_points(stroke, count, payload):
    """Rebuild a stroke's points from a dumped buffer."""
    stroke.points.add(count)
    if count == 0:
        return
    stroke.points.foreach_set(
        'co', np.frombuffer(payload, dtype=np.float32))


def dump_stroke(stroke):
    count, payload = dump_points(stroke)
    return {
        'display_mode': stroke.display_mode,
        'count': count,
        'points': payload,
    }


def load_stroke(stroke_data, stroke):
    display_mode = stroke_data.get('display_mode')
    if display_mode:
        stroke.display_mode = display_mode
    load_points(stroke, stroke_data.get('count', 0), stroke_data.get('points', b''))


def dump_frame(frame):
    return {
        'frame_number': frame.frame_number,
        'strokes': [dump_stroke(stroke) for stroke in frame.strokes],
    }


def stroke_key_data(stroke_data):
    digest = hashlib.blake2b(digest_size=8)
    digest.update(str(stroke_data.get('display_mode', '')).encode('ascii', 'replace'))
    digest.update(stroke_data.get('points', b'') or b'')
    return digest.hexdigest()


def stroke_key(stroke):
    """Content identity of a stroke, used to merge instead of replace."""
    return stroke_key_data(dump_stroke(stroke))


# Strokes last received from the other peer, per annotation name:
# {(layer info, frame number, stroke key)}. Merge alone can only add, so an
# erased stroke or a dragged point would stay on the other peer forever: the
# removal pass deletes exactly the strokes the peer used to have and no longer
# sends, leaving strokes that were drawn locally and never sent untouched.
_remote_stroke_keys = {}


# Strokes erased in this session, per annotation name. They are erased again
# whenever another peer's commit still carries them, because with three peers a
# stroke erased here can arrive right back from a peer that had not applied the
# deletion yet. Cleared when a session starts.
_local_tombstones = {}


def reset_remote_snapshots():
    """Forget what the other peer had; called when a session starts."""
    _remote_stroke_keys.clear()
    _local_tombstones.clear()


def forget_remote_snapshot(name):
    _remote_stroke_keys.pop(name, None)
    _local_tombstones.pop(name, None)


def add_tombstones(name, keys):
    """Remember erased strokes so peers cannot send them back."""
    if not keys:
        return
    tombstones = _local_tombstones.setdefault(name, set())
    tombstones.update(keys)


def tombstone_keys(name):
    return _local_tombstones.get(name, set())


def _incoming_stroke_keys(data):
    keys = set()
    for layer_data in data.get('layers', []):
        info = layer_data.get('info') or 'Note'
        for frame_data in layer_data.get('frames', []):
            number = frame_data['frame_number']
            for stroke_data in frame_data.get('strokes', []):
                keys.add((info, number, stroke_key_data(stroke_data)))
    return keys


def _remove_strokes(datablock, keys):
    """Remove local strokes whose identity is in ``keys``."""
    removed = 0
    for layer in datablock.layers:
        for frame in layer.frames:
            doomed = [
                stroke for stroke in frame.strokes
                if (layer.info, frame.frame_number, stroke_key(stroke)) in keys
            ]
            for stroke in doomed:
                frame.strokes.remove(stroke)
                removed += 1
        # Empty frames are kept: the layer/frame structure is how the other
        # peer addresses its strokes, and dropping a frame would move the next
        # incoming commit onto a fresh one.
    return removed


def _layer_state(layer):
    """Replicated layer properties, normalised for hashing."""
    state = {}
    for name in LAYER_PROPERTIES:
        value = getattr(layer, name, None)
        if isinstance(value, bool):
            state[name] = value
        elif isinstance(value, float):
            state[name] = round(value, 4)
        elif isinstance(value, int):
            state[name] = value
        else:
            try:
                state[name] = [round(float(c), 4) for c in value]
            except TypeError:
                state[name] = str(value)
    return state


def apply_layer_scalars(layer, layer_data):
    scalars = {k: v for k, v in layer_data.items() if k in LAYER_PROPERTIES}
    if scalars:
        Loader().load(layer, scalars)


def load_frame(frame_data, layer):
    frame = layer.frames.new(frame_data['frame_number'])
    for stroke_data in frame_data.get('strokes', []):
        load_stroke(stroke_data, frame.strokes.new())
    return frame


def dump_layer(layer):
    dumper = Dumper()
    dumper.include_filter = LAYER_PROPERTIES

    data = dumper.dump(layer)
    data['info'] = layer.info

    # A freshly created layer reports thickness 0 while the RNA range is
    # 1..10, so the value Blender hands back on load differs from the one we
    # sent. Clamping here keeps dump(load(dump(x))) == dump(x), which the
    # commit diffing relies on.
    data['thickness'] = max(1, min(10, int(layer.thickness)))

    data['frames'] = [dump_frame(frame) for frame in layer.frames]
    return data


def load_layer(layer_data, datablock):
    layer = datablock.layers.new(layer_data.get('info') or 'Note')

    scalars = {k: v for k, v in layer_data.items() if k in LAYER_PROPERTIES}
    if scalars:
        Loader().load(layer, scalars)

    for frame_data in layer_data.get('frames', []):
        load_frame(frame_data, layer)

    return layer


def annotation_signature(datablock):
    """Fingerprint of the annotation content, coordinates included.

    Only sizes and identifiers are not enough: erasing a stroke or moving the
    points of an existing one keeps the point count but changes what the user
    sees, and the change would never be pushed. Reading the coordinate buffers
    of a normal annotation costs well under a millisecond, which is cheap next
    to the commit it guards.
    """
    digest = hashlib.blake2b(digest_size=8)
    for layer in datablock.layers:
        digest.update(layer.info.encode('utf-8', 'replace'))
        digest.update(b'\0')
        digest.update(json.dumps(_layer_state(layer), sort_keys=True).encode())
        for frame in layer.frames:
            digest.update(frame.frame_number.to_bytes(4, 'little', signed=True))
            for stroke in frame.strokes:
                digest.update(stroke.display_mode.encode('ascii', 'replace'))
                count = len(stroke.points)
                digest.update(count.to_bytes(4, 'little'))
                if count:
                    buffer = np.empty(count * 3, dtype=np.float32)
                    stroke.points.foreach_get('co', buffer)
                    digest.update(buffer.tobytes())
    return digest.hexdigest()


# One stroke colour per user, derived from the name so both peers agree on it
# without sending it. Saturation/value stay constant; only the hue varies.
def user_layer_color(username):
    digest = hashlib.blake2b(username.encode('utf-8'), digest_size=2).digest()
    hue = int.from_bytes(digest, 'little') / 65535.0
    return colorsys.hsv_to_rgb(hue, 0.75, 0.95)


def ensure_own_layer(datablock, username):
    """Create or select the annotation layer named after ``username``.

    Notes from two peers used to pile up in one layer, so an eraser could not
    be pointed at the other's scribbles and the layer colour could not tell
    them apart. Layers replicate by name, so a layer per user is enough: no
    protocol change, and the strokes of each side stay separable.
    """
    if not username:
        return None

    layers = datablock.layers
    for index, layer in enumerate(layers):
        if layer.info == username:
            if layers.active_index != index:
                layers.active_index = index
            return layer

    layer = layers.new(username)
    # A fresh layer reports thickness 0 while the RNA range is 1..10; the dump
    # clamps it, so set the clamped value here and the layer does not look
    # changed again right after the first push.
    layer.thickness = 1
    layer.color = user_layer_color(username)
    layers.active_index = len(layers) - 1
    logging.debug(f"Annotation {datablock.name}: created layer {username}")
    return layer


def annotation_stroke_keys(datablock):
    """Identity of every stroke, as (layer info, frame number, digest)."""
    keys = set()
    for layer in datablock.layers:
        for frame in layer.frames:
            for stroke in frame.strokes:
                keys.add((layer.info, frame.frame_number, stroke_key(stroke)))
    return keys


def annotation_stroke_count(datablock):
    return sum(
        len(frame.strokes)
        for layer in datablock.layers
        for frame in layer.frames
    )


def set_own_layer_only(datablock, username, enabled):
    """Hide every layer but the user's, or show all layers again.

    Purely local: the hide flag is per-view state (see LOCAL_LAYER_STATE), so
    hiding the other peers' scribbles here never reaches their viewport.
    Returns how many layers were left visible.
    """
    visible = 0
    for layer in datablock.layers:
        hidden = bool(enabled) and layer.info != username
        layer.annotation_hide = hidden
        if not hidden:
            visible += 1
    return visible


def annotation_point_count(datablock):
    return sum(
        len(stroke.points)
        for layer in datablock.layers
        for frame in layer.frames
        for stroke in frame.strokes
    )


def annotation_scenes(datablock):
    return [
        scene for scene in bpy.data.scenes
        if getattr(scene, 'annotation', None) == datablock
    ]


def _annotation_layers_signature(datablock):
    """Content signature used to detect exact duplicates.

    The scene binding is deliberately excluded: the same notes bound to two
    scenes are still the same notes, and the binding is moved to the survivor
    before the copy is removed.
    """
    return json.dumps(
        BlAnnotation.dump(datablock).get('layers', []),
        sort_keys=True,
        default=repr,
    )


def cleanup_annotations(remove_empty=True, remove_duplicates=True, rebind=True):
    """Remove empty/unreferenced annotations and exact duplicate content.

    Only annotations that carry no strokes, are not referenced by a scene and
    have no other user are considered empty: a blank note the user is about to
    draw on is kept as long as it is bound. Duplicates are detected by the
    dumped layers, so two notes with different content are never merged.

    Returns a dict of counters, meant for logging and for the operator report.
    """
    stats = {
        'empty': 0,
        'duplicate': 0,
        'rebound': 0,
        'bound': 0,
        'kept': 0,
    }

    annotations = list(bpy.data.annotations)
    if not annotations:
        return stats

    # Keep the most valuable copy: one that a scene points at, then the one
    # with the most strokes. That ordering decides which duplicate survives.
    def keep_key(annotation):
        return (
            len(annotation_scenes(annotation)) == 0,
            -annotation_stroke_count(annotation),
            annotation.name,
        )

    ordered = sorted(annotations, key=keep_key)
    seen = {}

    for annotation in ordered:
        bound_scenes = annotation_scenes(annotation)

        if remove_empty and not bound_scenes \
                and annotation.users == 0 \
                and annotation_stroke_count(annotation) == 0:
            logging.debug(
                f"Auto cleanup: removing empty annotation {annotation.name}")
            bpy.data.annotations.remove(annotation)
            stats['empty'] += 1
            continue

        if not remove_duplicates:
            stats['kept'] += 1
            continue

        signature = _annotation_layers_signature(annotation)
        survivor = seen.get(signature)
        if survivor is None:
            seen[signature] = annotation
            stats['kept'] += 1
            continue

        # Move every scene that pointed at the copy to the survivor before the
        # copy disappears, otherwise those scenes would lose their notes.
        for scene in bound_scenes:
            scene.annotation = survivor
            stats['rebound'] += 1
        logging.debug(
            f"Auto cleanup: removing duplicate {annotation.name} "
            f"(same content as {survivor.name})")
        bpy.data.annotations.remove(annotation)
        stats['duplicate'] += 1

    if rebind:
        remaining = sorted(
            bpy.data.annotations,
            key=lambda a: (-annotation_stroke_count(a), a.name),
        )
        if remaining:
            for scene in bpy.data.scenes:
                if not hasattr(scene, 'annotation'):
                    continue
                if scene.annotation is None:
                    scene.annotation = remaining[0]
                    stats['bound'] += 1

    return stats


def log_cleanup(stats, reason):
    total = stats['empty'] + stats['duplicate']
    if total or stats['bound']:
        logging.info(
            f"Auto cleanup ({reason}): removed {stats['empty']} empty and "
            f"{stats['duplicate']} duplicate annotations, rebound "
            f"{stats['rebound']} scene pointers, bound {stats['bound']} "
            f"scene(s), kept {stats['kept']}")
    else:
        logging.debug(f"Auto cleanup ({reason}): nothing to do")
    return total


def dump_scene_bindings(datablock):
    """Scenes whose viewport annotation pointer points at this datablock.

    Blender 5.x keeps the annotation the viewport draws in ``Scene.annotation``.
    An annotation that is not referenced that way has no users, is invisible in
    the viewport, and is dropped the next time the file is saved, so the binding
    travels with the annotation itself.
    """
    return [scene.name for scene in annotation_scenes(datablock)]


class BlAnnotation(ReplicatedDatablock):
    bl_id = "annotations"
    bl_class = bpy.types.Annotation
    # Annotations have no scene back-reference and are not reachable through
    # another datablock's dependencies. Marking them as roots makes them part
    # of the session index, so they also survive a peer rejoin (a snapshot only
    # carries nodes reachable from the roots).
    is_root = True
    bl_check_common = False
    bl_icon = 'GREASEPENCIL'
    bl_reload_parent = False
    # A note is pushed as a DeepDiff delta against the previous commit instead
    # of the whole annotation, so a stroke added to one layer no longer resends
    # every stroke of every frame. The receiver rebuilds the full dump from the
    # delta before BlAnnotation.load runs, so merging is unchanged.
    use_delta = True

    @staticmethod
    def construct(data: dict) -> object:
        # Reuse the local datablock of the same name instead of producing
        # "Notes.001": annotations are file-global and a duplicate is always a
        # bug, never a legitimate second copy.
        name = data.get('name') or 'Annotations'
        existing = bpy.data.annotations.get(name)
        if existing is not None:
            return existing
        return bpy.data.annotations.new(name)

    @staticmethod
    def dump(datablock: object) -> dict:
        data = {
            'name': datablock.name,
            'layers': [dump_layer(layer) for layer in datablock.layers],
            'scenes': dump_scene_bindings(datablock),
        }
        # Tombstones for the strokes erased in this session. They travel on
        # every commit until the session ends: with more than two peers a
        # stroke erased here comes back from a peer that had not applied the
        # deletion yet, and the receiver needs the tombstone to drop it again.
        removed = tombstone_keys(datablock.name)
        if removed:
            data['removed'] = [f"{info}\t{frame}\t{digest}"
                               for info, frame, digest in sorted(removed)]
        return data

    @staticmethod
    def load(data: dict, datablock: object):
        if datablock is None:
            return

        # Merge by stroke content instead of rebuilding from scratch. Two peers
        # can draw into the same annotation between two commits; replacing the
        # layers discarded the strokes that were not in the incoming dump, and
        # the notes silently lost content. Additions from both sides are
        # unioned here.
        #
        # Adding is not enough once a stroke can be erased or its points moved:
        # the peer sends the strokes it still has, so whatever it used to send
        # and no longer does was deleted on that side. Only those keys are
        # removed, therefore a stroke drawn locally and not pushed yet survives
        # an incoming commit.
        name = datablock.name
        incoming = _incoming_stroke_keys(data)
        previous = _remote_stroke_keys.get(name, set())
        stale = previous - incoming
        if stale:
            removed = _remove_strokes(datablock, stale)
            if removed:
                logging.info(
                    f"Annotation {name}: removed {removed} stroke(s) erased by "
                    f"the other peer")
        _remote_stroke_keys[name] = incoming

        tombstones = set(tombstone_keys(name))
        incoming_tombstones = set()
        for item in data.get('removed', []):
            parts = str(item).split('\t', 2)
            if len(parts) == 3:
                try:
                    incoming_tombstones.add(
                        (parts[0], int(parts[1]), parts[2]))
                except ValueError:
                    continue
        tombstones.update(incoming_tombstones)
        # A deletion seen in a commit is ours from now on: if a third peer
        # sends that stroke back, it must be dropped again.
        add_tombstones(name, incoming_tombstones)

        local_layers = {layer.info: layer for layer in datablock.layers}

        for layer_data in data.get('layers', []):
            info = layer_data.get('info') or 'Note'
            layer = local_layers.get(info)
            if layer is None:
                layer = load_layer(layer_data, datablock)
                local_layers[info] = layer
                continue

            apply_layer_scalars(layer, layer_data)

            local_frames = {frame.frame_number: frame for frame in layer.frames}
            for frame_data in layer_data.get('frames', []):
                number = frame_data['frame_number']
                frame = local_frames.get(number)
                if frame is None:
                    frame = load_frame(frame_data, layer)
                    local_frames[number] = frame
                    continue

                existing = {stroke_key(stroke) for stroke in frame.strokes}
                for stroke_data in frame_data.get('strokes', []):
                    key = stroke_key_data(stroke_data)
                    if key in existing:
                        continue
                    load_stroke(stroke_data, frame.strokes.new())
                    existing.add(key)

        # Tombstones are applied last: the dump still lists the erased strokes
        # of whichever peer had not erased them yet, and removing them before
        # the merge would let the merge add them straight back.
        if tombstones:
            erased = _remove_strokes(datablock, tombstones)
            if erased:
                logging.info(
                    f"Annotation {name}: applied {erased} explicit delete(s)")

        # Bind to the receiving scenes so the notes are actually drawn and so
        # the datablock keeps a user instead of vanishing on the next save.
        # Never steal a scene pointer that already references another
        # annotation: several annotations can be replicated, but a scene draws
        # exactly one, and two peers rebinding each other's notes would make
        # the visible annotation flip back and forth.
        for scene_name in data.get('scenes', []):
            scene = bpy.data.scenes.get(scene_name)
            if scene is None:
                continue
            current = getattr(scene, 'annotation', None)
            if current is None:
                scene.annotation = datablock
            elif current != datablock:
                logging.debug(
                    f"Annotation {datablock.name}: scene {scene.name} already "
                    f"shows {current.name}, not stealing the pointer")

    @staticmethod
    def resolve(data: dict) -> object:
        uuid = data.get('uuid')
        found = resolve_datablock_from_uuid(uuid, bpy.data.annotations) if uuid else None
        if found is None:
            # Fallback by name: a peer that joins with an annotation from an
            # older session still resolves to the same datablock.
            name = data.get('name')
            if name:
                found = bpy.data.annotations.get(name)
        return found

    @staticmethod
    def resolve_deps(datablock: object) -> list[object]:
        # Annotations reference nothing: strokes carry no materials or files.
        return []

    @staticmethod
    def needs_update(datablock: object, data: dict) -> bool:
        return True


_type = bpy.types.Annotation
_class = BlAnnotation
