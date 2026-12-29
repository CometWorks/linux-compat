# Clipboard test

Checks that text copied in another application reaches the game, and that text
the game copies reaches other applications (SE-2169, DIS-0109).

LinuxCompat keeps SDL on its own thread. Before this fix (hub 1.0.39 and
earlier), a clipboard read from any other thread returned a cache that only the game's own copies updated, so
whatever another app had copied never arrived. Text boxes were not affected,
because their paste patches ask the SDL thread directly. Everything else was:
the `MyVRage.Platform.System.Clipboard` getter that game screens and plugins
read on the game thread, and EmptyKeys' `MyClipboardService.GetText` outside a
text box paste. Plugins that call `VRage.Platform.Windows.Forms.MyClipboardHelper`
directly failed outright: `GetClipboardText` with a `FileNotFoundException` for
`System.Windows.Forms`, `SetClipboard` with a `PlatformNotSupportedException`.

```bash
uv run --project ~/.claude/skills/se-remote python tests/clipboard/clipboard_test.py                 # this tree, Wayland
uv run --project ~/.claude/skills/se-remote python tests/clipboard/clipboard_test.py --display x11
uv run --project ~/.claude/skills/se-remote python tests/clipboard/clipboard_test.py hub             # the Pulsar Hub build
```

Exit 0 = pass, 1 = a scenario failed, 2 = the harness failed. Each scenario
prints a JSON line with what reached the game and what was expected.

## Scenarios

| Scenario | What it covers |
|---|---|
| Ctrl+V, multi-line text box (Custom Data) | the `PasteText` replacement of multi-line text boxes |
| Ctrl+V, single-line text box (chat) | the `PasteText` replacement of single-line text boxes |
| Ctrl+V from the keyboard, chat (Wayland only) | the same with real key events from the compositor, not Remote |
| `MyVRage.Platform.System.Clipboard` on the game thread | the getter game screens and plugins use |
| `MyClipboardHelper.GetClipboardText` / `SetClipboard` | the WinForms helper plugins call directly |
| other apps see what the game copied | the game's writes reach the desktop clipboard |
| game thread read after the game copied, then another app | the game's own copy does not shadow a newer one |

The game-thread scenarios go through `probe/`, a small dev folder plugin that
the test enables. Each update it answers a request file in the game's user data
folder (`clip-probe-request` → `clip-probe-result`).

## Results on sirius (Linux, 2026-12-02)

Game 1.211.018, Pulsar 2.4.3, linux-dependencies v1.0.47 and linux-native-wrappers v1.0.72 for the branch.

| Scenario | Hub 1.0.39, Wayland | Hub 1.0.39, X11 | Branch, Wayland | Branch, X11 |
|---|---|---|---|---|
| Ctrl+V, Custom Data | pass | pass | pass | pass |
| Ctrl+V, chat | pass | pass | pass | pass |
| Ctrl+V from the keyboard, chat | pass | n/a | pass | n/a |
| getter on the game thread | stale: an older copy | stale | pass | pass |
| the same, after another copy | stale | stale | pass | pass |
| `MyClipboardHelper.GetClipboardText` | `FileNotFoundException` | `FileNotFoundException` | pass | pass |
| `MyClipboardHelper.SetClipboard` | `PlatformNotSupportedException` | `PlatformNotSupportedException` | pass | pass |
| other apps see what the game copied | no | no | pass | pass |
| game thread read after the game copied, then another app | stale | stale | pass | pass |

## How it stays out of the way

Nothing shows on the desktop. `--display wayland` runs sway headless in Docker
(image built from `sway/`, socket under `TEST_ROOT/run`) on the first Mesa
render node (`RENDER_NODE` overrides it), with a virtual keyboard from `wtype` so the game window gets keyboard
focus, which Wayland requires before it hands a window the clipboard. The other
app is `wl-copy`/`wl-paste` in the container. `--display x11` runs weston
headless with Xwayland on Mesa EGL and uses `xclip` on that display. The
game's Vulkan can't present through an Xwayland on the NVIDIA EGL.

The client is an isolated Pulsar instance under `TEST_ROOT` (default
`~/.se-test/linux-compat-clipboard`): copied launcher, shared `NuGet` and
`Libraries`, its own game user data folder, client id (`CLIENT_ID`) and Remote
API port (`REMOTE_PORT`, default 24171), `-multiInstance --no-steam --headless`
with SDL pointed at the nested display. It stops only the process it started.
On a host without a Steam client, give the game's `Bin64` in `BIN64`.
Put a RAM guard in front of the launch with `LAUNCH_PREFIX`, for example the
workspace's `testing/parallel-test-work/run-test.sh se1 5.5 --`.

## What it needs

- Pulsar Interim in `PULSAR_SOURCE` (default `~/.config/Pulsar`), with its
  plugin sources and profiles in `Interim/`, or in `Legacy/` when there is no
  `Interim` folder, as Pulsar itself reads them
- the Remote plugin source in `REMOTE_REPO` (default `~/ws/se/se1/plugins/remote`)
  and the se-remote skill in `SE_REMOTE_DIR`
- Docker for Wayland; `weston` and `xclip` for X11
- this tree two levels below `linux-dependencies` and `linux-native-wrappers`,
  as for any dev folder build of the plugin
