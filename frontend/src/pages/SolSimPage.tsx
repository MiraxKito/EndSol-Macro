import { useContext, useEffect, useReducer, useRef, useState, type CSSProperties } from "react";
import RadiantForestOverlay from "../components/RadiantForestOverlay";
import ToggleSwitch from "../components/ToggleSwitch";
import { PanelEffectsContext } from "../contexts/PanelEffectsContext";
import { formatSimClock } from "../data/simClock";
import { NORMAL } from "../data/simCatalog";
import { SimRunner } from "../data/simRunner";
import { useT } from "../i18n";
import { Alerts, Effects, Loadout } from "./solsim/Controls";
import { Goals, Journal } from "./solsim/Journal";
import { delay, display, fmt, span, type SimPanel } from "./solsim/format";
import { auraInk, biomeInk } from "./solsim/colors";
import "./SolSimPage.css";

const GLITCH_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ#$%&@!?<>/\\|0123456789";
const GlitchLabel = ({ text }: { text: string }) => {
  const [shown, setShown] = useState(text);
  useEffect(() => {
    const id = window.setInterval(() => {
      setShown(text.split("").map(ch =>
        ch === " " || Math.random() < 0.78
          ? ch
          : GLITCH_GLYPHS[Math.floor(Math.random() * GLITCH_GLYPHS.length)],
      ).join(""));
    }, 350);
    return () => window.clearInterval(id);
  }, [text]);
  return <>{shown}</>;
};

