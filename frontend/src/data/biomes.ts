export type BiomeCatalog = Record<string, { color: string; category: string; display_name: string }>;

const NON_BIOMES = new Set(["NORMAL", "TIME", "DAYTIME", "NIGHTTIME", "LIMBO", "THE LIMBO"]);

export function isTrackedBiome(name: string): boolean {
    return Boolean(name) && !NON_BIOMES.has(name.trim().toUpperCase());
}
