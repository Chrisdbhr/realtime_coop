"""Render a final .blend and rasterize its annotations for visual comparison.

Usage::

    blender --background --python tests/harness/photo_render.py -- <blend> <render.png> <annotations.png> <report.json>
"""
import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H


def ensure_camera(scene):
    camera = scene.camera
    if camera is not None:
        return camera

    from mathutils import Vector

    camera_data = bpy.data.cameras.new("PhotoCamera")
    camera = bpy.data.objects.new("PhotoCamera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (18.0, -18.0, 16.0)
    direction = Vector((0, 0, 0)) - camera.location
    camera.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    scene.camera = camera
    return camera


def annotation_raster(width=512, height=512):
    """Rasterize every annotation stroke in the file with shared bounds."""
    chunks = []
    for annotation in bpy.data.annotations:
        for layer in annotation.layers:
            for frame in layer.frames:
                for stroke in frame.strokes:
                    if not len(stroke.points):
                        continue
                    co = np.zeros(len(stroke.points) * 3, dtype=np.float32)
                    stroke.points.foreach_get('co', co)
                    chunks.append(co.reshape(-1, 3))

    raster = np.zeros((height, width), dtype=np.uint8)
    if not chunks:
        return raster, 0

    points = np.concatenate(chunks, axis=0)
    minimum = points[:, :2].min(axis=0)
    maximum = points[:, :2].max(axis=0)
    span = np.maximum(maximum - minimum, 1e-6)

    for co in chunks:
        xy = (co[:, :2] - minimum) / span
        px = np.clip((xy[:, 0] * (width - 1)).astype(np.int32), 0, width - 1)
        py = np.clip(((1.0 - xy[:, 1]) * (height - 1)).astype(np.int32), 0, height - 1)
        for index in range(len(px) - 1):
            steps = max(abs(px[index + 1] - px[index]),
                        abs(py[index + 1] - py[index]), 1)
            xs = np.linspace(px[index], px[index + 1], steps + 1).astype(np.int32)
            ys = np.linspace(py[index], py[index + 1], steps + 1).astype(np.int32)
            raster[ys, xs] = 255

    return raster, len(chunks)


def save_raster(raster, path):
    height, width = raster.shape
    rgba = np.zeros((height, width, 4), dtype=np.float32)
    rgba[..., 0:3] = np.flipud(raster)[..., None].astype(np.float32) / 255.0
    rgba[..., 3] = 1.0

    name = os.path.basename(path)
    image = bpy.data.images.new(name, width=width, height=height, alpha=True)
    image.pixels.foreach_set(rgba.ravel())
    image.filepath_raw = path
    image.file_format = 'PNG'
    image.save()
    bpy.data.images.remove(image)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    blend, render_path, annotation_path, report_path = argv

    bpy.ops.wm.open_mainfile(filepath=blend)
    scene = bpy.context.scene

    ensure_camera(scene)
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.resolution_x = 480
    scene.render.resolution_y = 270
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.render.filepath = render_path
    try:
        scene.eevee.taa_render_samples = 16
    except AttributeError:
        pass

    bpy.ops.render.render(write_still=True)

    raster, strokes = annotation_raster()
    save_raster(raster, annotation_path)

    report = {
        "blend": blend,
        "render": render_path,
        "annotations": annotation_path,
        "annotation_strokes": strokes,
        "annotation_pixels": int((raster > 0).sum()),
        "annotation_count": len(bpy.data.annotations),
        "annotation_bound": (
            scene.annotation.name
            if getattr(scene, "annotation", None) is not None else None),
    }
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    print("[photo]", json.dumps(report))


if __name__ == "__main__":
    main()
