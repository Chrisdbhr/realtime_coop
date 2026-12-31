"""Client of the three-peer annotation scenario. See three_host.py.

Started twice, with RC_PEER=coala and RC_PEER=dora. Coala erases one of dora's
strokes afterwards, so the erase travels to a layer it did not draw.
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H

RUN = os.environ["RC_RUN"]
PORT = int(os.environ["RC_PORT"])
PEER = os.environ["RC_PEER"]
OTHER = "dora" if PEER == "coala" else "coala"

prefs = H.configure(PEER, PORT, os.path.join(RUN, f"cache-{PEER}"))

import bl_ext.user_default.realtime_coop.operators as OPS
from replication.interface import session

presets = prefs.server_preset
if not len(presets):
    prefs.generate_default_presets()
presets[0].ip = "127.0.0.1"
presets[0].port = PORT
presets[0].use_admin_password = False
presets[0].use_server_password = False

print(f"[{PEER}] joining", PORT)
bpy.ops.wm.session_join()
H.pump(OPS, 20, label="join")
print(f"[{PEER}] state after join", H.session_state())
if session.state != 2:
    print(f"[{PEER}] FATAL: could not join")
    sys.exit(2)

notes = bpy.context.scene.annotation
H.marker(RUN, f"{PEER}-ready")
H.wait_marker_pumping(OPS, RUN, "host-ready", 120)
H.wait_marker_pumping(OPS, RUN, "draw-go", 120)

# Both clients draw at the same time, into the layer the extension kept active,
# which is the one named after the user.
print(f"[{PEER}] layers while drawing",
      [(l.info, bool(l.annotation_hide)) for l in notes.layers])
H.add_strokes(notes, (100.0 if PEER == "coala" else 200.0,
                      102.0 if PEER == "coala" else 202.0), points=4)
H.pump(OPS, 8, label="draw")
print(f"[{PEER}] drawn, strokes per layer",
      [(l.info, sum(len(f.strokes) for f in l.frames)) for l in notes.layers])
H.marker(RUN, f"{PEER}-drawn")

H.wait_marker_pumping(OPS, RUN, "erase-go", 120)

if PEER == "coala":
    target = None
    for layer in notes.layers:
        if layer.info == OTHER and sum(len(f.strokes) for f in layer.frames):
            target = layer
            break
    if target is not None:
        frame = target.frames[0]
        frame.strokes.remove(frame.strokes[0])
        print(f"[coala] erased one stroke of {OTHER}")
    else:
        print(f"[coala] no {OTHER} stroke to erase")
    H.pump(OPS, 8, label="erase")
    H.marker(RUN, "coala-erased")

H.wait_marker_pumping(OPS, RUN, "host-done", 150)
H.pump(OPS, 10, label="settle")

state = H.world_snapshot()
state["session"] = H.session_state()
H.write_json(os.path.join(RUN, f"three-{PEER}.json"), state)
H.marker(RUN, f"{PEER}-settled")
print(f"[{PEER}] layers", [(a.name, [(l.info, sum(len(f.strokes) for f in l.frames))
                                    for l in a.layers])
                           for a in bpy.data.annotations])
print(f"[{PEER}] done", H.session_state())
