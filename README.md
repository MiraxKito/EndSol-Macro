<div align="center">

<p align="center"><img width="400" height="400" alt="endsol-macro" src="https://github.com/user-attachments/assets/f178a686-26c4-4e6b-a310-c285e7f1860c" /></p>

# EndSol Macro

**All-in-one automation panel for Sol's RNG (Roblox)**

Biome tracking · Discord webhooks · Sol's Book wiki (incl. Achievements) · Sol's Sim sandbox · Memory Match · Quest Board · Fishing · Potion Crafting · Multi-instance main/secondary windows

[Download](https://github.com/MiraxKito/EndSol-Macro/releases/latest) · [EndSol Discord](https://discord.gg/JxWAVRY8Xj) · [GitHub Issues](https://github.com/MiraxKito/EndSol-Macro/issues) · [Discussions](https://github.com/MiraxKito/EndSol-Macro/discussions)

<p align="center"><img width="971" height="513" alt="image" src="https://github.com/user-attachments/assets/5c362477-af4e-4aea-9d40-704cb3380ad0" /></p>

</div>

> Based on [Noteab-Macro](https://github.com/xVapure/Noteab-Macro) by xVapure — thanks to the original author. EndSol Macro is an independent continuation with its own feature set.

---

## ✨ Features

**Tracking & alerts**
- **Biome detection** — reads Roblox logs in real time and announces every biome with rich, fully customizable Discord webhooks: titles, colors, thumbnails, pings.
- **Aura webhooks** — rarity-aware announcements with configurable ping thresholds.
- **Daily stats webhook** — statistics are kept per day (auras, biomes, Memory Match pairs, fish, macro runtime) in a local JSON file, so they survive restarts, and one Discord summary is sent after each daily reset (00:00 UTC).

**Automation**
- **Memory Match** — auto-plays the Memory Match minigame: reveals tiles, remembers items and quantities as images (no OCR for tiles, including white/gray items), prioritizes high-value rewards, and verifies every pair.
- **Quest Board** — accepts or dismisses quests according to your preferences, tolerant to OCR noise.
- **Fishing** — fully automatic fishing with selling, merchant runs and failsafes.
- **Auto Jake Craft** — stand near Jake with his workshop closed for Full busy mode. Scheduled mode walks to Jake, adds ingredients, and returns to spawn. It supports a custom route.
- **Daily Check-In** — claims the Sol's RNG daily check-in automatically right after the reset (00:00 UTC).
- **Custom paths** — record your own walk routes (fishing spot, obby, egg routes, Memory Match, Quest Board, crafting station); playback compensates for the walk-speed mode automatically.
- **Potion Crafting** — rebuilt for the new (Eon 1-23) crafting UI: Simple mode drives the Auto button safely (state is detected and switched with verification) and clicks Add Everything + Craft; Full-time or Partial occupancy (the macro walks to the station on a schedule, crafts for the set duration, then resets back to spawn). Recording mode stays as a fallback.
- **Multiple-Instances** — one panel, many Roblox windows:
  - **built-in launcher** — add your accounts once (sessions are stored encrypted with Windows DPAPI, this PC only), then launch each client with one click: it signs into its own account automatically and joins the private server link from the Webhook page — no external multi-instance tools needed, works alongside Bloxstrap;
  - pick a **main window** — the full macro (detector, fishing, quests, Memory Match, merchant, actions) runs on it, and the detector reads the main window's *own* log;
  - **secondary windows** receive ordered Anti-AFK jumps plus per-window biome/aura/disconnect alerts from their own logs;
  - reconnect/failsafe closes only the main window's process — secondary windows always survive;
  - close any running client right from the panel's process list (graceful close, force-kill fallback, main window protected while the macro runs), and the mode can be toggled off while a single client is still running.

**Sol's Book — built-in wiki 📖**
- Browse **Auras, Biomes, Items, Gauntlets, Achievements and NPCs** databases synced from the Sol's RNG Fandom Wiki: rarity, obtainment, crafting recipes, effects, descriptions, rewards, NPC profiles and dialogue.
- **Media tab** per entry — labeled media galleries (artwork, in-game previews, cutscene videos, opening cutscenes) with captions, keyboard navigation and fullscreen view, plus theme music on a custom player. Everything plays from a local cache (works offline after the first view) and can be saved to disk.
<p align="center"><img width="1920" height="1019" alt="image" src="https://github.com/user-attachments/assets/1dfa2be2-1725-4efc-a2b4-c9ad8620442c" /></p>

**Sol's Sim — sandbox minigame 🎲**
- A sandbox of Sol's RNG inside the panel: roll auras on the real in-game odds (1 in N ÷ luck, the rarest hit wins, luck-exempt auras ignore luck), simulated biome spawns with a day/night clock, and gauntlet boosts taken straight from the wiki values.
- **Honest mode** (gauntlets only) or **Sandbox cheats** — roll speed ×2/×3/×5, luck slider, forced biome spawns; the in-game style Roll button shows the roll cooldown.
- **Radiant Forest** — track the Seven Radiant Moons and unlock the Remember roll for Tomorrow.
- Stats are stored locally and can be reset; drop alerts appear as in-panel banners with an optional Discord embed (no pings, no Windows notifications).
<p align="center"><img width="1920" height="1017" alt="image" src="https://github.com/user-attachments/assets/b42f4551-bd6e-4024-bbdc-95374d6fbb06" /></p>

**Panel**
- Desktop app built with **pywebview + React**: EN/RU localization, theming, panel customization, live logs and diagnostics.
- **Remote control** — Discord bot integration: check status and control the macro from your phone.
- **Status page** — feature schedule, per-module states and runtime diagnostics.

- **Window mode** — presets use their saved Fullscreen or Windowed mode. For custom calibrations, **Make Roblox instance on fullscreen** on uses fullscreen and off uses a maximized window. The macro checks the mode on start, reconnect and focus, and warns if the window geometry differs from the saved coordinates.

## Installation

Windows 10 and Windows 11 desktop builds use Microsoft Edge WebView2. If the runtime is missing, install [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/).

### Ready EXE (recommended)

1. Download `EndSolMacro.exe` from the [Releases](https://github.com/MiraxKito/EndSol-Macro/releases/latest) page.
2. Run it — everything is packed into one file. User data lives in `%LOCALAPPDATA%\EndSolMacro`.
3. Follow the in-panel instructions:
   - set up your Discord webhook and private server link,
   - choose the 1920×1080, 100% Fullscreen or Windowed calibration preset, or calibrate for your setup,
   - press **F1** to start (or **F2** to stop).

### From source

Requires **Python 3.10** and **Node.js**:

```bat
git clone https://github.com/MiraxKito/EndSol-Macro.git
cd EndSol-Macro
build_windows_exe.bat   :: creates .venv, installs deps, builds frontend + EXE
```

To just run from source without building the EXE:

```bat
build_frontend.bat      :: once, builds frontend/dist
Start.bat
```

See [BUILD_EXE.md](BUILD_EXE.md) for build details.

## ⚠️ Important notes

- Windows OCR is used to read game text — run Windows in your display language and keep the game in **English**.
- The built-in presets are for **1920×1080, 100% scaling**. Choose **Windowed** for a maximized Roblox window with the Windows taskbar visible.
- Use an imported calibration only with the same window geometry and display scaling. To troubleshoot reconnect, verify the Start button on the game's landing screen in that mode.
- Use of automation may violate Roblox ToS — use at your own risk on your own account.
- Never share your `config.json`: it contains your Discord webhook URL and bot token.

## Simple Potion Crafting

1. In **Macro Calibrations → Potion Crafting**, set the Items tab, search field, first result, Auto button, Auto Button State Region, recipe, Add Everything, confirmation Cancel, and Craft points. Drag the Auto region over the button fill.
2. Open **Potion Crafting**, turn on **Simple crafting mode**, and enter the potion’s in-game name. Pick **Auto-add** or **Auto-add + Auto Craft**. Use **Check current state** with the crafting panel open to verify the Auto calibration.
3. Use **Full** to craft continuously at the station. Use **Scheduled** to walk to Stella, craft for the configured duration, and reset to spawn. To use your own route, assign it to **Potion Crafting Station** in Custom Functions.
4. Enable **Auto Craft** and start the macro. Optional **Potion Switching** uses potion names in Simple mode and saved recipes in Recording mode.

Open **Crafting delays** to tune the pauses after Add, Cancel, and Craft. New configs start at 0.9 seconds after Add or Cancel and 3.5 seconds after Craft. If the crafting window reacts slowly, try 1.2–1.5 seconds and 4–5 seconds respectively.

## 🤝 Community calibrations

Running a non-standard setup (different resolution, scaling, or window mode)? Share your working calibration so others can use it: open [Discussions](https://github.com/MiraxKito/EndSol-Macro/discussions), pick the **Calibration sharing** template, and attach the JSON exported from *Macro Calibrations → Export*. Verified presets are added to the built-in calibration picker, where everyone can load them with one click.

## ✔ Safety

Download the EXE from the official GitHub Releases page. Before running a signed build, open **Properties → Digital Signatures** and verify the publisher. An unsigned build can be blocked by Windows 11 Smart App Control. Microsoft Defender SmartScreen can also warn about a new signed build while it establishes reputation. If Windows blocks the download or launch, keep protection enabled and use a release with a verified publisher. [Smart App Control](https://learn.microsoft.com/en-us/windows/apps/develop/smart-app-control/overview) · [SmartScreen reputation](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation)

## 💜 Support

EndSol Macro is free and will stay free. Support development through [Boosty](https://boosty.to/eds_mirax/donate) or [send Robux to @ictorma1](https://www.roblox.com/users/500242633/profile) with Roblox Plus.

## 📄 License

Free for personal, non-commercial use. See [LICENSE.txt](LICENSE.txt) — redistribution, republishing as your own, or commercial use is not allowed without permission. Third-party dependencies keep their own licenses.
