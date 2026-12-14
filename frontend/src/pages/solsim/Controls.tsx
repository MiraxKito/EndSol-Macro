import { useState } from "react";
import { useT } from "../../i18n";
import { describeFx, gearSlots, type GearSlot } from "../../data/simGear";
import { POTIONS } from "../../data/simMix";
import { NORMAL } from "../../data/simCatalog";
import { RADIANT_FOREST } from "../../data/radiantForest";
import { validDiscordHook } from "../../data/simRunner";
import ToggleSwitch from "../../components/ToggleSwitch";
import { fmt, span, type SimPanel } from "./format";

export function NumberBox({ title, value, min, max, commit }: {
  title: string; value: number; min: number; max: number; commit: (value: number) => void;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <input className="form-input" type="number" step={1} aria-label={title} min={min} max={max}
      value={draft ?? value} onChange={event => setDraft(event.currentTarget.value)}
      onKeyDown={event => {
        if (event.key === "Enter") event.currentTarget.blur();
        if (event.key === "Escape") setDraft(null);
      }}
      onBlur={() => {
        if (draft && Number.isFinite(Number(draft))) {
          commit(Math.max(min, Math.min(max, Math.trunc(Number(draft)))));
        }
        setDraft(null);
      }}
    />
  );
}

export function Loadout({ sim, runner, next, configure }: SimPanel) {
  const t = useT();
  const fx = next.gear;
  return (
    <div className="sim-blocks">
      <div className="sim-gear">
        {(Object.keys(gearSlots) as GearSlot[]).map(slot => (
          <label key={slot} className="sim-field">{t(gearSlots[slot])}
            <select className="form-input" value={sim.save.gauntlets[slot] ?? ""}
              onChange={e => runner.run(s => s.equip(slot, e.target.value || null), true)}>
              <option value="">{t("Empty")}</option>
              {sim.catalog.options[slot].map(name => <option key={name}>{name}</option>)}
            </select>
          </label>
        ))}
      </div>
      <div className="sim-line sim-passes">
        <ToggleSwitch label="VIP" checked={sim.settings.vip} onChange={vip => configure({ vip })} />
        <ToggleSwitch label="VIP+" checked={sim.settings.vip_plus} onChange={vip_plus => configure({ vip_plus })} />
        <span className="sim-caption">{t("VIP multiplier")} <b>×{fmt(next.vip)}</b></span>
      </div>
      <div className="sim-subgroup">
        {fx.chips.length === 0 && <p>{t("Try a device or a talisman to see what it changes.")}</p>}
        {fx.chips.map((value, i) => <p key={i}>{describeFx(value, t)}</p>)}
        {fx.stackLimit > 0 && <p>{t("Talisman stacks")}: {Math.min(fx.stackLimit, sim.pocketStacks)} / {fx.stackLimit}</p>}
        {fx.randomPct > 0 && <p>{t("Current bonus")}: {next.gem.speed ? t("Roll speed") : t("Luck")} +{fmt(next.gem.speed || next.gem.luck)}%</p>}
        {fx.notes.length > 0 && <details>
          <summary>{t("Inactive or unmodeled effects")}</summary>
          {fx.notes.map((note, i) => <p key={i}>{describeFx(note, t)}</p>)}
        </details>}
      </div>
    </div>
  );
}

