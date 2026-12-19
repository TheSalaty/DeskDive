# GNOME control experiment for DeskDive 0.4

This optional stdio MCP companion runs in the local Wayland session. The Rust desktop backend and its capability flags stay unchanged. The UI is in German. Tested on x86-64 GNOME Shell 51.1 with a physical keyboard, relative mouse and two 4K monitors. It is an experiment for supervised use.

## Setup

Use a Wayland build of DeskDive at `~/.local/bin/deskdive` for observation outside a control session. At `~/.config/deskdive/observe.toml` use

```toml
[routing]
speech="disabled"
brain="disabled"
motor="direct"
verify="os"
```

Install the GNOME portal backend, PipeWire, GStreamer with pipewiresrc and appsink, Python 3, Pillow, PyGObject, GTK 4 and libportal with GI bindings. The active user must already have read access to the matching evdev nodes. Do not run as root or grant broad input permissions for this experiment.

Back up any existing files in `~/.local/lib/deskdive/` and the extension directory. Inspect the scripts and run `./install.sh` here to replace the six companion modules and install the Shell extension. Log out and back in if needed, then run `gnome-extensions enable deskdive-control@local`. Configure your local MCP client to start `/usr/bin/python3 -B /absolute/path/to/.local/lib/deskdive/bridge.py --t3` for T3 Code, or use `--claude` for Claude. These flags label the image preview. Only use with a trusted client. Remove the MCP configuration and disable the extension to deactivate.

## Supervised use

- Request `desktop_control_start` and grant one monitor, keyboard and pointer in GNOME. No control restore token is stored. The system grant allows real desktop input. The companion implements the extra checks itself.
- Review each image locally before sharing it. Check for private content. Each approved control image yields one ID for up to 60 seconds. Use `desktop_act` with that ID. A separate `desktop_observe` is needed for the next action.
- Inspect the target window, marker and action in the Shell bar. Hold physical Ctrl, click the green button, release both and stop moving. The action may move or click the pointer, scroll, send a listed key, or type up to 80 printable characters. Never enter secrets. Keyboard layout and application behavior may affect results.
- Move the mouse or press a key during execution to interrupt it. Esc pauses. Press Esc twice within 350 ms or use Stopp to end control. Call `desktop_control_stop` on completion. Idle grants expire after 120 seconds.
- Control uses a running PipeWire stream. The local preview gates sending an image to the model. The bar is briefly hidden during capture. Outside control, observation uses DeskDive and may restore a read-only monitor choice.

The guard reads evdev while control is active. It does not record typed text. It correlates physical Ctrl with mouse events, including a supported Glide forwarded pointer. This relies on trusted local software and devices. Touch input, intercepted events, focus changes within one window, misleading application content and races between checking and dispatching are limitations. Do not rely on this as isolation against a malicious local process. An interruption cannot undo input already sent.

## Tests

Run `/usr/bin/python3 -m unittest -v` here for offline checks. Run `/usr/bin/python3 hardware_test.py` only on a local supervised desktop. This separate harness checks a disposable GTK window owned by the test process. One explicit confirmation covers its fixed sequence of click, typing DeskDive 42, Home and scroll. Move the mouse as prompted, then press Esc twice. The MCP path requires separate approval per action.
