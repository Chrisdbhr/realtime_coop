"""Shared helpers for the two-instance sync harness.

Runs inside Blender --background. Blender does not pump bpy.app.timers without
an event loop, so the harness calls each registered timer's execute() itself,
which is exactly what the timer callback would do one tick at a time.
"""
import hashlib
import json
import logging
import os
import time
import traceback

import bpy
import numpy as np

PACKAGE = "bl_ext.user_default.realtime_coop"


def configure(username, port, cache_dir):
    logging.getLogger().setLevel(logging.DEBUG)
    prefs = bpy.context.preferences.addons[PACKAGE].preferences
    prefs.username = username
    prefs.host_port = port
    prefs.init_method = 'BLEND'
    prefs.host_use_server_password = False
    prefs.host_use_admin_password = False
    prefs.connection_timeout = 15000
    # update_directory rejects a non-empty directory, so give every run a
    # fresh empty one instead of reusing a previous run's cache.
    os.makedirs(cache_dir, exist_ok=True)
    prefs.cache_directory = cache_dir
    return prefs


def build_scene():
    """A small scene touching several replicated datablock types."""
    scene = bpy.context.scene
    mesh = bpy.data.meshes.new("BoxMesh")
    obj = bpy.data.objects.new("Box", mesh)
    scene.collection.objects.link(obj)

    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bm.to_mesh(mesh)
    bm.free()

    material = bpy.data.materials.new("BoxMat")
    material.use_nodes = True
    bsdf = material.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.1, 0.2, 0.3, 1.0)
    mesh.materials.append(material)

    world = bpy.data.worlds.new("TestWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.4, 0.4, 0.4, 1.0)

    annotation = bpy.data.annotations.new("Notes")
    layer = annotation.layers.new("Layer1")
    frame = layer.frames.new(1)
    stroke = frame.strokes.new()
    stroke.points.add(3)
    stroke.points.foreach_set('co', np.array([0, 0, 0, 1, 1, 1, 2, 2, 2], dtype=np.float32))

    # Bind it the way drawing in the viewport does: an annotation that no scene
    # points at is not displayed and is dropped on save.
    scene.annotation = annotation

    return {"object": obj, "mesh": mesh, "material": material, "world": world,
            "annotation": annotation}


def add_stroke(annotation, origin_x):
    layer = annotation.layers[0] if len(annotation.layers) else annotation.layers.new("Layer1")
    frames = layer.frames
    frame = frames[0] if len(frames) else frames.new(1)
    stroke = frame.strokes.new()
    stroke.points.add(4)
    stroke.points.foreach_set(
        'co',
        np.array([origin_x, 0, 0, origin_x + 1, 0, 0, origin_x + 2, 0, 0, origin_x + 3, 0, 0],
                 dtype=np.float32))
    return stroke


def annotation_state():
    out = []
    for annotation in bpy.data.annotations:
        layers = []
        for layer in annotation.layers:
            frames = []
            for frame in layer.frames:
                strokes = []
                for stroke in frame.strokes:
                    co = np.zeros(len(stroke.points) * 3, dtype=np.float32)
                    stroke.points.foreach_get('co', co)
                    strokes.append({
                        "points": len(stroke.points),
                        "digest": hashlib.sha256(co.tobytes()).hexdigest()[:12],
                    })
                frames.append({"frame": frame.frame_number, "strokes": strokes})
            layers.append({"info": layer.info, "frames": frames})
        out.append({"name": annotation.name, "layers": layers})
    return sorted(out, key=lambda a: a["name"])


def snapshot():
    obj = bpy.data.objects.get("Box")
    mesh = bpy.data.meshes.get("BoxMesh")
    material = bpy.data.materials.get("BoxMat")
    world = bpy.data.worlds.get("TestWorld")

    vertex = None
    if mesh and len(mesh.vertices):
        co = np.zeros(3, dtype=np.float32)
        mesh.vertices[0].co.foreach_get('co') if False else None
        vertex = [round(v, 4) for v in tuple(mesh.vertices[0].co)]

    color = None
    if material and material.use_nodes:
        bsdf = material.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            color = [round(v, 4) for v in tuple(bsdf.inputs["Base Color"].default_value)]

    world_color = None
    if world and world.use_nodes:
        bg = world.node_tree.nodes.get("Background")
        if bg:
            world_color = [round(v, 4) for v in tuple(bg.inputs[0].default_value)]

    return {
        "objects": sorted(o.name for o in bpy.data.objects if not o.name.startswith("_")),
        "box_location": [round(v, 4) for v in tuple(obj.location)] if obj else None,
        "box_vertices": len(mesh.vertices) if mesh else None,
        "first_vertex": vertex,
        "material_color": color,
        "world_color": world_color,
        "materials": sorted(m.name for m in bpy.data.materials),
        "annotations": annotation_state(),
        "annotation_count": len(bpy.data.annotations),
        "annotation_bound": (
            bpy.context.scene.annotation.name
            if getattr(bpy.context.scene, 'annotation', None) is not None else None
        ),
    }


def pump(operators_module, seconds, interval=0.1, label="", on_tick=None):
    """Drive every registered timer for a wall-clock duration.

    view_layer.update() does not deliver depsgraph updates to handlers in
    background mode; evaluated_depsgraph_get().update() does, and that is what
    the GUI does on every redraw, so it is what the harness uses.
    """
    errors = {}
    deadline = time.time() + seconds
    ticks = 0
    while time.time() < deadline:
        ticks += 1
        try:
            bpy.context.evaluated_depsgraph_get().update()
        except Exception as e:
            errors.setdefault("depsgraph", f"{type(e).__name__}: {e}")

        for timer in list(operators_module.deleyables):
            try:
                timer.execute()
            except Exception as e:
                key = type(timer).__name__
                errors[key] = f"{type(e).__name__}: {e}"
        if on_tick:
            on_tick(ticks)
        time.sleep(interval)

    if errors:
        print(f"[pump] {label} timer errors: {json.dumps(errors)}")
    else:
        print(f"[pump] {label} {ticks} ticks, no timer errors")
    return errors


def session_state():
    from replication.interface import session
    repo = session.repository
    return {
        "state": session.state,
        "nodes": len(repo.graph.store) if repo and getattr(repo, "graph", None) else 0,
        "username": repo.username if repo else None,
    }
