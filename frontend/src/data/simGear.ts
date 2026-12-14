export type GearRow = {
  slot?: string;
  category?: string;
  usage?: string;
  raw_info?: Record<string, string>;
};

export type GearSlot = "left" | "right" | "pocket";
export type Loadout = Record<GearSlot, string | null>;
export const gearSlots = { left: "Left Hand", right: "Right Hand", pocket: "Pocket" } as const;

export function biomeMatchName(raw: unknown) {
  const name = String(raw ?? "").trim().toUpperCase().replace(/[_\s]+/g, " ");
  return name === "SANDSTORM" ? "SAND STORM" : name;
}

export type ClauseEffect = {
  luckPct: number;
  luckMult: number;
  speedPct: number;
  bonusCd: number | null;
  bonusMult: number | null;
  bonusMultFactor: number | null;
  removeBonus: boolean;
  everyN: number | null;
  everyMult: number | null;
  everyWindow: number | null;
  randomPct: number | null;
  stackCap: number | null;
  perStack: number | null;
  alternative: boolean;
  instant: { interval: number; count: number } | null;
  jackpotCoins: number;
  darkPointChance: number;
  darkPoints: number;
  bonusAuraBiomes: string[];
  cond: { kind: "phase"; phase: "day" | "night" } | { kind: "biomes"; biomes: string[] } | null;
  text: string;
};

export type GauntletFx = {
  biomeMult: Record<string, number>;
  flat: ClauseEffect[];
  conds: ClauseEffect[];
  notes: string[];
};

const fxNum = (s: string) => Number(s.replace(/,/g, ""));

type GearLine = { name: string; detail: string | ClauseEffect };

export function describeFx({ name, detail: e }: GearLine, t: (source: string) => string) {
  if (typeof e === "string") return name + ": " + e;
  const parts: string[] = [];
  if (e.luckPct) parts.push(t("Luck") + " " + (e.luckPct > 0 ? "+" : "") + e.luckPct + "%");
  if (e.luckMult !== 1) parts.push(t("Luck") + " ×" + e.luckMult);
  if (e.speedPct) parts.push(t("Roll speed") + " " + (e.speedPct > 0 ? "+" : "") + e.speedPct + "%");
  if (e.bonusCd != null) {
    parts.push(e.bonusCd === 1 ? t("Every roll is a bonus roll") : t("Bonus every {n} rolls").replace("{n}", String(e.bonusCd)));
  }
  if (e.bonusMult != null) parts.push(t("Bonus") + " ×" + e.bonusMult);
  if (e.bonusMultFactor != null) parts.push(t("Bonus multiplier") + " ×" + e.bonusMultFactor);
  if (e.removeBonus) parts.push(t("Bonus rolls disabled"));
  if (e.everyN != null && e.everyMult != null) {
    const window = e.everyWindow && e.everyWindow > 1 ? t(" for {n} rolls").replace("{n}", String(e.everyWindow)) : "";
    parts.push(t("Luck") + " ×" + e.everyMult + window + " " + t("every {n} rolls").replace("{n}", String(e.everyN)));
  }
  if (e.instant) parts.push(t("Polar Shift: {n} instant rolls").replace("{n}", String(e.instant.count)) + " " +
    t("every {n} rolls").replace("{n}", String(e.instant.interval)));
  if (e.randomPct != null) parts.push(t("Random luck or speed every 10 rolls") + ": 0–" + e.randomPct + "%");
  if (e.stackCap != null) parts.push(t("Luck at full stacks") + " +" + e.stackCap + "%");
  if (e.jackpotCoins) parts.push(t("Coins per Jackpot") + ": " + e.jackpotCoins);
  if (e.darkPoints) parts.push(t("Dark Points per bonus roll") + ": " + e.darkPoints + " (" + Number((e.darkPointChance * 100).toFixed(4)) + "%)");
  if (e.bonusAuraBiomes.length) parts.push(t("Native odds on bonus rolls") + ": " + e.bonusAuraBiomes.join(" / "));
  if (!parts.length) parts.push(e.text);
  if (e.cond) parts.push(e.cond.kind === "phase" ? t(e.cond.phase === "day" ? "Daytime" : "Nighttime") : e.cond.biomes.join(" / "));
  return name + ": " + parts.join(" · ");
}

