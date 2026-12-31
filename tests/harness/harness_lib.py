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
    level = 5 if os.environ.get("REALTIME_COOP_LOG_LEVEL") == "TRACE" else logging.DEBUG
    logging.getLogger().setLevel(level)
    prefs = bpy.context.preferences.addons[PACKAGE].preferences
    prefs.username = username
    prefs.host_port = port
    prefs.init_method = 'BLEND'
    prefs.host_use_server_password = False
    prefs.host_use_admin_password = False
    prefs.connection_timeout = 15000
    # The add-on refuses to host or join when Blender's online-access switch is
    # off (extension platform requirement). A GUI user has it on by default;
    # these profiles are created headless and may carry it off.
    bpy.context.preferences.system.use_online_access = True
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

    # Reuse the startup world when there is one: creating a second world would
    # leave the default world unlinked, and an unreferenced datablock is not
    # replicated (so the snapshots would differ for no good reason).
    world = scene.world or bpy.data.worlds.new("TestWorld")
    world.name = "TestWorld"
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
                frames.append({"frame": frame.frame_number, "strokes": sorted(
                    strokes, key=lambda stroke: stroke["digest"])})
            layers.append({"info": layer.info, "frames": frames})
        # Layer order is local: each peer creates its own layer first. The
        # content is what matters, so compare layers by name.
        layers.sort(key=lambda layer: layer["info"])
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


def pump(operators_module, seconds, interval=0.1, label="", on_tick=None,
         quiet=False):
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
    elif not quiet:
        print(f"[pump] {label} {ticks} ticks, no timer errors")
    return errors


