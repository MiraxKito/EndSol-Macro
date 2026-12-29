import { RADIANT_FOREST, canRollRadiantAura, type RadiantMoon } from "./radiantForest.ts";
import { biomeMatchName, parseGauntletFx, gearSlots, type GearRow, type GearSlot } from "./simGear.ts";
import { skipPotions, timedBoosts, type ItemRow } from "./simMix.ts";

export type AuraRow = {
  name?: string; display_name?: string; rarity?: number; rarity_name?: string; native_rarity?: number;
  exclusive_biome?: unknown; exclusive_biomes?: unknown[]; native_biome?: unknown;
  flags?: string[]; limited?: boolean; rarity_is_potion?: boolean; is_exclusive?: boolean;
  obtainment?: string; obtainment_type?: string; luck_exempt?: boolean; availability?: string;
  event_rolls?: Record<string, { rarity: number; phase?: Phase }>;
};
type BiomeRow = {
  name?: string; color?: string; category?: string; duration?: string;
  spawn_chance?: string; preview_url?: string; thumbnail_url?: string; availability?: string;
};
export type Sources = {
  auras: Record<string, AuraRow>;
  biomes: Record<string, BiomeRow>;
  gauntlets: Record<string, GearRow>;
  items: Record<string, ItemRow>;
};
export type Aura = {
  name: string;
  label: string;
  N: number;
  tier: string;
  native: boolean;
  luckExempt: boolean;
};
export type Biome = {
  name: string;
  color: string;
  preview: string;
  category: string;
  duration: number;
  chance: number;
  chanceText: string;
};
export type Catalog = ReturnType<typeof makeCatalog>;
export type Phase = "day" | "night";
export const NORMAL = "NORMAL";

const EXCLUDED_FLAGS = new Set(["craftable", "limited", "unobtainable", "dev_exclusive", "unreleased", "removed"]);
const EXCLUDED_TYPES = new Set(["potion", "quest_reward", "unobtainable", "craftable", "dev_exclusive", "removed"]);
const EXCLUDED_TIERS = new Set(["event", "dev exclusive", "removed"]);
const EXCLUDED_BIOMES = new Set(["PUMPKIN MOON", "GRAVEYARD", "BLOOD RAIN", "THE LIMBO", "DAYTIME", "NIGHTTIME", "TIME"]);
const BOSS_AURAS = new Set(["FRAGMENTS OF THE CRIMSON MOON", "NEFERKHAF", "MEMORY", "OBLIVION"]);
const NOT_PER_SECOND = new Set([NORMAL, "GLITCHED", "SINGULARITY", "CYBERSPACE", "AURORA", RADIANT_FOREST]);

const ready = (a: { availability?: string }) => !a.availability || a.availability === "available";
const validN = (n: unknown) => Number.isFinite(Number(n)) && Number(n) > 0;
const tierNames = ["Basic", "Epic", "Unique", "Legendary", "Mythic", "Exalted", "Glorious", "Transcendent", "Challenged", "Challenged+"];
const fallbackTiers = [0, 1000, 10000, 100000, 1000000, 10000000, 100000000, 1000000000];

export function auraTier(row: AuraRow | undefined, n: number) {
  const name = String(row?.rarity_name ?? "").trim().toLowerCase();
  return tierNames.find(tier => name === tier.toLowerCase()) ?? tierNames[Math.max(0, fallbackTiers.filter(min => n >= min).length - 1)];
}

function splitRefs(raw: unknown) {
  return String(raw ?? "").split(/\s+OR\s+|,|\/(?!\d)/i).map(biomeMatchName).filter(x => x && x !== "NONE");
}

function refs(raw: unknown) {
  return splitRefs(Array.isArray(raw) ? raw[0] : raw);
}

export function isSimRollable(name: string, a: AuraRow) {
  const eventRoll = a.availability === "available" && !!a.event_rolls && Object.values(a.event_rolls).some(r => validN(r?.rarity));
  if (!ready(a) || a.rarity_is_potion || (a.limited && !eventRoll) || !validN(a.rarity) && !validN(a.native_rarity)) return false;
  if (Array.isArray(a.flags) && a.flags.some(f => EXCLUDED_FLAGS.has(String(f).toLowerCase()) && !(eventRoll && f.toLowerCase() === "limited"))) return false;
  if (EXCLUDED_TYPES.has(String(a.obtainment_type ?? "").toLowerCase())) return false;
  const tier = String(a.rarity_name ?? "").toLowerCase();
  if (EXCLUDED_TIERS.has(tier) && !(eventRoll && tier === "event")) return false;
  if (/only rolls while\b.*\bis active/i.test(a.obtainment ?? "")) return false;
  return !BOSS_AURAS.has(biomeMatchName(name.split("|")[0]));
}

