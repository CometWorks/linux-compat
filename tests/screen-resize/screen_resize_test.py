"""Screen resize test for the linux-compat plugin (game client): dialogs survive a resize (SE-2909).

The window manager can resize the game window at any time, and BackbufferResizeRequest follows it
with MySandboxGame.SwitchSettings. The game then recreates the controls of every open screen.
The Message of the Day, Direct Connect and server password dialogs override RecreateControls
without clearing their old controls, so without ScreenRecreateControlsPatch every resize stacks
another copy of their controls on the old ones.

Runs an isolated headless Pulsar client that renders. On the main menu the probe plugin (probe/)
opens the three dialogs, then switches the backbuffer to 640x544 and back to 640x480. After each
step the test counts each dialog's controls through the Remote plugin and takes a screenshot.
Every dialog must keep the controls it opened with.

    uv run --with httpx python tests/screen-resize/screen_resize_test.py [LINUX_COMPAT_DIR|hub]

LINUX_COMPAT_DIR (default: this tree) is compiled as the linux-compat dev folder; "hub" runs the
Pulsar Hub build. Screenshots and the game log go to TEST_ROOT/<label>. Exit 0 pass, 1 a dialog's
control count changed, 2 the harness failed.

Environment: PULSAR_SOURCE (default ~/.config/Pulsar), TEST_ROOT, REMOTE_REPO (the Remote plugin's
working copy, its skills/se-remote is the API client), REMOTE_PORT, CLIENT_ID, GAME_CFG (the
SpaceEngineers.cfg to start from), BIN64 (the game's Bin64, when Pulsar can't find it through Steam)
and LAUNCH_PREFIX, e.g. the workspace's
testing/parallel-test-work/run-test.sh se1 5.5 --
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HOME = Path.home()
HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PULSAR_SOURCE = Path(os.environ.get("PULSAR_SOURCE", HOME / ".config/Pulsar"))
TEST_ROOT = Path(
    os.environ.get("TEST_ROOT", HOME / ".se-test/linux-compat-screen-resize")
)
REMOTE_REPO = Path(os.environ.get("REMOTE_REPO", HOME / "ws/se/se1/plugins/remote"))
PORT = int(os.environ.get("REMOTE_PORT", 24172))
CLIENT_ID = int(os.environ.get("CLIENT_ID", 76561199500000172))
GAME_CFG = Path(
    os.environ.get("GAME_CFG", HOME / ".config/SpaceEngineers/SpaceEngineers.cfg")
)
LAUNCH_PREFIX = os.environ.get("LAUNCH_PREFIX", "").split()
# the game's Bin64, when Pulsar can't find it through Steam
BIN64 = os.environ.get("BIN64")
sys.path.insert(0, str(REMOTE_REPO / "skills/se-remote"))
from se_remote import RemoteAPI  # noqa: E402

INSTANCE = TEST_ROOT / "pulsar"
APPDATA = TEST_ROOT / "appdata"
PROBE = "se2909-screen-resize-probe"
DIALOGS = ("MyGuiScreenServerConnect", "MyGuiScreenServerPassword", "MyGuiScreenMotD")
SIZES = ("640x480", "640x544", "640x480")


def harness_error(message: str) -> None:
    print(f"HARNESS ERROR: {message}", file=sys.stderr)
    raise SystemExit(2)


def until(what: str, predicate, timeout: float, process: subprocess.Popen):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            harness_error(
                f"the client exited with {process.returncode} while waiting for {what}"
            )
        try:
            value = predicate()
            if value:
                return value
        except Exception:  # noqa: BLE001 -- the API is slow or not up yet
            pass
        time.sleep(1)
    harness_error(f"timed out waiting for {what}")


def prepare(linux_compat: Path | None) -> None:
    # Pulsar keeps its data in Interim, or in Legacy when there is no Interim folder (SetupCoreData).
    folder = "Interim" if (PULSAR_SOURCE / "Interim").is_dir() else "Legacy"
    loader = INSTANCE / folder
    if not (INSTANCE / "Interim.bin").exists():
        # Copied launcher, shared NuGet and Libraries, never the Preloader.
        INSTANCE.mkdir(parents=True, exist_ok=True)
        for f in PULSAR_SOURCE.glob("Interim.*"):
            shutil.copy2(f, INSTANCE)
        for shared in ("NuGet", "Libraries"):
            if (PULSAR_SOURCE / shared).exists():
                (INSTANCE / shared).symlink_to(PULSAR_SOURCE / shared)
    if not (loader / "Sources").exists():  # copied plugin config
        for part in ("Sources", "Profiles", "GitHub"):
            if (PULSAR_SOURCE / folder / part).exists():
                shutil.copytree(PULSAR_SOURCE / folder / part, loader / part)
        shutil.copy(PULSAR_SOURCE / folder / "config.xml", loader)
    shutil.rmtree(
        loader / "DevFolder", ignore_errors=True
    )  # compile the trees under test again

    plugins = {
        "remote": (REMOTE_REPO, "Remote.xml"),
        PROBE: (HERE / "probe", "ScreenResizeProbe.xml"),
    }
    if linux_compat is not None:  # a dev folder source overrides the hub build
        plugins["linux-compat"] = (linux_compat, "ClientPlugin/ClientPlugin.xml")
    sources = ET.parse(loader / "Sources/sources.xml")
    root = sources.getroot()
    if (local := root.find("LocalPluginSources")) is not None:
        root.remove(local)
    local = ET.SubElement(root, "LocalPluginSources")
    for name, (folder, file) in plugins.items():
        plugin = ET.SubElement(local, "LocalPlugin")
        for tag, value in (
            ("Name", name),
            ("Folder", str(folder)),
            ("File", file),
            ("Enabled", "true"),
        ):
            ET.SubElement(plugin, tag).text = value
    sources.write(
        loader / "Sources/sources.xml", encoding="utf-8", xml_declaration=True
    )
    folders = "".join(
        f"<LocalFolderConfig><Id>{i}</Id><DebugBuild>false</DebugBuild></LocalFolderConfig>"
        for i in plugins
    )
    (loader / "Profiles/Current.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<Profile xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xmlns:xsd="http://www.w3.org/2001/XMLSchema"><Name>Current</Name><GitHub />'
        f"<DevFolder>{folders}</DevFolder><Local /><Mods /></Profile>\n",
        encoding="utf-8",
    )

    shutil.rmtree(APPDATA, ignore_errors=True)
    APPDATA.mkdir(parents=True)
    (APPDATA / "Remote.cfg").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<PluginConfig><Enabled>true</Enabled>'
        f"<ListenIP>127.0.0.1</ListenIP><ListenPort>{PORT}</ListenPort>"
        "<AdminPassword>SpaceEngineers</AdminPassword></PluginConfig>\n",
        encoding="utf-8",
    )
    shutil.copy(GAME_CFG, APPDATA / "SpaceEngineers.cfg")


def start() -> subprocess.Popen:
    command = [
        *LAUNCH_PREFIX, INSTANCE / "Interim.bin", *(["-bin64", BIN64] if BIN64 else []),
        "-multiInstance", "-lazySteam", "-noprompt", "-noupdate", "-nosplash", "-stablelogs", "-sources",
        "--no-steam", "-appdata", APPDATA, "--headless", "--no-audio", "--quality", "minimal",
        "--resolution", SIZES[0], "--client-id", CLIENT_ID, "--client-name", "ResizeTester",
    ]  # fmt: skip
    return subprocess.Popen(
        list(map(str, command)), cwd=INSTANCE, start_new_session=True,
        stdout=open(TEST_ROOT / "client.log", "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
    )  # fmt: skip


def game_log() -> str:
    try:
        return (APPDATA / "SpaceEngineers.log").read_text(errors="replace")
    except FileNotFoundError:
        return ""


def probe(command: str, logged: str, process: subprocess.Popen) -> None:
    before = game_log().count(logged)
    (APPDATA / "resize-probe-request").write_text(command)
    until(
        f"the probe: {logged}", lambda: game_log().count(logged) > before, 120, process
    )
    time.sleep(3)  # screen transitions


def count_controls(a: RemoteAPI) -> dict[str, int]:
    screens = a.list_screens()
    return {
        s["type"]: len(a.get_controls(s["index"], depth=0))
        for s in screens
        if s.get("type") in DIALOGS
    }


def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else str(REPO)
    linux_compat = None if arg == "hub" else Path(arg).resolve()
    label = "hub" if linux_compat is None else linux_compat.name
    out = TEST_ROOT / label
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    prepare(linux_compat)
    process = start()
    a = RemoteAPI(
        f"http://127.0.0.1:{PORT}", username="admin", password="SpaceEngineers"
    )
    try:
        until(
            "the main menu",
            lambda: any(
                s.get("type") == "MyGuiScreenMainMenu" for s in a.list_screens()
            ),
            1800,
            process,
        )
        probe("open", "ScreenResizeProbe: opened the dialogs", process)
        counts = []
        for step, size in enumerate(SIZES):
            if step:
                probe(size, f"ScreenResizeProbe: screen size {size}", process)
            counts.append(count_controls(a))
            (out / f"{step}-{size}.png").write_bytes(a.screenshot_bytes())
            print(
                json.dumps(
                    {"label": label, "step": step, "size": size, "controls": counts[-1]}
                ),
                flush=True,
            )
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        if (APPDATA / "SpaceEngineers.log").exists():
            shutil.copy(APPDATA / "SpaceEngineers.log", out)

    if sorted(counts[0]) != sorted(DIALOGS):
        harness_error(f"the dialogs did not all open: {counts[0]}")
    failures = 0
    for dialog in DIALOGS:
        seen = [c.get(dialog) for c in counts]
        ok = len(set(seen)) == 1
        failures += not ok
        print(
            json.dumps({"label": label, "dialog": dialog, "ok": ok, "controls": seen}),
            flush=True,
        )
    print(f"{label}: {'PASS' if not failures else f'FAIL ({failures})'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
