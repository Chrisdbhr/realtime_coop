"""Client side of the long-session soak. See soak_host.py."""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H

RUN = os.environ["RC_RUN"]
PORT = int(os.environ["RC_PORT"])
CACHE = os.path.join(RUN, "cache-client")
CYCLES = int(os.environ.get("RC_SOAK_CYCLES", "15"))
CYCLE_SECONDS = float(os.environ.get("RC_SOAK_SECONDS", "20"))

prefs = H.configure("coala", PORT, CACHE)

import bl_ext.user_default.realtime_coop.operators as OPS
from replication.interface import session

presets = prefs.server_preset
if not len(presets):
    prefs.generate_default_presets()
presets[0].ip = "127.0.0.1"
presets[0].port = PORT
presets[0].use_admin_password = False
presets[0].use_server_password = False

print("[soak-client] joining", PORT)
bpy.ops.wm.session_join()
H.pump(OPS, 20, label="join")
print("[soak-client] state after join", H.session_state())
if session.state != 2:
    print("[soak-client] FATAL: could not join")
    sys.exit(2)

H.marker(RUN, "client-ready")
H.wait_marker(RUN, "host-ready", 120)

health = []
for cycle in range(CYCLES):
    H.pump(OPS, CYCLE_SECONDS, label=f"cycle{cycle + 1}")
    notes = bpy.context.scene.annotation
    if notes is not None and cycle % 3 == 1:
        H.add_strokes(notes, (100.0 + cycle,), points=3)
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
    print("[soak-client] cycle", cycle + 1, entry)

H.wait_marker(RUN, "host-done", 180)
H.pump(OPS, 10, label="settle")
state = H.world_snapshot()
state["session"] = H.session_state()
state["health"] = health
H.write_json(os.path.join(RUN, "soak-client.json"), state)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(RUN, "soak-client.blend"))
H.marker(RUN, "client-done")
print("[soak-client] saved soak-client")
H.pump(OPS, 6, label="client-exit")
print("[soak-client] done", H.session_state())
