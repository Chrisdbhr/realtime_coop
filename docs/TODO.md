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
  `wm.session_cleanup_annotations`. It also runs automatically after a file
  loads and before hosting (`auto_cleanup_annotations`, toggle in Preferences >
  Cache).
- [x] Merge instead of replace on load: strokes are unioned by content digest,
  so two peers drawing into the same annotation between commits no longer lose
  each other's strokes.
- [x] The push signature hashes point coordinates and layer properties, so
  moving a point or changing thickness/color is sent. It used to only count
  points.
- [x] Annotations are roots of the session index and the host force-pushes them
  when a peer joins/rejoins, refreshing both the peer and the server snapshot.
- [x] The maintenance prune looks nodes up in the repository instead of assuming
  a name-derived uuid; it no longer wipes the push cache every tick (which made
  annotations stop syncing after the first commit).
- [x] Erasing a stroke and dragging its points now propagate. The receiver gets
  the set of strokes that peer used to have and removes what disappeared, and
  erased strokes also travel as tombstones that are re-applied when another
  peer's commit still carries them — with three peers a stroke erased here
  arrives back from a peer that had not applied the deletion yet. Strokes drawn
  locally since the last commit are not in that set and survive; everything is
  cleared when a session starts, so a joining peer with an older file cannot
  delete notes.
- [x] Commits travel as DeepDiff deltas (`BlAnnotation.use_delta`), so a stroke
  added to one layer no longer resends every stroke of every frame. The
  receiver rebuilds the full dump before loading.
- [ ] The full push that refreshes the server snapshot on a rejoin still sends
  the whole annotation.
- [ ] Ownership policy: the timer locks only while a stroke is pending and
  unlocks after the push, so two peers editing the same annotation alternate.
  Decide whether a stolen lock should warn the user.
- [x] Bind to the scene: Blender 5.x draws `Scene.annotation`, and an
  annotation that no scene points at has `users == 0`, is invisible and is
  discarded on save. `dump` travels with the bound scene names, `load` binds
  only when the scene pointer is empty (never steals another annotation),
  `BlScene` carries the pointer, and the cleanup operator rebinds an empty
  scene.
- [x] The eye toggle, the lock and the selection are per-view state: they used
  to be replicated, so hiding the other peer's layer in your viewport hid it for
  them too and their next push hid it again right after you turned it back on.
  They are no longer dumped, loaded or part of the change signature.
- [x] One layer per user: a layer named after the local user is kept active on
  scene-bound annotations (preference `own_annotation_layer`), with a hue
  derived from the name. Layers replicate by name, so no protocol change and the
  strokes of each side stay separable for erasing or hiding.
- [ ] A layer can be hidden locally; there is no per-user "hide everything but
  mine" shortcut yet, and the layer panel does not mark which layer belongs to
  which peer.
- [ ] A rename changes the derived uuid. The node is kept through
  `get_node_by_datablock`, but the two peers only agree while the name matches:
  renaming an annotation during a session is untested.

## 2b. Edits made while a datablock is not owned are dropped

Measured with two headless instances: the depsgraph handler only commits when
`node.owner` is the local user, `COMMON`, or the type sets `bl_check_common`.
An edit made between selecting the object and the server acknowledging the lock
is now committed once the lock lands (the handler accepts `COMMON`, the state a
datablock has before anyone owns it). An edit made while **another peer** owns
the datablock is still dropped without a warning.

- [ ] Queue "edited while owned by the other peer" and commit after the lock
  lands, or show a warning. Materials already use last-write-wins
  (`bl_check_common = True`); decide per type for meshes, curves and node
  groups.
- [x] Removed the automatic `purge_orphan_nodes` on scene/collection updates:
  it deleted live nodes (annotations have no dependencies; collections are
  incomplete mid-link), which produced duplicate objects and vanishing notes.
  Undo/redo still sanitizes.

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
