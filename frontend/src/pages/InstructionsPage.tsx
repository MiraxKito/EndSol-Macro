import React from "react";

const Section = ({ icon, title, children }: { icon: string; title: string; children: React.ReactNode }) => (
  <section className="card" style={{ marginBottom: 14 }}>
    <div className="card-header">
      <div className="card-icon">{icon}</div>
      <div><h3>{title}</h3></div>
    </div>
    <div style={{ color: "var(--text-secondary)", fontSize: 13, lineHeight: 1.7 }}>{children}</div>
  </section>
);

const Tip = ({ children }: { children: React.ReactNode }) => (
  <div style={{ padding: "10px 12px", margin: "10px 0", borderLeft: "3px solid var(--accent)", background: "rgba(124,91,245,.10)" }}>{children}</div>
);

export default function InstructionsPage() {
  return (
    <div className="animate-fade-in">
      <div className="page-header">
        <h2>Instructions</h2>
        <p>A practical guide to EndSol Macro, its tabs, settings, and safe operating order</p>
      </div>

      <Tip><strong>Recommended first setup:</strong> open <b>Macro Calibrations</b>, verify the Roblox window and resolution, then configure only the features you intend to use. Start the macro only after Roblox is loaded and focused.</Tip>

      <Section icon="🚀" title="Getting started">
        <ol>
          <li>Launch Roblox and join Sol's RNG. Keep the Roblox client visible while configuring mouse-based features.</li>
          <li>Apply the <b>Fullscreen</b> or <b>Windowed</b> preset that matches your setup. Both built-in presets use 1920×1080 at 100% Windows scaling. Windowed means maximized with the Windows taskbar and title bar visible.</li>
          <li>For your own coordinates, set <b>Make Roblox instance on fullscreen</b> in <b>Other Features</b> before using the overlay. On uses fullscreen. Off uses a maximized window. The macro applies that mode when it starts, rejoins, or focuses Roblox and uses the saved pixels as entered.</li>
          <li>Configure webhook, username, User ID, and private-server settings only if those features are enabled.</li>
          <li>Enable the desired feature toggles and press the main macro switch in the header.</li>
          <li>Use the log panel and <b>Status</b> page to confirm which worker is active. Avoid enabling conflicting foreground actions together.</li>
        </ol>
      </Section>

      <Section icon="🎣" title="Fishing">
        <p>Fishing opens the fishing UI, detects the indicator, performs the reel clicks, and optionally sells fish or runs merchant/BR-SC flows.</p>
        <ul><li>Calibrate the fishing bars, the Fish button and the catch result's Close button. If selling is enabled, verify the shop, Sell and sale confirmation points too.</li><li>Set the catch threshold and sale amount. <b>Reverse fishing</b> runs a sale first when Fishing Mode starts.</li><li>Extra actions wait until the catch result is closed or the sale is complete. Unassigned custom functions wait until the full catch-and-sell cycle finishes.</li><li><b>Playback multiplier</b> adjusts route timing. <b>Failsafe rejoin</b> uses <b>Auto Reconnect</b>.</li></ul>
      </Section>

      <Section icon="🧪" title="Auto Pop Buff and potion order">
        <p>Auto Pop uses the enabled loadout for the exact detected biome. Each selected item is searched in the inventory, checked by OCR when available, used for its configured amount, and then the next item is processed.</p>
        <ul><li>Open a biome's <b>Buff Selection</b> and enable the required items.</li><li>Use the <b>↑</b> and <b>↓</b> controls to set their order for that biome. The remaining enabled items follow.</li><li>If a rare biome appears, Auto Pop waits for the current action to finish before taking control. Fishing starts a fresh route when the biome actions finish.</li></ul>
        <Tip>For effects with dependencies or special timing, place the prerequisite potion first and the final/long-duration item last. Test a small amount before using a large amount.</Tip>
      </Section>

      <Section icon="⚒️" title="Auto Jake Craft">
        <p>Choose the Gear, Aura or Item tab and a recipe in <b>Auto Jake Craft</b>. The macro includes a route to Jake. To use your own, assign a walk from spawn to <b>Jake's Workshop</b> under <b>Custom Functions</b> and end it within interaction range. Check the <b>Jake Craft Calibration</b> points for your screen.</p>
        <p><b>Full busy</b> repeats Add Everything and Craft while the game is free. It yields between cycles when another action is ready, and waits while Fishing Mode or full-time Potion Crafting is enabled. <b>Scheduled</b> adds ingredients once per interval and returns to spawn. During fishing it waits for a closed catch result or a completed sale.</p>
      </Section>

      <Section icon="🏪" title="Merchant and automated actions">
        <p>For merchant alerts from chat, calibrate the <b>Here</b> tab and the chat OCR region. During fishing, chat detection sends an alert. Enable <b>Use merchant teleporter every x fishes</b> and set your purchases on the <b>Merchant</b> page to visit the shop.</p>
        <p>For <b>Auto Reconnect</b>, calibrate the in-game Start button on the landing screen. If Roblox opens and keeps returning to the main menu, check the window mode, scale and Start point in that order. The game log confirms entry after Start.</p>
      </Section>

      <Section icon="🗺️" title="Movements and paths">
        <p><b>Movements</b> controls saved routes such as Obby and Eden. Paths replay their recorded timestamps and key events; they are not recalculated from a generic speed formula.</p>
        <ul><li>Use the correct VIP/Non-VIP path option for the account.</li><li>Keep Roblox focused and use the same camera alignment as when the route was recorded.</li><li>Do not edit path JSON timestamps unless you intentionally want different timing.</li></ul>
      </Section>

      <Section icon="🛤️" title="Custom Functions">
        <p>Record a route for an existing feature or save a standalone action. Turn off a recording to keep it saved and use the built-in route again.</p>
        <ol><li>Open the recorder. Enable mouse capture if the action clicks or moves the camera.</li><li>Perform the action in Roblox and press <b>Stop &amp; Save</b> in the recorder.</li><li>Enter a name and select the feature, or leave it unassigned and configure when it may run.</li></ol>
        <Tip>Record in the window mode, resolution and camera position you intend to use for playback.</Tip>
      </Section>

      <Section icon="🧠" title="Memory Match">
        <p>Memory Match opens the confirmation with <b>E</b>, starts an available game and reads the 5×4 grid. A match in progress finishes before the next macro action.</p>
        <ul><li>Check the Start button on the confirmation, the card grid, and the Close button on the completed board in <b>Macro Calibrations</b>.</li><li><b>Check interval</b> controls the time between visits. To give Memory Match a turn while fishing, enable it on the <b>Fishing</b> page.</li><li><b>Playback speed multiplier</b> changes the route timing. 1.0 keeps the original timing.</li></ul>
      </Section>

      <Section icon="📜" title="Quest Board">
        <p>Quest Board walks to the board (optional custom path), opens it with <b>E</b>, reads each quest name with OCR, then accepts, dismisses, or claims it depending on your settings.</p>
        <ul><li>Calibrate the OCR region, Accept / Claim / Dismiss buttons, the left and right arrows, and the Close button.</li><li><b>Quest types — take or dismiss:</b> choose per category which quests the macro accepts (hunts, Meditation I/II, Breakthroughs) and which it dismisses (fishing, player hunts, deliveries, tutorial tasks). Unknown quests are dismissed for safety.</li><li><b>Check interval</b> behaves like the Memory Match option, and <b>Play Quest Board during fishing mode</b> is on the <b>Fishing</b> page.</li></ul>
      </Section>

      <Section icon="📖" title="Sol's Book">
        <p><b>Sol's Book</b> contains biomes, auras, items, gauntlets, achievements and NPCs from the Sol's RNG Fandom wiki.</p>
        <ul><li>While the macro runs it refreshes the data from Fandom automatically; the last verified copy is cached locally for offline use.</li><li>The source badge on the page shows whether you are viewing live Fandom data, the local cache, or the bundled offline snapshot.</li><li>Biome and aura statistics used by webhooks come from the same dataset.</li><li>An aura entry carries the wiki's own <b>Appearance</b> and <b>Ability</b> text next to its rarity and obtainment; the <b>Media</b> tab holds the gallery, cutscenes and theme music of that entry.</li><li>Biome icons are served from this project's own repository, so a broken icon link in <b>Discord Webhook Customization</b> is reported next to the field — the URL check accepts this repository's CDN and OysterDetector, and flags hosts Discord cannot fetch.</li></ul>
      </Section>

      <Section icon="🎲" title="Sol's Sim">
        <p><b>Sol's Sim</b> is a calculator for the game, not a game client: it never touches Roblox and never moves the mouse. It models the roll odds of a biome so you can compare paths before you play them.</p>
        <ul><li><b>Honest mode</b> uses the real rarity and boost values from the wiki. <b>Sandbox mode</b> adds a speed multiplier for quick comparisons — it is a simulation aid, never a prediction of a real roll.</li><li>Glove (gauntlet) effects are read from the wiki and applied in the simulation; the ones with real in-game timing are listed separately and are not simulated.</li><li>Rare biomes add their own ambience while they are selected, so you can see which world you are comparing.</li><li>The result tells you the expected rarity of a roll, the luck multiplier, and which buffs are active at that moment.</li></ul>
        <Tip>Sol's Sim never sends input to the game — it is safe to keep it open next to a running macro.</Tip>
      </Section>

      <Section icon="🎁" title="Daily Rewards">
        <p>Enable <b>Daily Check-In</b> in <b>Automated Actions</b> and verify the Daily Rewards calibrations. The macro claims the daily reward when the pop-up is available.</p>
      </Section>

      <Section icon="✨" title="Auras, Potion Crafting, and Webhook">
        <p><b>Auras</b> configures detection, recording, force-ping, and aura equipping. In <b>Potion Crafting</b>, use the exact in-game potion name for Simple mode or select a saved recording. Scheduled crafting returns to spawn after its session.</p>
        <p>Use <b>Webhook</b> to set Discord destinations. A saved URL can be disabled. Enter multiple user or role IDs separated by commas and configure <b>Join Server</b> per destination.</p>
      </Section>

      <Section icon="🪟" title="Multiple-Instances and safety">
        <p>Multiple-Instances is built in: enable the mode on its page, close all Roblox Player instances, and press Add account. Join a game from a browser signed into that Roblox account. EndSol saves the session encrypted on this PC. For future sessions, launch the saved accounts from the panel, pick the <b>main window</b> (or leave it automatic — the actively played window is detected by its log), and start the macro.</p>
        <ul>
          <li><b>Main window:</b> every full feature — detector, fishing, quests, Memory Match, merchant, item usage — runs here, and the main window's own Roblox log is read for biome/aura detection.</li>
          <li><b>Secondary windows:</b> they receive ordered Anti-AFK jumps and per-window biome/aura/disconnect alerts from their own logs (send them to your webhooks).</li>
          <li><b>Safe timing:</b> secondary Anti-AFK only jumps in free windows of the main cycle — it never steals focus during a fishing bite, sale, merchant run, or any other active automation. If the main cycle ever reports busy for unusually long (a stuck state), a safety cap (default 5 minutes) forces the jump so secondary windows still stay alive.</li>
          <li><b>Reconnect safety:</b> reconnect and fishing failsafe close only the main window's process — secondary windows are never killed.</li>
        </ul>
        <p>Never share webhook URLs, cookies, private-server links, or account identifiers. Stop the macro before changing calibration or closing Roblox.</p>
      </Section>

      <Section icon="⚙️" title="Status, Stats, Notice, Panel Customization, and Credits">
        <ul><li><b>Status:</b> shows enabled workers, active workers, and detected conflicts.</li><li><b>Stats:</b> shows session time, biome counts, and history.</li><li><b>Notice:</b> contains release notes and important warnings.</li><li><b>Panel Customization:</b> changes appearance, labels, icons, font, and background without changing automation logic.</li><li><b>Credits:</b> contains project attribution and original-author acknowledgement.</li></ul>
      </Section>

      <Section icon="🧭" title="Troubleshooting checklist">
        <ol><li>If a click misses, confirm Roblox mode, monitor and Windows scale before recalibrating the point.</li><li>If a route is too slow or too fast, verify the VIP/Non-VIP option and playback multiplier.</li><li>If an item is skipped, check its exact in-game name, OCR visibility, amount and Auto Pop order.</li><li>Open <b>Status</b> and check the session log. When reporting an issue in EndSol Discord, include the macro version and the relevant log excerpt with private links removed.</li></ol>
      </Section>
    </div>
  );
}
