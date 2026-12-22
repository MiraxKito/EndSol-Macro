import { useMemo, useState } from "react";
import { useT } from "../../i18n";
import ToggleSwitch from "../../components/ToggleSwitch";
import { POTIONS } from "../../data/simMix";
import { auraInk, biomeInk } from "./colors";
import { NumberBox } from "./Controls";
import { delay, display, fmt, percent, span, stamp, type SimPanel } from "./format";

const match = (str: string) => str.replace(/[\s_:|.-]+/g, "").toLowerCase();

export function Goals({ sim, runner, next, configure }: SimPanel) {
  const t = useT();
  const [query, search] = useState("");
  const catalog = sim.catalog;
  const settings = sim.settings;
  const labels = useMemo(() => {
    const names = new Map(catalog.entries.map(a => [a.name, a.label]));
    for (const potion of POTIONS) {
      for (const gate of potion.gated ?? []) names.set(gate.name, gate.name);
    }
    names.set("Tomorrow", "Tomorrow");
    return names;
  }, [catalog]);
  const options = useMemo(() => {
    const q = match(query);
    return [...labels].filter(([key, label]) => match(label).includes(q) || match(key).includes(q))
      .sort((a, b) => a[1].localeCompare(b[1]));
  }, [query, labels]);
  const target = settings.target;
  const chance = next.choices.find(c => target === c.aura.name);
  const targetCount = sim.stats.counts[target] || 0;
  const n = next.choices.length;
  const pinned = sim.pinned;
  const pinnedChance = pinned?.odds.get(target) ?? 0;
  const history = sim.history;
  const high = history.reduce((max, point) => Math.max(max, point.luck), 1);
  const missing = POTIONS.filter(item => item.gated?.some(gate => target === gate.name)).map(p => p.name);
  const inPool = next.pool.some(a => a.name === target);
  return (
    <div className="sim-blocks">
      <div className="sim-halves">
        <label className="sim-field">{t("Find an aura")}
          <input type="search" className="form-input" value={query} placeholder={t("Search by aura name")}
            onChange={event => search(event.currentTarget.value)}
            onKeyDown={event => {
              if (event.key === "Enter" && options.length === 1) {
                configure({ target: options[0][0] });
                search("");
              }
            }} />
        </label>
        <label className="sim-field">{t("Target aura")}
          <select className="form-input" value={target} onChange={event => {
            const name = event.target.value;
            configure(name ? { target: name } : { target: "", stop_on_target: false });
            search("");
          }}>
            <option value="">{t("No target")}</option>
            {target && !options.some(([key]) => key === target) && <option value={target}>{labels.get(target) ?? display(target)}</option>}
            {options.map(([name, label]) => <option key={name} value={name}>{label}</option>)}
          </select>
        </label>
      </div>
      {query && <div className="sim-line">
        {options.length ? options.slice(0, 5).map(([name, label]) => (
          <button key={name} className="sim-link" onClick={() => { configure({ target: name }); search(""); }}>{label}</button>
        )) : <span className="sim-caption">{t("No matching auras.")}</span>}
      </div>}
      {target && <>
        <div className="sim-forecast">
          <strong>{labels.get(target) ?? display(target)}</strong>
          {chance ? <>
            <b>{percent(chance.probability)}</b>
            <span>{chance.probability < 1 ? "≈ 1 / " + fmt(Math.round(1 / chance.probability)) : t("Next roll")}</span>
          </> : <span>{inPool ? t("Not reachable with the current luck or effects.")
            : missing.length ? t("Requires") + ": " + missing.join(" / ")
            : target === "Tomorrow" ? t("Collect all seven moons during one Radiant Forest.")
            : t("Not in the current pool. Check the biome and time of day.")}</span>}
          <span>{t("Collected")}: {fmt(targetCount)}</span>
        </div>
        <div className="sim-line">
          <button className="btn" disabled={sim.rememberReady} onClick={() => runner.run(s => s.compare())}>
            {pinned ? t("Replace comparison") : t("Pin for comparison")}
          </button>
          {pinned
            ? <button className="sim-link" onClick={() => runner.run(s => s.clearComparison())}>{t("Clear comparison")}</button>
            : <span className="sim-caption">{t("Pin this roll, then change gear or try another biome.")}</span>}
        </div>
        {pinned && <div className="sim-pinned">
          <div className="sim-line sim-spread">
            <b>{t("Pinned odds")}: {percent(pinnedChance)}</b>
            {pinnedChance > 0 && <span>{t("Current vs. pinned")}: ×{((chance?.probability ?? 0) / pinnedChance).toLocaleString("en-US", { maximumSignificantDigits: 4 })}</span>}
          </div>
          <p className="sim-caption">{[...pinned.gear, pinned.biome, t(pinned.phase === "day" ? "Daytime" : "Nighttime"),
            "×" + fmt(pinned.luck), delay(pinned.delay) + " " + t("s / roll")].join(" · ")}</p>
        </div>}
        <ToggleSwitch label={t("Stop auto-roll when this aura drops")} checked={settings.stop_on_target}
          onChange={stop_on_target => configure({ stop_on_target })} />
      </>}
      <div className="sim-line sim-spread">
        <label className="sim-field">{t("Auto-roll limit")}
          <NumberBox title={t("Auto-roll limit")} min={0} max={1_000_000} value={settings.stop_after}
            commit={stop_after => configure({ stop_after })} />
        </label>
        <span className="sim-caption">{settings.stop_after > 0
          ? t("This run") + ": " + fmt(sim.autoCount) + " / " + fmt(settings.stop_after)
          : t("0 keeps rolling until you stop or reach your target.")}</span>
      </div>
      <div className="sim-subgroup">
        <h4>{t("Next roll")} · {fmt(n)} {t("possible outcomes")}</h4>
        {!sim.rememberReady && <p className="sim-math">
          ({fmt(next.base)} × {fmt(next.bonusMult)} × {fmt(next.spike)} + {fmt(next.pot.special)}) × {fmt(next.vip)} × {fmt(next.accretion)} = <b>×{fmt(next.luck)}</b>
        </p>}
        <p className="sim-caption">{t("Estimates use the current biome, luck, effects and the odds of missing rarer auras. They change from roll to roll.")}</p>
        <p className="sim-caption">{t("The simulator uses Fandom data. It cannot predict your next roll in Roblox.")}</p>
        {history.length > 1 && <>
          <div className="sim-line sim-spread"><span>{t("Luck history")}</span><b>×{fmt(high)}</b></div>
          <div className="sim-history">
            {history.map(point => (
              <span key={point.roll} title={"#" + fmt(point.roll) + " · ×" + fmt(point.luck)}
                data-bonus={point.bonus || point.spike > 1} style={{ height: Math.max(4, point.luck / high * 100) + "%" }} />
            ))}
          </div>
        </>}
      </div>
    </div>
  );
}

