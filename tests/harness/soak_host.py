"""Host side of the long-session soak (real time, no hurry).

Runs ~5 minutes of wall clock with periodic edits, so timers, caches and node
counts are exercised the way a real session does. Started as::

    blender --background --python tests/harness/soak_host.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H

RUN = os.environ["RC_RUN"]
PORT = int(os.environ["RC_PORT"])
CACHE = os.path.join(RUN, "cache-host")
CYCLES = int(os.environ.get("RC_SOAK_CYCLES", "15"))
CYCLE_SECONDS = float(os.environ.get("RC_SOAK_SECONDS", "20"))

H.configure("chris", PORT, CACHE)
handles = H.build_scene()
notes = handles["annotation"]
box = handles["object"]

import bl_ext.user_default.realtime_coop.operators as OPS
from replication.interface import session

bpy.ops.wm.session_host()
H.pump(OPS, 8, label="boot")
print("[soak-host] state after boot", H.session_state())
if session.state != 2:
    print("[soak-host] FATAL: session did not become active")
    sys.exit(2)

H.marker(RUN, "host-ready")
H.wait_marker(RUN, "client-ready", 120)
print("[soak-host] client ready")

health = []
for cycle in range(CYCLES):
    H.lock_object_tree(box)
    box.location.x += 0.1
    if cycle % 3 == 0:
        H.add_strokes(notes, (float(cycle),), points=3)
    H.pump(OPS, CYCLE_SECONDS, label=f"cycle{cycle + 1}")
    repo = session.repository
    entry = {
        "cycle": cycle,
        "nodes": len(repo.graph),
        "annotations": len(bpy.data.annotations),
        "strokes": sum(len(f.strokes) for a in bpy.data.annotations
                       for l in a.layers for f in l.frames),
        "state": session.state,
    }
    health.append(entry)
    print("[soak-host] cycle", cycle + 1, entry)

state = H.world_snapshot()
state["session"] = H.session_state()
state["health"] = health
H.write_json(os.path.join(RUN, "soak-host.json"), state)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(RUN, "soak-host.blend"))
print("[soak-host] saved soak-host")
H.marker(RUN, "host-done")
H.pump(OPS, 6, label="host-exit")
print("[soak-host] done", H.session_state())
