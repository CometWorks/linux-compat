"""Clipboard test for the linux-compat plugin (game client): text copied in other apps reaches the game.

Starts a nested compositor that nothing on the desktop sees, runs an isolated headless Pulsar client
whose SDL window lives on it, and checks every way the game and plugins read or write the clipboard
against what another application put there (SE-2169, DIS-0109):

- Ctrl+V in a multi-line text box (Custom Data) and a single-line one (chat), keys sent by Remote
- Ctrl+V from the compositor's keyboard (--display wayland only, wtype)
- the clipboard probe plugin (probe/): MyVRage.Platform.System.Clipboard read on the game thread, as
  the game's own screens and many plugins do, and VRage.Platform.Windows.Forms.MyClipboardHelper,
  which plugins call directly

    uv run --project ~/.claude/skills/se-remote python tests/clipboard/clipboard_test.py \
        [--display wayland|x11] [--keep-running] [LINUX_COMPAT_DIR]

wayland runs sway headless in Docker (image built from sway/), x11 runs weston headless with Xwayland.
LINUX_COMPAT_DIR (default: this tree) is compiled as the linux-compat dev folder; "hub" runs the
Pulsar Hub build instead. Exit 0 pass, 1 a scenario failed, 2 the harness failed.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

HOME = Path.home()
HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
SE_REMOTE_DIR = Path(os.environ.get("SE_REMOTE_DIR", HOME / ".claude/skills/se-remote"))
sys.path.insert(0, str(SE_REMOTE_DIR))
from se_remote import CallOp, RemoteAPI  # noqa: E402

PULSAR_SOURCE = Path(os.environ.get("PULSAR_SOURCE", HOME / ".config/Pulsar"))
TEST_ROOT = Path(os.environ.get("TEST_ROOT", HOME / ".se-test/linux-compat-clipboard"))
REMOTE_REPO = Path(os.environ.get("REMOTE_REPO", HOME / "ws/se/se1/plugins/remote"))
PORT = int(os.environ.get("REMOTE_PORT", 24171))
CLIENT_ID = int(os.environ.get("CLIENT_ID", 76561199500000171))
# The game's Bin64, when Pulsar can't find it through Steam's libraryfolders.vdf
BIN64 = os.environ.get("BIN64")
# Optional RAM guard, e.g. the workspace's testing/parallel-test-work/run-test.sh se1 5.5 --
LAUNCH_PREFIX = os.environ.get("LAUNCH_PREFIX", "").split()

INSTANCE = TEST_ROOT / "pulsar"
APPDATA = TEST_ROOT / "appdata"
RUN = TEST_ROOT / "run"
PID_FILE = TEST_ROOT / "game.pid"
CONTAINER = "linux-compat-clipboard-sway"
IMAGE = "linux-compat-clipboard-sway"
X_DISPLAY = os.environ.get("NESTED_DISPLAY", ":71")
WAYLAND_SOCKET = "wayland-1"
CTRL = ["LeftControl"]
PB = (-2, 12, 1)  # the programmable block of RemoteAPITestSpace's Visitor Ion
GRID_NAME = "Visitor Ion"


def harness_error(message: str) -> None:
    print(f"HARNESS ERROR: {message}", file=sys.stderr)
    raise SystemExit(2)


# ---- the other application's clipboard ----------------------------------------------------------


class Compositor:
    def __init__(self, kind: str):
        self.kind = kind
        self.weston: subprocess.Popen | None = None

    def start(self) -> None:
        RUN.mkdir(parents=True, exist_ok=True)
        if self.kind == "wayland":
            subprocess.run(
                ["docker", "build", "-q", "-t", IMAGE, str(HERE / "sway")],
                check=True,
                stdout=subprocess.DEVNULL,
            )
            subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
            (RUN / WAYLAND_SOCKET).unlink(missing_ok=True)
            (RUN / f"{WAYLAND_SOCKET}.lock").unlink(missing_ok=True)
            # The game's DXVK needs linux-dmabuf, so sway renders with GL on a Mesa render
            # node; the proprietary NVIDIA driver is not in the image.
            node = os.environ.get("RENDER_NODE") or next(
                (f"/dev/dri/{d.name}" for d in sorted(Path("/sys/class/drm").glob("renderD*"))
                 if (d / "device/vendor").read_text().strip() != "0x10de"), None)  # fmt: skip
            gpu = ["--device", node, "--group-add", str(os.stat(node).st_gid), "-e", "WLR_RENDERER=gles2",
                   "-e", f"WLR_RENDER_DRM_DEVICE={node}"] if node else ["-e", "WLR_RENDERER=pixman"]  # fmt: skip
            subprocess.run(
                ["docker", "run", "-d", "--name", CONTAINER, "--user", f"{os.getuid()}:{os.getgid()}", *gpu,
                 "-e", "XDG_RUNTIME_DIR=/run/w", "-e", "WLR_BACKENDS=headless", "-e", "WLR_LIBINPUT_NO_DEVICES=1",
                 "-v", f"{RUN}:/run/w", IMAGE, "sway", "--unsupported-gpu", "-c", "/sway.conf"],
                check=True, stdout=subprocess.DEVNULL,
            )  # fmt: skip
            self._wait(lambda: (RUN / WAYLAND_SOCKET).exists(), "sway did not start")
            # A seat without a keyboard gets no keyboard focus, and a window without focus no selection.
            self.sway("wtype", "-s", "86400000", "x", detach=True)
        else:
            # Xwayland's GPU must be one the game's Vulkan can present to: keep weston
            # on Mesa, not the proprietary NVIDIA EGL.
            env = dict(os.environ, XDG_RUNTIME_DIR=str(RUN))
            mesa = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")
            if mesa.exists():
                env.setdefault("__EGL_VENDOR_LIBRARY_FILENAMES", str(mesa))
            self.weston = subprocess.Popen(
                ["weston", "--backend=headless", "--renderer=gl", "--xwayland", "--socket=wl-clipboard-test",
                 "--width=1280", "--height=720"],
                env=env, stdout=open(RUN / "weston.log", "w"), stderr=subprocess.STDOUT, start_new_session=True,
            )  # fmt: skip
            self._wait(
                lambda: "xserver listening" in (RUN / "weston.log").read_text(),
                "weston did not start",
            )
            global X_DISPLAY
            X_DISPLAY = re.search(
                r"xserver listening on display (:\d+)", (RUN / "weston.log").read_text()
            ).group(1)

    def stop(self) -> None:
        if self.kind == "wayland":
            subprocess.run(["docker", "rm", "-f", CONTAINER], capture_output=True)
        elif self.weston:
            os.killpg(self.weston.pid, signal.SIGTERM)

    def game_env(self) -> dict:
        env = dict(os.environ)
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("DISPLAY", None)
        if self.kind == "wayland":
            env.update(
                SDL_VIDEO_DRIVER="wayland", WAYLAND_DISPLAY=str(RUN / WAYLAND_SOCKET)
            )
        else:
            env.update(SDL_VIDEO_DRIVER="x11", DISPLAY=X_DISPLAY)
        return env

    def sway(
        self, *args: str, detach: bool = False, **kw
    ) -> subprocess.CompletedProcess:
        cmd = ["docker", "exec", *(["-d"] if detach else []), "-e", "XDG_RUNTIME_DIR=/run/w",
               "-e", f"WAYLAND_DISPLAY={WAYLAND_SOCKET}", CONTAINER, *args]  # fmt: skip
        return subprocess.run(cmd, check=True, capture_output=True, timeout=20, **kw)

    def copy(self, text: str) -> subprocess.Popen | None:
        """Puts text on the clipboard as another application would and returns its owner process."""
        owner = None
        if self.kind == "wayland":
            self.sway("wl-copy", text)
        else:
            owner = subprocess.Popen(
                ["xclip", "-selection", "clipboard", "-quiet"], stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=dict(os.environ, DISPLAY=X_DISPLAY),
            )  # fmt: skip
            owner.stdin.write(text.encode())
            owner.stdin.close()
        self._wait(
            lambda: self.paste() == text,
            "the other application did not take the clipboard",
        )
        return owner

    def paste(self) -> str:
        if self.kind == "wayland":
            return self.sway("wl-paste", "-n").stdout.decode()
        r = subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, timeout=10,
                           env=dict(os.environ, DISPLAY=X_DISPLAY))  # fmt: skip
        return r.stdout.decode()

    def ctrl_v(self) -> None:
        """A real Ctrl+V: key events from the compositor's virtual keyboard, held like a person would."""
        self.sway(
            "wtype",
            "-P",
            "Control_L",
            "-s",
            "80",
            "-P",
            "v",
            "-s",
            "120",
            "-p",
            "v",
            "-s",
            "80",
            "-p",
            "Control_L",
        )

    @staticmethod
    def _wait(check, message: str, timeout: float = 30) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if check():
                    return
            except (OSError, subprocess.SubprocessError):
                pass
            time.sleep(0.2)
        harness_error(message)


