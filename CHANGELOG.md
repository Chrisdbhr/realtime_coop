# Changelog

## 0.9.11

- **New icons.** The panel icons and the store assets are generated from
  geometry (`docs/store/generate_icons.py`, `docs/store/make_assets.py`), so the
  binaries are ours and can be released as CC0, which the extension platform
  requires. Same file names and 500x500 size as before.

## 0.9.10

- **Store submission prep.** The manifest now credits the upstream author and
  the fork maintainer (`copyright`, `maintainer = "ChrisJogos"`) and links a
  public support tracker. The display name stays "Realtime Coop Creation": the
  extension platform forbids the word "Blender" in an extension name.
- **Online access is respected.** Hosting and joining are refused with an
  explanatory error when `bpy.app.online_access` is off, which the extension
  platform requires from add-ons that use the network permission.

## 0.9.9

- **The session indicator is a green dot.** It used to draw the state name in
  the viewport and kept showing "DISCONNECTED" after a session ended. Now a
  small green disc is drawn while the session is active and nothing at all when
  it is not. The position and size controls are unchanged; the draw handler is
  guarded so a GPU failure cannot break the overlay.
- **"Only my annotation layer"**: a toggle in the overlay panel hides every
  other peer's layer in your viewport (the local hide flag, so it never reaches
  their side). One click brings everyone back.
- **Annotation commits travel as deltas.** `BlAnnotation.use_delta` makes a
  push send the DeepDiff against the previous commit instead of every stroke of
  every layer; the receiver rebuilds the full dump before loading, so the merge,
  erase and per-user layer logic is unchanged.
- **Erasing with three peers.** A stroke erased here came right back from a peer
  that had not applied the deletion yet, and the set-difference merge could not
  delete a stroke that peer had drawn itself. Erased strokes now travel as
  tombstones for the rest of the session, are re-applied whenever an incoming
  commit still carries them, and are remembered when they arrive from another
  peer. New harness `three_host.py` / `three_client.py`: host, coala and dora
  draw at the same time into their own layers, coala erases a dora stroke, all
  three snapshots match.

## 0.9.8

- **The layer eye toggle is local again.** The hide flag travelled with the
  commit, so hiding the other peer's notes in your viewport hid them for them
  too, and their next push hid the layer again right after you turned it back
  on — the "starts hidden, I show it, it hides again" behaviour. Hide, lock and
  selection are per-view state now: not dumped, not loaded, and toggling them
  no longer triggers a commit. Colour, opacity, thickness, onion skinning and
  "in front" still replicate.

## 0.9.7

- **One annotation layer per user.** Notes from two peers used to pile up in
  the same layer, so the eraser could not be aimed at the other person's
  scribbles. While connected, a layer named after the local user is created on
  every scene-bound annotation and kept active, with a colour derived from the
  name (both peers compute the same one, nothing extra on the wire). Layers
  already replicate by name, so strokes stay separable with no protocol change.
  Preference > Cache: "Keep my own annotation layer active" turns it off.

## 0.9.6

- **Erasing a stroke or dragging its points now reaches the other peer.** The
  merge only ever added: the peer kept the erased stroke forever, and moving a
  point produced a second stroke next to the old one. A commit still carries the
  full annotation, and the receiver removes exactly the strokes that peer used
  to send and no longer does. Strokes drawn locally and not pushed yet are not
  in that set, so concurrent drawing still merges instead of losing content.
  The set is reset when a session starts, so the first commit can only add —
  a peer joining with an older file cannot delete the notes of the side that
  stayed.

## 0.9.5

- **Rejoining right after quitting failed.** The server keeps the previous
  connection of the same user registered for a few seconds and answers the new
  one with `FAILED: client already logged in`, so the join had to be clicked
  again. The join operator returns before that answer arrives, so the retry
  lives in the session `on_exit` handler: it re-runs the join every 2.5 s, up to
  four times, and stays quiet instead of raising the "Session disconnected"
  dialog for a retry.
- The soak harness (`tests/harness/soak_host.py`, `soak_client.py`) holds two
  instances together for five minutes in real time. `RC_REJOIN_DELAY` makes the
  rejoin test reach the retry path on purpose.

## 0.9.4

Reliability pass driven by a two-instance stress run on a real `w-desert.blend`
(25 objects, textures, 25 s of edits, a peer rejoin, then a long steady state).

### Annotation sync

