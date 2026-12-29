# Screen resize test

Checks that dialogs keep a single set of controls when the game window changes
size (SE-2909).

The window manager can resize the game window at any time, and
`BackbufferResizeRequest` follows it with `MySandboxGame.SwitchSettings`. The
game then recreates the controls of every open screen. Screens clear their old
controls in `MyGuiScreenBase.RecreateControls`, but three dialogs override it
without calling it: the Message of the Day, Direct Connect and the server
password prompt. Before `ScreenRecreateControlsPatch`, every resize stacked
another copy of their controls on the old ones. The old multiline text keeps
its line layout from the old size, so the Message of the Day showed its text
twice, slightly shifted. A server shows that dialog, instead of the respawn
screen, to a player who joins while their character is still in the world, for
example after a reconnect.

On Windows the game window has a fixed size, and the video options can't be
opened over these dialogs, so this only happens on Linux.

```bash
uv run --with httpx python tests/screen-resize/screen_resize_test.py                  # this tree
uv run --with httpx python tests/screen-resize/screen_resize_test.py ../linux-compat-main
uv run --with httpx python tests/screen-resize/screen_resize_test.py hub              # the Pulsar Hub build
```

The test starts an isolated headless Pulsar client that renders, at 640x480.
On the main menu the probe plugin in `probe/` opens the three dialogs. Then it
switches the backbuffer to 640x544 and back to 640x480, the same call
`BackbufferResizeRequest` makes. After each step the test counts each dialog's
controls through the Remote plugin and takes a screenshot. Each dialog must
keep the controls it opened with.

Exit 0 = pass, 1 = a dialog's control count changed, 2 = the harness failed.
Screenshots and the game log go to `TEST_ROOT/<label>`. The docstring of
`screen_resize_test.py` lists the environment variables for ports, ids,
folders and the RAM guard.

## Results on msi (Linux, 2026-12-20)

Game 1.211.019, Pulsar Interim. `main` is 14faacb (1.0.44, the hub build) as a
dev folder, since that build is the control.

| Dialog | main: controls at 640x480, 640x544, 640x480 | branch |
|---|---|---|
| `MyGuiScreenServerConnect` | 6, 12, 18 | 6, 6, 6 |
| `MyGuiScreenServerPassword` | 4, 8, 12 | 4, 4, 4 |
| `MyGuiScreenMotD` | 2, 4, 6 | 2, 2, 2 |

The Message of the Day after both resizes, on main and on the branch:

![three copies of the text](before.png)
![one copy of the text](after.png)
