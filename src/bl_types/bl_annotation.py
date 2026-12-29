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

import numpy as np

import bpy

from replication.protocol import ReplicatedDatablock
from .dump_anything import Dumper, Loader
from .bl_datablock import resolve_datablock_from_uuid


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
    'annotation_hide',
    'lock',
    'lock_frame',
    'is_ruler',
    'select',
    'show_in_front',
]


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
    """Cheap structural fingerprint used to detect drawing progress.

    Only sizes and identifiers are read, never point coordinates, so this can
    run every timer tick without touching the stroke buffers. Two equal
    signatures a tick apart mean the user stopped drawing.
    """
    return tuple(
        (
            layer.info,
            len(layer.frames),
            tuple(
                (frame.frame_number, tuple(len(stroke.points) for stroke in frame.strokes))
                for frame in layer.frames
            ),
        )
        for layer in datablock.layers
    )


class BlAnnotation(ReplicatedDatablock):
    bl_id = "annotations"
    bl_class = bpy.types.Annotation
    bl_check_common = False
    bl_icon = 'GREASEPENCIL'
    bl_reload_parent = False

    @staticmethod
    def construct(data: dict) -> object:
        return bpy.data.annotations.new(data.get('name') or 'Annotations')

    @staticmethod
    def dump(datablock: object) -> dict:
        return {
            'name': datablock.name,
            'layers': [dump_layer(layer) for layer in datablock.layers],
        }

    @staticmethod
    def load(data: dict, datablock: object):
        if datablock is None:
            return

        # Strokes are rebuilt from scratch: annotations have no stable handle
        # per stroke across peers, so merging would duplicate geometry.
        while len(datablock.layers):
            datablock.layers.remove(datablock.layers[0])

        for layer_data in data.get('layers', []):
            load_layer(layer_data, datablock)

    @staticmethod
    def resolve(data: dict) -> object:
        uuid = data.get('uuid')
        return resolve_datablock_from_uuid(uuid, bpy.data.annotations)

    @staticmethod
    def resolve_deps(datablock: object) -> list[object]:
        # Annotations reference nothing: strokes carry no materials or files.
        return []

    @staticmethod
    def needs_update(datablock: object, data: dict) -> bool:
        return True


_type = bpy.types.Annotation
_class = BlAnnotation
