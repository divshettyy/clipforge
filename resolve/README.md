# ClipForge → DaVinci Resolve bridge (optional, legacy)

> Not required for normal ClipForge use — the ffmpeg render is the final
> product. This bridge only exists for people who already use Resolve.

ClipForge runs in **WSL**; DaVinci Resolve runs on the **Windows** host. The two
pieces here connect them:

| File | Runs on | Role |
|------|---------|------|
| `bridge_server.py` | **Windows** (Resolve's Python) | HTTP server that drives the Resolve scripting API |
| `push_client.py`   | **WSL** (ClipForge app) | copies clips to a shared folder and calls the bridge |

The WSL side copies rendered clips into `C:\Users\Public\ClipForge`
(`/mnt/c/Users/Public/ClipForge` from WSL), translates each to a Windows path,
and POSTs them to the bridge. The bridge imports them into a project named
**ClipForge** and appends them to a 1080×1920 timeline.

---

## 1. Install the bridge on Windows

`bridge_server.py` uses **only the Python standard library**, so run it with the
Python that ships inside DaVinci Resolve (or any Python 3 — but Resolve's bundled
interpreter is simplest because it already knows where the scripting lib is).

Copy `bridge_server.py` to the Windows host, e.g. `C:\Users\Public\ClipForge\bridge_server.py`.

### 1a. Enable external scripting in Resolve

Open DaVinci Resolve →
**Preferences → System → General → External scripting using:** set to **Local**.

Keep Resolve **open** (a project loaded or on the project manager) the whole time
the bridge runs — the scripting API only works while Resolve is running.

### 1b. Set the scripting environment variables (Windows)

The standard Resolve scripting paths live under
`%PROGRAMDATA%\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting`.

**PowerShell** (current session):

```powershell
$env:RESOLVE_SCRIPT_API = "C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting"
$env:RESOLVE_SCRIPT_LIB = "C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"
$env:PYTHONPATH = "$env:RESOLVE_SCRIPT_API\Modules;$env:PYTHONPATH"
```

**cmd.exe** (current session):

```cmd
set RESOLVE_SCRIPT_API=C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting
set RESOLVE_SCRIPT_LIB=C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll
set PYTHONPATH=%RESOLVE_SCRIPT_API%\Modules;%PYTHONPATH%
```

To make them permanent, set them under **System Properties → Environment
Variables** (or `setx`), then open a fresh terminal.

`bridge_server.py` imports the API as `import DaVinciResolveScript`; if that fails
it adds `%RESOLVE_SCRIPT_API%\Modules` to `sys.path` and, as a last resort, loads
the native lib directly from `RESOLVE_SCRIPT_LIB`. Setting all three variables
above covers every path.

### 1c. Set the required token, then run the bridge

The bridge **requires** a shared-secret token and binds **127.0.0.1** by
default. Without `CLIPFORGE_BRIDGE_TOKEN` it refuses to start. Generate one
and set the same value on both sides:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
$env:CLIPFORGE_BRIDGE_TOKEN = "<paste the generated value>"
python bridge_server.py
```

It prints `ClipForge Resolve bridge listening on 127.0.0.1:8765`.

**WSL2 NAT exception:** WSL cannot reach a Windows loopback listener in NAT
mode. Only then, opt in to the wider bind explicitly — the token stays
mandatory, so it is never unauthenticated:

```powershell
$env:CLIPFORGE_BRIDGE_HOST = "0.0.0.0"
python bridge_server.py
```

(WSL2 mirrored networking reaches Windows loopback directly; keep the
default bind there.)

### 1d. Confirm it works (on Windows)

```cmd
curl -H "X-ClipForge-Token: <your token>" http://127.0.0.1:8765/health
```

Expected: `{"resolve": true}` when Resolve is open and scripting is enabled.
`{"resolve": false}` means the bridge is up but can't talk to Resolve — recheck
step 1a/1b and that Resolve is running.

### 1e. Windows Firewall (only for the 0.0.0.0 opt-in)

With the default loopback bind no firewall rule is needed. If you set
`CLIPFORGE_BRIDGE_HOST=0.0.0.0` for WSL2 NAT, allow Python on private
networks when Windows Defender Firewall prompts, or add an inbound rule for
TCP **8765** scoped to private networks. Every request still needs the
`X-ClipForge-Token` header; `push_client.py` sends it automatically when
`CLIPFORGE_BRIDGE_TOKEN` is set in the WSL-side `.env` (same value as
Windows). Requests without it get `401`.

---

## 2. WSL side (`push_client.py`)

This is part of the ClipForge app and needs no setup — the FastAPI server calls it.
It uses only `urllib` from the stdlib (no `requests`).

- `resolve_health() -> bool` — GETs `/health` with a ~2 s timeout; returns `True`
  only when the bridge reports Resolve connected. Never raises, never hangs.
- `push_to_resolve(job_dir, slugs=None) -> dict` — selects the rendered clips
  (all, or those whose `slug` is in `slugs`), copies each into
  `config.WIN_SHARE_DIR`, translates the paths with `config.win_path(...)`, and
  POSTs them to the bridge. Returns the bridge's parsed JSON
  (`{"ok": true, "added": N}`), or `{"ok": false, "error": ...}` on a local error.

From WSL the bridge is reached at `config.WIN_HOST_IP:config.RESOLVE_BRIDGE_PORT`.
The host IP is auto-detected (WSL2 default-route gateway under NAT, loopback
otherwise) — no hardcoded address; override with `CLIPFORGE_WIN_HOST` only if
detection is wrong on your machine. Clips are dropped in
**`C:\Users\Public\ClipForge`** (`/mnt/c/Users/Public/ClipForge`), which must be
visible to both WSL and the Windows host.

Quick manual test from WSL:

```bash
cd ~/clipforge
venv/bin/python -c \
  "from resolve.push_client import resolve_health; print(resolve_health())"

# push a specific job's clips (bridge must be running on Windows):
venv/bin/python resolve/push_client.py data/jobs/<job-id>
```

### If WSL can't reach the host

- Confirm the detected host: `python -c "import config; print(config.WIN_HOST_IP)"`
  and compare with the default-route gateway from `ip route show` in WSL.
  Override via `CLIPFORGE_WIN_HOST` if they differ.
- Make sure the bridge is actually listening (step 1d, with the token
  header). In WSL2 NAT it must be started with
  `CLIPFORGE_BRIDGE_HOST=0.0.0.0` and the firewall must allow inbound 8765
  on private networks (step 1e); a `401` means the token differs between
  the Windows environment and the WSL `.env`.

---

## Endpoint reference

| Method | Path | Body | Response |
|--------|------|------|----------|
| `GET`  | `/health` | — | `{"resolve": <bool>}` |
| `POST` | `/import` | `{"timeline":"ClipForge","paths":["C:\\Users\\Public\\ClipForge\\01_x.mp4", ...]}` | `{"ok": true, "added": N}` or `{"ok": false, "error": "..."}` |

The bridge gets/creates the **ClipForge** project, forces timeline resolution to
**1080×1920**, imports the media into the media pool, creates the **ClipForge**
timeline if it doesn't exist, and appends the imported clips to it.
