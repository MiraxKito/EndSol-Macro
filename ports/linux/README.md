# EndSol Macro 1.1.9 for Linux

This build runs the desktop panel and tracker. It does not install Roblox or manage accounts. The game must already work on your desktop and be signed in. Roblox [does not list Linux as a supported player platform](https://en.help.roblox.com/hc/en-us/articles/203312800-Computer-Hardware-Operating-System-Requirements). This adapter targets one local X11 window and [Sober's client logs](https://vinegarhq.org/Sober/Troubleshooting.html). A change in that client can affect recognition or controls.

## Get started

Use Python 3.10–3.13 and a local graphical session. On Debian 12 or Ubuntu 24.04, these are the system packages to look for in your package manager:

```sh
sudo apt install python3 python3-venv python3-tk python3-gi python3-gi-cairo \
  gir1.2-gtk-3.0 gir1.2-webkit2-4.1 tesseract-ocr tesseract-ocr-eng tesseract-ocr-jpn \
  gstreamer1.0-plugins-good gstreamer1.0-libav
```

Only your package manager needs permission to install system libraries. Don't run EndSol or pip with sudo. Don't give it access to raw input devices, administrator groups, browser data or Roblox credentials.

Download the Linux archive and its checksum from the same release. From that folder:

```sh
sha256sum -c EndSol-Macro-Linux.tar.gz.sha256
tar -xzf EndSol-Macro-Linux.tar.gz
cd EndSol-Macro-Linux
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r ports/linux/requirements.txt
./endsol --check
./endsol
```

`--check` tests the packaged panel files, Book data, simulator saves and Linux update guard with a temporary profile. It doesn't test live gameplay. `./endsol --doctor` reports the desktop libraries, OCR, display, game window and rejoin handler separately. The last two can be missing if you only want the Book or simulator.

## Before the first run

1. Use an X11 login session with an EWMH window manager, XTEST and X-Resource 1.2. Open one game window on the same display. Keep the game visible and select an English keyboard layout. No other game window should be open.
2. Enter your Roblox username in EndSol. Pick fullscreen or maximized windowed first, then check the points and regions under **Calibrations**. A Windows title bar and a Linux title bar aren't the same height. A route can adapt to a different viewport; a saved button is a fixed screen point.
3. Start with **F1** or **Start**. Stop with **F2** or **Stop**. If the panel reports a missing log, check whether the active session is writing to `~/.var/app/org.vinegarhq.Sober/data/sober/sober_logs/`. A newer log from a different account isn't a reason to keep clicking.
4. For reconnect, set a private Sol's RNG server link and verify that the desktop already opens Roblox links with Sober. EndSol does not change file associations. It asks the verified game window to close and waits for the old process to exit before reopening. A new log and an Equipped event must confirm the new session. If the launcher stays open, EndSol stops rather than opening a second game. Daily schedules use the device's local time.

## What's shared, what's different

| Area | Linux behavior |
| --- | --- |
| Panel, themes, Status, Fandom data, Sol's Book and Sol's Sim | Same desktop frontend and Python API. WebKitGTK and the installed media codecs handle playback. |
| Alerts, filters, webhooks, Discord controls | Same settings and queue. A screenshot requires the active, verified game window. One account only. |
| Fishing, sales, merchants, Memory Match, quests, crafting, routes, inventory and aura handling | Same tracker and calibration keys. X11 handles input, window focus and captures; Tesseract reads the screen. Check the game UI language, graphics and points after changing window managers. |
| Recording | F1/F2 are polled while the panel is open. The route recorder reads movement keys and mouse state only in the selected foreground game during recording. Very short wheel or key taps can be missed. Recording clips requires a separate Linux recorder and a shortcut that works in the game. |
| Wayland | Panel, Book and simulator only. EndSol does not control other windows or grab the desktop through a permission workaround. |
| Windows-only features | No Windows account launcher, multi-instance controls, Medal/Xbox integration, browser safe-mode API, PC shutdown command or EXE updater. The native Linux desktop is updated manually. |

Keep `${XDG_CONFIG_HOME:-$HOME/.config}/EndSolMacro` private. It contains the settings, logs, recordings, calibrations and optional Discord credentials. To update, unpack the new archive in a clean folder and repeat the environment setup. Your profile stays outside the install folder. Never send that folder with a bug report.

The desktop package has an offline check, not an end-to-end Roblox certification. Before leaving a session unattended, watch one item use, a complete route and a reconnect. If Start stays blocked, the Status tab shows what the panel is waiting for.

## From a source checkout

Use the regular frontend build. The separate mobile panel isn't part of this package.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
python3 -B ports/linux/package.py
```

The archive and checksum go to `dist/ports/`. For a source run, install the requirements as above at the project root and use `sh ports/linux/endsol`.
