# Changelog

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
