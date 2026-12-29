# Two-instance sync harness

Runs two headless Blender processes (a host and a client) against the real
extension and compares what each side holds at the end. It exists because the
annotation bug that motivated it (duplicated datablocks after a rejoin) does not
show up in a single-process test.

Blender does not pump `bpy.app.timers` without an event loop, so `pump()` calls
each registered timer's `execute()` itself, and it calls
`evaluated_depsgraph_get().update()` rather than `view_layer.update()`: only the
former delivers depsgraph updates to handlers in background mode, which is what
the GUI does on every redraw.

## Run

Install the built zip in two isolated profiles first, then:

```powershell
$b = "C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"
$dir = "tests\harness"
$env:RC_PORT = "5603"

$env:BLENDER_USER_CONFIG = "...\cfg-a"
$env:BLENDER_USER_EXTENSIONS = "...\ext-a"
$host = Start-Process $b -ArgumentList @("--background", "--python", "$dir\host.py") -PassThru -WindowStyle Hidden

Start-Sleep -Seconds 4

$env:BLENDER_USER_CONFIG = "...\cfg-b"
$env:BLENDER_USER_EXTENSIONS = "...\ext-b"
Start-Process $b -ArgumentList @("--background", "--python", "$dir\client.py") -Wait -NoNewWindow
```

Both sides write `host.json` / `client.json` next to the scripts:
object transform, first mesh vertex, material base colour, world colour, and the
full annotation tree (stroke count plus a digest of every stroke's coordinates).

`host.py` locks the Box before editing, which is what selecting it in the
viewport does. Without a lock the depsgraph handler only commits datablocks
owned by the local user or `COMMON`.

Expected result: every field matches, `annotation_count` is 1 on both sides, and
no timer raises (the harness prints `no timer errors` per phase).

## w-desert stress run

`wdesert_host.py` and `wdesert_client.py` run the longer scenario used to
validate 0.9.4. Both processes open a **copy** of `w-desert.blend` (copy the
three `w-desert*.png` textures next to it), so the original file is never
touched. They synchronize through marker files in `RC_RUN`:

```powershell
$run = "$env:TEMP\opencode\rc-test\run-stress"
Copy-Item "C:\projetos\g-resultarias\graphics\worlds\w-desert.blend" "$run\host.blend"
Copy-Item "C:\projetos\g-resultarias\graphics\worlds\w-desert.blend" "$run\client.blend"
Copy-Item "C:\projetos\g-resultarias\graphics\worlds\w-desert*.png" $run

$env:RC_RUN = $run
$env:RC_PORT = "5650"
$env:REALTIME_COOP_LOG_LEVEL = "TRACE"   # or DEBUG
$env:BLENDER_USER_CONFIG = "...\cfg-a"; $env:BLENDER_USER_EXTENSIONS = "...\ext-a"
Start-Process $b -ArgumentList @("--background", "$run\host.blend", "--python", "wdesert_host.py") -WindowStyle Hidden

Start-Sleep -Seconds 5
$env:BLENDER_USER_CONFIG = "...\cfg-b"; $env:BLENDER_USER_EXTENSIONS = "...\ext-b"
Start-Process $b -ArgumentList @("--background", "$run\client.blend", "--python", "wdesert_client.py") -Wait
```

Phases: host creates seven objects, a material and notes; client joins and
creates three objects, a material and notes; both edit existing geometry and the
shared annotation; the client adds more objects and edits the host's notes; then
the client quits and rejoins; finally the host edits once more. Both sides save
`*-final.blend` / `*-post.blend` and JSON snapshots.

Validation:

```powershell
python tests\harness\compare_snapshots.py $run\host-final.json $run\client-final.json
python tests\harness\compare_snapshots.py $run\host-post.json $run\client-post.json

blender --background --factory-startup --python tests\harness\photo_render.py -- `
  $run\host-post.blend $run\host-render.png $run\host-annotations.png $run\host-photo.json
# ... same for client ...

blender --background --factory-startup --python tests\harness\compare_images.py -- `
  $run\host-render.png $run\client-render.png
blender --background --factory-startup --python tests\harness\compare_images.py -- `
  $run\host-annotations.png $run\client-annotations.png
```

The annotation raster is generated from the saved strokes, so `IMAGE MATCH` is
visual proof that both files carry the same notes. The scene render is compared
with a small tolerance because EEVEE is not bit-exact between processes.
`REALTIME_COOP_LOG_LEVEL=TRACE` enables the per-tick annotation lines; the
server subprocess is started at DEBUG or above because it has no TRACE level.

## Long-session soak

`soak_host.py` / `soak_client.py` keep a session alive in real time instead of
pumping as fast as possible. Fifteen cycles of 20 s each (`RC_SOAK_CYCLES`,
`RC_SOAK_SECONDS`) with edits every cycle, notes every third cycle:

```powershell
$env:RC_RUN = "$env:TEMP\opencode\rc-test\run-soak"
$env:RC_PORT = "5663"
$env:RC_SOAK_CYCLES = "15"; $env:RC_SOAK_SECONDS = "20"
$env:BLENDER_USER_CONFIG = "...\cfg-a"; $env:BLENDER_USER_EXTENSIONS = "...\ext-a"
Start-Process $b -ArgumentList @("--background", "--python", "soak_host.py") -WindowStyle Hidden
Start-Sleep -Seconds 5
$env:BLENDER_USER_CONFIG = "...\cfg-b"; $env:BLENDER_USER_EXTENSIONS = "...\ext-b"
Start-Process $b -ArgumentList @("--background", "--python", "soak_client.py") -Wait
```

Both sides log per cycle `nodes`, `annotations`, `strokes` and `state`, so a
leak shows up as a rising node or annotation count. Compare the two snapshots
with `compare_snapshots.py` afterwards; each cache folder should stay in the
kilobytes.