- **Notes stopped being pushed after the first commit.** The maintenance timer
  pruned the annotation caches every tick using a name-derived uuid, but a node
  registered through the scene kept the uuid it was given at registration, so
  the prune deleted the "already committed" marker continuously. The timer now
  looks the node up in the repository and prunes at most every 30 s.
- **Concurrent drawing lost strokes.** `BlAnnotation.load` rebuilt every layer
  from the incoming dump, discarding strokes the local peer had drawn since the
  last commit. Notes are now merged by stroke content; drawing on both sides
  unions instead of overwriting. Erasing a stroke is not propagated yet.
- **Edits that only moved points were never sent.** The change signature only
  counted points. It now hashes the coordinate buffers and the layer display
  properties.
- **A rejoin showed the notes as they were when the session was hosted.** The
  server keeps the initial snapshot; later commits are broadcast but do not
  update it. Annotations are now roots of the session index, and when a peer
  appears the host force-pushes the full annotation for 30 s (every 5 s). A
  full push also refreshes the server copy for the next rejoin.

### Duplicate objects and vanishing nodes

- **`purge_orphan_nodes` removed live nodes on every scene/collection update.**
  Collections are momentarily incomplete while objects are linked, and
  annotations have no dependencies at all, so nodes were deleted and the same
  datablock was registered again under a new uuid. The result was
  `Cube.001`, `Cube.002`, ... on both sides and notes disappearing mid-session.
  A live session no longer purges; undo/redo still sanitizes.
- `construct`/`resolve` fall back to the datablock name for objects, meshes,
  materials and collections, so a node that arrives twice cannot split the
  scene into suffixed copies.

### Loading and joining a real file

- **A missing texture aborted host sync.** `BlImage.resolve_deps` added the
  path even when the file did not exist, and `BlFile.dump` raised inside the
  listen timer. Missing files now skip the byte transfer with a warning, and
  `repair_image_paths` rebinds `//name` next to the blend or in the cache.
- **Joining with no admin password left the previous annotations behind.**
  `clean_scene` now clears `bpy.data.annotations` too.
- **Selecting a non-empty cache folder crashed Blender with a stack overflow**
  (the update callback reassigned its own property recursively). Any existing
  folder is accepted now.

### Logging and long sessions

- Timers survive up to three consecutive failures instead of disconnecting on
  the first one.
- `SessionMaintenanceTimer` logs node states, annotation/apply counts and
  reports nodes stuck in `FETCHED` for more than 30 s.
- `REALTIME_COOP_LOG_LEVEL=TRACE` enables per-tick logs below DEBUG. The server
  subprocess receives a standard level name; TRACE used to crash it with
  `KeyError: 'TRACE'`.
- Image commits compare the cheap translation instead of always reporting a
  change, so an idle session no longer re-pushes every texture on every
  depsgraph tick.
- The host operator now marks the session as hosted (`session.is_host`), which
  the join/rejoin refresh relies on.

### Tests

- `tests/harness/wdesert_host.py` / `wdesert_client.py`: two instances, real
  `w-desert.blend`, creation of 10+ objects and materials, edits of existing
  geometry, bidirectional annotation drawing, a peer rejoin and a 25 s steady
  state. Snapshot comparison, scene render and annotation raster comparison are
  part of the harness (`compare_snapshots.py`, `photo_render.py`,
  `compare_images.py`).
- `tests/test_annotation_roundtrip.py`: 31 checks, including coordinate
  signatures, merge-on-load, cleanup of empty/duplicate annotations, scene
  binding and name-derived identity.

## 0.9.3

Annotations existed but were never displayed, on either side.

- **The viewport annotation is `Scene.annotation`.** Blender 5.x draws the
  datablock that pointer references and gives it a user; an annotation created
  with `bpy.data.annotations.new()` has `users == 0`, is invisible, and is
  dropped the next time the file is saved. A peer receiving the notes got a
  datablock nobody pointed at, which is why hundreds of annotations could exist
  while the viewport showed none.
  - `BlAnnotation.dump` now travels with `scenes`, the scenes whose pointer
    references it, and `load` sets `scene.annotation` on the receiving side.
  - `BlScene` carries the `annotation` name as well, so a scene recreated by a
    peer points at the right datablock.
  - `wm.session_cleanup_annotations` now rebinds a scene whose pointer is empty
    to the annotation with the most strokes, which brings notes back on screen
    in files already affected.

## 0.9.2

Fix for annotations that stopped syncing, plus two bugs that made a first join
fail outright.

