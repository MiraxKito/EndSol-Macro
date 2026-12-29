import { readSimClock, RADIANT_NIGHT } from "./simClock.ts";
import { collectRadiantMoon, isTomorrowReady, RADIANT_FOREST, type RadiantMoon } from "./radiantForest.ts";
import { biomeMatchName, equippedEffects, type GearSlot } from "./simGear.ts";
import { addTimedBoost, EMPTY_POTIONS, POTIONS, queuePotion, resolvePotions, type ActiveBoost, type PotionKey } from "./simMix.ts";
import { buildPool, chooseBiome, drawTable, NORMAL, rollByFormula, type Aura, type Biome, type Catalog, type Choice } from "./simCatalog.ts";
import { freshStats, readSave, type DropLogEntry, type SimSave, type SimSettings } from "./simSave.ts";

type SimBiome = Biome & {
  forced: boolean;
  endsAt: number;
  startedAt: number;
  moons?: readonly RadiantMoon[];
  claimed?: boolean;
};

export type SimAlert = { type: "aura"; drop: DropLogEntry } | { type: "biome"; biome: Biome };
export const REMEMBER_ROLL_MS = 2500;
const INSTANT_MS = Math.round(1000 / 15);

type Comparison = {
  gear: string[];
  biome: string;
  phase: string;
  luck: number;
  delay: number;
  odds: Map<string, number>;
};
const TOMORROW: Aura = {
  name: "Tomorrow", label: "Tomorrow", N: 0, tier: "Challenged+", native: false, luckExempt: true,
};
const rememberTable: Choice[] = [{ aura: TOMORROW, end: 1, probability: 1 }];

function counter(map: Record<string, number>, key: string) {
  if (Object.hasOwn(Object.prototype, key)) return;
  map[key] = (map[key] || 0) + 1;
}

export class SimSession {
  catalog: Catalog;
  save: SimSave;
  running = false;
  elapsed = 0;
  clock = readSimClock(0);
  biome: SimBiome | null = null;
  potions = { ...EMPTY_POTIONS };
  timed = new Map<string, ActiveBoost>();
  skip: { name: string; left: number } | null = null;
  pinned: Comparison | null = null;
  alerts: SimAlert[] = [];
  sessionRolls = 0;
  sessionBest: Aura | null = null;
  sessionNew = 0;
  autoCount = 0;
  stopReason: "target" | "count" | "pool" | null = null;
  last: Aura | null = null;
  history: { roll: number; luck: number; bonus: boolean; spike: number }[] = [];
  readyAt = 0;
  cooldown = 0;
  remembering = false;
  private sincePocket = 0;
  private sinceLeft = 0;
  private clockOrigin = 0;
  private nextSecond = 1000;
  private gem = { luck: 0, speed: 0 };
  private random: () => number;
  private effects?: { id: string; value: ReturnType<typeof equippedEffects> };
  private pools = new Map<string, Aura[]>();
  private tables = new Map<string, Choice[]>();

  constructor(catalog: Catalog, save: unknown = {}, random = Math.random) {
    this.catalog = catalog;
    this.save = readSave(save, catalog);
    this.random = random;
  }

  get settings() { return this.save.settings; }
  get stats() { return this.save.stats; }
  get sandbox() { return this.settings.mode === "sandbox"; }
  get biomeName() { return this.biome?.name ?? NORMAL; }
  get rememberReady() { return isTomorrowReady(this.biome?.moons, this.biome?.claimed); }
  get pocketStacks() {
    const name = this.save.gauntlets.pocket;
    if (!name) return 0;
    if (name === "Overtime Talisman") return Math.min(10, 1 + Math.floor((this.elapsed - this.sincePocket) / 600_000));
    return this.stats.soul_stacks[name] || 0;
  }

  start() {
    if (this.running) return;
    this.running = true;
    this.sessionRolls = this.sessionNew = this.autoCount = 0;
    this.sessionBest = this.last = this.stopReason = null;
    this.history = [];
    this.elapsed = this.clockOrigin = this.sincePocket = this.sinceLeft = 0;
    this.readyAt = this.cooldown = 0;
    this.nextSecond = 1000;
    this.clock = readSimClock(0);
    this.randomizeGem();
  }

  close() {
    this.running = this.remembering = false;
    this.pinned = null;
    this.biome = null;
    this.clearBoosts();
    this.alerts.length = 0;
  }

  reset() {
    this.save.stats = freshStats();
    this.pinned = null;
    this.history = [];
    this.sessionRolls = this.sessionNew = this.autoCount = this.sinceLeft = 0;
    this.sincePocket = this.elapsed;
    this.sessionBest = this.last = this.stopReason = null;
    this.settings.auto_roll = false;
    this.clearBoosts();
    this.changeBiome(null, false, 0);
    this.readyAt = this.cooldown = 0;
    this.alerts.length = 0;
    this.randomizeGem();
  }

