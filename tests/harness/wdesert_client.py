"""Client side of the w-desert stress scenario (see wdesert_host.py)."""
import os
import sys
import time

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H

RUN = os.environ["RC_RUN"]
PORT = int(os.environ["RC_PORT"])
CACHE = os.path.join(RUN, "cache-client")

prefs = H.configure("coala", PORT, CACHE)
import bl_ext.user_default.realtime_coop.operators as OPS
from bl_ext.user_default.realtime_coop.handlers import (
    auto_cleanup_annotations, repair_external_assets)
from replication.interface import session

presets = prefs.server_preset
if not len(presets):
    prefs.generate_default_presets()
presets[0].ip = "127.0.0.1"
presets[0].port = PORT
presets[0].use_admin_password = False
presets[0].use_server_password = False

print("[client] file:", bpy.data.filepath)
repair_external_assets("stress load")
print("[client] cleanup:", auto_cleanup_annotations("stress load"))

print("[client] joining", PORT)
bpy.ops.wm.session_join()
H.pump(OPS, 10, label="join")
print("[client] state after join:", H.session_state())
if session.state != 2:
    print("[client] FATAL: session did not become active")
    sys.exit(2)
H.marker(RUN, "client-ready")


def get_object(name):
    obj = bpy.data.objects.get(name)
    if obj is None:
        print(f"[client] missing object {name}")
    return obj


def lock_and_log(datablock, label):
    owner = H.lock_datablock(datablock)
    print(f"[client] lock {label}: owner={owner}")
    return owner


H.wait_marker(RUN, "phase-a.done", 120)
print("[client] phase A received")


# --- phase B: client creates its own models and notes ----------------------
created = []
for name, primitive, location in (
        ("CoalaCube", "cube", (4, -4, 1)),
        ("CoalaSphere", "sphere", (5, -4, 1)),
        ("CoalaCone", "cone", (6, -4, 1)),
):
    obj = H.make_mesh_object(name, primitive, size=0.7, location=location)
    created.append(obj)
    print(f"[client] created {obj.name}")

coala_material = bpy.data.materials.new("CoalaMat")
coala_material.use_nodes = True
bsdf = coala_material.node_tree.nodes.get("Principled BSDF")
bsdf.inputs["Base Color"].default_value = (0.8, 0.2, 0.1, 1.0)
created[0].data.materials.append(coala_material)
print("[client] created CoalaMat")

shared_notes = bpy.context.scene.annotation
if shared_notes is None:
    shared_notes = bpy.data.annotations.new("Annotations")
    bpy.context.scene.annotation = shared_notes
print("[client] shared annotation:", shared_notes.name)
H.add_strokes(shared_notes, (-6.0, -4.0), points=5)

coala_extra_notes = bpy.data.annotations.new("CoalaExtraNotes")
H.add_strokes(coala_extra_notes, (60.0, 62.0), points=3)
print("[client] created CoalaExtraNotes (not scene-bound)")

for obj in created:
    lock_and_log(obj, obj.name)
    lock_and_log(obj.data, f"{obj.data.name} (mesh)")
lock_and_log(coala_material, "CoalaMat")

for name, mutate in (
        ("Cube.002", lambda o: setattr(o.scale, "y", 1.4)),
        ("Cube.006", lambda o: setattr(o.location, "z", o.location.z + 1.5)),
        ("Cube.007", lambda o: setattr(o.rotation_euler, "x", 0.2)),
):
    obj = get_object(name)
    if obj is None:
        continue
    lock_and_log(obj, name)
    mutate(obj)
    print(f"[client] phase B edited {name}")

H.pump(OPS, 14, label="phaseB")
H.marker(RUN, "phase-b.done")
print("[client] phase B done", H.session_state())

H.wait_marker(RUN, "phase-c.done", 120)
print("[client] phase C received")


# --- phase D: edit host content and add more geometry ----------------------
host_extra = bpy.data.annotations.get("HostExtraNotes")
if host_extra is not None:
    owner = H.lock_datablock(host_extra, affect_dependencies=False)
    print(f"[client] lock HostExtraNotes owner={owner}")
    if owner == "coala":
        H.add_strokes(host_extra, (40.0, 42.0), points=4)
        print("[client] phase D added strokes to HostExtraNotes")

H.add_strokes(shared_notes, (70.0, 72.0), points=4)
print("[client] phase D added strokes to shared notes")

