"""Host side of the w-desert stress scenario.

Started as::

    blender --background <w-desert copy.blend> --python tests/harness/wdesert_host.py

The other process is wdesert_client.py. They coordinate through marker files in
RC_RUN, so the phases line up even though the two Blender instances start a few
seconds apart.
"""
import json
import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H

RUN = os.environ["RC_RUN"]
PORT = int(os.environ["RC_PORT"])
CACHE = os.path.join(RUN, "cache-host")

prefs = H.configure("chris", PORT, CACHE)
import bl_ext.user_default.realtime_coop.operators as OPS
from bl_ext.user_default.realtime_coop.handlers import (
    auto_cleanup_annotations, repair_external_assets)
from replication.interface import session
from replication import porcelain

print("[host] file:", bpy.data.filepath)
repair_external_assets("stress load")
cleanup = auto_cleanup_annotations("stress load")
print("[host] cleanup:", cleanup)
print("[host] annotations:", [(a.name, a.users, len(a.layers)) for a in bpy.data.annotations])

bpy.ops.wm.session_host()
H.pump(OPS, 8, label="boot")
print("[host] state after boot:", H.session_state())
if session.state != 2:
    print("[host] FATAL: session did not become active")
    sys.exit(2)

H.wait_marker(RUN, "client-ready", 90)
print("[host] client ready")


def lock_and_log(datablock, label):
    owner = H.lock_datablock(datablock)
    print(f"[host] lock {label}: owner={owner}")
    return owner


def get_object(name):
    obj = bpy.data.objects.get(name)
    if obj is None:
        print(f"[host] missing object {name}")
    return obj


# --- phase A: create models, material, notes; edit existing datablocks ------
created = []
for name, primitive, location in (
        ("HostCubeA", "cube", (-4, 4, 1)),
        ("HostCubeB", "cube", (-3, 4, 1)),
        ("HostSphere", "sphere", (-2, 4, 1)),
        ("HostCone", "cone", (-1, 4, 1)),
        ("HostCylinder", "cylinder", (0, 4, 1)),
        ("HostCubeC", "cube", (1, 4, 1)),
        ("HostCubeD", "cube", (2, 4, 1)),
):
    obj = H.make_mesh_object(name, primitive, size=0.8, location=location)
    created.append(obj)
    print(f"[host] created {obj.name} verts={len(obj.data.vertices)}")

host_material = bpy.data.materials.new("HostMat")
host_material.use_nodes = True
bsdf = host_material.node_tree.nodes.get("Principled BSDF")
bsdf.inputs["Base Color"].default_value = (0.2, 0.6, 0.2, 1.0)
bsdf.inputs["Roughness"].default_value = 0.35
created[2].data.materials.append(host_material)
print("[host] created material HostMat")

shared_notes = bpy.context.scene.annotation
if shared_notes is None:
    shared_notes = bpy.data.annotations.new("Annotations")
    bpy.context.scene.annotation = shared_notes
print("[host] shared annotation:", shared_notes.name)
H.add_strokes(shared_notes, (-4.0, -2.0, 0.0), points=5)

host_extra_notes = bpy.data.annotations.new("HostExtraNotes")
H.add_strokes(host_extra_notes, (50.0, 52.0), points=3)
print("[host] created HostExtraNotes (not scene-bound)")

for obj in created:
    lock_and_log(obj, obj.name)
    lock_and_log(obj.data, f"{obj.data.name} (mesh)")
lock_and_log(host_material, "HostMat")

# existing geometry from w-desert
for name, mutate in (
        ("Cube.001", lambda o: setattr(o.location, "z", o.location.z + 2.0)),
        ("ground", lambda o: setattr(o.scale, "x", o.scale.x * 1.2)),
        ("pyramid", lambda o: setattr(o.rotation_euler, "z", 0.3)),
):
    obj = get_object(name)
    if obj is None:
        continue
    lock_and_log(obj, name)
    if obj.data:
        lock_and_log(obj.data, f"{obj.data.name} (mesh)")
    mutate(obj)
    print(f"[host] edited {name}")

