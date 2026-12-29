import { useT } from "../i18n";

export default function NoticePage() {
  const t = useT();
  return <>
    <div className="page-header">
      <h2>{t("Notice")}</h2>
      <p>
        {t("Current EndSol Macro changes")} ·{" "}
        <a href="https://github.com/MiraxKito/EndSol-Macro" target="_blank" rel="noreferrer" style={{ color: "var(--accent)" }}>
          GitHub Repo
        </a>
      </p>
    </div>
    <div className="card" data-no-i18n>
      <div className="card-header"><div><h3>v1.2.2 - Recovery, festive auras and settings</h3><p>More reliable recovery and fishing, current festive content, and easier account and aura settings.</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Sol's Book and Sol's Sim:</b> the current Christmas auras, Aurora biome and Pole Light Catalyst are available.</li>
        <li>Manage Force Ping, Never Ping, Never Report and Force Record in separate lists with aura suggestions.</li>
        <li>Account removal now asks for confirmation. Full Local Data Reset is available under Profiles &amp; Backup.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Reconnect:</b> EndSol gives Roblox time to finish joining after sleep or a network interruption. It also handles a late Play menu or automatic start. Status shows when Roblox has opened and the game is still loading.</li>
        <li><b>Fishing:</b> improved recognition of faint Fish labels and removed a redundant check before the next cast. An unreadable screen no longer counts as a catch. Fishing waits for rejoin to finish before restarting.</li>
        <li><b>Fish sales:</b> interrupted sales keep track of selections already submitted. If the confirmation button stops appearing, the log shows how many selections were submitted.</li>
        <li><b>Multi-instance:</b> the selected mode is retained when starting the macro or saving settings. Improved checks before launching additional accounts on Windows.</li>
        <li>Aura notifications no longer include the biome where the aura appeared.</li>
      </ul></div>
    </div>
    <div className="card" data-no-i18n>
      <div className="card-header"><div><h3>v1.2.1 — Fishing and session controls</h3><p>More ways to manage your accounts, keep fishing and choose a preset that fits your window.</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Full multi-instance mode (Experimental)</b> is in testing. You can choose up to two additional accounts to take turns with your main account. Each saved profile has its own settings, calibration, activity and alert options. Profiles remain available after closing Roblox; other windows receive Anti-AFK.</li>
        <li>Set up additional accounts using the familiar settings pages. Full fishing includes the route to the spot, sales and configured item actions.</li>
        <li>Schedule aura and inventory screenshots for each account. Screenshots are taken during that account’s active turn. Recorder shortcuts and remote control stay shared with the main panel.</li>
        <li>Saved accounts selected for full multi-instance mode can reconnect through the launcher with Auto Reconnect enabled. Other accounts continue while a disconnected account waits to return.</li>
        <li>Rare biome actions take priority across accounts. EndSol completes the current safe action, then uses the configured buffs on the main account and selected profiles in order.</li>
        <li><b>Biome Selector</b> uses one selected Drive if a biome change is still needed after Strange Controller and Biome Randomizer. It also works between catches.</li>
        <li><b>Scheduled App Restart:</b> restart EndSol and resume the cycle without closing Roblox.</li>
        <li>Panel sound feedback, enabled by default, with independent volume and a preview in Panel Customization.</li>
        <li><b>Remote Control:</b> change more merchant, fishing, Eden, daily quest and restart settings through Discord.</li>
        <li>Choose between two 1920×1080 windowed presets at 100% display scale, depending on the height of your Roblox window.</li>
        <li>Memory Match has separate calibration points for closing the starting prompt and finished match. Quest Board only needs the right-arrow calibration.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Fishing:</b> restored the original reeling sequence. Fish is recognised by its text. Other actions and remote commands that use the game wait until the catch window has closed or before the next cast.</li>
        <li><b>Merchants:</b> repeated visits during cooldown now close the dialogue. Merchant Leave can be calibrated separately, and shop alerts show the selected stock before purchasing. Mari recognises more item names, including Fortune Spoid I-III. Rin alerts are more reliable, and shops have more time to open before items are selected.</li>
        <li><b>Items:</b> restored quick name entry and improved recognition of names with apostrophes, including Stella's Candle.</li>
        <li><b>Reconnect:</b> scheduled and Discord rejoins use the same flow. Auto Reconnect allows a returning Player to finish loading, leaves other accounts open and shows when it is waiting for Roblox. Camera zoom-out takes place after the game loads.</li>
        <li><b>Daily Quests:</b> the bot allows time for the selected quest to change before rerolling and sends an updated screenshot without spending a second reroll.</li>
        <li><b>Memory Match:</b> interrupted rounds can resume on the same window, keeping the cards already seen. Matching now compares item artwork and quantity separately. Quest Board dismisses unreadable quests and avoids repeating actions on the same slot.</li>
        <li><b>Crafting:</b> improved opening Jake's workshop before crafting.</li>
        <li><b>Sol's Sim:</b> restored the wide biome view, fixed the Roll button size and improved rare biome effects.</li>
      </ul></div>
    </div>
    <div className="card" data-no-i18n>
      <div className="card-header"><div><h3>v1.2.0 — New Year, Sol’s Book and reconnects</h3><p>A winter panel, the classic Sol's Book layout, and better recovery when Roblox is slow to start.</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>New Year</b> dresses the panel in winter colours and snow. Turn it off under Macro Theme → Event themes.</li>
        <li><b>Auto Reconnect</b> lets you set how long to wait for the game to load after each relaunch.</li>
        <li>Open the current Roblox log from Status on Windows.</li>
        <li>Choose <b>Daily Quests</b> in <b>/screenshot</b> to see your list at any time without rerolling or changing the automatic schedule.</li>
        <li>On Windows, Remote Control can take screenshots, equip an aura or use an item without starting the cycle. Stop the cycle and use <b>/restart_app confirm:True</b> to reopen EndSol without closing Roblox.</li>
        <li><b>Sol’s Book</b> now lists ingredients and quantities for craftable auras.</li>
        <li>On Windows, you can preview a support report before saving it and choose a small camera zoom-out after rejoining.</li>
        <li>Idle Mode can wait for a pause in typing or mouse activity before Anti-AFK switches windows.</li>
        <li>Optional faster merchant alerts on Windows help you spot arrivals sooner.</li>
        <li>EndSol Activity can send a silent quota signal to your first enabled Discord webhook. Turn it on under Other Features.</li>
      </ul></div>
      <div className="changelog-item"><h4>✨ Changes</h4><ul>
        <li><b>Sol's Book</b> brings back the classic archive layout.</li>
        <li>Choose a recorded recipe or simple crafting by name under Auto Craft.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Sol’s Sim</b> shows aura names in their rarity colours again. Day, night and biome names are easier to tell apart.</li>
        <li>Multi-instance keeps the same main account when Roblox reconnects or its window closes. A secondary window never takes over.</li>
        <li>If Roblox takes too long to start, EndSol pauses automatic launches and resumes when you enter the game. You can still press Stop.</li>
        <li>Slow Discord deliveries no longer delay every channel. Pending remote actions are cancelled when you stop the macro.</li>
        <li>Merchant alerts show the shop when EndSol can confirm its stock. Mari checks all five slots and skips unclear item names.</li>
        <li>Jester Exchange runs after shopping even when there is nothing to buy.</li>
        <li>Aura Storage closes Roblox chat before opening, so chat can't block the search or a screenshot.</li>
        <li>The stop summary now counts tracked runtime over a rolling 24 hours. Full fishing adds each confirmed catch to Daily Stats, even if you sell the fish.</li>
        <li>Remote Control checks that the chosen quest changed before sending the updated list. It won’t spend a second reroll if the result is unclear.</li>
        <li>Sol's Book loads the selected picture before the rest of the gallery.</li>
      </ul></div>
    </div>
    <div className="card">
      <div className="card-header"><div><h3>v1.1.9 — Scheduled rejoins, Sol's Sim and alerts</h3><p>Set when Roblox rejoins, try more builds in Sol's Sim, and choose which aura alerts reach Discord.</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Scheduled rejoin:</b> pick an interval or a daily time in Other Features &gt; Game &amp; Controls. EndSol waits for a break in the current action.</li>
        <li><b>Aura exclusions:</b> mute the ping or skip the Discord report for selected auras. Type a name to get suggestions, then separate entries with commas.</li>
        <li><b>Fishing on the spot:</b> walk to the fishing spot yourself, then let EndSol cast and reel without routes, sales or alerts.</li>
        <li><b>Discord Remote on Windows:</b> <code>/shutdown_pc</code> requests a normal shutdown with 20 seconds to cancel.</li>
        <li><b>Sol's Sim:</b> try more gear, potions and runes, set a target, and check the odds. A session can keep rolling while you open another tab.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Fishing:</b> EndSol always attempts to close the catch window before the next cast.</li>
        <li><b>Reconnect:</b> the macro waits until you're back in the game and keeps the fishing sale threshold you set.</li>
        <li><b>Daily Check-In:</b> once the reward is collected, EndSol remembers it and does not retry that day.</li>
        <li><b>Discord controls:</b> queued commands report the result, including when a command could not run.</li>
      </ul></div>
      <div className="changelog-item"><h4>✨ Improvements</h4><ul>
        <li><b>Sol's Book:</b> available entries come first, with older and admin entries in separate groups. Biome Rolls lists auras you can still roll there.</li>
        <li><b>Session summary:</b> see which biomes and merchants you found and how many times each appeared.</li>
        <li><b>Panel and webhooks:</b> clearer customization, a separate preview, and fewer settings in the way while the main feature is off.</li>
        <li><b>Status:</b> see what is running or waiting. Open system details and logs when you need them.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.8-hotfix — Daily quests and settings</h3></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Daily quests while fishing</b> — Enable Auto claim daily quests and the macro will wait for a catch or sale before collecting rewards, then resume fishing.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Discord webhooks</b> — New URL fields stay open so you can add multiple destinations.</li>
        <li><b>Settings</b> — Refreshing the panel no longer clears unfinished webhook designs, potion names or calibration preset selections. Custom items and calibration edits save in order with other changes.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.8 — Fishing, reconnects and panel updates</h3><p>Changes to fish sales, recorded routes and the settings panel.</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Minimum graphics on reconnect:</b> optional in Other Features. It waits for the game to load before changing Roblox graphics and is off by default.</li>
        <li><b>Detailed logs:</b> turn this on in Other Features &gt; System for more detail about fishing, fish sales and reconnects. It's off by default.</li>
        <li><b>Midnight:</b> the default theme for new settings. Existing themes are kept.</li>
        <li><b>Discord controls:</b> more switches in /toggle. Use /set to check or change Jake's interval, the idle timeout, and fishing playback speed. For queued actions, the bot updates its original private reply with the result.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Reconnect:</b> waits for an in-progress launch instead of sending duplicate requests. If the game says it will start automatically, the macro gives it time to finish. A stalled supported launcher gets one recovery attempt before the macro stops with a reason.</li>
        <li><b>Window mode:</b> the macro checks fullscreen or maximized windowed before using saved points. If it cannot set the window mode after reconnecting, it switches to Idle Mode and reports why.</li>
        <li><b>Fishing:</b> if the catch window stays open, the macro gives it a moment, then retries the close button before repeating the route. Once Fish is back, it casts again.</li>
        <li><b>Fish sales:</b> the macro no longer relies on reading the word Sell before moving on to the next fish.</li>
        <li><b>Recorded routes:</b> improved jump timing on fishing routes. The cursor also moves to its recorded position before a click or drag.</li>
        <li><b>Stop:</b> actions no longer enter a stopped queue.</li>
      </ul></div>
      <div className="changelog-item"><h4>✨ Improvements</h4><ul>
        <li><b>Other Features:</b> jump straight to System, Panel &amp; media, Game &amp; controls or Profiles &amp; backup.</li>
        <li><b>Status:</b> see the last 50 log lines while the tab is open, or choose Open log file for the full session.</li>
        <li><b>Music player:</b> clearer track info, a themed autoplay switch, and a seek bar you can use with a mouse or keyboard.</li>
        <li><b>Multiple-Instances:</b> see the main and background windows at a glance. Linked accounts have separate monitoring history; macro routines still run on the main window.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.7 — Auto Jake Craft</h3><p>Smoother fish sales, more reliable reconnects, and fixes for rare biome alerts</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Auto Jake Craft:</b> repeats a workshop recipe while the game is free or adds ingredients on a schedule. Includes gear, auras, and items such as Condensed Memory.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Fishing:</b> improved fish sale confirmation and recovery when the sale cannot complete.</li>
        <li><b>Keyboard layout:</b> the macro keeps running if Windows cannot confirm the active layout.</li>
        <li><b>Reconnect and calibrations:</b> improved the Roblox window and Start button checks. Saved points stay where they were set.</li>
        <li><b>Rare biome alerts:</b> improved delivery with custom webhook settings.</li>
        <li><b>Sol's Book and aura alerts:</b> updated the catalog, fixed NPC tables and removed repeated obtainment text.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.6-hotfix - OCR and functions polishing</h3><p>EndSol Macro Discord server is here. Join to get faster answers and update notifications</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li>The header links to the EndSol Discord community.</li>
        <li><b>Reverse Fishing:</b> visit the fish shop before the first catch of a session.</li>
        <li><b>Webhooks:</b> pause destinations without deleting them, add several Discord ping IDs, and show Join Server only for rare biomes where needed.</li>
        <li><b>Potion Crafting:</b> adjust Simple mode's crafting delays from the panel.</li>
        <li><b>Calibrations:</b> added a 1920×1080, 100% Windowed preset for a maximized Roblox window.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Fishing:</b> checks the bar calibration before casting and waits for the catch result to clear before restarting the route.</li>
        <li><b>Fish selling:</b> stop trying to sell when the shop shows no confirmation and return to fishing.</li>
        <li><b>Quest Board:</b> close the board if the next slot shows the same quest.</li>
        <li><b>Keyboard layout:</b> fishing waits for English input without repeatedly toggling Shift Lock. The macro checks the layout before using a Merchant Teleporter.</li>
        <li><b>Chat:</b> merchant and Eden checks both select Here before reading messages.</li>
        <li><b>Merchant logs:</b> routine chat scans no longer fill the session log.</li>
        <li><b>Idle Mode:</b> automatic game actions pause while Idle Mode is on.</li>
        <li><b>Roblox window:</b> Windowed calibrations maximize the main window after reconnect. Fullscreen follows the auto-fullscreen setting.</li>
        <li><b>Config recovery:</b> recover settings and counters from the last working config after a damaged save.</li>
        <li><b>Calibrations:</b> updated the default Memory Match and chat points and fixed saving custom points.</li>
        <li><b>Custom Functions:</b> short steps and held keys play back more accurately, including on the Eden route.</li>
        <li><b>Concerts:</b> Monstruo appears once in the biome data.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.6 — Fishing, merchant shops and Custom Functions</h3></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Custom Functions:</b> record keyboard and optional mouse actions, disable saved overrides, and set the order of scheduled recordings. Fishing can run opted-in recordings after a completed sale.</li>
        <li><b>Fishing:</b> Stop reels in the line while waiting for a bite. Auto Reconnect can rejoin after two routes fail to start fishing.</li>
        <li><b>Music player:</b> drag tracks to reorder Starred and the Playlist independently.</li>
        <li><b>Sol's Book:</b> added Aftermath videos and NPC portraits, and made the media cache limit adjustable in Other Features.</li>
        <li><b>Sol's Sim:</b> see the game clock below the biome name. The Seven Radiant Moons light up as you roll their auras.</li>
        <li><b>Concerts:</b> track Ado concerts in Stats and configure Discord alerts and Auto Pop for each one. The macro can pick up newly published biomes from the wiki while it runs.</li>
        <li><b>Panel:</b> Ado’s Takeover adds blue ribbons and a rose. Choose lighter or static effects on slower devices.</li>
        <li><b>Support:</b> the Donations page links to the developer's Roblox profile for Robux transfers.</li>
      </ul></div>
      <div className="changelog-item"><h4>⚙️ Changed</h4><ul>
        <li><b>Routes:</b> updated the default paths for fishing, Memory Match and Stella, plus the default Memory Match calibrations.</li>
        <li><b>Fishing settings:</b> the merchant options explain which one sends alerts and which buys items.</li>
        <li><b>Remote Control:</b> <code>/logs</code> returns 30 lines by default.</li>
        <li><b>Keyboard layout:</b> the macro checks that Roblox switches to English before running a fishing route.</li>
        <li><b>Music player:</b> the add button in Sol's Book is hidden for tracks already in the player.</li>
        <li><b>Sol's Book and webhooks:</b> refreshed aura and biome data.</li>
        <li><b>Sol's Sim:</b> Halloween biomes and auras have left the roll pool.</li>
        <li><b>Panel:</b> settings search covers more options.</li>
        <li><b>Calibrations:</b> the latest backup replaces the previous one.</li>
        <li><b>Daily Check-In:</b> the setting shows its toggle and description.</li>
        <li><b>Logs:</b> successful Anti-AFK jumps are silent.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Fishing:</b> queued actions wait for a closed catch result or a completed sale.</li>
        <li><b>Merchant Teleporter:</b> waits for the dialogue and the shop before scanning stock, then sends a screenshot of the open shop. Jester Exchange recognizes item names alongside prices.</li>
        <li><b>Merchant chat alerts:</b> the macro selects the Here tab and skips repeat announcements.</li>
        <li><b>Memory Match:</b> the start prompt is recognized. The solver explores fresh tiles and revisits a tile only when it finds a match. Cooldown prompts close before the next action, and active matches stay open.</li>
        <li><b>Potion crafting:</b> scheduled crafting returns the character to spawn before other actions begin.</li>
        <li><b>Biome actions:</b> configured resets and potions wait for the current operation to finish. Fishing resumes with a fresh route.</li>
        <li><b>Discord alerts:</b> biome alerts send in order, avoid duplicates on slow connections, and can still arrive when Discord rejects an attachment.</li>
        <li><b>Remote Control:</b> commands wait for a safe point during fishing. Fullscreen screenshots keep fishing at the same spot.</li>
        <li><b>Connection recovery:</b> failed offline rejoins retry with longer delays to avoid repeated client restarts.</li>
        <li><b>Music player:</b> seeking and pause work in cached tracks.</li>
        <li><b>Sol's Book:</b> images load independently of videos.</li>
        <li><b>Panel:</b> the theme picker fits the header.</li>
        <li><b>Logs:</b> biome changes are logged once.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.4 — Connection status, a calmer offline wait, cleaner wiki pages</h3><p>The panel shows whether the internet is alive, the macro waits out an outage instead of shutting down, and the wiki reads like the wiki</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Connection status on the Status page:</b> online/offline, TCP latency and web/API latency.</li>
        <li><b>Event theme switch:</b> a toggle in the Macro Theme menu turns the seasonal overlay on or off without touching the colour preset.</li>
        <li><b>NPC pages in Sol's Book:</b> profile, quests, stock and dialogue are shown as text, lists and tables instead of raw wiki markup.</li>
        <li><b>Aura announcements say how the aura is obtained:</b> next to the biome, each announcement shows the obtainment method and a short description.</li>
      </ul></div>
      <div className="changelog-item"><h4>⚙️ Changed</h4><ul>
        <li><b>An outage no longer stops the macro:</b> it stays started and waits for the line, Start does nothing while it waits, and Stop (or F2) cancels the wait.</li>
        <li><b>Discord hears about an outage when it is over:</b> the "internet is back" message carries the outage window and how long the line was gone.</li>
        <li><b>The panel waits for the backend:</b> a full loading screen stays up until the macro is actually ready.</li>
        <li><b>A slow connection no longer delays the start:</b> the wiki refresh happens after the panel is up, and the Discord "macro started" message never holds the first cycle.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Wiki data refreshed:</b> auras, biomes, items, gauntlets, achievements and NPCs come from the current wiki.</li>
        <li><b>Custom Paths list one Memory Match entry:</b> the VIP and non-VIP variants were two halves of the same recording; the recorder already adapts the walk timing, so old assignments keep working under the single entry.</li>
        <li><b>Achievements ship with the EXE:</b> the badge list is bundled, so the tab is not empty on a fresh install without internet.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.3 — Auras the game names differently, correct rare biome messages, a calmer Sim</h3><p>True Jade and friends are finally detected, the rare biome messages carry the real numbers, and the simulator's animations no longer jump</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Remote Control lists its switches:</b> <code>/toggle</code> without a name now prints every feature with its description and whether it is on, so nothing has to be guessed. The panel shows the same list.</li>
        <li><b>Halloween theming added.🎃</b></li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Auras the game names differently are found now:</b> True Jade and the other auras the game logs in its own order were never announced — they are now, and their names are written the way the game writes them.</li>
        <li><b>The rare biome messages have the right numbers:</b> the Singularity message now names the aura that actually ends the biome, and the aura counts match the game.</li>
        <li><b>The macro does not stay blocked after a network problem:</b> if the internet drops while the macro is running, it parks itself and starts again by itself when the connection is back — and every feature (fishing included) works again instead of staying locked.</li>
        <li><b>A game that stopped at the Home screen is noticed:</b> if the client comes back from a connection problem without joining, the macro reconnects instead of clicking into the menu.</li>
        <li><b>Offline recovery really restarts the game:</b> when the internet returns, the macro closes the old game window, opens a fresh one and resumes only after the game is actually in.</li>
        <li><b>Multiple Instances stay independent:</b> a reconnect or failsafe closes only the main window, other accounts keep running.</li>
        <li><b>Multiple Instances keep the accounts apart:</b> a window is recognized by the Roblox account id now that the game no longer writes player names to its logs, and main-window actions never land in another account's window.</li>
        <li><b>Cleaner logs and lighter background work:</b> every log line now has a time, the log file no longer grows without limit, and repeated background checks run less often.</li>
        <li><b>Only a real game entry counts as a rejoin:</b> the macro waits for the game's in-game status, nothing else; if the Start screen does not become the game within three minutes, it checks the connection and reopens the game instead of clicking forever.</li>
        <li><b>The daily summary shows only the date:</b> no timezone clutter in the Discord message anymore.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.2 — Calibration polish & non-minor fixes</h3><p>Calibration sharing, music player improvements and remote controls</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Calibration profiles:</b> export your points to share with users who play at the same resolution, window mode and Windows scaling.</li>
        <li><b>Remote Control gets new commands:</b> <code>/toggle</code> switches a feature on or off (fishing, Dry mode, potion crafting, …), <code>/logs</code> sends the last lines of the macro log, <code>/biome</code> shows the current biome and the last aura, <code>/stats</code> shows today's totals and <code>/restart_macro</code> restarts the macro without closing Roblox.</li>
        <li><b>Aura preview in the webhook page:</b> type an aura name in Discord Webhook Customization and see exactly how the announcement will look in Discord before it ever fires.</li>
        <li><b>Sol's Sim — two more one-roll potions:</b> Popping Potion and Godlike Potion are in the sandbox with their real luck values.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>The music player keeps its place:</b> pausing and resuming continues where it stopped, switching tracks works, and the book's music no longer plays on top of the panel player.</li>
        <li><b>Dry mode is now really dry:</b> with Dry mode on the macro does not click or press anything in the game — the merchant, fishing, crafting, quests and Memory Match stay untouched.</li>
        <li><b>Potion crafting switches potions for real:</b> in Simple mode the macro now crafts the potions one after another, and in Partial mode the recorded recipe is actually played back instead of falling back to the simple routine.</li>
        <li><b>Your panel theme survives a restart:</b> "My Palette" is saved properly and is picked up when the panel starts again; editing the palette switches to it right away.</li>
        <li><b>A disconnect that does not heal itself:</b> when the game cannot get back into the server on its own (the client ends up on error 277 or 279), the macro notices it and reconnects for you instead of waiting forever.</li>
        <li><b>The Player Logger was removed:</b> it relied on log lines the game no longer writes, so it could not work. The button is gone instead of sitting there broken.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.1-fix — Full wiki text, own biome icons, music player</h3><p>Sol's Book stops cutting the wiki short, the rare biomes look like themselves, and the panel gets a music player</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Music player:</b> a built-in player with starred tracks, a playlist and repeat modes — it can play in the background after the panel starts. The button sits in the header next to the theme.</li>
        <li><b>Sol's Book — full entries:</b> the wiki's own <b>Appearance</b> and <b>Ability</b> text is shown next to the rarity, and the flavour quote opens the entry.</li>
        <li><b>Own biome icons:</b> the biome icons ship with the macro and come from this repository's CDN.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Sol's Book — nothing cut short:</b> biome descriptions run to the end, every aura shows its own picture (not an inventory screenshot or a cutscene), and auras behind a redirect now load properly.</li>
        <li><b>Sol's Book — no more hanging ⏱:</b> the page loads the list and the entries much faster.</li>
        <li><b>Sol's Sim — rare biomes:</b> Glitched tears the screen apart, Singularity became a real black hole, and The Radiant Forest can now replace Lost Forest (1 in 20).</li>
        <li><b>Update prompt:</b> a fix release under a new tag reaches everyone who already has the macro.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.1 — The Forest Update & Sol's Sim Upgrade</h3><p>One-roll potions, the real luck formula, connection-aware reconnects, and a wave of fixes</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Sol's Sim — one-roll potions:</b> Heavenly, Oblivion, Potion of Bound, Potion of the Dune, Red Moon Potion I/II and Pump King's Blood, with their real effects and the auras only they unlock (Neferkhaf, Fragments of the Crimson Moon, Oblivion, Memory).</li>
        <li><b>Sol's Sim — biome log:</b> the statistics panel keeps a history of which biomes appeared and when.</li>
        <li><b>Sol's Book player:</b> the track title is always visible and the music can be put on repeat.</li>
        <li><b>New game content (Radiant Forest update):</b> Lost Forest and The Radiant Forest are known everywhere — Stats, Webhook, Auto-Pop Buffs and Sol's Sim — with the game's own Weather / Biomes / Rare grouping.</li>
        <li><b>Calibration sharing:</b> a GitHub Discussions template for sharing calibration presets.</li>
      </ul></div>
      <div className="changelog-item"><h4>✨ Improvements</h4><ul>
        <li><b>Sol's Sim rolls follow the exact in-game luck formula</b> from the wiki, fixed-chance auras and potion luck included. The luck panel shows a full breakdown (base, cheat, gauntlets, potions, VIP) and the drop log tags bonus rolls and luck spikes.</li>
        <li><b>Sol's Book:</b> aura entries no longer repeat the same rarity numbers and read naturally; biome previews are wide cinematic strips that unfold while you hold the mouse on them; theme music is available for every biome, Pumpkin Moon and Graveyard included.</li>
        <li><b>Panel themes work again:</b> built-in presets are no longer overridden by the custom palette, which is now its own <b>My Palette</b> theme in the picker.</li>
        <li><b>Connection-aware reconnects:</b> after a disconnect the macro waits 2 minutes for the game's own auto-rejoin, then reconnects only with a verified internet connection; with no internet it switches off and restores itself (macro + game) once the line is stable.</li>
        <li><b>Credits and license updated</b> — including the rule that even partial reuse of the macro requires the author's consent.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Sol's Sim settings</b> no longer revert to old values on the next launch.</li>
        <li><b>VIP+VIP+</b> gives ×1.3 together (it used to stack to ×1.56), and event auras that need an admin effect (Megaphone, Astral : Astrald) no longer drop in the sim.</li>
        <li><b>Sim odds:</b> biome bonuses and biome-exclusive chances are correct now (some were far too generous); locked auras show their base odds in the statistics; fixed-chance auras ignore luck like in the real game; resetting the stats asks for confirmation first.</li>
        <li><b>Settings loss on startup</b> fixed for setups without a webhook or username; fishing counters only count real catches; potion-crafting slot files persist again.</li>
        <li><b>Background stability:</b> a quick Stop→Start no longer duplicates background loops (Anti-AFK could fire several times), and Memory Match / Quest Board wait for other actions instead of clashing with them.</li>
        <li><b>Remote Control</b> denies every bot command until the owner's Discord ID is configured, and the local API is hardened against outside access.</li>
        <li><b>Images load reliably:</b> sim banners and Sol's Book media go through the local cache — no more missing pictures.</li>
        <li><b>Aura webhook thresholds</b> are respected by more aura types.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.1.0 — Sol's Sim & Sol's Book media</h3><p>New sandbox minigame and a nicer media experience in the built-in wiki</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Sol's Sim</b> — a sandbox of Sol's RNG inside the panel: roll auras, build a collection and track your stats.</li>
        <li><b>Sol's Book media</b> — media galleries with captions and fullscreen view, ←/→ navigation, and a music player with volume and track length.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Sol's Book:</b> biome previews now show the actual biome picture instead of an icon.</li>
        <li><b>Memory Match:</b> item recognition limitations documented.</li>
        <li><b>Daily Rewards:</b> "Collect Daily Event Check-in" renamed to <b>Daily Check-In</b>.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.0.9 — Achievements, new Potion Crafting, Multi-Instances QoL</h3><p>Sol's Book Achievements, Potion Crafting rebuilt for the new UI, MI close buttons, lag fixes</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Sol's Book — Achievements:</b> a new section with every in-game achievement — icon, description, how to obtain it and the reward — searchable and filtered by category, auto-updated from the wiki.</li>
        <li><b>Potion Crafting rebuilt for the new crafting UI:</b> <b>Simple mode</b> drives the Auto button safely (the current state is detected and switched with verification) and clicks Add Everything + Craft; <b>Full / Partial occupancy</b> — in Partial mode the macro walks to the crafting station on a schedule (a walk path is bundled), crafts for the set duration, then resets back to spawn.</li>
        <li><b>Multiple-Instances:</b> a <b>Close</b> button on every running window in the process list (graceful close, force-kill fallback; the main window is protected while the macro runs), and the mode can now be turned off while a single client is still running.</li>
        <li><b>Required Roblox username:</b> the macro refuses to start without a valid username (format + online check on the Webhook page) — log reading, stats and multi-instance resolution depend on it.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Memory Match:</b> white/gray (desaturated) items are now read from their silhouettes, and a pair the game scores between two captures is no longer miscounted.</li>
        <li><b>Lag fixes:</b> the main Roblox log is scanned incrementally with bounded reads — no more read bursts and Defender spikes while the panel runs.</li>
        <li><b>Sol's Book media:</b> thumbnails whose file names contain underscores/encoded characters now resolve correctly (some images previously failed to load).</li>
        <li><b>Daily stats webhook:</b> the summary now names the configured player and states that stats cover the main window only.</li>
      </ul></div>
      <div className="changelog-item"><h4>✨ Other</h4><ul>
        <li>Windows toast notifications were removed; all feedback lives in the panel log.</li>
        <li>Rare-biome webhook texts refreshed (Glitched, Dreamspace, Singularity and others).</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.0.8 — Multiple-Instances: Main Window & Secondary Windows</h3><p>Play on several Roblox windows at once, cleaner settings, a new Status page and start/stop sounds</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Multiple windows:</b> pick your main Roblox window — the macro plays fully on it (fishing, quests, Memory Match, merchant), while your other windows stay logged in and send biome, aura and disconnect alerts to Discord.</li>
        <li><b>Smart Anti-AFK for other windows:</b> they only jump when the main window isn't busy, your current window gets its focus back right after, and jumps got more reliable on slower PCs.</li>
        <li><b>Start/stop sounds:</b> two short pleasant sounds tell you when the macro starts and stops — even if Roblox is in fullscreen.</li>
        <li><b>Self-fixing Roblox window:</b> if Roblox got minimized, shrunk or restarted in a small window, the macro fixes it automatically so no clicks are missed.</li>
        <li><b>Separate Discord webhook for multi-windows (optional):</b> get a message when multi-window mode starts or stops and how many windows it's watching.</li>
      </ul></div>
      <div className="changelog-item"><h4>✨ Improvements</h4><ul>
        <li><b>Cleaner settings:</b> options for disabled features are now hidden until you turn the feature on.</li>
        <li><b>New Status page:</b> see at a glance what's running, your session time and the main window.</li>
        <li><b>Less interruptions:</b> auras you filtered out no longer steal focus or take screenshots, and aura info from the wiki got more accurate.</li>
        <li><b>Auto-start after inactivity:</b> more reliable — if the macro stops on its own while you're away, it starts again.</li>
        <li><b>Reliability:</b> reconnects no longer close your other Roblox windows, and background tasks recover from errors on their own.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.0.7 — Memory Match, Sol's Book (Items & Gauntlets), Optimization & UI Polish</h3><p>Fixed Memory Match tile matching; added Items & Gauntlets tabs to Sol's Book; FPS optimization; UI styling</p></div></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Memory Match:</b> fixed tile matching and tolerance thresholds so matching items are correctly paired and not prematurely discarded.</li>
        <li><b>Donation link:</b> fixed Boosty URL to end in /donate.</li>
        <li><b>Sol's Book:</b> fixed cutscene downloads and added a Save button for theme music.</li>
        <li><b>Auto-Start after inactivity:</b> the idle timeout was silently clamped to a 5-minute minimum, so shorter values (e.g. 2 minutes) never triggered. The configured timeout is now honored (1–1440 minutes).</li>
        <li><b>Sol's Book performance:</b> removed mini GIF icons from all selection lists (Items, Gauntlets, Auras, Biomes) — lists now render instantly as text with rarity color dots; previews remain only in the detail pane and Media tab as static thumbnails.</li>
      </ul></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Sol's Book:</b> added dedicated Items and Gauntlets databases with full descriptions, obtainment methods, and uses directly from Fandom Wiki.</li>
      </ul></div>
      <div className="changelog-item"><h4>✨ Improvements</h4><ul>
        <li><b>Performance:</b> optimized process check intervals and caching to prevent FPS drops on low-end systems.</li>
        <li><b>UI Polish:</b> unified border-radius styling across panel components to fit the overall aesthetic.</li>
        <li><b>Discord Webhooks:</b> updated version metadata and footers across all webhook notifications.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.0.6 — Memory Match, Sol's Book & new extras</h3><p>Memory Match reads quantities reliably; The Limbo added to Sol's Book; new optional automations and tools</p></div></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Memory Match:</b> no longer gets stuck flipping the same two tiles when items look identical but have different quantities. Quantities are detected with a new image-processing pipeline (binarized text, upscaled reads) and compared pixel-wise, so unreadable text can no longer create false pairs.</li>
        <li><b>Custom paths:</b> custom Eden Path recordings are now used during Eden pathing (previously only the bundled route played).</li>
        <li><b>Sol's Book:</b> the Crafting badge no longer shows on potion-only auras — they now get their own Potion badge; media captions are more informative.</li>
      </ul></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Sol's Book:</b> The Limbo dimension in the Biomes chapter with its exclusive auras and a captioned image gallery.</li>
        <li><b>Feature Schedule</b> on the Status page: what every automation will do next and when.</li>
        <li><b>Config Profiles:</b> save and switch complete setting sets with one click.</li>
        <li><b>Optional toggles (off by default):</b> Dry-run mode (log actions without performing them), key-release failsafe after reconnect, daily stats webhook, Windows notifications on Legendary+ auras.</li>
        <li><b>Clear Logs</b> button in System Settings.</li>
      </ul></div>
      <div className="changelog-item"><h4>✨ Other</h4><ul>
        <li>The media cache is limited to 300 MB and cleaned up automatically at every startup.</li>
        <li>The macro now uses its own GitHub repository for updates and data files.</li>
      </ul></div>
    </div>
    <div className="card"><div className="card-header"><div><h3>v1.0.5 — Soft-disconnect reconnect, Memory Match & Quest Board fixes, localization</h3><p>Reconnects on silent internet drops; smarter Memory Match matching; Quest Board recognises more quest names; EN/RU panel language</p></div></div>
      <div className="changelog-item"><h4>✅ New</h4><ul>
        <li><b>Panel localization (EN / RU)</b> with a language switcher in Other Features → System Settings.</li>
        <li><b>Reconnect on silent internet drops</b> and a Remote Access help panel with bot setup steps.</li>
        <li><b>Sol's Book rarity colors:</b> aura entries are colored by rarity type instead of a single yellow; stats reset now asks for confirmation.</li>
      </ul></div>
      <div className="changelog-item"><h4>🛠️ Fixed</h4><ul>
        <li><b>Quest Board</b> recognises more Breakthrough quests.</li>
        <li><b>Memory Match</b> matches cards more reliably when the game shows through the tiles.</li>
      </ul></div>
    </div>

  </>;
}
