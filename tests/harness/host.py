"""Host side of the two-instance sync test."""
import json
import os
import sys
import time

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness_lib as H

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "host.json")
PORT = int(os.environ.get("RC_PORT", "5571"))
CACHE = os.path.join(os.environ["TEMP"], "opencode", "rc-test", "cache-host", time.strftime("%H%M%S"))

H.configure("chris", PORT, CACHE)
scene_handles = H.build_scene()
annotation = scene_handles["annotation"]
obj = scene_handles["object"]
material = scene_handles["material"]

import bl_ext.user_default.realtime_coop.operators as OPS
from replication.interface import session

print(f"[host] starting on {PORT}")
bpy.ops.wm.session_host()

H.pump(OPS, 6, label="boot")
print(f"[host] after boot {H.session_state()}")

# Emulate what selecting an object does in the viewport: the selection timer
# takes the rights on it, and only then are the user's edits committed.
from replication import porcelain as RCP
repo = session.repository
box_node = repo.get_node_by_datablock(obj)
if box_node is None:
    print("[host] Box is not in the graph")
else:
    RCP.lock(repo, [box_node.uuid], ignore_warnings=True, affect_dependencies=True)
    print(f"[host] locked Box ({box_node.uuid[:8]})")

for name in ("BoxMesh", "BoxMat"):
    instance = bpy.data.meshes.get(name) or bpy.data.materials.get(name)
    node = repo.get_node_by_datablock(instance)
    print(f"[host] {name} node={'yes' if node else 'no'} owner={node.owner if node else '-'}")
    if node:
        RCP.lock(repo, [node.uuid], ignore_warnings=True, affect_dependencies=True)
        print(f"[host] locked {name} -> owner={repo.graph.get(node.uuid).owner}")

def owners():
    out = {}
    for name, coll in (("Box", bpy.data.objects), ("BoxMesh", bpy.data.meshes),
                       ("BoxMat", bpy.data.materials), ("Notes", bpy.data.annotations)):
        instance = coll.get(name)
        node = repo.get_node_by_datablock(instance) if instance else None
        out[name] = node.owner if node else None
    return out


# --- mutation round 1: move object, repaint material, draw a stroke ---
print(f"[host] owners before round1: {owners()}")
obj.location.x += 2.5
bsdf = material.node_tree.nodes.get("Principled BSDF")
bsdf.inputs["Base Color"].default_value = (0.9, 0.1, 0.1, 1.0)
H.add_stroke(annotation, 5.0)
print("[host] mutated round 1")
H.pump(OPS, 8, label="round1")

# --- mutation round 2: second stroke, world color, mesh vertex ---
print(f"[host] owners before round2: {owners()}")
H.add_stroke(annotation, 20.0)
bpy.data.worlds["TestWorld"].node_tree.nodes["Background"].inputs[0].default_value = (0.1, 0.9, 0.2, 1.0)
mesh = bpy.data.meshes["BoxMesh"]
vertex = mesh.vertices[0]
vertex.co.x += 0.75
print("[host] mutated round 2")
H.pump(OPS, 14, label="round2")

# --- steady state: keep editing for a while, the session must not stall ----
for index in range(4):
    H.add_stroke(annotation, 40.0 + index * 10)
    obj.location.y += 1.0
    H.pump(OPS, 5, label=f"steady{index + 1}")

state = H.snapshot()
state["session"] = H.session_state()
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(state, f, indent=1)
print("[host] wrote", OUT)
print("[host] snapshot", json.dumps({k: v for k, v in state.items() if k != "annotations"}))
