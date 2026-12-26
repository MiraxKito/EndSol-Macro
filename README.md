<div align="center">

<img width="180" alt="EndSol Macro logo" src="assets/endsol-macro.svg">

# EndSol Macro

**A companion for Sol's RNG on Roblox, with Windows and Linux builds.**

Track biomes and auras, send Discord alerts, or set up routines for fishing, quests and crafting.

[Download the latest release](https://github.com/MiraxKito/EndSol-Macro/releases/latest) · [EndSol Discord](https://discord.gg/JxWAVRY8Xj) · [Report a bug](https://github.com/MiraxKito/EndSol-Macro/issues) · [Discussions](https://github.com/MiraxKito/EndSol-Macro/discussions)

</div>

![EndSol Macro desktop dashboard](https://github.com/user-attachments/assets/9a7b3cd3-d0e7-4c1d-82f5-fa56da0a7eb6)


EndSol started from [Noteab-Macro](https://github.com/xVapure/Noteab-Macro) by xVapure. Thanks to the original author and everyone who has sent in routes, calibrations or bug reports.

## Get started

1. Download **EndSolMacro.exe** from [GitHub Releases](https://github.com/MiraxKito/EndSol-Macro/releases/latest). The desktop app uses Microsoft Edge WebView2; if the runtime is missing, install [WebView2 Evergreen](https://developer.microsoft.com/microsoft-edge/webview2/).
2. Open Sol's RNG in Roblox Player and keep the game UI in **English** so text recognition can read it. The EndSol panel itself supports English and Russian.
3. In **Other Features**, set **Make Roblox instance on fullscreen** to match how you want the game to run. In **Macro Calibrations**, apply the corresponding **1920×1080 at 100% Windows scaling** preset: **Fullscreen**, or **Windowed** for a maximized window with the taskbar visible. For a different setup, calibrate the features you plan to use.
4. Enable one feature first so you can check its route and buttons before adding more. Press **F1** to start and **F2** to stop. Discord webhooks and a private server link are optional unless the feature you're setting up needs them.

**Using your own window size?** Stop the macro and open **Macro Calibrations**. Check **Current Roblox window**, then choose the feature under **Calibrate my features** and mark its controls in Roblox. **Check without clicking** can test Fish or the green Sell confirmation on the current frame. If Fish is missed at a smaller or larger size, mark the optional Fish button region around the entire button while keeping the click point inside. Save the result under **My calibration presets**. You can save just the shown groups and review changes before loading or importing a preset. Points are never moved or scaled automatically.

**Updating from 1.1.8?** Your saved points and regions stay as they are. Missing or empty entries get the built-in defaults. You only need to apply a preset when you want to replace your current calibrations.

### Linux

Download the Linux **AppImage** and matching **.sha256** file from the [v1.1.9 release](https://github.com/MiraxKito/EndSol-Macro/releases/tag/v1.1.9). The Linux build uses the same panel and catalog. Use an X11 session for actions such as fishing, quests, crafting and merchants. On Wayland, you can still open the panel, Sol’s Book and Sol’s Sim; live game input, screen capture, and visual calibration need X11.

Linux uses one running game session. The Windows account launcher, multiple-instance mode, clip hotkeys, and EXE updater are not included. See the [Linux setup and checks](ports/linux/README.md) before turning on game actions.

## What it does

| Feature | What to expect |
| --- | --- |
| **Biome and aura tracking** | Set rarity thresholds and Discord destinations. In **Auras**, mute mentions for specific names or leave them out of reports entirely. |
| **Fishing** | Runs a configured route to the fishing spot, handles the fishing loop and can visit Captain Flarg to sell. Reverse Fishing can start the session at the shop. Check your fishing and shop calibrations before enabling sales. |
| **Quests and minigames** | Processes Quest Board entries by preference and has separate routines for daily check-in and Memory Match. |
| **Merchants and items** | Set up merchant checks, potion or buff use, and other item actions from the panel. Enable only the actions you want. |
| **Crafting** | Set up potion crafting at Stella's Workshop, or add ingredients to selected gear, aura or item recipes at Jake's Workshop. Use a fixed station or a scheduled visit where supported. |
| **Custom Functions** | Record a route or an action. Disable a custom recording to go back to the built-in route for that feature, if there is one. |
| **Multiple Roblox windows** | Choose **Main + background windows** for one fully automated account, or **Open window profiles** to run up to three accounts in turn, including the main account. Each additional account has saved activity settings, calibration and statistics. Full fishing uses its own route, sales and item settings. Further windows receive Anti-AFK. |
| **Discord remote controls** | Optional owner-only controls for checking status and toggling features from Discord. Use `/set` to list supported settings and adjust their values. For queued actions, the bot updates its original private reply when the macro reports the result. |

**Status** shows what is running or waiting. Expand system details only when you need them, or open the log file from the panel. Themes live in **Panel Customization**. If you use the built-in account launcher, add an account from the panel with all Roblox Player windows closed, then join from a browser already signed into that account. In Open window profiles, enable the mode, launch the accounts and choose up to two additional profiles. Each saved profile starts with a copy of the main activity settings and can be edited separately, even after its window closes. Stop the cycle before editing profiles or adding accounts. Close an account before deleting its saved profile. Login sessions, shared route recordings, Discord destinations and application-level controls stay shared. With **Auto Reconnect** enabled, a selected saved account can return through the built-in launcher after a disconnect. Set its private server link or Own Server before starting; accounts without a saved session must be returned manually.

### Scheduled rejoin

In **Other Features → Game & Controls**, set Roblox to rejoin every 30 minutes to 12 hours, or once a day at a time you choose. A daily schedule follows the clock on the device running EndSol. Keep the macro running and configure a server to rejoin; the macro waits for a safe break rather than closing Roblox in the middle of an action.

### Sol's Book and Sol's Sim

**Sol's Book** is an in-panel reference for auras, biomes, items, gauntlets, achievements and NPCs. The main lists put what you can obtain now first, then past content, with admin entries separate. Recipes, effects and media are shown where the source provides them.

**Sol's Sim** is separate from the live game. Roll auras and try gear in Honest, or change luck and biomes in Sandbox. Started rolls can keep going while you use another panel tab. Nothing you earn here transfers to Roblox.

<details>
<summary>Sol's Book and Sol's Sim screenshots</summary>

![Sol's Book entry in EndSol Macro](https://github.com/user-attachments/assets/6955c8f1-9727-426c-b244-d1f49a6c9a50)
![Sol's Sim rolling interface](https://github.com/user-attachments/assets/38712b9d-7407-4389-a189-fb29d0ea2958)

</details>

## Simple Potion Crafting

1. Under **Macro Calibrations → Potion Crafting**, check the item tab, search, first result, **Open Recipe**, **Auto** button and its state region, **Add Everything**, **Cancel** and **Craft**. Select the fill of the Auto button when marking its state region.
2. In **Potion Crafting**, select **Simple**, enter the potion's in-game name and choose **Auto-add** or **Auto-add + Auto Craft**. Use **Check current state** with the correct panel open before starting.
3. Use **Full** to remain at the station or **Scheduled** to visit Stella for a set time. A custom route can be assigned to **Potion Crafting Station** under **Custom Functions**. Use **Recording** for a saved recipe instead of the Simple flow.
4. If the panel responds slowly, increase the pauses in **Crafting delays** rather than repeating clicks.

## If something doesn't line up

- Match the preset to your actual screen scaling and Roblox window mode. A maximized window is not the same as the game's fullscreen mode, and a calibration from another geometry can miss.
- If Roblox reconnects but stays on the game's landing screen, check the **Join Button in Sol's RNG** calibration. If Roblox never opens, check the reconnect message in the macro log.
- **Minimum Roblox graphics on reconnect** is optional under **Other Features**. Leave it off to keep Roblox graphics as they are.
- When reporting a problem, include the EndSol version, feature name, resolution, scaling, window mode and the relevant log lines. Remove private server links, Discord webhook URLs and bot tokens. Do not post your full `config.json`.
- **Music player:** Use the music button to open your collection or playlist. Drag the progress bar or focus it and use the arrow keys to seek. Autoplay follows the playlist switch.
- Share a working preset by exporting only the calibration in **Macro Calibrations** and attaching it to a [Calibration sharing discussion](https://github.com/MiraxKito/EndSol-Macro/discussions).

## Run or build from source

The Windows app uses Python 3.10, React and pywebview. Install Python and Node.js, then:

```bat
git clone https://github.com/MiraxKito/EndSol-Macro.git
cd EndSol-Macro
py -3.10 -m pip install -r requirements.txt
build_frontend.bat
Start.bat
```

To make the Windows EXE, run `build_windows_exe.bat` from the project root. Open `dist\EndSolMacro.exe` when it finishes. See [BUILD_EXE.md](BUILD_EXE.md) for signing and build requirements.

## Download safety and license

Use the repository's [Releases page](https://github.com/MiraxKito/EndSol-Macro/releases/latest), not reuploads. If Windows blocks the app, keep its security protections on and ask in the project Discord or GitHub Issues. EndSol is independent of Sol's Studio and Roblox. Before using automation, check the current Roblox and experience rules.

EndSol is free for personal, non-commercial use under [LICENSE.txt](LICENSE.txt). Third-party dependencies retain their own licenses. If you want to support development, here's the [Boosty page](https://boosty.to/eds_mirax/donate).