const parseClause = (raw: string, priorSpeed: boolean): { effect: ClauseEffect | null; notes: string[] } => {
  const text = raw.trim().replace(/^Or\s+/i, "").replace(/^\[[^\]]+\]\s*:\s*/i, "").replace(/\.$/, "");
  if (!text) return { effect: null, notes: [] };

  const effect: ClauseEffect = {
    luckPct: 0, luckMult: 1, speedPct: 0,
    bonusCd: null, bonusMult: null, bonusMultFactor: null, removeBonus: false,
    everyN: null, everyMult: null, everyWindow: null,
    randomPct: null, stackCap: null, perStack: null,
    alternative: /^Or\s+/i.test(raw.trim()), instant: null, bonusAuraBiomes: [],
    jackpotCoins: 0, darkPointChance: 0, darkPoints: 0,
    cond: null, text,
  };
  const notes: string[] = [];
  let any = false;

  const phaseM = text.match(/\bduring\s+(nighttime|daytime)\b/i);
  const biomeM = text.match(/(?:if current biome is|during)\s+([^.;]+?)\s*$/i);
  if (phaseM) {
    effect.cond = { kind: "phase", phase: phaseM[1].toLowerCase() === "daytime" ? "day" : "night" };
  } else if (biomeM && !/nighttime|daytime/i.test(biomeM[1])) {
    const biomes = biomeM[1].split(/\s*,\s*|\s+or\s+|\s+and\s+/i).map(s => biomeMatchName(s)).filter(Boolean);
    if (biomes.length) effect.cond = { kind: "biomes", biomes };
  }

  const rawPieces = text.split(/\s+and\s+/i);
  const pieces: string[] = [];
  for (const rp of rawPieces) {
    const p = rp.trim();
    if (!p) continue;
    if (pieces.length && !/\d/.test(p)) pieces[pieces.length - 1] += ` and ${p}`;
    else pieces.push(p);
  }

  for (const p of pieces) {
    const cash = p.match(/^get\s+([\d,]+)\s+coins?\s+every time you roll Jackpot$/i);
    if (cash) {
      effect.jackpotCoins = fxNum(cash[1]);
      any = true;
      continue;
    }
    const dark = p.match(/^each bonus roll gives you a\s+([\d.]+)% chance to earn\s+([\d,]+)\s+Dark Points?$/i);
    if (dark) {
      effect.darkPointChance = fxNum(dark[1]) / 100;
      effect.darkPoints = fxNum(dark[2]);
      any = true;
      continue;
    }
    if (/bonus\s+roll/i.test(p)) {
      let parsed = false;
      if (/removes?\s+bonus\s+roll/i.test(p)) {
        effect.removeBonus = true;
        parsed = true;
      }

      let m2 = p.match(/from\s+[\d.]+\s*rolls?\s*(?:->|to)\s*([\d.]+)\s*rolls?/i);
      if (m2 && /countdown|cooldown/i.test(p)) {
        effect.bonusCd = Number(m2[1]);
        parsed = true;
      }

      m2 = p.match(/([\d.]+)\s*(?:->|to)\s*([\d.]+)\s*bonus\s+roll\s*(?:countdown|cooldown)/i);
      if (m2) {
        effect.bonusCd = Number(m2[2]);
        parsed = true;
      }
      if (/multi/i.test(p)) {

        m2 = p.match(/^x\s*([\d.]+)\s*bonus\s+roll\s*multi\w*/i);
        if (m2) {
          if (/\bon every roll\b/i.test(p)) {
            effect.bonusMult = Number(m2[1]);
            effect.bonusCd = 1;
          } else {
            effect.bonusMultFactor = Number(m2[1]);
          }
          parsed = true;
        } else {

          m2 = p.match(/from\s+[\d.]+x?\s*(?:->|to)\s*([\d.]+)x/i);
          if (m2 && /multi/i.test(p)) {
            effect.bonusMult = Number(m2[1]);
            parsed = true;
          }

          m2 = p.match(/([\d.]+)x\s*(?:->|to)\s*([\d.]+)x\s*bonus\s+roll\s*multi\w*/i);
          if (m2) {
            effect.bonusMult = Number(m2[2]);
            parsed = true;
          }

          m2 = p.match(/([\d.]+)\s*(?:->|to)\s*([\d.]+)\s*bonus\s+roll\s*multi\w*/i);
          if (m2) {
            effect.bonusMult = Number(m2[2]);
            parsed = true;
          }
        }
      }

      const rollNative = p.match(/allows?\s+you\s+to\s+roll\s+([a-z][a-z ]*?)\s+auras?\s+with\s+native\s+rarity/i);
      if (rollNative) {
        effect.bonusAuraBiomes.push(biomeMatchName(rollNative[1]));
        parsed = true;
      }
      if (parsed) {
        any = true;
        continue;
      }
      notes.push(p);
      continue;
    }

    if (/every\s+\d|next\s+\d+\s+rolls/i.test(p)) {
      const polar = p.match(/every\s+(\d+)th\s+roll\s+gives\s+(\d+)\s+stacks\s+of\s+Polar Shift/i);
      if (polar) {
        effect.instant = { interval: Number(polar[1]), count: Number(polar[2]) };
        any = true;
        continue;
      }

      let m2 = p.match(/next\s+(\d+)\s+rolls?\s+grant\s+x([\d.]+)(?:\s*(?:base\s+|basic\s+)?luck)?(?:\s*\(?\s*(?:for\s+)?every\s+(\d+)(?:th)?\s*roll\s*\)?)?/i);
      if (m2) {
        effect.everyWindow = Number(m2[1]);
        effect.everyMult = Number(m2[2]);
        const ev = p.match(/every\s+(\d+)(?:th)?\s*roll/i);
        effect.everyN = m2[3] ? Number(m2[3]) : (ev ? Number(ev[1]) : null);
        any = true;
        continue;
      }

      m2 = p.match(/x([\d.]+)\s*(?:base\s+|basic\s+)?luck(?:\s+for)?\s+every\s+(\d+)(?:th)?\s*roll/i);
      if (m2) {
        effect.everyMult = Number(m2[1]);
        effect.everyN = Number(m2[2]);
        const win = p.match(/next\s+(\d+)\s+rolls?/i);
        effect.everyWindow = win ? Number(win[1]) : 1;
        any = true;
        continue;
      }

      m2 = p.match(/([\d.]+)x?\s*(?:base\s+|basic\s+)?luck\s+every\s+(\d+)(?:th)?\s+rolls?/i);
      if (m2) {
        effect.everyMult = Number(m2[1]);
        effect.everyN = Number(m2[2]);
        effect.everyWindow = 1;
        any = true;
        continue;
      }
      notes.push(p);
      continue;
    }

    if (/per\s+stack/i.test(p)) {
      const m2 = p.match(/([\d.]+)%[^;]*?per\s+stack\s+up\s+to\s+([\d.]+)%/i);
      if (m2) {
        effect.perStack = Number(m2[1]);
        effect.stackCap = Number(m2[2]);
        any = true;
        continue;
      }
      notes.push(p);
      continue;
    }

    if (/randomized/i.test(p)) {
      const m2 = p.match(/([\d.]+)\s*-\s*([\d.]+)%/);
      if (m2) {
        effect.randomPct = Number(m2[2]);
        any = true;
        continue;
      }
      notes.push(p);
      continue;
    }

    if (/rarity\s+decrease/i.test(p)) {
      // The seasonal pool is not active. Don't report a boosted aura that can't roll.
      notes.push(text);
      continue;
    }

    if (/dark\s+point|duplicate|\bcoins\b/i.test(p)) {
      notes.push(p);
      continue;
    }
    const before = { l: effect.luckPct, s: effect.speedPct, m: effect.luckMult };
    const multM = p.match(/x\s*([\d.]+)\s*(?:base\s+|basic\s+)?luck/i);
    if (multM) effect.luckMult *= Number(multM[1]);
    const luckRe = /([+-]?[\d,]+(?:\.\d+)?)%\s*(?:base\s+|basic\s+)?luck(?:\s+boost)?/gi;
    let m: RegExpExecArray | null;
    while ((m = luckRe.exec(p)) !== null) effect.luckPct += fxNum(m[1]);
    const speedRe = /([+-]?[\d,]+(?:\.\d+)?)%\s*roll\s*speed/gi;
    while ((m = speedRe.exec(p)) !== null) effect.speedPct += fxNum(m[1]);
    const changed = effect.luckPct !== before.l || effect.speedPct !== before.s || effect.luckMult !== before.m;
    if (changed) {
      any = true;
      continue;
    }

    const bare = p.match(/^([+-]?[\d,]+(?:\.\d+)?)%\s*(?:during\b.*)?$/i);
    if (bare) {
      if (priorSpeed) effect.speedPct += fxNum(bare[1]);
      else effect.luckPct += fxNum(bare[1]);
      any = true;
    } else {
      notes.push(p);
    }
  }
  return { effect: any ? effect : null, notes };
};