# Erase one stroke and drag a point of another. The host has both, so it must
# drop the erased one instead of keeping it forever and must replace the moved
# one instead of ending up with two copies.
shared_frame = shared_notes.layers[0].frames[0]
if len(shared_frame.strokes) >= 2:
    shared_frame.strokes.remove(shared_frame.strokes[0])
    print("[client] phase D erased one shared stroke")
    dragged = shared_frame.strokes[0]
    coords = np.empty(len(dragged.points) * 3, dtype=np.float32)
    dragged.points.foreach_get("co", coords)
    coords[0] += 3.0
    dragged.points.foreach_set("co", coords)
    print("[client] phase D moved a point of a shared stroke")

# The eye toggle is local: hide our own layer and the host must keep it
# visible on its side, in spite of every commit that follows.
for layer in shared_notes.layers:
    if layer.info == "coala":
        layer.annotation_hide = True
        print("[client] phase D hid the coala layer locally")
        break

bpy.ops.wm.session_own_layer_only()
H.pump(OPS, 4, label="own-layer-only")
print("[client] own layer only:",
      [(l.info, bool(l.annotation_hide)) for l in shared_notes.layers])
bpy.ops.wm.session_own_layer_only()
H.pump(OPS, 4, label="show-all-layers")
print("[client] all layers:",
      [(l.info, bool(l.annotation_hide)) for l in shared_notes.layers])

for name, mutate in (
        ("HostCone", lambda o: setattr(o.location, "z", o.location.z + 2.0)),
        ("HostCubeB", lambda o: setattr(o.scale, "x", 1.6)),
):
    obj = get_object(name)
    if obj is None:
        continue
    lock_and_log(obj, name)
    mutate(obj)
    print(f"[client] phase D edited {name}")

coala_material.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (
    0.1, 0.4, 0.9, 1.0)
print("[client] phase D repainted CoalaMat")

for name, primitive, location in (
        ("CoalaLateA", "cube", (7, -4, 1)),
        ("CoalaLateB", "cylinder", (8, -4, 1)),
):
    obj = H.make_mesh_object(name, primitive, size=0.6, location=location)
    lock_and_log(obj, name)
    print(f"[client] phase D created {obj.name}")

H.pump(OPS, 14, label="phaseD")
H.marker(RUN, "phase-d.done")
print("[client] phase D done", H.session_state())

H.pump(OPS, 15, label="settle")
H.marker(RUN, "client-settled")
H.wait_marker(RUN, "host-settled", 90)
H.pump(OPS, 10, label="final-sync")
state = H.world_snapshot()
state["session"] = H.session_state()
H.write_json(os.path.join(RUN, "client-final.json"), state)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(RUN, "client-final.blend"))
print("[client] saved client-final")

# --- leave and rejoin: annotations must not duplicate and must come back ---
bpy.ops.wm.session_quit()
H.pump(OPS, 3, label="quit")
print("[client] quit, annotations now:", len(bpy.data.annotations))
# Reconnecting too soon is answered with "client already logged in", which the
# join schedules a retry for. RC_REJOIN_DELAY=0 forces that path.
time.sleep(float(os.environ.get("RC_REJOIN_DELAY", "10")))

print("[client] rejoin attempt 1")
bpy.ops.wm.session_join()
H.pump(OPS, 14, label="rejoin-1")
print("[client] rejoined:", H.session_state())

# Timers are not pumped by Blender in background mode, so run the retries the
# same way the scheduler would: one shot every JOIN_RETRY_DELAY seconds.
for retry in range(OPS.JOIN_RETRY_LIMIT):
    if session.state == 2:
        break
    if not bpy.app.timers.is_registered(OPS.retry_join):
        print("[client] no retry scheduled")
        break
    print(f"[client] automatic retry {retry + 1}/{OPS.JOIN_RETRY_LIMIT}")
    bpy.app.timers.unregister(OPS.retry_join)
    time.sleep(OPS.JOIN_RETRY_DELAY)
    OPS.retry_join()
    H.pump(OPS, 14, label=f"rejoin-retry-{retry + 1}")
    print("[client] state after retry:", H.session_state())
print("[client] annotations after rejoin:",
      [(a.name, a.users, len(a.layers)) for a in bpy.data.annotations])
for annotation in bpy.data.annotations:
    strokes = sum(len(f.strokes) for l in annotation.layers for f in l.frames)
    print(f"[client]   {annotation.name}: strokes={strokes}")
H.marker(RUN, "client-rejoin.done")

H.wait_marker(RUN, "host-post.done", 120)
print("[client] host post-rejoin edit received")
H.pump(OPS, 20, label="post-rejoin-sync")
state = H.world_snapshot()
state["session"] = H.session_state()
H.write_json(os.path.join(RUN, "client-post.json"), state)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(RUN, "client-post.blend"))
print("[client] saved client-post")
H.marker(RUN, "client-done")
print("[client] done")
