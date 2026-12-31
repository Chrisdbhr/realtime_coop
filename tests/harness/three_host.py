"""Host of the three-peer annotation scenario.

Two clients draw at the same time into the same annotation, each into their own
layer, then one client erases a stroke of the other. Everything has to converge
on all three instances.

    blender --background --python tests/harness/three_host.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H

RUN = os.environ["RC_RUN"]
PORT = int(os.environ["RC_PORT"])

H.configure("chris", PORT, os.path.join(RUN, "cache-host"))
handles = H.build_scene()
notes = handles["annotation"]

import bl_ext.user_default.realtime_coop.operators as OPS
from replication.interface import session

bpy.ops.wm.session_host()
H.pump(OPS, 8, label="boot")
print("[h3] state after boot", H.session_state())
if session.state != 2:
    print("[h3] FATAL: session did not become active")
    sys.exit(2)

H.add_strokes(notes, (0.0, 2.0), points=4)
H.pump(OPS, 8, label="host-draw")
H.marker(RUN, "host-ready")

for peer in ("coala", "dora"):
    H.wait_marker_pumping(OPS, RUN, f"{peer}-ready", 120)
    print("[h3]", peer, "ready")

H.marker(RUN, "draw-go")
for peer in ("coala", "dora"):
    H.wait_marker_pumping(OPS, RUN, f"{peer}-drawn", 120)
    print("[h3]", peer, "drawn")

H.pump(OPS, 6, label="after-draw")
H.marker(RUN, "erase-go")
H.wait_marker_pumping(OPS, RUN, "coala-erased", 120)
print("[h3] coala erased a dora stroke")

H.pump(OPS, 12, label="after-erase")
state = H.world_snapshot()
state["session"] = H.session_state()
H.write_json(os.path.join(RUN, "three-host.json"), state)
H.marker(RUN, "host-done")

# Stay alive until both clients applied everything: exiting kills the server
# subprocess, and a client that has not caught up would snapshot stale notes.
for peer in ("coala", "dora"):
    H.wait_marker_pumping(OPS, RUN, f"{peer}-settled", 120)
H.pump(OPS, 4, label="host-exit")

print("[h3] layers", [(a.name, [(l.info, sum(len(f.strokes) for f in l.frames))
                               for l in a.layers])
                      for a in bpy.data.annotations])
print("[h3] done", H.session_state())
