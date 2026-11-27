# Godot plugin

Create and edit Godot projects, scenes, nodes and resources. Run GDScript and shaders, import assets, animate characters, render frames, debug and export. The api tool reads the installed engine API. Use execute for engine operations without a dedicated tool. Editor mode requires the bundled project addon and supports unsaved scenes.

## Requirements

Python 3.9 or newer and Godot 4 with GDScript. Set GODOT_BIN or put godot on PATH. Tested on macOS with Godot 4.7.2. Linux uses the POSIX process and locking APIs but has not been tested. Windows process handling is included but untested. C# compilation requires a .NET engine edition. Native scripts run with the permissions of the engine process.

## Install

```sh
codex plugin marketplace add fashionwonderland/godot-codex-plugin
codex plugin add godot@wonderland-godot
```

Open a new local chat and select the plugin. Ask it to inspect a selected project or render a scene.

## Verification and updates

Run `python3 -BI godot/check.py` from the repository root. Add `--graphics` to exercise the editor, animation, physics, glTF import and GPU rendering. The server checks stable GitHub Releases (or stable version tags when there is no release) weekly while running. To install a newer release, refresh the Git marketplace with `codex plugin marketplace upgrade wonderland-godot` and run the plugin add command again.