export function Effects({ sim, runner, next, configure }: SimPanel) {
  const t = useT();
  const [selection, selectBoost] = useState("");
  const settings = sim.settings;
  const boost = sim.catalog.boosts.get(selection);
  const skips = sim.catalog.skips.get(selection);
  const forest = sim.biomeName === "LOST FOREST" && sim.clock.phase === "night" && sim.catalog.biomes.has(RADIANT_FOREST);
  return (
    <div className="sim-blocks">
      <div className="sim-gear">
        <label className="sim-field">{t("Luck multiplier")}
          <NumberBox title={t("Luck multiplier")} value={settings.luck} min={1} max={100_000_000}
            commit={luck => configure({ luck })} />
        </label>
        <label className="sim-field">{t("Roll speed")}
          <select className="form-input" aria-label={t("Roll speed")}
            value={sim.rememberReady ? "remember" : settings.speed} disabled={sim.rememberReady}
            onChange={e => configure({ speed: Number(e.target.value) })}>
            {sim.rememberReady && <option value="remember">{t("Remember")}</option>}
            {[1, 2, 3, 5].map(speed => <option key={speed} value={speed}>×{speed}</option>)}
          </select>
        </label>
        <label className="sim-field">{t("Start a biome")}
          <select className="form-input" value="" onChange={e => runner.run((s, now) => s.force(e.target.value, now))}>
            <option value="" disabled>{t("Choose a biome")}</option>
            {[...sim.catalog.biomes.keys()].filter(b => b !== NORMAL).sort().map(name => <option key={name}>{name}</option>)}
          </select>
        </label>
      </div>
      <div className="sim-line sim-range">
        <span>×1</span>
        <input aria-label={t("Luck multiplier")} type="range" min="0" max="8" step="0.01"
          value={Math.log10(settings.luck)} aria-valuetext={"×" + fmt(settings.luck)}
          onChange={event => configure({ luck: Math.round(10 ** Number(event.target.value)) })} />
        <span>×100M</span>
      </div>
      <div className="sim-line">
        {forest && <button className="btn" onClick={() => runner.run((s, now) => s.force(RADIANT_FOREST, now))}>{t("Use Condensed Memory")}</button>}
        {sim.biome && <button className="btn" onClick={() => runner.run((s, now) => s.force(NORMAL, now))}>{t("End biome")}</button>}
        <button className="btn" disabled={!sim.skip && !sim.timed.size && !Object.values(sim.potions).some(Boolean)}
          onClick={() => runner.run(s => s.clearBoosts())}>{t("Clear potions and runes")}</button>
      </div>

      <div className="sim-subgroup">
        <h4>{t("Timed potions and runes")}</h4>
        {!sim.catalog.boosts.size && !sim.catalog.skips.size ? <p>{t("No timed effects found. Close the simulator and reload its data.")}</p> : <>
          <div className="sim-line">
            <select aria-label={t("Timed potions and runes")} className="form-input sim-grow" value={selection}
              onChange={e => selectBoost(e.target.value)}>
              <option value="">{t("Choose an effect")}</option>
              {[...sim.catalog.boosts.keys(), ...sim.catalog.skips.keys()].sort().map(name => <option key={name}>{name}</option>)}
            </select>
            <button className="btn" disabled={!boost && !skips}
              onClick={() => runner.run(s => skips ? s.useSkip(selection) : s.useBoost(selection))}>{t("Use")}</button>
          </div>
          {boost && <p className="sim-caption">{[
            boost.luck && "+" + fmt(boost.luck) + "% " + t("Luck"),
            boost.speed && "+" + fmt(boost.speed) + "% " + t("Roll speed"),
            boost.native.length && t("Native rarity") + ": " + (boost.native.includes("*") ? t("Regular biomes") : boost.native.join(", ")),
            span(boost.seconds),
          ].filter(Boolean).join(" · ")}</p>}
          {skips && <p className="sim-caption">{t("Instant cooldown")}: {fmt(skips)} {t("rolls")}</p>}
          <p className="sim-caption">{t("Use the same effect to extend it. A different tier replaces it.")}</p>
          {sim.skip && <div className="sim-line sim-spread">
            <span>{sim.skip.name} · {fmt(sim.skip.left)} {t("rolls")}</span>
            <button className="sim-link" onClick={() => runner.run(s => s.clearSkip())}>{t("Remove")}</button>
          </div>}
          {[...sim.timed.values()].map(item => (
            <div className="sim-line sim-spread" key={item.slot}>
              <span>{item.name} · {span(Math.ceil((item.until - sim.elapsed) / 1000))}</span>
              <button className="sim-link" onClick={() => runner.run(s => s.timed.delete(item.slot))}>{t("Remove")}</button>
            </div>
          ))}
        </>}
      </div>

      <div className="sim-subgroup">
        <h4>{t("One-roll potions")}</h4>
        <p className="sim-caption">{t("Each roll uses one dose of every queued potion. Heavenly and Oblivion replace each other.")}</p>
        {next.pot.wipe && <p className="sim-warn">{t("The next roll clears timed boosts and overrides other potions.")}
          {next.pot.suppressed.length > 0 && " " + next.pot.suppressed.join(", ")}</p>}
        <div className="sim-potions">
          {POTIONS.map(item => (
            <div className="sim-dose" key={item.key}>
              <span>{item.name}<small>+{fmt(item.specialLuck)}
                {item.gated?.map(g => <span key={g.name}> · {g.name} 1/{fmt(g.N)}</span>)}</small></span>
              <button className="btn" aria-label={item.name + " −1"} disabled={sim.potions[item.key] === 0}
                onClick={() => runner.run(s => s.arm(item.key, -1))}>−</button>
              <b>{sim.potions[item.key]}</b>
              <button className="btn" aria-label={item.name + " +1"} disabled={sim.potions[item.key] === 99}
                onClick={() => runner.run(s => s.arm(item.key, 1))}>+</button>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function Alerts({ sim, runner, configure }: SimPanel) {
  const t = useT();
  const settings = sim.settings;
  const url = settings.discord_webhook_url;
  const valid = validDiscordHook(url);
  const available = !!window.pywebview?.api?.sim_notify_discord;
  return (
    <div className="sim-blocks">
      <div className="sim-line sim-spread">
        <label className="sim-field">{t("Aura alert threshold (1 in)")}
          <NumberBox title={t("Aura alert threshold (1 in)")} value={settings.notify_aura_min_rarity} min={99_000_000}
            max={Number.MAX_SAFE_INTEGER} commit={notify_aura_min_rarity => configure({ notify_aura_min_rarity })} />
        </label>
        <ToggleSwitch label={t("Rare biomes")} checked={settings.notify_rare_biomes}
          onChange={notify_rare_biomes => configure({ notify_rare_biomes })} />
      </div>
      <p className="sim-caption">{t("The minimum is 99,000,000. Only natural biome changes trigger an alert.")}</p>
      <div className="sim-subgroup">
        <ToggleSwitch label={t("Send simulator results to Discord")} disabled={!available}
          description={t("No mentions. At most one message every five seconds, even in the background.")}
          checked={settings.discord_enabled} onChange={discord_enabled => configure({ discord_enabled })} />
        {!available ? <p className="sim-warn">{t("Simulator webhooks are unavailable in this build.")}</p> : settings.discord_enabled && <>
          <label className="sim-field">{t("Simulator webhook URL")}
            <input type="password" autoComplete="off" className="form-input" value={url}
              aria-invalid={!!url && !valid}
              onChange={event => configure({ discord_webhook_url: event.target.value.trim() })} />
          </label>
          {!valid && <p className="sim-warn">{t("Paste a Discord webhook URL to enable delivery.")}</p>}
          {runner.discordError && <p className="sim-warn">{t("Delivery failed. Check the URL and the webhook settings.")}</p>}
        </>}
      </div>
    </div>
  );
}