  configure(patch: Partial<SimSettings>) {
    const s = this.settings;
    const modeChanged = patch.mode !== undefined && s.mode !== patch.mode;
    if ((patch.auto_roll && !s.auto_roll) || modeChanged) {
      this.autoCount = 0;
      this.stopReason = null;
    }
    if (patch.target !== undefined || patch.stop_after !== undefined) this.stopReason = null;
    if (modeChanged && patch.mode === "honest") {
      this.clearBoosts();
      if (this.biome?.forced) this.changeBiome(null, false, 0);
    }
    Object.assign(s, patch);
    if (s.auto_roll && s.stop_after > 0 && this.autoCount >= s.stop_after) {
      this.stopReason = "count";
      s.auto_roll = false;
    }
  }

  equip(slot: GearSlot, name: string | null) {
    if (name && !this.catalog.options[slot].includes(name)) return;
    if (this.save.gauntlets[slot] === name) return;
    this.save.gauntlets[slot] = name;
    if (slot === "left") {
      this.sinceLeft = this.sessionRolls;
      this.randomizeGem();
    }
    if (slot === "pocket") this.sincePocket = this.elapsed;
  }

  arm(key: PotionKey, delta: number) {
    if (this.running && this.sandbox) queuePotion(this.potions, key, delta);
  }

  useBoost(name: string) {
    const boost = this.catalog.boosts.get(name);
    if (this.running && this.sandbox && boost) addTimedBoost(this.timed, boost, this.elapsed);
  }

  useSkip(name: string) {
    const rolls = this.catalog.skips.get(name);
    if (this.running && this.sandbox && rolls) {
      const remaining = this.skip?.name === name ? this.skip.left : 0;
      this.skip = { name, left: remaining + rolls };
    }
  }

  clearSkip() {
    this.skip = null;
  }

  clearComparison() {
    this.pinned = null;
  }

  compare() {
    const p = this.preview();
    this.pinned = {
      gear: Object.values(this.save.gauntlets).filter((name): name is string => !!name),
      biome: this.biomeName, phase: this.clock.phase, luck: p.luck, delay: p.delay,
      odds: new Map(p.choices.map(row => [row.aura.name, row.probability])),
    };
  }

  clearBoosts() {
    this.skip = null;
    this.potions = { ...EMPTY_POTIONS };
    this.timed.clear();
  }

  force(name: string, timestamp: number) {
    if (!this.running || !this.sandbox) return;
    if (name === NORMAL) this.changeBiome(null, false, timestamp);
    else {
      const b = this.catalog.biomes.get(name);
      if (b) this.changeBiome(b, true, timestamp);
    }
  }

  private changeBiome(next: Biome | null, forced: boolean, timestamp: number) {
    if (this.biome?.moons) this.clockOrigin += this.elapsed - this.biome.startedAt;
    if (this.remembering) this.readyAt = this.elapsed;
    this.remembering = false;
    this.biome = null;
    this.clock = readSimClock((this.elapsed - this.clockOrigin) / 1000);
    if (!next) return;
    this.biome = { ...next, forced, startedAt: this.elapsed, endsAt: this.elapsed + next.duration * 1000 };
    if (next.name === RADIANT_FOREST) {
      this.biome.moons = [];
      this.clock = RADIANT_NIGHT;
    }
    counter(this.stats.biome_visits, next.name);
    const log = this.stats.biome_log;
    log.push({ name: next.name, ts: timestamp, forced });
    if (log.length > 200) log.splice(0, log.length - 200);
    if (!forced && this.settings.notify_rare_biomes && next.category === "rare") {
      this.alerts.push({ type: "biome", biome: next });
    }
  }

  private gear() {
    const loadout = this.save.gauntlets;
    const context = { biome: this.biomeName, phase: this.clock.phase, pocketStacks: this.pocketStacks };
    const id = [loadout.left, loadout.right, loadout.pocket, context.biome, context.phase, context.pocketStacks].join("|");
    if (this.effects?.id !== id) this.effects = { id, value: equippedEffects(this.catalog.gears, loadout, context) };
    return this.effects.value;
  }

  private randomizeGem() {
    const limit = this.gear().randomPct;
    this.gem = { luck: 0, speed: 0 };
    if (limit > 0) this.gem[this.random() < 0.5 ? "luck" : "speed"] = this.random() * limit;
  }