# ---- the client -----------------------------------------------------------------------------------


def _register(sources: Path, name: str, folder: Path | None, file: str = "") -> None:
    tree = ET.parse(sources)
    local = tree.getroot().find("LocalPluginSources")
    for plugin in local.findall("LocalPlugin"):
        if plugin.findtext("Name") == name:
            local.remove(plugin)
    if folder is not None:
        plugin = ET.SubElement(local, "LocalPlugin")
        for tag, value in (
            ("Name", name),
            ("Folder", str(folder)),
            ("File", file),
            ("Enabled", "true"),
        ):
            ET.SubElement(plugin, tag).text = value
    tree.write(sources, encoding="utf-8", xml_declaration=True)


def prepare(linux_compat: Path | None) -> None:
    if not (PULSAR_SOURCE / "Interim.bin").exists():
        harness_error(f"Pulsar Interim not found in {PULSAR_SOURCE}")
    # Pulsar keeps its data in Interim, or in Legacy when there is no Interim folder (SetupCoreData).
    folder = "Interim" if (PULSAR_SOURCE / "Interim").is_dir() else "Legacy"
    data = INSTANCE / folder
    if not (INSTANCE / "Interim.bin").exists():
        # Copied launcher, shared NuGet and Libraries, never the Preloader.
        INSTANCE.mkdir(parents=True, exist_ok=True)
        for f in PULSAR_SOURCE.glob("Interim.*"):
            shutil.copy2(f, INSTANCE)
        for shared in ("NuGet", "Libraries"):
            if (PULSAR_SOURCE / shared).exists() and not (INSTANCE / shared).exists():
                (INSTANCE / shared).symlink_to(PULSAR_SOURCE / shared)
    if not (data / "Sources").exists():  # copied plugin config
        for part in ("Sources", "Profiles"):
            shutil.copytree(PULSAR_SOURCE / folder / part, data / part)
    shutil.rmtree(
        data / "DevFolder", ignore_errors=True
    )  # compile the tree under test again
    ids = "".join(f"<LocalFolderConfig><Id>{i}</Id><DebugBuild>false</DebugBuild></LocalFolderConfig>"
                  for i in ("remote", "se2169-clipboard-probe"))  # fmt: skip
    (data / "Profiles" / "Current.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<Profile xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f'xmlns:xsd="http://www.w3.org/2001/XMLSchema"><Name>Current</Name><GitHub /><DevFolder>{ids}</DevFolder>'
        "<Local /><Mods /></Profile>\n",
        encoding="utf-8",
    )
    sources = data / "Sources" / "sources.xml"
    _register(sources, "remote", REMOTE_REPO, "Remote.xml")
    _register(sources, "se2169-clipboard-probe", HERE / "probe", "ClipboardProbe.xml")
    # A dev folder source overrides the hub build of the force-enabled LinuxCompat.
    _register(sources, "linux-compat", linux_compat, "ClientPlugin/ClientPlugin.xml")
    _register(sources, "dotnet-compat", None)  # players run the hub build

    APPDATA.mkdir(parents=True, exist_ok=True)
    (APPDATA / "Remote.cfg").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<PluginConfig xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xmlns:xsd="http://www.w3.org/2001/XMLSchema"><Enabled>true</Enabled><ListenIP>127.0.0.1</ListenIP>'
        f"<ListenPort>{PORT}</ListenPort><AdminPassword>SpaceEngineers</AdminPassword></PluginConfig>\n",
        encoding="utf-8",
    )
    game_cfg = APPDATA / "SpaceEngineers.cfg"
    if not game_cfg.exists():
        shutil.copy(HOME / ".config/SpaceEngineers/SpaceEngineers.cfg", game_cfg)
    text = game_cfg.read_text(encoding="utf-8")
    # Experimental mode, and none of the first-run screens a host where nobody played yet shows.
    settings = {"ExperimentalMode": "True", "FirstTimeRun": "False", "WelcomeScreenCurrentStatus": "1",
                "GDPRConsent": "False", "GDPRConsentSentUpdated": "True", "GoodBotHints": "False"}  # fmt: skip
    for key, value in settings.items():
        text, found = re.subn(
            rf"(<Key>{key}</Key>\s*<Value>\s*<Value[^>]*>)\w*(</Value>)",
            rf"\g<1>{value}\2",
            text,
        )
        if not found:
            text = text.replace(
                "</dictionary>",
                f'<item><Key>{key}</Key><Value><Value xsi:type="xsd:string">{value}</Value></Value></item>'
                "</dictionary>",
                1,
            )
    game_cfg.write_text(text, encoding="utf-8")


