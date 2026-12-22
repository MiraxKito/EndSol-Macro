import type { CSSProperties } from "react";
import { RARITY_COLORS } from "../../data/rarityColors";
import { auraTier, type Catalog } from "../../data/simCatalog";

function ink(color: string) {
  return { "--sim-ink": color } as CSSProperties;
}

// The roll already carries its tier, including fixed chances and Remember.
// Older saves and collection entries can have just a name.
export function auraInk(catalog: Catalog, name: string, tier?: string, rarity?: number) {
  const row = catalog.byName.get(name);
  const resolved = tier || (name === "Tomorrow" ? "Challenged+" : auraTier(row, rarity ?? row?.rarity ?? 0));
  return ink(RARITY_COLORS[resolved] || RARITY_COLORS.Basic);
}

export function biomeInk(catalog: Catalog, name: string) {
  return ink(catalog.biomes.get(name)?.color ?? "#9079de");
}
