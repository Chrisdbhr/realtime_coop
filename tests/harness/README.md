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
viewport does. Without that lock the depsgraph handler skips the commit, because
it only commits datablocks the local user owns.

Expected result: every field matches, `annotation_count` is 1 on both sides, and
no timer raises (the harness prints `no timer errors` per phase).
