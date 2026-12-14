import type { Catalog } from "./simCatalog.ts";
import { type Loadout } from "./simGear.ts";

export type SimSettings = {
  mode: "honest" | "sandbox";
  speed: number;
  luck: number;
  auto_roll: boolean;
  quick_roll: boolean;
  notify_aura_min_rarity: number;
  notify_rare_biomes: boolean;
  discord_enabled: boolean;
  discord_webhook_url: string;
  vip: boolean;
  vip_plus: boolean;
  target: string;
  stop_on_target: boolean;
  stop_after: number;
};

export type DropLogEntry = {
  name: string;
  rarity: number;
  tier: string;
  biome: string;
  ts: number;
  fx?: string[];
  luck?: number;
  mode?: SimSettings["mode"];
};
export type SimStats = {
  rolls: number;
  unique_auras: string[];
  counts: Record<string, number>;
  rarest: { name: string; rarity: number } | null;
  biome_visits: Record<string, number>;
  playtime_s: number;
  log: DropLogEntry[];
  biome_log: { name: string; ts: number; forced: boolean }[];
  soul_stacks: Record<string, number>;
  jackpot_coins: number;
  dark_points: number;
};

export type SimSave = {
  version: number;
  stats: SimStats;
  settings: SimSettings;
  gauntlets: Loadout;
};

export function freshStats(): SimStats {
  return {
    rolls: 0, unique_auras: [], counts: {}, rarest: null, biome_visits: {},
    playtime_s: 0, log: [], biome_log: [], soul_stacks: {}, jackpot_coins: 0, dark_points: 0,
  };
}

function object(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function count(n: unknown, min = 0, max = Number.MAX_SAFE_INTEGER) {
  return Number.isFinite(Number(n)) ? Math.max(min, Math.min(max, Math.trunc(Number(n)))) : min;
}

function totals(input: unknown) {
  const values = Object.entries(object(input))
    .filter(([name, n]) => name.length && count(n) && !Object.hasOwn(Object.prototype, name))
    .map(([name, n]) => [name, count(n)] as const);
  return Object.fromEntries(values);
}

export function readSave(input: unknown, catalog: Catalog): SimSave {
  const raw = object(input);
  const s = object(raw.settings);
  const stats = object(raw.stats);
  const rarest = object(stats.rarest);
  const counts = totals(stats.counts);
  const gl = object(raw.gauntlets);
  const gauntlets: Loadout = { left: null, right: null, pocket: null };
  for (const key of ["left", "right", "pocket"] as const) {
    const name = gl[key];
    if (typeof name === "string" && catalog.options[key].includes(name)) gauntlets[key] = name;
  }
  const collected = Array.isArray(stats.unique_auras) ? stats.unique_auras.filter(n => typeof n === "string" && n) : [];
  const log = (Array.isArray(stats.log) ? stats.log : []).filter(v => typeof v?.name === "string").slice(0, 25);
  const visits = (Array.isArray(stats.biome_log) ? stats.biome_log : []).filter(v => typeof v?.name === "string").slice(-200);
  const modes = new Set(["honest", "sandbox"]);
  return {
    version: 2,
    gauntlets,
    settings: {
      mode: s.mode === "sandbox" ? "sandbox" : "honest",
      speed: [1, 2, 3, 5].includes(Number(s.speed)) ? Number(s.speed) : 1,
      luck: count(s.luck, 1, 100_000_000),
      auto_roll: s.auto_roll === true,
      quick_roll: s.quick_roll !== false,
      notify_aura_min_rarity: count(s.notify_aura_min_rarity, 99_000_000),
      notify_rare_biomes: s.notify_rare_biomes !== false,
      discord_enabled: s.discord_enabled === true,
      discord_webhook_url: typeof s.discord_webhook_url === "string" ? s.discord_webhook_url : "",
      vip: s.vip === true,
      vip_plus: s.vip_plus === true,
      target: typeof s.target === "string" ? s.target : "",
      stop_on_target: s.stop_on_target === true,
      stop_after: count(s.stop_after, 0, 1_000_000),
    },
    stats: {
      rolls: count(stats.rolls),
      unique_auras: [...new Set([...collected, ...Object.keys(counts)])],
      counts,
      rarest: typeof rarest.name === "string" && count(rarest.rarity)
        ? { name: rarest.name, rarity: count(rarest.rarity) } : null,
      playtime_s: count(stats.playtime_s),
      biome_visits: totals(stats.biome_visits),
      soul_stacks: totals(stats.soul_stacks),
      jackpot_coins: count(stats.jackpot_coins),
      dark_points: count(stats.dark_points),
      log: log.map(v => ({
        name: v.name, rarity: count(v.rarity), tier: String(v.tier ?? ""), biome: String(v.biome ?? ""),
        ts: count(v.ts, 0, 8_640_000_000_000_000), luck: Number.isFinite(v.luck) ? v.luck : undefined,
        mode: modes.has(v.mode) ? v.mode : undefined,
        fx: Array.isArray(v.fx) ? v.fx.map(String) : undefined,
      })),
      biome_log: visits.map(v => ({ name: v.name, ts: count(v.ts, 0, 8_640_000_000_000_000), forced: v.forced === true })),
    },
  };
}

export class SimWriter {
  private pending: SimSave | null = null;
  private running: Promise<boolean> | null = null;
  private write: (data: SimSave) => Promise<boolean>;

  constructor(write: (data: SimSave) => Promise<boolean>) {
    this.write = write;
  }

  save(data: SimSave) {
    // Bridge calls can overlap on the same .tmp file. Only queue the latest snapshot.
    this.pending = structuredClone(data);
    this.running ??= this.drain();
    return this.running;
  }

  private async drain() {
    let ok = false;
    try {
      while (this.pending) {
        const payload = this.pending;
        this.pending = null;
        try {
          ok = await Promise.resolve().then(() => this.write(payload));
        } catch {
          ok = false;
        }
      }
      return ok;
    } finally {
      this.running = null;
    }
  }
}