  preview() {
    const settings = this.settings;
    const gear = this.gear();
    const nextRoll = this.sessionRolls + 1;
    const leftRoll = nextRoll - this.sinceLeft;
    const bonusIn = gear.removeBonus ? null : gear.bonusCd - ((leftRoll - 1) % gear.bonusCd);
    const bonus = bonusIn === 1;
    const bonusMult = bonus ? gear.bonusMult : 1;
    let spike = 1;
    for (const effect of gear.periodic) {
      // "Next N rolls" starts after the trigger. "Every Nth roll" includes it.
      const offset = effect.everyWindow > 1 ? leftRoll - 1 : leftRoll;
      if (offset >= effect.everyN && offset % effect.everyN < effect.everyWindow) spike *= effect.everyMult;
    }
    const polar = gear.instant;
    const polarShift = !!polar && leftRoll > polar.interval && (leftRoll - 1) % polar.interval < polar.count;
    const pot = resolvePotions(this.sandbox && !this.rememberReady ? this.potions : EMPTY_POTIONS);
    const native: string[] = [];
    let timedLuck = 0, timedSpeed = 0;
    if (this.sandbox && !pot.wipe) {
      for (const buff of this.timed.values()) {
        if (buff.until <= this.elapsed) continue;
        timedLuck += buff.luck;
        timedSpeed += buff.speed;
        native.push(...buff.native);
      }
    }
    const vip = settings.vip && settings.vip_plus ? 1.3 : settings.vip || settings.vip_plus ? 1.2 : 1;
    const accretion = this.biomeName === "SINGULARITY" ? 1.1 : 1;
    const base = (1 + (gear.luckPct + timedLuck + this.gem.luck) / 100) * gear.luckMult * (this.sandbox ? settings.luck : 1);
    const luck = Math.max(1, (base * bonusMult * spike + pot.special) * vip * accretion);
    const speed = Math.max(0.1, 1 + (gear.speedPct + timedSpeed + this.gem.speed) / 100);
    const sandboxSpeed = this.sandbox ? settings.speed : 1;
    const instant = polarShift ? "Polar Shift" : !pot.wipe && this.skip ? this.skip.name : null;
    const spin = settings.quick_roll ? 0 : 2000;
    const delay = Math.max(INSTANT_MS, Math.round((spin + (instant ? INSTANT_MS : 1200 / speed)) / sandboxSpeed));
    const tide = bonus ? gear.bonusAuraBiomes : [];
    const key = [this.biomeName, this.clock.phase, this.biome?.moons?.join(","), native.join(","), tide.join(",")].join("|");
    let pool = this.pools.get(key);
    if (!pool) {
      pool = buildPool(this.catalog, this.biomeName, this.clock.phase, this.biome?.moons, native, tide);
      if (this.pools.size >= 8) this.pools.clear();
      this.pools.set(key, pool);
    }
    const tableKey = key + ":" + luck + ":" + pot.gated.map(g => g.name + g.N).join(",");
    let choices = this.rememberReady ? rememberTable : this.tables.get(tableKey);
    if (!choices) {
      choices = drawTable(this.catalog, pool, luck, pot.gated);
      if (this.tables.size >= 12) this.tables.clear();
      this.tables.set(tableKey, choices);
    }
    return {
      gear, bonusIn, bonus, bonusMult, spike, instant, pot, vip, accretion, base, luck,
      delay, speed, choices, pool, gem: this.gem,
    };
  }

  nextWake(visible: boolean) {
    if (!this.running) return null;
    if (!visible) return 1000;
    const rolling = this.settings.auto_roll || this.remembering;
    const due = rolling || this.readyAt > this.elapsed ? this.readyAt : Infinity;
    const wait = Math.ceil(Math.min(this.nextSecond, due) - this.elapsed);
    return wait <= 0 ? 0 : Math.max(rolling ? 100 : 16, wait);
  }

  advance(delta: number, timestamp: number) {
    if (!this.running || !Number.isFinite(delta) || delta < 0) return;
    // Do not turn a laptop waking up into hours of rolls or a burst of alerts.
    const end = this.elapsed + Math.min(delta, 60_000);
    for (;;) {
      const rolling = this.settings.auto_roll || this.remembering;
      const next = Math.min(this.nextSecond, rolling ? Math.max(this.elapsed, this.readyAt) : Infinity);
      if (next > end) break;
      this.elapsed = next;
      const at = Math.round(timestamp - (end - next));
      if (next === this.nextSecond) {
        this.nextSecond += 1000;
        this.stats.playtime_s++;
        this.expire(at);
        const previousMinute = this.clock.minute;
        if (!this.biome?.moons) this.clock = readSimClock((next - this.clockOrigin) / 1000);
        if (!this.biome) {
          const aurora = this.catalog.biomes.get("AURORA");
          const atTen = previousMinute < 600 && this.clock.minute >= 600;
          const spawn = aurora && atTen && this.random() < aurora.chance ? aurora
            : chooseBiome(this.catalog, this.gear().biomeMult, this.random);
          if (spawn) this.changeBiome(spawn, false, at);
        }
      }
      if ((this.settings.auto_roll || this.remembering) && next >= this.readyAt) this.roll(at);
    }
    this.elapsed = end;
    this.expire(timestamp);
  }