const journalPages = ["Recent rolls", "Collection", "Biomes"] as const;
export function Journal({ sim, runner }: SimPanel) {
  const t = useT();
  const [page, setPage] = useState<typeof journalPages[number]>("Recent rolls");
  const [query, setQuery] = useState("");
  const [confirm, setConfirm] = useState(false);
  const s = sim.stats;
  const best = s.rarest;
  const name = (key: string) => sim.catalog.byName.get(key)?.display_name ?? display(key);
  const collected = page === "Collection" ? s.unique_auras.filter(key => match(name(key)).includes(match(query)))
    .sort((a, b) => (s.counts[b] || 0) - (s.counts[a] || 0) || a.localeCompare(b)) : [];
  return (
    <div className="sim-blocks">
      <div className="sim-totals">
        <div><small>{t("Total rolls")}</small><b>{fmt(s.rolls)}</b></div>
        <div><small>{t("Unique auras")}</small><b>{fmt(s.unique_auras.length)}</b></div>
        <div><small>{t("Time played")}</small><b>{span(s.playtime_s)}</b></div>
        <div><small>{t("Rarest drop")}</small><b>{best
          ? <><span className="sim-ink" style={auraInk(sim.catalog, best.name, undefined, best.rarity)}>{name(best.name)}</span> · 1 / {fmt(best.rarity)}</>
          : "—"}</b></div>
      </div>
      <div className="sim-line sim-caption">
        {sim.sessionBest && <span>{t("Session best")}: <b className="sim-ink" style={auraInk(sim.catalog, sim.sessionBest.name, sim.sessionBest.tier)}>{sim.sessionBest.label}</b></span>}
        <span>{t("Jackpot coins")}: <b>{fmt(s.jackpot_coins)}</b></span>
        <span>Dark Points: <b>{fmt(s.dark_points)}</b></span>
      </div>
      <div className="sim-line">
        {journalPages.map(label => <button key={label} className="sim-link" aria-pressed={page === label}
          onClick={() => setPage(label)}>{t(label)}</button>)}
      </div>
      {page === "Recent rolls" && <div className="sim-list">
        {!s.log.length && <p>{t("Your last 25 rolls will appear here.")}</p>}
        {s.log.map((drop, i) => <details key={s.rolls - i}>
          <summary>
            <b className="sim-ink" style={auraInk(sim.catalog, drop.name, drop.tier, drop.rarity)}>{name(drop.name)}</b>
            {" · "}{drop.rarity ? "1 / " + fmt(drop.rarity) : drop.tier} · <span className="sim-ink" style={biomeInk(sim.catalog, drop.biome)}>{drop.biome}</span>
            <small>{stamp(drop.ts)}</small>
          </summary>
          <p>#{fmt(s.rolls - i)} · {[drop.tier, drop.mode && t(drop.mode === "honest" ? "Honest" : "Sandbox"),
            drop.luck && "×" + fmt(drop.luck), ...drop.fx ?? []].filter(Boolean).join(" · ")}</p>
        </details>)}
      </div>}
      {page === "Collection" && <>
        <input type="search" className="form-input" value={query} placeholder={t("Search by aura name")}
          aria-label={t("Search by aura name")} onChange={e => setQuery(e.target.value)} />
        <div className="sim-list">
          {!collected.length && <p>{s.unique_auras.length ? t("No matching auras.") : t("No auras collected yet.")}</p>}
          {collected.map(key => <div key={key} className="sim-line sim-spread"><span className="sim-ink" style={auraInk(sim.catalog, key)}>{name(key)}</span><b>×{fmt(s.counts[key] ?? 0)}</b></div>)}
        </div>
      </>}
      {page === "Biomes" && <>
        <div className="sim-line sim-caption">
          {Object.entries(s.biome_visits).map(([biome, visits]) => <span key={biome}><span className="sim-ink" style={biomeInk(sim.catalog, biome)}>{biome}</span> · {fmt(visits)}</span>)}
        </div>
        <div className="sim-list">
          {!s.biome_log.length && <p>{t("No biome visits yet.")}</p>}
          {s.biome_log.slice(-50).reverse().map((entry, i) =>
            <div className="sim-line sim-spread" key={entry.ts + ":" + i}>
              <b className="sim-ink" style={biomeInk(sim.catalog, entry.name)}>{entry.name}</b><span>{entry.forced ? t("Forced") : t("Natural")} · {stamp(entry.ts)}</span>
            </div>)}
        </div>
      </>}
      <div className="sim-subgroup">
        {confirm ? <>
          <p className="sim-reset-warning">{t("Clear all simulator stats, talisman stacks and the current run? Your gear and preferences will stay. This cannot be undone.")}</p>
          <div className="sim-line">
            <button className="btn" onClick={() => setConfirm(false)}>{t("Keep my data")}</button>
            <button className="btn btn-stop" onClick={() => { setConfirm(false); runner.run(s => s.reset(), true); }}>{t("Reset stats")}</button>
          </div>
        </> : <button className="sim-link" onClick={() => setConfirm(true)}>{t("Reset simulator stats")}</button>}
      </div>
    </div>
  );
}