function biomeDuration(desc: string) {
  let total = 0;
  // Durations often repeat the same time in brackets.
  for (const [, value, unit] of desc.replace(/\(.*?\)/g, " ").matchAll(/(\d+)\s*(h(?:ours?|rs?)?|m(?:in(?:ute)?s?)?|s(?:ec(?:ond)?s?)?)\b/gi)) {
    const multiplier = { h: 3600, m: 60, s: 1 }[unit[0].toLowerCase()] ?? 1;
    total += Number(value) * multiplier;
  }
  return total;
}

function biomeChance(desc: string) {
  const match = desc.match(/1\s*(?:in|\/)\s*([\d,]+(?:\.\d+)?)/i);
  const n = Number(match?.[1].replaceAll(",", ""));
  return validN(n) ? Math.min(1, 1 / n) : 0;
}

export function makeCatalog(data: Sources) {
  const biomes = new Map<string, Biome>();
  const natural: Biome[] = [];
  const commonNatives = new Set(["DAYTIME", "NIGHTTIME"]);
  for (const [key, b] of Object.entries(data.biomes)) {
    const name = biomeMatchName(b?.name || key);
    const category = String(b?.category || "").toLowerCase();
    const currentEvent = category === "event" && b?.availability === "available" && name === "AURORA";
    if (!b || !ready(b) || EXCLUDED_BIOMES.has(name) || (!currentEvent && !["biome", "weather", "rare"].includes(category))) continue;
    const chanceText = String(b.spawn_chance || "");
    const chance = biomeChance(chanceText);
    const duration = biomeDuration(String(b.duration || ""));
    if (name !== NORMAL && !duration) continue;
    // The bundled catalog predates the tracker's preview field. Never read a user override as game art.
    const preview = String(b.preview_url ?? b.thumbnail_url ?? "").trim();
    const biome = {
      name, category, duration, chance, chanceText,
      color: /^#[\da-f]{6}$/i.test(b.color ?? "") ? String(b.color) : "#9079de",
      preview: /^https:\/\/(?:sol-rng\.fandom\.com\/wiki\/Special:FilePath\/|static\.wikia\.nocookie\.net\/sol-rng\/)/i.test(preview) ? preview : "",
    };
    biomes.set(name, biome);
    if (category !== "rare" && category !== "event") commonNatives.add(name);
    if (!NOT_PER_SECOND.has(name) && chance && !/via |after |per night|per day|admin|summon|replace/i.test(chanceText)) {
      natural.push(biome);
    }
  }

  const allowed = (ref: string) => commonNatives.has(ref) || biomes.has(ref);
  const byName = new Map<string, AuraRow>();
  const entries = [];
  for (const [key, raw] of Object.entries(data.auras)) {
    if (!raw || typeof raw !== "object") continue;
    const name = String(raw.name || key).trim();
    if (!name || byName.has(name)) continue;
    byName.set(name, raw);
    if (!isSimRollable(name, raw)) continue;
    const exclusive = refs(raw.exclusive_biome);
    if (Array.isArray(raw.exclusive_biomes)) exclusive.push(...raw.exclusive_biomes.flatMap(splitRefs));
    const native = refs(raw.native_biome);
    if ((raw.is_exclusive || exclusive.length) && !exclusive.some(allowed)) continue;
    // A native bonus in a closed biome is different from an exclusive drop.
    if (!exclusive.length && native.length && !native.some(allowed) && !validN(raw.rarity)) continue;
    entries.push({
      raw, name, exclusive, native,
      label: String(raw.display_name || name.replaceAll("_", " ")),
    });
  }

  const gears = new Map<string, ReturnType<typeof parseGauntletFx>>();
  const options: Record<GearSlot, string[]> = { left: [], right: [], pocket: [] };
  for (const [name, g] of Object.entries(data.gauntlets)) {
    const slot = (Object.keys(gearSlots) as GearSlot[]).find(k => gearSlots[k] === (g?.slot || g?.category));
    if (!slot) continue;
    gears.set(name, parseGauntletFx(g));
    options[slot].push(name);
  }
  for (const list of Object.values(options)) list.sort((a, b) => a.localeCompare(b));
  return {
    entries, byName, natural, biomes, commonNatives, gears, options,
    boosts: timedBoosts(data.items), skips: skipPotions(data.items),
  };
}

