import { biomeMatchName } from "./simGear.ts";

export type PotionKey = "heavenly" | "bound" | "dune" | "red_moon_1" | "red_moon_2" | "oblivion" | "pump_king" | "popping" | "godlike";

type PotionDef = {
  key: PotionKey;
  name: string;
  effect: string;
  specialLuck: number;
  gated?: { name: string; N: number }[];
  wipesOthers?: boolean;
  conflicts?: PotionKey[];
};

export const POTIONS: PotionDef[] = [
  { key: "popping", name: "Popping Potion", effect: "Popping Blessing", specialLuck: 10000 },
  { key: "dune", name: "Potion of the Dune", effect: "Burrower's Gift", specialLuck: 10000, gated: [{ name: "Neferkhaf", N: 1000 }] },
  { key: "red_moon_1", name: "Red Moon Potion I", effect: "Fragmented Moonlight", specialLuck: 11000, gated: [{ name: "Fragments of the Crimson Moon", N: 1000 }] },
  { key: "bound", name: "Potion of Bound", effect: "Binding", specialLuck: 50000 },
  { key: "heavenly", name: "Heavenly Potion", effect: "Heavenly", specialLuck: 150000, conflicts: ["oblivion"] },
  { key: "red_moon_2", name: "Red Moon Potion II", effect: "絶滅", specialLuck: 200000, gated: [{ name: "Fragments of the Crimson Moon", N: 100 }] },
  { key: "godlike", name: "Godlike Potion", effect: "Deification", specialLuck: 400000 },
  {
    key: "oblivion", name: "Oblivion Potion", effect: "Oblivion", specialLuck: 600000, wipesOthers: true, conflicts: ["heavenly"],
    gated: [{ name: "Oblivion", N: 2000 }, { name: "Memory", N: 100 }],
  },
  { key: "pump_king", name: "Pump King's Blood", effect: "BLOOD DREAM", specialLuck: 700000, wipesOthers: true },
];

export type PotionState = Record<PotionKey, number>;
export const EMPTY_POTIONS: PotionState = {
  heavenly: 0, bound: 0, dune: 0, red_moon_1: 0, red_moon_2: 0, oblivion: 0, pump_king: 0,
  popping: 0, godlike: 0,
};

// Wipes suppress potion effects, not gear or VIP.
export const resolvePotions = (state: PotionState) => {
  const used: string[] = [];
  const suppressed: string[] = [];
  const gated: { name: string; N: number }[] = [];
  let special = 0;
  const pkb = state.pump_king > 0;
  const oblivion = !pkb && state.oblivion > 0;
  for (const def of POTIONS) {
    if (state[def.key] <= 0) continue;
    if ((pkb && def.key !== "pump_king") || (oblivion && def.key !== "oblivion")) {
      suppressed.push(def.name);
      continue;
    }
    special += def.specialLuck;
    used.push(def.effect);
    for (const g of def.gated || []) gated.push(g);
  }

  const bestGate = new Map<string, number>();
  for (const g of gated) bestGate.set(g.name, Math.min(bestGate.get(g.name) ?? Infinity, g.N));
  return {
    special,
    used,
    suppressed,
    wipe: pkb || oblivion,
    gated: [...bestGate.entries()].map(([name, N]) => ({ name, N })),
  };
};

export function queuePotion(state: PotionState, key: PotionKey, delta: number) {
  const definition = POTIONS.find(p => p.key === key);
  if (!definition || !Number.isFinite(delta)) return;
  state[key] = Math.max(0, Math.min(99, state[key] + Math.trunc(delta)));
  if (state[key] && delta > 0) {
    for (const other of definition.conflicts ?? []) state[other] = 0;
  }
}

export type TimedBoost = {
  name: string;
  slot: string;
  seconds: number;
  luck: number;
  speed: number;
  native: string[];
};
export type ActiveBoost = TimedBoost & { until: number };
export type ItemRow = { name?: string; usage?: string; description?: string; availability?: string };

export function skipPotions(items: Record<string, ItemRow>) {
  const effects = new Map<string, number>();
  for (const [key, record] of Object.entries(items)) {
    if (!record || record.availability === "admin") continue;
    const usage = String(record.usage ?? "");
    const skip = usage.match(/(?:no rolling cooltime|rolling cooltime to instant).*?lasts\s+(?:next\s+)?([\d,]+)\s+rolls/i);
    const count = Number(skip?.[1].replaceAll(",", ""));
    if (Number.isSafeInteger(count) && count > 0) effects.set(String(record.name || key).replaceAll("_", " "), count);
  }
  return effects;
}

const timedPotion = /^(Lucky|Speed|Fortune|Haste|Mixed) Potion(?: (?:L|XL|I{1,3}))?$/i;

function duration(text: string) {
  const match = text.match(/(\d+)\s*(minute|second)s?\b/i);
  return match ? Number(match[1]) * (/minute/i.test(match[2]) ? 60 : 1) : 0;
}

// A wiki edit we can't read must not turn into a free buff.
export function timedBoosts(items: Record<string, ItemRow>) {
  const boosts = new Map<string, TimedBoost>();
  for (const [key, record] of Object.entries(items)) {
    if (!record || record.availability === "admin") continue;
    const name = String(record.name || key).replaceAll("_", " ");
    const family = name.match(timedPotion)?.[1];
    if (family) {
      const usage = String(record.usage ?? "");
      const seconds = duration(usage);
      const luck = Number(usage.match(/\+([\d.]+)%\s*(?:Basic )?Luck\b/i)?.[1] || 0);
      const speed = Number(usage.match(/\+([\d.]+)%\s*(?:Roll Speed|Quick Roll)\b/i)?.[1] || 0);
      if (seconds && (luck > 0 || speed > 0)) {
        boosts.set(name, { name, slot: family, seconds, luck, speed, native: [] });
      }
    } else if (name.startsWith("Rune of ")) {
      const desc = String(record.description ?? "");
      const seconds = duration(desc);
      const match = desc.match(/roll\s+([\w /]+?)\s+Auras?\s+(?:with|at)\s+Native Rarity/i);
      if (!seconds || !match) continue;
      const ref = biomeMatchName(match[1]);
      const native = ref === "DAY/NIGHT" ? ["DAYTIME", "NIGHTTIME"]
        : ref === "EVERY BIOME AMPLIFIED" ? ["*"] : [ref];
      boosts.set(name, { name, slot: name, seconds, luck: 0, speed: 0, native });
    }
  }
  return boosts;
}

export function addTimedBoost(active: Map<string, ActiveBoost>, boost: TimedBoost, now: number) {
  const previous = active.get(boost.slot);
  // A larger bottle of the same buff adds time. Different tiers replace it.
  const same = previous && previous.luck === boost.luck && previous.speed === boost.speed;
  const start = same ? Math.max(now, previous.until) : now;
  active.set(boost.slot, { ...boost, until: start + boost.seconds * 1000 });
}