### Fixed

- **Annotations kept multiplying and stopped syncing.** Annotation nodes were
  identified by a random uuid, and `porcelain.add` mints a new one every time
  it is called, so each rejoin registered the same annotation under a new id.
  The peer could not resolve that id, constructed a second annotation with the
  same name, and the new copy was registered and pushed back in turn. A single
  session reported 578 annotation datablocks this way. Annotations now use a
  uuid derived from their name (`annotation_uuid`), `resolve` falls back to the
  name, and `construct` reuses the local datablock of the same name instead of
  creating `Notes.001`.
- **Cleanup for files already affected**: `wm.session_cleanup_annotations`
  (Preferences > Add-ons > Realtime Coop > Cache) removes empty annotations and
  annotations with identical content. It only runs while no session is active.
- **Material edits were dropped silently.** Shader node changes often arrive
  while the material is not owned locally; the handler skipped them. Materials
  now commit regardless of ownership (last writer wins), like scenes, worlds and
  collections already did.
- **First join failed with "wrong admin password".** The generated `localhost`
  preset authenticated as ADMIN while the host does not use an admin password by
  default, and a disabled password was sent as the string `"None"`. Disabled
  passwords are now sent as an empty string and the default preset has no admin
  password.
- **Changing the cache directory raised `TypeError`** on Blender 5.x
  (`id properties not supported for this type`).
- Presence metadata sent `selected_objects` as a `set`, which broke the viewport
  widgets with `'set' object is not subscriptable`.

## 0.9.1

Branding cleanup. No behaviour change.

- The sidebar category, panel labels, notification dialog, session snapshot menu
  entries, undo step name and log file prefix all read "Realtime Coop" instead
  of the upstream "Multiuser".
- Panel identifiers `MULTIUSER_*_PT_panel` renamed to `REALTIMECOOP_*_PT_panel`
  (parent links updated with them).
- The in-add-on documentation button opens this repository instead of the
  upstream site.
- Default value of the custom panel category preference is now
  "Realtime Coop". Existing preferences keep whatever was stored, so an
  upgraded install still shows the old tab title until it is changed in
  Preferences > Add-ons.

## 0.9.0

First release as **Realtime Coop Creation**, a fork of `multi_user` 0.8.4.
Extension id changed from `multi_user` to `realtime_coop` so it can coexist
with the official extension without registering duplicate operators.

### Added

- Annotation (viewport notes) replication for Blender 5.0 and newer, where
  `Scene.grease_pencil` no longer exists and annotations are stand-alone
  datablocks in `bpy.data.annotations`.
  - `bl_types/bl_annotation.py`: `dump`/`load` of layers, frames, strokes and
    stroke points. Points are transferred as a single float32 numpy buffer
    (an annotation point only carries `co`).
  - `timers.AnnotationUpdates` rewritten to scan `bpy.data.annotations` and to
    commit only after the stroke stopped growing, instead of on every tick.
    Rights are taken while a stroke is pending and released after the push.
  - Existing annotations are seeded into the repository when hosting and on
    `wm.session_init`.

### Fixed

- Images: a relative `//path` that resolves only on the author's machine no
  longer wins over the shared cache. Resolution order is now: local cache,
  then a real local path, then the cache path so a later transfer can fill it.
- Images: `Path("//name.png").name` returns an empty string on Windows (`//`
  parses as a UNC root), which previously produced a cache *directory* as the
  file path. Base names are now stripped explicitly.
- Files: the cache directory is created before writing a received file.
  Previously `open(..., "wb")` raised `FileNotFoundError`, which the handler
  swallowed as a warning, so the texture never landed.
- `bl_gpencil.py`: removed a duplicated `compute_delta` definition.
- `bl_object.py`: `UV_PROJECT` projectors are sent as `uuid` with `name` as
  fallback instead of name only; a `logging.error` call was missing its
  f-string prefix.
- Regexes in `preferences.py` and `bl_material.py` use raw strings, dropping
  the `SyntaxWarning` emitted on every import.
- `timers.is_annotating()` returns `False` instead of raising when no 3D view
  exists (background runs, non-3D editors).
- `ApplyTimer` reports the datablock type and name plus a full traceback the
  first time a node fails to apply, and downgrades repeats to debug level.

### Notes

- Changing the extension id moves the cache directory
  (`bpy.utils.extension_path_user`), so an existing `multi_user` cache is not
  reused. See `docs/TODO.md`.