def api() -> RemoteAPI:
    return RemoteAPI(
        f"http://127.0.0.1:{PORT}", username="admin", password="SpaceEngineers"
    )


def start(compositor: Compositor) -> None:
    command = [
        *LAUNCH_PREFIX, INSTANCE / "Interim.bin", *(["-bin64", BIN64] if BIN64 else []),
        "-multiInstance", "-lazySteam", "-noprompt", "-noupdate", "-nosplash", "-stablelogs", "-sources",
        "--no-steam", "-appdata", APPDATA, "--headless", "--no-audio", "--quality", "minimal",
        "--resolution", "1280x720", "--client-id", CLIENT_ID, "--client-name", "ClipboardTester",
    ]  # fmt: skip
    process = subprocess.Popen(
        list(map(str, command)), cwd=INSTANCE, env=compositor.game_env(), start_new_session=True,
        stdout=open(TEST_ROOT / "client.log", "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    PID_FILE.write_text(str(process.pid))
    a = api()
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        if process.poll() is not None:
            harness_error(
                f"the client exited with {process.returncode}, see {TEST_ROOT / 'client.log'}"
            )
        try:
            a.ping()
            return
        except Exception:  # noqa: BLE001 -- not listening yet
            time.sleep(2)
    harness_error("the client's Remote API did not come up")


def stop() -> None:
    try:
        pid = int(PID_FILE.read_text())
        os.killpg(pid, signal.SIGTERM)
        for _ in range(60):
            os.killpg(pid, 0)
            time.sleep(1)
        os.killpg(pid, signal.SIGKILL)
    except (OSError, ValueError):
        pass
    PID_FILE.unlink(missing_ok=True)


def load_world(a: RemoteAPI) -> None:
    saves = APPDATA / "Saves" / str(CLIENT_ID)
    saves.mkdir(parents=True, exist_ok=True)
    world = saves / "RemoteAPITestSpace"
    shutil.rmtree(world, ignore_errors=True)
    with zipfile.ZipFile(REMOTE_REPO / "Worlds/RemoteAPITestSpace.zip") as zf:
        zf.extractall(saves)
    a.load(str(world))
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        time.sleep(2)
        try:
            boxes = [
                s for s in a.list_screens() if s.get("type") == "MyGuiScreenMessageBox"
            ]
            for box in boxes:
                a.control_click(text="OK", screen=box["index"])
            if not boxes and a.get_state().get("ready"):
                return
        except Exception:  # noqa: BLE001 -- the API times out while a world loads
            pass
    harness_error("the world did not become ready")


# ---- scenarios ------------------------------------------------------------------------------------


def wait_screen(
    a: RemoteAPI, kind: str, present: bool = True, timeout: float = 10
) -> int | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = [
            s["index"]
            for s in a.list_screens()
            if s["type"] == kind and s["state"] == "OPENED"
        ]
        if present and found:
            return found[0]
        if not present and not found:
            return None
        time.sleep(0.2)
    raise TimeoutError(f"{kind} {'did not open' if present else 'did not close'}")


def custom_data_paste(a: RemoteAPI, paste) -> str:
    grid = next(g["entityId"] for g in a.list_grids() if g["name"] == GRID_NAME)
    a.set_custom_data(grid, PB, "")
    if not any(s["type"] == "MyGuiScreenTerminal" for s in a.list_screens()):
        r = a.batch(calls=[
            CallOp.grid_method(grid, "GridIntegerToWorld", {"pos": list(PB)}),
            CallOp.grid_method(grid, "GridIntegerToWorld", {"pos": [PB[0], PB[1] + 5, PB[2]]}),
        ])  # fmt: skip
        pb, spot = r.call(0)["world"], r.call(1)["world"]
        a.character_teleport(*spot)
        time.sleep(2)
        a._post(
            "/v1/character/look-at",
            {"x": pb[0], "y": pb[1], "z": pb[2], "toleranceDegrees": 1},
        )
        time.sleep(0.5)
        a.key("F")
    terminal = wait_screen(a, "MyGuiScreenTerminal")
    a.control_click(name="CustomData", screen=terminal)
    editor = wait_screen(a, "MyGuiScreenTextPanel")
    time.sleep(0.5)
    hover = a._post(
        "/v1/input/control/hover",
        {"control": "MyGuiControlMultilineEditableText", "screen": editor},
    )
    a._post("/v1/input/click", hover["pixel"])  # the screen opens with the focus on OK
    time.sleep(0.3)
    paste()
    time.sleep(1)
    a.type_text("#")
    time.sleep(0.3)
    a.control_click(text="OK", screen=editor)
    wait_screen(a, "MyGuiScreenTextPanel", present=False)
    a.close_screen(wait_screen(a, "MyGuiScreenTerminal"))
    wait_screen(a, "MyGuiScreenTerminal", present=False)
    return a.get_block(grid, PB)["customData"]


def chat_paste(a: RemoteAPI, paste) -> str:
    a.key("Enter")
    wait_screen(a, "MyGuiScreenChat")
    time.sleep(0.5)
    paste()
    time.sleep(1)
    a.type_text("#")
    time.sleep(0.3)
    text = a.get_focus()["control"]["properties"]["text"]
    a.key("Escape")
    wait_screen(a, "MyGuiScreenChat", present=False)
    return text


def probe(command: str) -> str:
    request, result = APPDATA / "clip-probe-request", APPDATA / "clip-probe-result"
    result.unlink(missing_ok=True)
    request.write_text(command)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if result.exists():
            return result.read_text()
        time.sleep(0.1)
    return "TIMEOUT"


def probe_text(command: str) -> str:
    """The text a probe read, or its error."""
    return probe(command).removeprefix("OK:")


def run_scenarios(a: RemoteAPI, compositor: Compositor, label: str) -> int:
    failures = 0

    def check(name: str, actual: str, expected: str) -> None:
        nonlocal failures
        ok = actual == expected
        failures += not ok
        print(
            json.dumps(
                {
                    "label": label,
                    "scenario": name,
                    "ok": ok,
                    "actual": actual,
                    "expected": expected,
                }
            ),
            flush=True,
        )

    def other_app(fn, name: str, suffix: str = "#") -> None:
        text = f"from-another-app-{random.randrange(10**6):06d}"
        owner = compositor.copy(text)
        try:
            actual = fn()
        finally:
            if owner:
                owner.kill()
        check(name, actual, text + suffix)

    remote_ctrl_v = lambda: a.key("V", CTRL)  # noqa: E731
    other_app(
        lambda: custom_data_paste(a, remote_ctrl_v),
        "Ctrl+V, multi-line text box (Custom Data)",
    )
    other_app(
        lambda: chat_paste(a, remote_ctrl_v), "Ctrl+V, single-line text box (chat)"
    )
    if compositor.kind == "wayland":
        other_app(
            lambda: chat_paste(a, compositor.ctrl_v), "Ctrl+V from the keyboard, chat"
        )
    other_app(
        lambda: probe_text("get-system"),
        "MyVRage.Platform.System.Clipboard on the game thread",
        "",
    )
    other_app(lambda: probe_text("get-system"), "the same, after another copy", "")
    other_app(
        lambda: probe_text("get-helper"), "MyClipboardHelper.GetClipboardText", ""
    )
    text = f"from-the-game-{random.randrange(10**6):06d}"
    if compositor.kind == "wayland":
        # A player's copy follows a key press. Wayland only takes the selection from a
        # client with the serial of an input event newer than the current selection.
        compositor.sway("wtype", "-P", "Shift_L", "-s", "50", "-p", "Shift_L")
        time.sleep(0.3)
    check("MyClipboardHelper.SetClipboard", probe("set-helper:" + text), "OK:")
    time.sleep(0.5)
    check("other apps see what the game copied", compositor.paste(), text)
    other_app(
        lambda: probe_text("get-system"),
        "game thread read after the game copied, then another app",
        "",
    )
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--display", choices=("wayland", "x11"), default="wayland")
    parser.add_argument("--keep-running", action="store_true")
    parser.add_argument("linux_compat", nargs="?", default=str(REPO))
    args = parser.parse_args()
    linux_compat = (
        None if args.linux_compat == "hub" else Path(args.linux_compat).resolve()
    )
    label = f"{'hub' if linux_compat is None else linux_compat.name}-{args.display}"

    if PID_FILE.exists():
        harness_error(f"a client of this test is already running ({PID_FILE})")
    compositor = Compositor(args.display)
    prepare(linux_compat)
    compositor.start()
    try:
        start(compositor)
        a = api()
        load_world(a)
        failures = run_scenarios(a, compositor, label)
    finally:
        if not args.keep_running:
            stop()
            compositor.stop()
    print(f"{label}: {'PASS' if not failures else f'FAIL ({failures})'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