export const parseGauntletFx = (g: GearRow | null | undefined): GauntletFx => {
  const fx: GauntletFx = { biomeMult: {}, flat: [], conds: [], notes: [] };
  if (!g) return fx;
  let text = String(g.usage || g.raw_info?.["boost(s)"] || "");
  const biomeRe = /(\d+(?:\.\d+)?)x chance (?:to get |of |for )?(?:the )?([a-z][a-z ]*?) biome\.?/gi;
  let m: RegExpExecArray | null;
  while ((m = biomeRe.exec(text)) !== null) {
    const key = biomeMatchName(m[2]);
    const mult = Number(m[1]);
    if (key && Number.isFinite(mult)) fx.biomeMult[key] = (fx.biomeMult[key] || 1) * mult;
  }
  text = text.replace(biomeRe, "");

  for (const clause of text.split(/[;]+|\.(?=\s|Or\s|$)/)) {
    const prev = fx.flat.at(-1);
    const { effect, notes } = parseClause(clause, !!(prev?.speedPct && !prev.luckPct));
    fx.notes.push(...notes);
    if (effect) {
      if (effect.cond) fx.conds.push(effect);
      else fx.flat.push(effect);
    }
  }
  return fx;
};

type GearContext = {
  biome: string;
  phase: "day" | "night";
  pocketStacks: number;
};

