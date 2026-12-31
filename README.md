# Realtime Coop Creation

Real-time collaboration inside Blender. Fork of
[multi_user](https://extensions.blender.org/add-ons/multi-user/) by Swann
Martinez, extended with viewport annotation (notes) synchronisation.

Licensed under GPL-3.0-or-later, same as upstream. See `NOTICE` for the list of
changes and `CHANGELOG.md` for the release history.

## Why a fork

Upstream targets Blender 4.x annotation handling (`Scene.grease_pencil`), which
Blender 5.0 removed. On 5.x annotations are stand-alone datablocks
(`bpy.types.Annotation`, `bpy.data.annotations`) and upstream skips them
entirely — `bl_types/bl_scene.py` carries the TODO "support proper annotation
for blender 5.0". This fork adds that support and fixes texture path handling
across machines.

## What this fork changes

- **Annotations replicate on Blender 5.x.** New `bl_types/bl_annotation.py`
  plus a rewritten `AnnotationUpdates` timer. A commit is sent once the stroke
  stops growing, not on every tick. Notes are merged by stroke content, so two
  peers drawing into the same annotation do not lose each other's strokes, and
  erasing a stroke or dragging its points reaches the other side.
- **Annotations survive rejoins.** They are roots of the session index; when a
  peer appears the host pushes the full annotation and refreshes the server
  snapshot. Empty/duplicate annotations left by older versions are cleaned
  automatically on load and before hosting.
- **Each peer draws into their own layer.** While connected, a layer named
  after the local user is created on scene-bound annotations and kept active,
  coloured from a hash of the name. The eye toggle and the lock stay local to
  each viewport; they are not replicated, and "Only my annotation layer" hides
  everyone else's in one click.
- **The session indicator is a green dot** drawn only while a session is
  active; a disconnected client shows nothing in the viewport.
- **Textures resolve across machines.** Image paths look for the local cache
  first, then next to the blend; a missing source now skips the file transfer
  instead of aborting host sync.
- **Long sessions stay alive.** Timers tolerate transient errors, node caches
  are pruned, stuck nodes are reported, and image nodes only commit when their
  translation changed (they used to re-push every texture on every tick).
- **Cache directories are created before writing**, so a received file no
  longer fails silently with `FileNotFoundError`. Selecting a non-empty cache
  folder no longer recurses into a stack overflow.
- **`//relative` file names** are handled correctly; `Path("//a.png").name`
  returns an empty string on Windows.
- Fixes: duplicated `compute_delta` in `bl_gpencil.py`, `UV_PROJECT`
  projectors referencing objects by name, invalid escape sequences in regexes,
  and a `logging.error` call missing its f-string prefix.

Details and open work: `docs/TODO.md`.

## Install

Blender 4.5 or newer.

1. `Edit > Preferences > Get Extensions`, open the dropdown arrow, then
   **Install from Disk…**
2. Pick the built `realtime_coop-<version>.zip`
3. Enable **Realtime Coop Creation** and restart Blender

Both peers must run the same version. If the official *Multiuser* extension is
also enabled, disable it: two copies register the same operator ids and break
the session.

### Build

```powershell
blender --command extension build --source-dir src --output-dir build
blender --command extension validate src
```

### Test

The suite runs inside Blender against an installed copy, so install the built
zip first:

```powershell
blender --background --python-exit-code 1 --python tests/test_annotation_roundtrip.py
```

It skips with exit code 0 when the extension is not enabled in the profile.

The two-instance stress run (real `w-desert.blend`, peer rejoin, snapshot and
image comparison) is documented in `tests/harness/README.md`.

## Host the repository for peers

Releases are published by `.github/workflows/release.yml`: pushing a `v*` tag
builds the package, generates the repository index and deploys `dist/` to
GitHub Pages. Nothing is served by hand.

A peer adds it once: `Get Extensions > dropdown > Add Repository` with

```
https://chrisdbhr.github.io/realtime_coop/index.json
```

After that Blender notifies them when a new version appears.

### Release procedure

```powershell
# 1. bump "version" in src/blender_manifest.toml
git commit -am "chore: release 0.9.4"
git tag v0.9.4
git push origin main --tags
```

The workflow refuses to publish when the tag and the manifest version disagree.

To build locally without CI:

```powershell
blender --command extension server-generate --repo-dir dist
```

## Python: is it the right language?

Yes, and this is not a preference — Blender add-ons are Python because `bpy`
is a Python API. The alternatives are worse for this job:

- **C/C++ native module**: Blender's C addon API is gone in 4.2+; what remains
  is writing a Python extension that wraps C (pybind/nanobind). It buys nothing
  here: profiling points to the network and to `bpy` calls, not to Python
  interpreting. Bulk data already bypasses Python loops through numpy
  (`foreach_get`/`foreach_set`, see `bl_annotation.py` and `bl_mesh.py`).
- **Geometry Nodes / drivers**: cannot do cross-process transport.

So Python stays. If a specific path ever measures slow, move that buffer to
numpy or a compiled helper — do not rewrite the add-on.

## Requirements

Wheels are vendored under `wheels/` and declared in `blender_manifest.toml`:
`replication`, `deepdiff`, `orderly_set`.
