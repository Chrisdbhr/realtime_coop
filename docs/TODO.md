# Backlog

Status is measured against the code in `src/`, not against the upstream
roadmap. Each item names the file that would change.

## 1. Modifier sync — verify and complete (REQUESTED)

**Not a greenfield feature.** Modifiers are already replicated:

- `src/bl_types/bl_object.py:429` `dump_modifiers()` — generic dump plus
  special cases for `NODES`, `PARTICLE_SYSTEM`, `SOFT_BODY`, `CLOTH`,
  `UV_PROJECT`.
- `src/bl_types/bl_object.py:500` `load_modifiers()` — rebuilds the stack.
- `src/bl_types/bl_object.py:729` dump side of the object, `:636` load side.
- `src/bl_types/bl_object.py:870` dependency discovery (textures and geometry
  node groups inside modifier stacks).

What is actually missing is per-type confidence and the gaps below:

- [ ] Test matrix: dump → load → dump roundtrip per modifier type
  (`BEVEL`, `SUBSURF`, `BOOLEAN`, `ARRAY`, `SOLIDIFY`, `MIRROR`, `SCREW`,
  `CLOTH`, `SOFT_BODY`, `NODES` with inputs, `PARTICLE_SYSTEM`, `UV_PROJECT`,
  `TRIANGULATE`, `WEIGHTED_NORMAL`).
- [ ] `OBJECT_DATA` modifiers on curves/lattices/GP objects are untested.
- [ ] `grease_pencil_modifiers` are dumped only in `bl_object.py:734` and are
  not loaded back — asymmetric, needs a load path.
- [ ] `load_modifiers()` calls `modifiers.clear()`, so a peer that only edited
  one modifier receives a full rebuild; check whether that breaks
  `MultiplayerSynchronizer`-style references or vertex groups on undo.
- [x] `UV_PROJECT.projectors` referenced objects by name only — now sends
  `uuid` first with `name` as fallback (`bl_object.py:450`, `:524`).
- [ ] `PARTICLE_SYSTEM` deletes the auto-generated default settings
  (`bl_object.py:520`) — verify it does not delete settings still in use when
  two particle modifiers exist on one object.

## 2. Annotation replication (implemented, needs hardening)

`src/bl_types/bl_annotation.py` — new in this fork.

- [x] Stable identity: node uuid is derived from the annotation name
  (`annotation_uuid`), `resolve` falls back to the name, and `construct`
  reuses an existing datablock of the same name. Before this, every rejoin
  registered all annotations under fresh uuids and each peer constructed a new
  copy per received commit (578 datablocks in one reported session).
- [x] Cleanup operator for files already polluted:
  `wm.session_cleanup_annotations`.
- [ ] Add `compute_delta()` so a commit sends only the changed layer/frame.
  Today a commit dumps every stroke of every frame.
- [ ] Ownership policy: the timer locks only while a stroke is pending and
  unlocks after the push, so two peers editing the same annotation alternate.
  Decide whether a stolen lock should warn the user.
- [ ] Annotations are not scene-bound since 5.0 and are added to the repository
  directly (`operators.py`, host and `wm.session_init`). Confirm behaviour when
  a peer joins a session whose annotations were created later.
- [x] Bind to the scene: Blender 5.x draws `Scene.annotation`, and an
  annotation that no scene points at has `users == 0`, is invisible and is
  discarded on save. `dump` travels with the bound scene names, `load` rebinds
  them, `BlScene` carries the pointer, and the cleanup operator rebinds a scene
  whose pointer is empty.
- [ ] A rename changes the derived uuid. The node is kept through
  `get_node_by_datablock`, but the two peers only agree while the name matches:
  renaming an annotation during a session is untested.

## 2b. Edits made while a datablock is not owned are dropped

Measured with two headless instances: the depsgraph handler only commits when
`node.owner == username` or `bl_check_common`. An edit made between selecting
the object and the server acknowledging the lock is lost without a warning.
Materials were the visible case and now set `bl_check_common = True`; the same
question applies to meshes, curves and node groups.

- [ ] Decide per type whether last-write-wins is acceptable, or make the handler
  keep an "edited while not owned" queue and commit after the lock lands.

## 3. Cache directory migration

The extension id changed from `multi_user` to `realtime_coop`, and
`bpy.utils.extension_path_user()` derives the cache path from the package name.
Existing caches are left behind, so a first run re-downloads every texture.

- [ ] On register, if the old `multi_user` cache dir exists and the new one is
  empty, copy it over once.

## 4. Hot path: datablock lookup

- [ ] `src/bl_types/bl_datablock.py:23` `get_datablock_from_uuid()` walks every
  `bpy.data` collection on each call, and it is called from `apply()` paths.
  Consider an index invalidated on datablock add/remove instead of scanning.

## 5. Housekeeping

- [ ] `src/bl_types/bl_gpencil.py` had two identical `compute_delta`
  definitions; the duplicate was removed in this fork. Keep an eye on upstream
  merges reintroducing it.
- [ ] Add the per-type roundtrip harness used for annotations
  (`bl_types/bl_annotation.py`) as a real test under `tests/` instead of a
  scratch script.