export function equippedEffects(gears: Map<string, GauntletFx>, loadout: Loadout, context: GearContext) {
  const effects = {
    biomeMult: {} as Record<string, number>,
    luckPct: 0, speedPct: 0, luckMult: 1,
    bonusCd: 10, bonusMult: 2, removeBonus: false,
    periodic: [] as { everyN: number; everyMult: number; everyWindow: number }[],
    instant: null as ClauseEffect["instant"],
    randomPct: 0, stackLimit: 0, jackpotCoins: 0, darkPointChance: 0, darkPoints: 0,
    bonusAuraBiomes: [] as string[],
    chips: [] as GearLine[], notes: [] as GearLine[],
  };
  const enabled = ({ cond }: ClauseEffect) => !cond || (cond.kind === "phase"
    ? cond.phase === context.phase
    : cond.biomes.includes(context.biome));

  for (const slot of ["left", "right", "pocket"] as const) {
    const name = loadout[slot];
    const gear = name && gears.get(name);
    if (!gear) continue;
    for (const [biome, multiplier] of Object.entries(gear.biomeMult)) {
      effects.biomeMult[biome] = (effects.biomeMult[biome] || 1) * multiplier;
      effects.chips.push({ name, detail: biome + " ×" + multiplier });
    }

    // Aqua Device and Shining Star replace the base buff. Ragnaröker adds to it.
    const active = gear.conds.filter(enabled);
    const clauses = active.some(e => e.alternative) ? active : [...gear.flat, ...active];
    for (const e of clauses) {
      effects.luckPct += e.luckPct;
      effects.luckMult *= e.luckMult;
      effects.speedPct += e.speedPct;
      if (e.bonusCd && e.bonusCd > 0) effects.bonusCd = e.bonusCd;
      if (e.bonusMult && e.bonusMult > 0) effects.bonusMult = e.bonusMult;
      if (e.bonusMultFactor) effects.bonusMult *= e.bonusMultFactor;
      if (e.removeBonus) effects.removeBonus = true;
      if (e.everyN && e.everyMult) {
        effects.periodic.push({ everyN: e.everyN, everyMult: e.everyMult, everyWindow: e.everyWindow || 1 });
      }
      if (e.instant) effects.instant = e.instant;
      if (e.jackpotCoins) effects.jackpotCoins = e.jackpotCoins;
      if (e.darkPoints) {
        effects.darkPointChance = e.darkPointChance;
        effects.darkPoints = e.darkPoints;
      }
      if (e.randomPct) effects.randomPct = Math.max(effects.randomPct, e.randomPct);
      if (e.perStack && e.stackCap && slot === "pocket") {
        effects.stackLimit = Math.round(e.stackCap / e.perStack);
        effects.luckPct += Math.min(context.pocketStacks * e.perStack, e.stackCap);
      }
      effects.bonusAuraBiomes.push(...e.bonusAuraBiomes);
      effects.chips.push({ name, detail: e });
    }
    for (const c of gear.conds) {
      if (!enabled(c) && c.cond) effects.notes.push({ name, detail: c });
    }
    effects.notes.push(...gear.notes.map(detail => ({ name, detail })));
  }

  return effects;
}