export function buildPool(
  catalog: Catalog, biome: string, phase: Phase, moons: readonly RadiantMoon[] | undefined,
  nativeAccess: string[] = [], tide: string[] = [],
) {
  const active = new Set([biome, phase === "day" ? "DAYTIME" : "NIGHTTIME", ...tide]);
  const nativeActive = new Set([...active, ...nativeAccess]);
  if (biome === "GLITCHED" || nativeAccess.includes("*")) {
    for (const ref of catalog.commonNatives) nativeActive.add(ref);
  }
  const pool: Aura[] = [];
  for (const { raw, name, label, exclusive, native } of catalog.entries) {
    if (!canRollRadiantAura(name, biome === RADIANT_FOREST ? moons : undefined)) continue;
    if (biome === "NULL" && name.toUpperCase() === "BREAKTHROUGH") continue;
    if (raw.event_rolls && raw.availability === "available") {
      const roll = raw.event_rolls[biome];
      if (roll && validN(roll.rarity) && (!roll.phase || roll.phase === phase)) {
        pool.push({ name, label, N: roll.rarity, native: true, tier: auraTier(raw, roll.rarity), luckExempt: !!raw.luck_exempt });
      }
      continue;
    }
    if (exclusive.length && !exclusive.some(ref => active.has(ref))) continue;
    const inNative = native.some(ref => nativeActive.has(ref)) && validN(raw.native_rarity);
    const N = Number(inNative || (exclusive.length && !validN(raw.rarity)) ? raw.native_rarity : raw.rarity);
    if (!validN(N)) continue;
    pool.push({ name, label, N, native: inNative, tier: auraTier(raw, N), luckExempt: !!raw.luck_exempt });
  }
  return pool.sort((a, b) => b.N - a.N);
}

export type Choice = { aura: Aura; probability: number; end: number };

export function drawTable(catalog: Catalog, pool: Aura[], luck: number, gates: { name: string; N: number }[]) {
  const fixed = pool.filter(a => a.luckExempt);
  for (const { name, N } of gates) {
    const record = catalog.byName.get(name) ?? catalog.byName.get(name.replaceAll(" ", "_"));
    fixed.push({ name, label: name, N, tier: auraTier(record, N), luckExempt: true, native: false });
  }
  if (gates.length) fixed.sort((a, b) => b.N - a.N);

  // The chance of reaching this row depends on all the rarer rolls missing.
  // Cache that walk once for both the roll and the odds shown in the panel.
  const table: Choice[] = [];
  let previous = 0;
  const add = (aura: Aura, denominator: number) => {
    const probability = (1 - previous) / denominator;
    if (probability <= 0) return;
    previous += probability;
    table.push({ aura, probability, end: previous });
  };
  for (const a of fixed) add(a, Math.max(1, Math.round(a.N)));
  const fixedEnd = previous;
  let fallback: Aura | undefined;
  for (const a of pool) {
    if (a.luckExempt) continue;
    const value = Math.floor(a.N / Math.max(1, luck));
    if (value <= 1) fallback ??= a;
    else add(a, value);
  }
  if (fallback) add(fallback, 1);

  // At ×1 there may be no fallback. Redistribute the unassigned tail over
  // ordinary rolls only, otherwise fixed chances would increase at low luck.
  if (previous > fixedEnd && previous < 1) {
    const scale = (1 - fixedEnd) / (previous - fixedEnd);
    for (const row of table) {
      if (row.aura.luckExempt) continue;
      row.probability *= scale;
      row.end = fixedEnd + (row.end - fixedEnd) * scale;
    }
    table[table.length - 1].end = 1;
  }
  return table;
}

export function rollByFormula(table: Choice[], random: () => number) {
  const hit = random();
  if (!table.length || hit >= table[table.length - 1].end) return undefined;
  let left = 0, right = table.length - 1;
  while (left < right) {
    const mid = (left + right) >>> 1;
    if (table[mid].end <= hit) left = mid + 1;
    else right = mid;
  }
  return table[left];
}

export function chooseBiome(catalog: Catalog, multipliers: Record<string, number>, random: () => number) {
  const target = random();
  let boundary = 0;
  for (const biome of catalog.natural) {
    boundary += biome.chance * (multipliers[biome.name] ?? 1);
    if (target >= boundary) continue;
    // GLITCHED is rolled on a biome change, not once per second.
    const glitch = catalog.biomes.get("GLITCHED");
    if (glitch && random() < glitch.chance) return glitch;
    const singularity = catalog.biomes.get("SINGULARITY");
    if (biome.name === "STARFALL" && singularity && random() < singularity.chance) return singularity;
    return biome;
  }
  return null;
}