  private expire(at: number) {
    if (this.biome && this.elapsed >= this.biome.endsAt) this.changeBiome(null, false, at);
    for (const [slot, boost] of this.timed) if (boost.until <= this.elapsed) this.timed.delete(slot);
  }

  manual(timestamp: number) {
    if (!this.running || this.settings.auto_roll || this.remembering || this.elapsed < this.readyAt) return;
    this.roll(timestamp);
  }

  private roll(timestamp: number) {
    this.expire(timestamp);
    if (this.rememberReady && !this.remembering) {
      this.remembering = true;
      this.cooldown = REMEMBER_ROLL_MS;
      this.readyAt = this.elapsed + this.cooldown;
      return;
    }
    const remembered = this.remembering;
    this.remembering = false;
    const p = this.preview();
    const aura = rollByFormula(p.choices, this.random)?.aura;
    if (!aura) {
      this.settings.auto_roll = false;
      this.stopReason = "pool";
      return;
    }

    this.last = aura;
    this.cooldown = p.delay;
    this.readyAt = this.elapsed + this.cooldown;
    const stats = this.stats;
    this.sessionRolls++;
    stats.rolls++;
    if (!stats.unique_auras.includes(aura.name)) {
      stats.unique_auras.push(aura.name);
      this.sessionNew++;
    }
    counter(stats.counts, aura.name);
    if (aura.N > (stats.rarest?.rarity ?? 0)) stats.rarest = { name: aura.name, rarity: aura.N };
    if (aura.N > (this.sessionBest?.N ?? 0)) this.sessionBest = aura;
    const fx: string[] = [];
    if (!remembered) {
      if (p.bonus) fx.push("Bonus ×" + p.bonusMult);
      if (p.spike > 1) fx.push("×" + p.spike);
      if (p.instant) fx.push(p.instant);
      if (p.gear.jackpotCoins && biomeMatchName(aura.name) === "JACKPOT") {
        stats.jackpot_coins += p.gear.jackpotCoins;
        fx.push("+" + p.gear.jackpotCoins + " Coins");
      }
      if (p.bonus && p.gear.darkPointChance > 0 && this.random() < p.gear.darkPointChance) {
        stats.dark_points += p.gear.darkPoints;
        fx.push("+" + p.gear.darkPoints + " Dark Point");
      }
      if (p.accretion > 1) fx.push("Accretion Disk");
      if (aura.native) fx.push("Native");
      fx.push(...p.pot.used);
      if (this.skip && (p.pot.wipe || --this.skip.left <= 0)) this.skip = null;
      if (p.pot.wipe) this.timed.clear();
      else for (const buff of this.timed.values()) fx.push(buff.name);
      if (this.sandbox) for (const { key } of POTIONS) if (this.potions[key]) this.potions[key]--;
    }

    const entry: DropLogEntry = {
      name: aura.name, rarity: aura.N, tier: aura.tier, biome: this.biomeName,
      ts: timestamp, fx, mode: this.settings.mode, luck: remembered ? undefined : p.luck,
    };
    stats.log.unshift(entry);
    if (stats.log.length > 25) stats.log.pop();
    this.history.push({ roll: this.sessionRolls, luck: p.luck, bonus: p.bonus, spike: p.spike });
    if (this.history.length > 60) this.history.shift();
    if (remembered || aura.N >= this.settings.notify_aura_min_rarity) this.alerts.push({ type: "aura", drop: entry });

    if (this.biome?.moons) {
      this.biome.moons = collectRadiantMoon(this.biome.moons, aura.name);
      if (remembered) this.biome.claimed = true;
    }
    if (this.biomeName === "SINGULARITY" && biomeMatchName(aura.name) === "ASTRAIOS") {
      this.changeBiome(null, false, timestamp);
    }
    const pocket = this.save.gauntlets.pocket;
    if (pocket && /^Soul (Collector|Master)'s Talisman$/.test(pocket)
        && biomeMatchName(aura.name) === "LOST SOUL" && this.pocketStacks < p.gear.stackLimit) {
      counter(stats.soul_stacks, pocket);
    }
    if (p.gear.randomPct && (this.sessionRolls - this.sinceLeft) % 10 === 0) this.randomizeGem();

    if (this.settings.auto_roll) {
      this.autoCount++;
      if (this.settings.stop_on_target && this.settings.target === aura.name) this.stopReason = "target";
      else if (this.settings.stop_after > 0 && this.autoCount >= this.settings.stop_after) this.stopReason = "count";
      if (this.stopReason) this.settings.auto_roll = false;
    }
  }
}