const GlitchSquares = () => {
  const ref = useRef<HTMLCanvasElement | null>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const COLORS = ["#ff3b6b", "#ffd93d", "#3ddc97", "#4fc3f7", "#c77dff", "#ff8a3d", "#ffffff", "#00ffc8"];
    type Block = { x: number; y: number; w: number; h: number; age: number; life: number; color: string };
    const blocks: Block[] = [];
    let width = 0;
    let height = 0;
    let frame = 0;
    let last = 0;
    const resize = () => {
      const dpr = Math.min(1.25, window.devicePixelRatio || 1);
      width = canvas.clientWidth || window.innerWidth;
      height = canvas.clientHeight || window.innerHeight;
      canvas.width = Math.max(1, Math.floor(width * dpr));
      canvas.height = Math.max(1, Math.floor(height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    window.addEventListener("resize", resize);
    const spawn = () => {
      const size = 8 + Math.random() * 30;
      const life = 6 + Math.floor(Math.random() * 14);
      blocks.push({
        x: Math.random() * Math.max(1, width - size),
        y: Math.random() * Math.max(1, height - size),
        w: size,
        h: size * (0.35 + Math.random() * 1.3),
        age: 0,
        life,
        color: COLORS[Math.floor(Math.random() * COLORS.length)],
      });
    };
    let raf = 0;
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      if (now - last < 40) return;
      last = now;
      frame++;
      ctx.clearRect(0, 0, width, height);
      const wanted = 10 + Math.floor(Math.random() * 12);
      while (blocks.length < wanted) spawn();
      if (frame % 3 === 0) spawn();
      for (let i = blocks.length - 1; i >= 0; i--) {
        const b = blocks[i];
        b.age++;
        if (b.age >= b.life) { blocks.splice(i, 1); continue; }
        const t = b.age / b.life;
        const fade = t < 0.25 ? t / 0.25 : (1 - (t - 0.25) / 0.75);
        ctx.globalAlpha = 0.55 * Math.max(0, fade);
        ctx.fillStyle = b.color;
        ctx.fillRect(b.x, b.y, b.w, b.h);
      }
      ctx.globalAlpha = 1;
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, []);
  return <canvas ref={ref} className="sim-fx sim-fx-glitch-squares" />;
};

function BiomeImage({ url }: { url: string }) {
  const [image, setImage] = useState("");
  useEffect(() => {
    let mounted = true;
    const thumbnail = window.pywebview?.api?.ensure_media_thumbnail;
    if (url && thumbnail) {
      void Promise.resolve().then(() => thumbnail(url, 512)).then(res => {
        if (mounted && res?.success && res.static_preview && res.local_url) setImage(String(res.local_url));
      }).catch(() => undefined);
    }
    return () => { mounted = false; };
  }, [url]);
  return image ? <img src={image} alt="" draggable={false} /> : null;
}

function World({ sim, next, runner, configure, visible }: SimPanel & { visible: boolean }) {
  const t = useT();
  const quality = useContext(PanelEffectsContext);
  const biome = sim.biome;
  const name = sim.biomeName;
  const normal = sim.catalog.biomes.get(NORMAL);
  const preview = biome?.preview || normal?.preview || "";
  const remaining = Math.max(0, sim.readyAt - sim.elapsed);
  const remembering = sim.rememberReady || sim.remembering;
  const auto = sim.settings.auto_roll;
  const label = sim.remembering ? t("Remembering…") : remembering ? t("Remember") : t("Roll");
  const bonus = next.bonusIn === null ? t("Off")
    : next.bonus ? "×" + fmt(next.gear.bonusMult) + " · " + t("Next up")
    : fmt(next.gear.bonusCd - next.bonusIn) + " / " + fmt(next.gear.bonusCd);
  const fx = name === "DREAMSPACE" ? "dream" : name === "CYBERSPACE" ? "cyber" : name === "SINGULARITY" ? "sing" : "";
  const glitch = name === "GLITCHED";
  const motion = visible && quality !== "static";
  const last = sim.last;
  const target = sim.settings.target;
  const limit = sim.settings.stop_after;
  return (
    <>
      {visible && biome?.moons && <RadiantForestOverlay moons={biome.moons} ready={sim.rememberReady}
        remembering={sim.remembering} claimed={!!biome.claimed} />}
      {motion && quality === "full" && glitch && <GlitchSquares />}
      {visible && fx && <div aria-hidden className={"sim-fx sim-fx-" + fx} data-quality={quality} />}
      <section className="card sim-world" style={{ "--sim-color": biome?.color ?? normal?.color ?? "var(--accent)" } as CSSProperties}>
        <div className="sim-art">
          {visible && preview && <BiomeImage key={preview} url={preview} />}
          <div className="sim-world-info">
            <div className="sim-line sim-spread">
              <strong className="sim-ink" style={biomeInk(sim.catalog, name)}>{glitch && motion ? <GlitchLabel text={name} /> : name}</strong>
              <time className="sim-clock" data-phase={sim.clock.phase} dateTime={formatSimClock(sim.clock.minute)}
                title={t(sim.clock.phase === "day" ? "Daytime" : "Nighttime")}>
                {formatSimClock(sim.clock.minute)}
              </time>
            </div>
            {biome && <span>{span(Math.max(0, Math.ceil((biome.endsAt - sim.elapsed) / 1000)))}
              {biome.forced && " · " + t("Forced")}</span>}
            <div className="sim-result">
              <small>{last ? "#" + fmt(sim.sessionRolls) + " · " + last.tier : t("This session")}</small>
              {last
                ? <b className="sim-ink" style={auraInk(sim.catalog, last.name, last.tier, last.N)}>{last.label}</b>
                : <b>{t("Ready to roll")}</b>}
              <span>{last ? [last.N ? "1 / " + fmt(last.N) : t("Seven Radiant Moons"), last.native && t("Native rarity")].filter(Boolean).join(" · ")
                : t("Roll once or turn on auto-roll.")}</span>
            </div>
          </div>
        </div>
        <div className="sim-rolling">
          <div className="sim-line sim-spread">
            <span>{t("Next luck")} <b>{remembering ? "—" : "×" + fmt(next.luck)}</b></span>
            <span>{t("Bonus")} <b>{remembering ? "—" : bonus}</b></span>
          </div>
          <button className={"sim-roll-btn" + (remembering ? " sim-roll-btn--remember" : "")}
            aria-busy={sim.remembering} disabled={auto || remaining > 0 || sim.remembering}
            onClick={() => runner.run((s, now) => s.manual(now))}>
            {remaining > 0 && <span key={sim.readyAt} className={"sim-roll-btn__fill" + (motion ? " sim-roll-btn__fill--anim" : "")}
              style={{ animationDuration: sim.cooldown + "ms", animationDelay: remaining - sim.cooldown + "ms" }} />}
            {["tl", "tr", "bl", "br"].map(pos => <span className={"sim-roll-btn__corner sim-roll-btn__corner--" + pos} key={pos} />)}
            <span className="sim-roll-btn__text">{label}</span>
          </button>
          <div className="sim-line sim-speed">
            <ToggleSwitch label={t("Auto-roll")} checked={auto} onChange={auto_roll => configure({ auto_roll })} />
            <ToggleSwitch label={t("Quick roll")} checked={sim.settings.quick_roll} onChange={quick_roll => configure({ quick_roll })} />
          </div>
          <div className="sim-line sim-spread sim-caption">
            <span>{remembering ? t("Seven Radiant Moons") : (next.instant ? next.instant + " · " : "") + delay(next.delay) + " " + t("s / roll")}</span>
            <span>{t("New auras")}: <b>{fmt(sim.sessionNew)}</b></span>
          </div>
        </div>
      </section>
      {(sim.stopReason || auto && (target || limit > 0)) && <div className="sim-line sim-feedback" role="status">
        {sim.stopReason === "pool" ? t("No rollable auras found. Close the simulator and reload its data.")
          : sim.stopReason === "target" ? t("Target reached. Auto-roll stopped.") + " " + display(target)
          : sim.stopReason === "count" ? t("Roll limit reached. Auto-roll stopped.")
          : <>
            {target && <span>{t("Target aura")}: {display(target)}</span>}
            {limit > 0 && <span>{fmt(sim.autoCount)} / {fmt(limit)}</span>}
          </>}
      </div>}
    </>
  );
}

const pages = { Gear: Loadout, Effects, "Odds & goals": Goals, Journal, Alerts };

export default function SolSimPage({ active = true }: { active?: boolean }) {
  const t = useT();
  const [, redraw] = useReducer(value => value + 1, 0);
  const [runner] = useState(() => new SimRunner(redraw));
  const [tab, select] = useState<keyof typeof pages>("Gear");
  useEffect(() => () => runner.dispose(), [runner]);
  useEffect(() => {
    const sync = () => runner.setVisible(active && !document.hidden);
    const save = () => runner.flush();
    sync();
    document.addEventListener("visibilitychange", sync);
    window.addEventListener("pagehide", save);
    return () => {
      document.removeEventListener("visibilitychange", sync);
      window.removeEventListener("pagehide", save);
    };
  }, [runner, active]);

  const sim = runner.session;
  const visible = active && runner.visible;
  const current = tab === "Effects" && !sim?.sandbox ? "Gear" : tab;
  const Panel = pages[current];
  const panel: SimPanel | null = sim?.running ? {
    sim, runner, next: sim.preview(), configure: patch => runner.run(s => s.configure(patch), true),
  } : null;
  const stats = sim?.stats;
  const toast = runner.toast;
  const away = runner.away;
  return (
    <div className="page-container sim-page" data-no-i18n>
      <header className="page-header sim-line sim-spread">
        <h2>Sol's Sim</h2>
        <div className="sim-line">
          {panel && <select className="form-input" aria-label={t("Simulation mode")} value={panel.sim.settings.mode}
            onChange={e => {
              const mode = e.target.value === "sandbox" ? "sandbox" : "honest";
              panel.configure({ mode });
              if (mode === "sandbox" || tab === "Effects") select(mode === "sandbox" ? "Effects" : "Gear");
            }}>
            <option value="honest">{t("Honest")}</option>
            <option value="sandbox">{t("Sandbox")}</option>
          </select>}
          {(panel || runner.saving === "error") && <button className="btn" disabled={runner.saving === "busy"}
            onClick={() => runner.saveNow()}>{t(runner.saving === "busy" ? "Saving…" : runner.saving === "ok" ? "Saved" : "Save now")}</button>}
          {panel
            ? <button className="btn" onClick={() => runner.run(s => s.close())}>{t("Close simulator")}</button>
            : <button className="btn" disabled={runner.loading} onClick={() => void runner.load()}>{t("Reload data")}</button>}
        </div>
      </header>
      {runner.saving === "error" && <p className="sim-warn" role="alert">{t("Could not save your simulator progress. Try Save now again.")}</p>}
      {runner.failed && <p className="sim-warn" role="alert">{t("Could not read the catalog or your save. Your previous data is untouched. Try Reload data.")}</p>}
      {runner.loading && <p className="sim-caption" role="status">{t("Loading your simulator and the local catalog…")}
        {runner.attempt > 0 && " (" + runner.attempt + " / 30)"}</p>}
      {!runner.loading && sim && stats && !panel && (
        <section className="card sim-cover">
          <h3>{t("Try a loadout")}</h3>
          <p>{t("Compare devices, check your chances or roll for a specific aura. Your Roblox inventory stays as it is.")}</p>
          <div className="sim-totals">
            <div><small>{t("Total rolls")}</small><b>{fmt(stats.rolls)}</b></div>
            <div><small>{t("Unique auras")}</small><b>{fmt(stats.unique_auras.length)}</b></div>
            <div><small>{t("Time played")}</small><b>{span(stats.playtime_s)}</b></div>
            <div><small>{t("Rarest drop")}</small>{stats.rarest
              ? <b className="sim-ink" style={auraInk(sim.catalog, stats.rarest.name, undefined, stats.rarest.rarity)}>{display(stats.rarest.name)}</b>
              : <b>—</b>}</div>
          </div>
          <div className="sim-line">
            <button className="btn btn-accent" onClick={() => runner.run(s => s.start())}>{t("Launch simulator")}</button>
            <span>{t(sim.sandbox ? "Sandbox" : "Honest")}{sim.settings.auto_roll && " · " + t("Auto-roll on")}</span>
          </div>
          <p className="sim-caption">{t("Your session keeps running on other tabs. Close the simulator to stop it.")}</p>
        </section>
      )}
      {panel && <>
        <World {...panel} visible={visible} />
        {visible && toast && <div className="sim-toast" role="status">
          {toast.type === "aura"
            ? <><b className="sim-ink" style={auraInk(panel.sim.catalog, toast.drop.name, toast.drop.tier, toast.drop.rarity)}>{display(toast.drop.name)}</b>
              {" · "}{toast.drop.rarity ? "1 / " + fmt(toast.drop.rarity) : t("Seven Radiant Moons")}</>
            : <><b className="sim-ink" style={biomeInk(panel.sim.catalog, toast.biome.name)}>{toast.biome.name}</b> · {toast.biome.chanceText}</>}
        </div>}
        {away && <div className="sim-line sim-feedback sim-spread" role="status">
          <span>{t("While you were away")}: {fmt(away.rolls)} {t("rolls")} · {t("New auras")}: {fmt(away.discovered)}</span>
          <button className="sim-link" onClick={() => runner.dismissAway()}>{t("Hide summary")}</button>
        </div>}
        <nav className="sim-tabs" aria-label={t("Simulator controls")}>
          {(Object.keys(pages) as (keyof typeof pages)[]).filter(key => key !== "Effects" || panel.sim.sandbox).map(key =>
            <button key={key} aria-pressed={key === current} onClick={() => select(key)}>{t(key)}</button>)}
        </nav>
        <section className="card sim-body"><Panel {...panel} /></section>
        <p className="sim-caption sim-boundary">{panel.sim.sandbox
          ? t("Switching to Honest clears forced biomes, potions and runes. Your collection stays.")
          : t("Honest follows the clock. Switch to Sandbox to try potions, change luck or start a biome.")}</p>
      </>}
    </div>
  );
}
