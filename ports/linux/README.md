# EndSol Macro 1.2.1 for Linux

This build runs the desktop panel and tracker. It does not install Roblox or manage accounts. The game must already work on your desktop and be signed in. Roblox [does not list Linux as a supported player platform](https://en.help.roblox.com/hc/en-us/articles/203312800-Computer-Hardware-Operating-System-Requirements). This adapter targets one local X11 window and [Sober's client logs](https://vinegarhq.org/Sober/Troubleshooting.html). A change in that client can affect recognition or controls.

## Get started

Download `EndSol-Macro-1.2.1-x86_64.AppImage` and its matching `.sha256` file from the [v1.2.1 release](https://github.com/MiraxKito/EndSol-Macro/releases/tag/v1.2.1), or obtain the two files from the build output. The AppImage bundles Python and Tesseract. Install GTK 3 and WebKitGTK 4.1 from your distribution if they aren't already available. On Debian/Ubuntu the package names are `gir1.2-gtk-3.0` and `gir1.2-webkit2-4.1`; distro and release names may vary. EndSol does not need administrator access.

From the download folder:

```sh
sha256sum -c EndSol-Macro-1.2.1-x86_64.AppImage.sha256
chmod +x EndSol-Macro-1.2.1-x86_64.AppImage
./EndSol-Macro-1.2.1-x86_64.AppImage
```

You can also mark it executable in the file manager and open it there. Use `--check` to validate the packaged panel and catalog without starting the game, or `--doctor` to check desktop libraries, OCR, display, game window and rejoin handler. The last two can be missing if you only want the Book or simulator.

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
| Windows-only features | Camera zoom on reconnect, the Windows account launcher, multi-instance controls and the EXE updater are not available. The Linux app is updated manually. |

Keep `${XDG_CONFIG_HOME:-$HOME/.config}/EndSolMacro` private. It contains the settings, logs, recordings, calibrations and optional Discord credentials. To update, close EndSol, then download the new AppImage and its matching checksum from the same release. Verify it and make it executable as above, then open the new file. Your existing profile is reused. Never send your profile folder with a bug report.

The desktop package has an offline check, not an end-to-end Roblox certification. Before leaving a session unattended, watch one item use, a complete route and a reconnect. If Start stays blocked, the Status tab shows what the panel is waiting for.

## From a source checkout

Use the regular frontend build. The separate mobile panel isn't part of this package.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
python3 -B ports/linux/package.py
```

This packages the source payload (not the AppImage). For a source run, use Python 3.10–3.13 and a virtual environment with GTK, WebKitGTK and Tesseract system packages available. Install `ports/linux/requirements.txt` into that environment and run `sh ports/linux/endsol` from the project root.