subdiv = created[4].modifiers.new("HostSubdiv", 'SUBSURF')
subdiv.levels = 2
print("[host] added Subsurf to HostCylinder")

H.pump(OPS, 14, label="phaseA")
H.marker(RUN, "phase-a.done")
print("[host] phase A done", H.session_state())

H.wait_marker(RUN, "phase-b.done", 90)
print("[host] phase B done")


# --- phase C: edit both sides' content, mix ownership -----------------------
for name, mutate in (
        ("HostSphere", lambda o: setattr(o.location, "x", o.location.x + 3.0)),
        ("HostCone", lambda o: setattr(o.location, "y", o.location.y + 1.5)),
        ("HostCubeA", lambda o: setattr(o.scale, "z", 1.5)),
        ("Cube.002", lambda o: setattr(o.location, "x", o.location.x + 2.0)),
        ("Cube.006", lambda o: setattr(o.rotation_euler, "y", 0.4)),
):
    obj = get_object(name)
    if obj is None:
        continue
    lock_and_log(obj, name)
    mutate(obj)
    print(f"[host] phase C edited {name}")

bsdf.inputs["Base Color"].default_value = (0.9, 0.8, 0.1, 1.0)
print("[host] phase C repainted HostMat")
H.add_strokes(shared_notes, (10.0, 12.0, 14.0, 16.0), points=4)

coala_extra = bpy.data.annotations.get("CoalaExtraNotes")
if coala_extra is not None:
    owner = H.lock_datablock(coala_extra, affect_dependencies=False)
    print(f"[host] lock CoalaExtraNotes owner={owner}")
    if owner == "chris":
        H.add_strokes(coala_extra, (30.0, 32.0), points=4)
        print("[host] phase C added strokes to CoalaExtraNotes")

late = H.make_mesh_object("HostLate", "cube", size=0.5, location=(5, 5, 0.5))
lock_and_log(late, "HostLate")
collection = bpy.data.collections.new("HostLateCollection")
bpy.context.scene.collection.children.link(collection)
collection.objects.link(late)
print("[host] created collection HostLateCollection")

H.pump(OPS, 14, label="phaseC")
H.marker(RUN, "phase-c.done")
print("[host] phase C done", H.session_state())

H.wait_marker(RUN, "phase-d.done", 90)
print("[host] phase D done")

H.pump(OPS, 15, label="settle")
H.marker(RUN, "host-settled")
H.wait_marker(RUN, "client-settled", 90)
H.pump(OPS, 5, label="final-sync")
state = H.world_snapshot()
state["session"] = H.session_state()
H.write_json(os.path.join(RUN, "host-final.json"), state)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(RUN, "host-final.blend"))
print("[host] saved host-final")
H.marker(RUN, "host-final.done")

# --- rejoin: wait for the client to leave, wipe and rebuild from the host --
H.wait_marker(RUN, "client-rejoin.done", 120)
H.pump(OPS, 6, label="post-rejoin-settle")
print("[host] after client rejoin:", H.session_state())
for annotation in bpy.data.annotations:
    strokes = sum(len(f.strokes) for l in annotation.layers for f in l.frames)
    print(f"[host]   {annotation.name}: strokes={strokes}")
if shared_notes is not None:
    print("[host] layer visibility:",
          [(l.info, bool(l.annotation_hide)) for l in shared_notes.layers])

late.location.x += 1.0
H.add_strokes(shared_notes, (20.0,), points=4)
H.pump(OPS, 25, label="post-rejoin-edit")
state = H.world_snapshot()
state["session"] = H.session_state()
H.write_json(os.path.join(RUN, "host-post.json"), state)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(RUN, "host-post.blend"))
print("[host] saved host-post")
H.marker(RUN, "host-post.done")

H.wait_marker(RUN, "client-done", 120)
print("[host] done", json.dumps(H.session_state()))