def wait_marker_pumping(operators_module, run_dir, name, timeout=120,
                        interval=0.5):
    """Wait for a marker while keeping the session timers running.

    A plain wait blocks the event loop, so commits that arrive meanwhile are
    never applied and the peer falls behind exactly like it would not in the
    GUI. The host and the two clients use this whenever they wait for each
    other.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(os.path.join(run_dir, name)):
            print(f"[wait] marker {name} seen")
            return True
        pump(operators_module, interval, quiet=True)
    print(f"[wait] marker {name} NOT seen after {timeout}s")
    return False


def session_state():
    from replication.interface import session
    repo = session.repository
    return {
        "state": session.state,
        "nodes": len(repo.graph.store) if repo and getattr(repo, "graph", None) else 0,
        "username": repo.username if repo else None,
    }


# --- stress scenario helpers ------------------------------------------------

USER_NAMES = {"chris", "coala"}


def marker(run_dir, name):
    """Create a barrier file the other process waits for."""
    path = os.path.join(run_dir, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(str(time.time()))
    return path


def wait_marker(run_dir, name, timeout=120):
    path = os.path.join(run_dir, name)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(path):
            logging.debug(f"Marker {name} seen")
            return True
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for marker {name}")


def write_json(path, payload):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1, sort_keys=True)
    return path


def _rounded(values, digits=4):
    return [round(float(v), digits) for v in values]


def _mesh_digest(mesh):
    if mesh is None or not len(mesh.vertices):
        return None
    co = np.zeros(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get('co', co)
    return hashlib.sha256(co.tobytes()).hexdigest()[:16]


def _material_state(material):
    state = {
        "use_nodes": material.use_nodes,
        "nodes": [],
    }
    if material.use_nodes and material.node_tree:
        state["nodes"] = sorted(
            (node.bl_idname, node.name) for node in material.node_tree.nodes)
        bsdf = material.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            state["base_color"] = _rounded(bsdf.inputs["Base Color"].default_value)
            state["metallic"] = round(float(bsdf.inputs["Metallic"].default_value), 4)
            state["roughness"] = round(float(bsdf.inputs["Roughness"].default_value), 4)
    return state


def world_snapshot():
    """Generic, comparable snapshot of the datablocks the scenario touches."""
    objects = {}
    for obj in bpy.data.objects:
        if obj.name in USER_NAMES or obj.name.startswith("_"):
            continue
        data = {
            "type": obj.type,
            "data": obj.data.name if obj.data else None,
            "location": _rounded(obj.location),
            "rotation": _rounded(obj.rotation_euler),
            "scale": _rounded(obj.scale),
            "parent": obj.parent.name if obj.parent else None,
            "materials": [slot.material.name if slot.material else None
                          for slot in obj.material_slots],
            "modifiers": sorted(
                (mod.type, mod.name, bool(mod.show_viewport))
                for mod in obj.modifiers),
            "hide_render": bool(obj.hide_render),
        }
        if obj.type == 'MESH':
            data["vertices"] = len(obj.data.vertices)
            data["polygons"] = len(obj.data.polygons)
            data["vertex_digest"] = _mesh_digest(obj.data)
        elif obj.type == 'LIGHT':
            data["light"] = {
                "type": obj.data.type,
                "energy": round(float(obj.data.energy), 4),
                "color": _rounded(obj.data.color),
            }
        elif obj.type == 'CAMERA':
            data["camera"] = {
                "type": obj.data.type,
                "lens": round(float(obj.data.lens), 4),
            }
        objects[obj.name] = data

    materials = {}
    mesh_names = set()
    for obj in bpy.data.objects:
        if obj.name in USER_NAMES or obj.name.startswith("_"):
            continue
        if obj.type == 'MESH' and obj.data is not None:
            mesh_names.add(obj.data.name)
        for slot in obj.material_slots:
            material = slot.material
            if material is None or material.name in USER_NAMES:
                continue
            materials[material.name] = _material_state(material)

    worlds = {}
    for world in bpy.data.worlds:
        state = {"use_nodes": world.use_nodes}
        if world.use_nodes and world.node_tree:
            bg = world.node_tree.nodes.get("Background")
            if bg:
                state["color"] = _rounded(bg.inputs[0].default_value)
                state["strength"] = round(float(bg.inputs[1].default_value), 4)
        worlds[world.name] = state

    scenes = {}
    for scene in bpy.data.scenes:
        scenes[scene.name] = {
            "annotation": scene.annotation.name if (
                hasattr(scene, "annotation") and scene.annotation) else None,
            "world": scene.world.name if scene.world else None,
            "frames": [scene.frame_start, scene.frame_end],
        }

    return {
        "objects": objects,
        "materials": materials,
        "worlds": worlds,
        "scenes": scenes,
        "collections": sorted(c.name for c in bpy.data.collections
                              if c.name not in USER_NAMES),
        "annotations": annotation_state(),
        "annotation_count": len(bpy.data.annotations),
        "annotation_names": sorted(
            (a.name, int(a.users)) for a in bpy.data.annotations),
        "datablock_counts": {
            "objects": len(bpy.data.objects),
            "meshes": len(mesh_names),
            "materials": len(materials),
            "annotations": len(bpy.data.annotations),
            "collections": len(bpy.data.collections),
        },
    }


def ensure_node(repo, datablock):
    from replication import porcelain

    node = repo.get_node_by_datablock(datablock)
    if node is not None:
        return node

    if isinstance(datablock, bpy.types.Annotation):
        from bl_ext.user_default.realtime_coop.bl_types.bl_annotation import (
            ensure_annotation_node)
        return ensure_annotation_node(repo, datablock)

    uuid = porcelain.add(repo, datablock)
    return repo.graph.get(uuid)


def lock_datablock(datablock, affect_dependencies=True):
    """Take the rights on a datablock, as selecting it in the viewport does."""
    from replication.interface import session
    from replication import porcelain

    if session is None or session.repository is None:
        return None
    repo = session.repository
    node = ensure_node(repo, datablock)
    if node is None:
        return None
    porcelain.lock(repo, [node.uuid], ignore_warnings=True,
                   affect_dependencies=affect_dependencies)
    return repo.graph.get(node.uuid).owner


def lock_object_tree(obj):
    """Lock object, mesh and its materials, the way an edit session needs."""
    owners = {"object": lock_datablock(obj)}
    if obj.data is not None:
        owners["data"] = lock_datablock(obj.data)
    for slot in obj.material_slots:
        if slot.material:
            owners[f"material:{slot.material.name}"] = lock_datablock(slot.material)
    return owners


def make_mesh_object(name, primitive="cube", size=1.0, location=(0, 0, 0)):
    """Create an independent mesh object (no linked mesh from a duplicate)."""
    import bmesh

    mesh = bpy.data.meshes.new(f"{name}Mesh")
    bm = bmesh.new()
    if primitive == "sphere":
        bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=size)
    elif primitive == "cone":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=12,
                              radius1=size, radius2=0.0, depth=size * 2)
    elif primitive == "cylinder":
        bmesh.ops.create_cone(bm, cap_ends=True, segments=12,
                              radius1=size, radius2=size, depth=size * 2)
    else:
        bmesh.ops.create_cube(bm, size=size)
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    bpy.context.scene.collection.objects.link(obj)
    return obj


def add_strokes(annotation, origins, points=4):
    # Draw where the viewport would draw: the active layer. The extension keeps
    # the local user's own layer active while connected.
    layers = annotation.layers
    if len(layers):
        index = min(max(0, layers.active_index), len(layers) - 1)
        layer = layers[index]
    else:
        layer = layers.new("Layer1")
    frames = layer.frames
    frame = frames[0] if len(frames) else frames.new(1)
    for origin in origins:
        stroke = frame.strokes.new()
        stroke.points.add(points)
        values = []
        for index in range(points):
            values.extend([origin + index, index * 0.5, index * 0.25])
        stroke.points.foreach_set('co', np.array(values, dtype=np.float32))
    return frame


def annotation_photo(annotation, width=512, height=512):
    """Rasterize every stroke (X/Y projection) into a uint8 grayscale array."""
    raster = np.zeros((height, width), dtype=np.uint8)
    all_points = []
    for layer in annotation.layers:
        for frame in layer.frames:
            for stroke in frame.strokes:
                if not len(stroke.points):
                    continue
                co = np.zeros(len(stroke.points) * 3, dtype=np.float32)
                stroke.points.foreach_get('co', co)
                all_points.append(co.reshape(-1, 3))

    if not all_points:
        return raster

    points = np.concatenate(all_points, axis=0)
    minimum = points[:, :2].min(axis=0)
    maximum = points[:, :2].max(axis=0)
    span = np.maximum(maximum - minimum, 1e-6)

    for co in all_points:
        xy = (co[:, :2] - minimum) / span
        px = np.clip((xy[:, 0] * (width - 1)).astype(np.int32), 0, width - 1)
        py = np.clip(((1.0 - xy[:, 1]) * (height - 1)).astype(np.int32), 0, height - 1)
        for index in range(len(px) - 1):
            steps = max(abs(px[index + 1] - px[index]),
                        abs(py[index + 1] - py[index]), 1)
            xs = np.linspace(px[index], px[index + 1], steps + 1).astype(np.int32)
            ys = np.linspace(py[index], py[index + 1], steps + 1).astype(np.int32)
            raster[ys, xs] = 255

    return raster
