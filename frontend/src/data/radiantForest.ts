export const RADIANT_FOREST = "THE RADIANT FOREST";

export const RADIANT_MOON_AURAS = [
  "Jade",
  "Jade: Purity",
  "Kyawthuite",
  "Kyawthuite: Remembrance",
  "Twilight: Withering Grace",
  "Twilight: Iridescent Memory",
  "Twilight",
] as const;

export type RadiantMoon = typeof RADIANT_MOON_AURAS[number];

const auraId = (name: string) => name.toLowerCase().replace(/[^a-z0-9]/g, "");
const moonById = new Map(RADIANT_MOON_AURAS.map(name => [auraId(name), name]));
const requirements = new Map<string, readonly RadiantMoon[]>([
  ["truejade", RADIANT_MOON_AURAS.slice(0, 2)],
  ["truekyawthuite", RADIANT_MOON_AURAS.slice(2, 4)],
  ["truetwilight", RADIANT_MOON_AURAS.slice(4)],
]);

export const isTomorrow = (name: string) => auraId(name) === "tomorrow";

export function canRollRadiantAura(name: string, moons: readonly RadiantMoon[] | undefined): boolean {
  if (isTomorrow(name)) return false;
  const required = requirements.get(auraId(name));
  return !required || !!moons && required.every(moon => moons.includes(moon));
}

export function collectRadiantMoon(moons: readonly RadiantMoon[], drop: string): readonly RadiantMoon[] {
  const moon = moonById.get(auraId(drop));
  return moon && !moons.includes(moon) ? [...moons, moon] : moons;
}

export function isTomorrowReady(moons: readonly RadiantMoon[] | undefined, claimed = false): boolean {
  return !claimed && moons?.length === RADIANT_MOON_AURAS.length;
}
