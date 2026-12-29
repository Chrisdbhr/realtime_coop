"""Client side of the two-instance sync test."""
import json
import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "client.json")
PORT = int(os.environ.get("RC_PORT", "5571"))
CACHE = os.path.join(os.environ["TEMP"], "opencode", "rc-test", "cache-client", time.strftime("%H%M%S"))

prefs = H.configure("coala", PORT, CACHE)

import bl_ext.user_default.realtime_coop.operators as OPS

# the client needs a server preset pointing at the host
presets = prefs.server_preset
if not len(presets):
    prefs.generate_default_presets()
presets[0].ip = "127.0.0.1"
presets[0].port = PORT
presets[0].use_admin_password = False
presets[0].use_server_password = False
print(f"[client] preset[0] {presets[0].name} -> {presets[0].ip}:{presets[0].port}")

print(f"[client] joining 127.0.0.1:{PORT}")
bpy.ops.wm.session_join()

H.pump(OPS, 40, label="sync")

state = H.snapshot()
state["session"] = H.session_state()
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(state, f, indent=1)
print("[client] wrote", OUT)
print("[client] snapshot", json.dumps({k: v for k, v in state.items() if k != "annotations"}))
