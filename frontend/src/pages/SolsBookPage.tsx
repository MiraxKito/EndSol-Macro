import { memo, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import "./SolsBook.css";
import { RARITY_COLORS } from "../data/rarityColors";
import { useT } from "../i18n";
import type { ReactNode } from "react";
import { PanelEffectsContext } from "../contexts/PanelEffectsContext";
import { useMusicPlayer } from "../contexts/MusicPlayerContext";
import { claimAudio, onAudioOwnerChange, releaseAudio } from "../utils/audioLock";

// Owners of the single audio slot. Every sound source claims it when it
// starts, so nothing ever plays on top of anything else.
const VIDEO_OWNER = "solbook-video";
const BOOK_MUSIC_OWNER = "solbook-music";
// Every player needs its own id: two players with the same id would think
// they are the same owner and the lock would let them play at the same time.
let audioOwnerSeq = 0;

type Entry = Record<string, any>;
type MapData = Record<string, Entry>;
type ImageItem = { url: string; caption?: string };
type MediaRole = "art" | "ingame" | "collection" | "cutscene" | "opening" | "aftermath" | "music";

const normColor = (value: any) => {
  const raw = String(value ?? "").replace(/^(?:0x|#)/i, "");
  return /^[\da-f]{6}$/i.test(raw) ? "#" + raw : "#8b7cff";
};

const rarityClass = (value: any) => {
  const n = Number(String(value ?? "").replace(/,/g, ""));
  if (!Number.isFinite(n) || n <= 0) return "UNKNOWN";
  if (n >= 1_000_000_000) return "TRANSCENDENT";
  if (n >= 100_000_000) return "GLORIOUS";
  if (n >= 10_000_000) return "EXALTED";
  if (n >= 1_000_000) return "MYTHIC";
  if (n >= 100_000) return "LEGENDARY";
  if (n >= 10_000) return "UNIQUE";
  if (n >= 1_000) return "EPIC";
  return "BASIC";
};

const ENTRY_COLORS: Record<string, string> = {
  ...RARITY_COLORS,
  "Right Hand": "#818cf8",
  "Left Hand": "#c084fc",
  "Pocket Lantern": "#facc15",
  "Talisman": "#38bdf8",
  "Potions": "#ec4899",
  "Runes": "#a855f7",
  "Tools": "#06b6d4",
  "Materials": "#eab308",
  "Chests": "#f97316",
  "Other": "#94a3b8",
};

/** Shimmer/gradient text class for the rarity label (App.css). */
const rarityTextClass = (type: string) =>
  type === "Challenged" || type === "Challenged+" ? "rarity-text rarity-text--challenged"
  : type === "Transcendent" ? "rarity-text rarity-text--transcendent"
  : type === "Glorious" ? "rarity-text rarity-text--glorious"
  : type === "Dev Exclusive" ? "rarity-text rarity-text--dev"
  : "";

const entryAccent = (info: Entry | undefined | null, section: string) => {
  if (section === "biomes") return normColor(info?.color || "#7c6cff");
  if (section === "achievements") return "#fbbf24";
  if (!info) return "#94a3b8";
  if (info.color) return normColor(info.color);
  const type = entryRarityType(info);
  if (type === "Event" && isEventAura(info)) {
    const tier = canonicalRarity(rarityClass(info?.rarity));
    return ENTRY_COLORS[tier] || ENTRY_COLORS["Event"];
  }
  return ENTRY_COLORS[type] || ENTRY_COLORS[info?.category] || "#94a3b8";
};

const auraFlags = (e: Entry | null | undefined) => Array.isArray(e?.flags) ? e.flags : [];
const isEventAura = (e: Entry | null | undefined) =>
  !!e && (entryRarityType(e) === "Event" || auraFlags(e).includes("limited") || !!e.limited);
const isCraftableAura = (e: Entry | null | undefined) =>
  !!e && (auraFlags(e).includes("craftable") || e.obtainment_type === "craftable") && !e.rarity_is_potion;
const isPotionAura = (e: Entry | null | undefined) => !!e && !!e.rarity_is_potion;

const RARITY_ORDER = [
  "Basic", "Epic", "Unique", "Legendary", "Mythic", "Exalted", "Glorious",
  "Transcendent", "Challenged", "Challenged+", "Event", "Dev Exclusive",
  "Right Hand", "Left Hand", "Pocket Lantern", "Talisman",
  "Potions", "Runes", "Tools", "Materials", "Chests"
];

const THE_LIMBO_ENTRY = (exclusiveAuras: string[]): Entry => ({
  name: "THE LIMBO",
  color: "0x5B2AA8",
  category: "Dimension",
  spawn_chance: "Entry dimension (not a weather roll)",
  duration: "Stays until you leave",
  chat_message: "Doesn't post a chat message on spawn",
  thumbnail_url: "https://static.wikia.nocookie.net/sol-rng/images/3/33/LimboEntrance.png/revision/latest?cb=20260503035230",
  description: "A hidden dimension added in the Eon 1-5 Update, captioned \"The Timeless Land\". "
    + "Unlocked through Stella's second quest: the Glass Candle recipe lets you past the Unnamed Entity, "
    + "then four candle quests open the way. Only Limbo-exclusive auras can be rolled here - Overworld auras "
    + "are impossible to obtain, and most Overworld buffs are disabled (gear buffs and Final Luck still work), "
    + "so survival relies on Forbidden Potions and Void Hearts. Four falls into the void are survivable; "
    + "the fifth sends you back to Sol's Island. The Portable Crack allows re-entry. Home of Dave and Eden (NPC).",
  exclusive_auras: exclusiveAuras,
  gallery: [
    { url: "https://static.wikia.nocookie.net/sol-rng/images/3/33/LimboEntrance.png/revision/latest?cb=20260503035230", caption: "The Limbo entrance, guarded by the Unnamed Entity" },
    { url: "https://static.wikia.nocookie.net/sol-rng/images/d/d2/Limbo_Outside.png/revision/latest?cb=20250817144719", caption: "The dark void with floating semi-blue-grey islands" },
    { url: "https://static.wikia.nocookie.net/sol-rng/images/f/f9/Limbo_bridge.png/revision/latest?cb=20250615193902", caption: "Torch-lit pathway between the islands" },
    { url: "https://static.wikia.nocookie.net/sol-rng/images/b/b8/LimboCandles.png/revision/latest?cb=20260306190644", caption: "One of the four candle quests" },
    { url: "https://static.wikia.nocookie.net/sol-rng/images/3/31/Sol%27s_RNG_Limbo_v1.10.png/revision/latest?cb=20260818125121", caption: "Infographic: current Limbo auras (v1.10, by MattPlays607)" },
  ],
  _metadata_source: "fandom",
});

const canonicalRarity = (raw: any) => {
  const value = String(raw ?? "").trim();
  if (!value) return "Other";
  const lower = value.toLowerCase();
  if (lower === "challenged+") return "Challenged+";
  if (lower === "dev exclusive" || lower === "dev-exclusive") return "Dev Exclusive";
  const found = RARITY_ORDER.find(r => r.toLowerCase() === lower);
  if (found) return found;
  if (lower === "unknown") return "Other";
  return value.charAt(0).toUpperCase() + value.slice(1);
};

const entryRarityType = (info: Entry) =>
  canonicalRarity(info?.category || info?.group || info?.rarity_name || (info?.rarity ? rarityClass(info.rarity) : "Other"));

const shelves = [
  ["biomes", "Biomes"], ["auras", "Auras"], ["items", "Items"],
  ["gauntlets", "Gauntlets"], ["achievements", "Achievements"], ["npcs", "NPCs"],
] as const;
type Shelf = typeof shelves[number][0];
const shelfMarks: Record<Shelf, string> = {
  auras: "✧",
  biomes: "☁︎",
  items: "🎒",
  gauntlets: "🥊",
  achievements: "🏆",
  npcs: "👤",
};

const groupTitles = { available: "Available now", unavailable: "Unavailable", admin: "Admin only" };
type Group = keyof typeof groupTitles;
const groups: Group[] = ["available", "unavailable", "admin"];
const grouped = (section: string) => ["auras", "items", "biomes"].includes(section);

function groupOf(entry: Entry): Group {
  if (groups.includes(entry.availability)) return entry.availability;
  const tags = [entry.category, entry.rarity_name, entry.obtainment_type, ...auraFlags(entry)]
    .map(tag => String(tag || "").toLowerCase().replace(/[-_]/g, " "));
  if (tags.some(tag => ["admin", "admin only", "developer", "dev exclusive"].includes(tag))) return "admin";
  if (entry.limited || tags.some(tag => ["event", "limited", "unobtainable", "removed", "unreleased"].includes(tag))) return "unavailable";
  return "available";
}

const rawCatalog = (value: unknown) => {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const rows = Object.entries(value).filter(([key, info]) =>
    key.trim() && typeof info === "object" && info !== null && !Array.isArray(info));
  return rows.length ? Object.fromEntries(rows) as MapData : null;
};

const wikiPage = (url: unknown) => {
  if (typeof url !== "string" || !/^https:\/\/sol-rng\.fandom\.com\/wiki\/[^?#]+/i.test(url)) return "";
  try {
    const path = decodeURIComponent(new URL(url).pathname);
    return /^\/wiki\/(?!Special:)/i.test(path) && !path.includes("..") ? url : "";
  } catch { return ""; }
};

const readerSort = new Intl.Collator("en", { numeric: true, sensitivity: "base" });


function exclusiveWorlds(entry: Entry) {
  const first = Array.isArray(entry.exclusive_biome) ? entry.exclusive_biome[0] : entry.exclusive_biome;
  const rest = Array.isArray(entry.exclusive_biomes) ? entry.exclusive_biomes : [];
  const worlds = new Set<string>();
  for (const raw of [first, ...rest]) {
    if (typeof raw !== "string") continue;
    for (const name of raw.split(/\s+OR\s+/i).map(prettyName)) {
      if (name && name.toUpperCase() !== "NONE") worlds.add(name);
    }
  }
  return Array.from(worlds);
}

const auraObtainment = (e: Entry) => {
  const raw = String(e.obtainment || "").trim();
  if (isCraftableAura(e)) return raw || "Craft at Jake's Workshop.";
  if (isPotionAura(e) || e.rarity_is_potion) return raw || "Fixed-chance potion roll.";
  if (/^limited\b/i.test(raw)) {
    const value = raw.replace(/^limited[\s:—-]*/i, "");
    const details = value.startsWith("(") && value.endsWith(")") ? value.slice(1, -1) : value;
    const event = details.replace(/\(limited\)/gi, "").replace(/\s{2,}/g, " ").trim();
    return event ? `Limited event: ${event.replace(/\.$/, "")}.` : "Limited event aura.";
  }
  const native = Array.isArray(e.native_biome) ? e.native_biome : [];
  const nativeName = native[0] && native[0] !== "None" ? prettyName(native[0]) : "";
  const worlds = exclusiveWorlds(e);
  const location = worlds.join(" or ");
  const generic = !raw || /^(?:(?:any biome|standard roll)(?: \(standard roll\))?\.?|obtainment (?:details unavailable|not verified)\.?)$/i.test(raw);
  if (location) {
    if (/^exclusive to\b/i.test(raw)) {
      const rate = Number(e.rarity);
      const note = /cannot be rolled through breakthrough/i.test(raw) ? " Breakthrough does not apply." : "";
      const method = raw.replace(/\s*[;·]\s*cannot be rolled through breakthrough.*$/i, "").replace(/\.$/, "");
      const odds = rate > 0 ? new RegExp(`\\s*\\(1\\s*(?:in|/)\\s*(?:${rate}|${fmtNum(rate)})\\)`, "i") : null;
      return `${odds ? method.replace(odds, "") : method}.${note}`;
    }
    if (generic) return `Exclusive to ${location}.`;
    return worlds.some(world => raw.toLowerCase().includes(world.toLowerCase()))
      ? raw
      : `${raw.replace(/\.$/, "")}. Biome: ${location}.`;
  }
  if (nativeName && (generic || /^native to\b/i.test(raw))) {
    const odds = Number(e.native_rarity);
    if (odds > 0) return `1 in ${fmtNum(odds)} in ${nativeName}.`;
    return /^native to\b/i.test(raw) ? raw : `Native to ${nativeName}.`;
  }
  const breakthrough = raw.match(/^1 in ([\d,]+) anywhere \(breakthrough\)\s*·\s*(.+)$/i);
  if (breakthrough && Number(breakthrough[1].replace(/,/g, "")) === Number(e.rarity)) {
    return `${breakthrough[2].replace(/\.$/, "")}. Available elsewhere through Breakthrough.`;
  }
  return generic ? (e.obtainment_type === "standard" ? "Standard roll." : "") : raw;
};


const fmtNum = (n: any) => {
  const num = Number(String(n ?? "").replace(/,/g, ""));
  return Number.isFinite(num) ? num.toLocaleString("en-US") : String(n ?? "");
};

const prettyName = (key: any) => String(key ?? "").replace(/_/g, " ").trim();

/** Display name for a dataset entry: a repaired record may carry its real
 *  wiki name (e.g. the "Fragments_of_the_Crimson_Moon|紅月の災厄" key is the
 *  separate craftable aura "Calamity of the Crimson Moon"). */
const entryDisplayName = (key: any, info: Entry | null | undefined) => {
  const named = String(info?.display_name || info?.name || "").trim();
  return prettyName(named || key);
};

const SOURCE_LABELS: Record<string, string> = {
  fandom: "Wiki",
  fandom_article: "Wiki",
  fandom_cache: "Cached",
  fandom_snapshot: "Offline copy",
  fandom_detail: "Wiki",
};

const sourceLabel = (value: any) => {
  const key = String(value ?? "");
  return SOURCE_LABELS[key] || "Wiki";
};

const auraRarityText = (e: Entry) => {
  if (!e) return "Unknown";
  if (isCraftableAura(e)) return "Crafted";
  if (isPotionAura(e)) return "Fixed chance";
  const global = Number(e.rarity);
  if (e.is_exclusive && !(global > 0)) return "Exclusive";
  if (Number.isFinite(global) && global > 0) return `1 in ${fmtNum(global)}`;
  return groupOf(e) === "admin" ? "Admin only" : e.rarity_name === "Unobtainable" ? "No regular roll" : "Not listed";
};

const searchableText = (name: string, info: Entry) => {
  const bits = [prettyName(name.includes("|") && info?._fandom_title ? info._fandom_title : name)];
  if (info?.display_name) bits.push(String(info.display_name));
  const named = String(info?.name ?? "").trim();
  if (named) bits.push(named.toLowerCase());
  const excl = Array.isArray(info?.exclusive_biomes) ? info.exclusive_biomes : [];
  if (excl.length) bits.push(...excl.map(prettyName));
  const exclRaw = Array.isArray(info?.exclusive_biome) ? info.exclusive_biome : [];
  if (exclRaw[0] && exclRaw[0] !== "None") bits.push(prettyName(exclRaw[0]));
  const native = Array.isArray(info?.native_biome) ? info.native_biome : [];
  if (native[0] && native[0] !== "None") bits.push(prettyName(native[0]));
  if (info?.obtainment) bits.push(String(info.obtainment));
  if (info?.category) bits.push(String(info.category));
  if (info?.slot) bits.push(String(info.slot));
  if (info?.group) bits.push(String(info.group));
  return bits.join(" ").toLowerCase().replace(/[_:]+/g, " ").replace(/\s+/g, " ");
};

export default function SolsBookPage({ active }: { active?: boolean }) {
  const t = useT();
  const effects = useContext(PanelEffectsContext);
  const lightMedia = effects !== "full";
  const [biomes, setBiomes] = useState<MapData>({});
  const [items, setItems] = useState<MapData>({});
  const [gauntlets, setGauntlets] = useState<MapData>({});
  const [auras, setAuras] = useState<MapData>({});
  const [achievements, setAchievements] = useState<MapData>({});
  const [npcs, setNpcs] = useState<MapData>({});
  const [section, setSection] = useState<Shelf>("biomes");
  const [queryInput, setQueryInput] = useState("");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<string | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailTab, setDetailTab] = useState<"info" | "media">("info");
  // Live wiki detail is merged into a SEPARATE override store instead of the
  // big dataset maps: mutating `auras`/`biomes` recreated the whole map and
  // re-filtered/re-rendered the entire 479-row list on every detail load.
  const [auraDetailOverrides, setAuraDetailOverrides] = useState<MapData>({});
  const [biomeDetailOverrides, setBiomeDetailOverrides] = useState<MapData>({});

  // Search stays responsive on huge datasets: the input updates instantly,
  // the actual filter runs debounced.
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(queryInput), 150);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  const articleRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (articleRef.current) articleRef.current.scrollTop = 0;
  }, [selected, section, detailTab]);

  const catalogLoaded = useRef(false);
  const catalogPending = useRef(false);
  const [unavailable, setUnavailable] = useState<Shelf[]>([]);
  const load = useCallback(async (silent = false) => {
    if (catalogPending.current) return;
    catalogPending.current = true;
    if (!silent) setLoading(true);
    try {
      const api = window.pywebview?.api as unknown as Record<string, () => Promise<unknown>> | undefined;
      const getters = {
        biomes: "get_full_biome_data", auras: "get_full_aura_data", items: "get_full_item_data",
        gauntlets: "get_full_gauntlet_data", achievements: "get_full_achievement_data", npcs: "get_full_npc_data",
      };
      // Keep the five working shelves if one bridge call fails.
      const results = await Promise.all(shelves.map(async ([name]) => {
        try { return rawCatalog(await api?.[getters[name]]?.()); } catch { return null; }
      }));
      const [biomeData, auraData, itemData, gauntletData, achievementData, npcData] = results;
      if (biomeData) {
        const limboAuras = Object.entries(auraData || {})
          .filter(([, info]) => groupOf(info) === "available" &&
            exclusiveWorlds(info).some(name => /^(?:the )?limbo$/i.test(name)))
          .map(([n, info]) => entryDisplayName(n, info));
        setBiomes({ ...biomeData, "THE LIMBO": THE_LIMBO_ENTRY(limboAuras) });
      }
      if (auraData) setAuras(auraData);
      if (itemData) setItems(itemData);
      if (gauntletData) setGauntlets(gauntletData);
      if (achievementData) setAchievements(achievementData);
      if (npcData) setNpcs(npcData);
      setUnavailable(shelves.flatMap(([name], i) => results[i] ? [] : [name]));
      if (results.some(Boolean)) catalogLoaded.current = true;
    } finally {
      catalogPending.current = false;
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (active === false) return;
    const open = () => { void load(catalogLoaded.current); };
    open();
    window.addEventListener("pywebviewready", open);
    return () => window.removeEventListener("pywebviewready", open);
  }, [active, load]);

  const catalogs = { biomes, auras, items, gauntlets, achievements, npcs };
  const data = catalogs[section];
  const categories = useMemo(() => {
    const set = new Map<string, string>();
    Object.values(data).forEach(item => {
      const value = entryRarityType(item);
      set.set(value.toLowerCase(), value);
    });
    const list = Array.from(set.values());
    list.sort((a, b) => {
      if (a === "Other") return 1;
      if (b === "Other") return -1;
      const ia = RARITY_ORDER.indexOf(a);
      const ib = RARITY_ORDER.indexOf(b);
      if (ia === -1 && ib === -1) return a.localeCompare(b);
      if (ia === -1) return 1;
      if (ib === -1) return -1;
      return ia - ib;
    });
    return list;
  }, [data]);

  // Build search strings once per catalog, not on every keystroke.
  const sortedEntries = useMemo(() => Object.entries(data).sort(([a, x], [b, y]) => {
    const order = grouped(section) ? groups.indexOf(groupOf(x)) - groups.indexOf(groupOf(y)) : 0;
    return order || readerSort.compare(entryDisplayName(a, x), entryDisplayName(b, y));
  }), [data, section]);
  const searchIndex = useMemo(() => new Map(sortedEntries.map(([name, info]) =>
    [name, { text: searchableText(name, info), category: entryRarityType(info) }])), [sortedEntries]);
  const entries = useMemo(() => {
    const q = query.toLowerCase().replace(/[_:]+/g, " ").replace(/\s+/g, " ").trim();
    return sortedEntries.filter(([name]) => {
      const row = searchIndex.get(name)!;
      return (!q || row.text.includes(q)) && (category === "all" || row.category === category);
    });
  }, [sortedEntries, searchIndex, query, category]);

  const entryBase = selected ? data[selected] : null;
  const entryOverride = selected
    ? (section === "auras" ? auraDetailOverrides[selected] : section === "biomes" ? biomeDetailOverrides[selected] : undefined)
    : undefined;
  const entry = useMemo(() => entryBase && (entryOverride ? { ...entryBase, ...entryOverride } : entryBase),
    [entryBase, entryOverride]);
  const auraHowToGet = useMemo(() => section === "auras" && entry ? auraObtainment(entry) : "", [section, entry]);
  const accent = entryAccent(entry, section);
  const selectEntry = useCallback((name: string) => setSelected(name), []);

  const auraImages = useMemo<ImageItem[]>(() => {
    if (section !== "auras" || !entry) return [];
    const out: ImageItem[] = [];
    const push = (url: any, caption?: string) => {
      if (typeof url === "string" && url.length > 0) out.push({ url, caption });
    };
    // The wiki's own pictures of the aura come first: the collection icon
    // is the aura's face, the in-game shot is the second best preview.
    // Everything else (gallery art) follows.
    push(entry.image_collection_url, "Collection icon");
    push(entry.image_ingame_url, "In-game preview");
    if (Array.isArray(entry.image_urls)) {
      entry.image_urls.forEach((item: any) => {
        if (typeof item === "string") push(item);
        else if (item && typeof item.url === "string") push(item.url, typeof item.caption === "string" ? item.caption : undefined);
      });
    }
    const seen = new Set<string>();
    return out.filter(item => {
      // One file can arrive through several URLs — dedupe by file name so the
      // gallery never shows the same picture twice.
      const key = mediaFileName(item.url).toLowerCase();
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [section, entry]);
  const auraVideoUrl = typeof entry?.video_url === "string" && entry.video_url ? entry.video_url : "";
  const auraVideoKind = typeof entry?.video_kind === "string" ? entry.video_kind : "";
  const auraCutsceneNote = typeof entry?.cutscene_note === "string" ? entry.cutscene_note : "";
  const auraMusicUrl = typeof entry?.music_url === "string" && entry.music_url ? entry.music_url : "";
  const auraMusicFile = (typeof entry?.music_name === "string" && entry.music_name) ? entry.music_name : (typeof entry?.music_file === "string" ? entry.music_file : "");

  const biomeImages = useMemo<ImageItem[]>(() => {
    if (section !== "biomes" || !entry) return [];
    const isImageFile = (u: string) => /\.(png|jpe?g|gif|webp)(\/|$|\?)/i.test(u);
    const out: ImageItem[] = [];
    const push = (url: any, caption?: string) => {
      if (typeof url === "string" && url.length > 0 && isImageFile(url)) out.push({ url, caption });
    };
    // Info-page preview: the rectangular in-game biome view (preview_url).
    // thumbnail_url is the square spawn icon — it must NEVER double as the
    // preview; when the wiki has no scene yet, the preview area stays empty.
    push(entry.preview_url, "In-game view");
    if (Array.isArray(entry.gallery)) {
      entry.gallery.forEach((g: any) => push(g?.url, typeof g?.caption === "string" ? g.caption : undefined));
    }
    const seen = new Set<string>();
    return out.filter(item => {
      // One file can arrive through several URLs (the CDN /revision/latest
      // form and the Special:FilePath form) — dedupe by file name, or the
      // media gallery shows every picture twice.
      const key = mediaFileName(item.url).toLowerCase();
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [section, entry]);
  const biomeMusicUrl = typeof entry?.music_url === "string" && entry.music_url ? entry.music_url : "";
  const biomeMusicFile = (typeof entry?.music_name === "string" && entry.music_name) ? entry.music_name : (typeof entry?.music_file === "string" ? entry.music_file : "");
  const biomeVideoUrl = typeof entry?.video_url === "string" && entry.video_url ? entry.video_url : "";
  const biomeVideoKind = typeof entry?.video_kind === "string" ? entry.video_kind : "";
  const biomeCutsceneNote = typeof entry?.cutscene_note === "string" ? entry.cutscene_note : "";

  useEffect(() => {
    if (!selected || !entries.some(([name]) => name === selected)) {
      setSelected(entries[0]?.[0] || null);
    }
  }, [section, entries, selected]);

  useEffect(() => { setDetailTab("info"); }, [selected, section]);

  useEffect(() => {
    setDetailLoading(false);
    if (active === false || !selected || !entryBase) return;
    const api = window.pywebview?.api;
    const fetch = section === "auras" ? api?.get_aura_detail
      : section === "biomes" && selected !== "THE LIMBO" ? api?.get_biome_detail : undefined;
    if (!fetch) return;
    const setOverrides = section === "auras" ? setAuraDetailOverrides : setBiomeDetailOverrides;
    let alive = true;
    setDetailLoading(true);
    const timer = window.setTimeout(() => {
      void Promise.resolve().then(() => fetch.call(api, selected)).then(detail => {
        if (!alive || !detail || typeof detail !== "object" || detail.error) return;
        setOverrides(current => ({ ...current, [selected]: detail }));
      }).catch(() => { /* Keep the local entry. */ })
        .finally(() => { if (alive) setDetailLoading(false); });
    }, section === "auras" ? 0 : 90);
    return () => { alive = false; window.clearTimeout(timer); };
  }, [active, section, selected, entryBase]);

  const sub = t(shelves.find(([id]) => id === section)![1]);
  const icon = entry?.thumbnail_url || (section === "auras" ? "" : entry?.image_url);
  const title = entryDisplayName(selected, entry);
  const clips = Array.isArray(entry?.aftermath_videos)
    ? entry.aftermath_videos.filter((clip: any) => clip?.url && clip.url !== auraVideoUrl) : [];
  const mediaCount = section === "auras"
    ? auraImages.length + Number(!!auraVideoUrl) + Number(!!auraMusicUrl) + clips.length
    : biomeImages.length + Number(!!biomeVideoUrl) + Number(!!biomeMusicUrl);
  const recipe = entry?.raw_info?.recipe || entry?.recipe;
  const obtainment = String(entry?.how_to_get || entry?.raw_info?.source || "")
    .replace(recipe ? /\s*\|\s*Recipe:\s*.+$/i : /$^/, "").trim();
  // Gallery details can be older than the last catalog refresh.
  const nativeAuras = Array.isArray(entryBase?.native_auras) ? entryBase.native_auras : [];
  const overview = selected === "GLITCHED" && nativeAuras.length !== 4 && typeof entry?.description === "string"
    ? entry.description.replace("This biome features four unique auras that cannot be obtained in any other biome.", "").trim()
    : entry?.description;
  const setShelf = (id: Shelf) => {
    if (section === id) return;
    setSection(id);
    setCategory("all");
    setQueryInput("");
    setQuery("");
    setSelected(null);
  };

  return <div className="page-container fade-in book-reader" data-no-i18n>
    <div className="page-header book-heading">
      <div>
        <h2>Sol’s Book</h2>
        <p>{t("Discover the secrets behind the auras and biomes of Sol’s RNG.")}</p>
      </div>
      <button className="btn" onClick={() => void load()} disabled={loading}>{t(loading ? "Updating…" : "Refresh")}</button>
    </div>

    <div className="book-tome">
      <div className="book-tome__page">
      <div className="book-panel book-titlepage">
        <p>{t("The EndSol Reference Archive")}</p>
        <h3>{t("The Almanac of Chance")}</h3>
        <ul className="book-totals" aria-label={t("Catalog totals")}>
          {shelves.map(([id, label]) => <li key={id} data-shelf={id}>
            <strong>{Object.keys(catalogs[id]).length.toLocaleString()}</strong> {t(label)}
          </li>)}
        </ul>
      </div>
      <div className="book-toolbar">
      <nav className="book-shelves" aria-label={t("Book sections")}>
        {shelves.map(([id, label]) => (
          <button type="button" className="btn" key={id} onClick={() => setShelf(id)} aria-pressed={section === id}>
            <span className="book-tab-glyph" aria-hidden="true">{shelfMarks[id]}</span>{t(label)}
          </button>
        ))}
      </nav>
      <div className="book-tools">
        <input type="search" className="form-input" value={queryInput} onChange={e => setQueryInput(e.target.value)}
          aria-label={t("Search") + " " + sub} placeholder={t("Search") + " · " + sub + "…"} />
        <select className="form-input" aria-label={t("Category")} value={category} onChange={e => setCategory(e.target.value)}>
          <option value="all">{t("All categories")}</option>
          {categories.map(value => <option key={value} value={value}>{value}</option>)}
        </select>
      </div>
      </div>
      {unavailable.includes(section) && !loading && <div role="status" className="book-warning">
        {t(Object.keys(data).length ? "Couldn’t refresh this section. Showing the last saved entries." : "This section didn’t load.")}
        <button type="button" className="btn" onClick={() => void load()}>{t("Try again")}</button>
      </div>}
      <div className="book-layout">
        <BookList key={JSON.stringify([section, query, category])} entries={entries} section={section}
          selected={selected} onSelect={selectEntry} loading={loading} />
        <div className="book-article" ref={articleRef}>
          {!entry && !loading && !unavailable.includes(section) && <div className="form-hint">{t("Try a shorter name or choose another category.")}</div>}
          {active !== false && entry && <>
            <header className="book-entry-heading">
              <div className="book-panel book-entry-art">
                {icon ? <CachedThumb requireStill staticOnly url={String(icon)} alt={title}
                  style={{ width: "100%", height: "100%", objectFit: "contain", padding: 4 }}
                  placeholder={<span className="book-shelf-glyph" aria-hidden="true">{shelfMarks[section]}</span>} />
                  : <span className="book-shelf-glyph" aria-hidden="true">{shelfMarks[section]}</span>}
              </div>
              <div className="book-identity">
                <div className={"book-entry-kind " + (section === "auras" ? rarityTextClass(entryRarityType(entry)) : "")} style={{ color: accent }}>
                  {t(String(section === "biomes" ? entry.category || "Biome"
                    : section === "gauntlets" ? entry.slot || entry.hand || "Gauntlet"
                    : section === "items" ? entry.category || "Item"
                    : section === "achievements" ? entry.category || "Achievement"
                    : section === "npcs" ? entry.group || "NPC" : entryRarityType(entry)))}
                </div>
                <div className="book-entry-title">
                  <h3>{title}</h3>
                  {section === "auras" && isEventAura(entry) && <span className="book-badge book-badge-event">{t("Event")}</span>}
                  {section === "auras" && isCraftableAura(entry) && <span className="book-badge book-badge-craft">{t("Crafting")}</span>}
                  {section === "auras" && isPotionAura(entry) && <span className="book-badge book-badge-potion">{t("Potion")}</span>}
                  {section === "auras" && entry.luck_exempt && !isPotionAura(entry) && <span className="book-badge">{t("Fixed chance")}</span>}
                  {section === "gauntlets" && entry.limited && <span className="book-badge book-badge-event">{t("Limited")}</span>}
                </div>
                <div className="book-source">{t(sourceLabel(entry._metadata_source || entry.metadata_source))}{detailLoading && " · " + t("Loading…")}</div>
              </div>
            </header>
            {(section === "auras" || section === "biomes") && (
              <div className="book-switch">
                <button className={detailTab === "info" ? "btn btn-accent" : "btn"} aria-pressed={detailTab === "info"} onClick={() => setDetailTab("info")}>{t("Info")}</button>
                <button className={detailTab === "media" ? "btn btn-accent" : "btn"} aria-pressed={detailTab === "media"} onClick={() => setDetailTab("media")}>{t("Media")}{mediaCount > 0 ? " (" + mediaCount + ")" : ""}</button>
              </div>
            )}

            {detailTab === "media" && section === "auras" ? (
              <AuraMediaViewer lightweight={lightMedia} images={auraImages} videoUrl={auraVideoUrl} videoKind={auraVideoKind} aftermathVideos={clips} cutsceneNote={auraCutsceneNote} musicUrl={auraMusicUrl} musicFile={auraMusicFile} name={entryDisplayName(selected, entry)} accent={accent} source="aura" />
            ) : detailTab === "media" && section === "biomes" ? (
              <AuraMediaViewer lightweight={lightMedia} images={biomeImages} videoUrl={biomeVideoUrl} videoKind={biomeVideoKind} cutsceneNote={biomeCutsceneNote} musicUrl={biomeMusicUrl} musicFile={biomeMusicFile} name={entryDisplayName(selected, entry)} accent={accent} source="biome" />
            ) : section === "gauntlets" || section === "items" ? <>
              {section === "gauntlets" && (entry.slot || entry.hand) && <Fact label="Gear slot" value={entry.slot || entry.hand} />}
              {entry.usage && <Section title={section === "gauntlets" ? "Boosts" : "Usage"}>{entry.usage}</Section>}
              {entry.effects && entry.effects !== entry.usage && <Section title="Effect">{entry.effects}</Section>}
              {entry.drops && <Section title="Contents">
                {String(entry.drops).split("; ").map((line, i) => <div key={i}>{line}</div>)}
              </Section>}
              {obtainment && obtainment !== recipe && <Section title="How to get it">{obtainment}</Section>}
              {(recipe || !!entry.recipe_lines?.length) && <Section title="Crafting recipe">
                {Array.isArray(entry.recipe_lines) && entry.recipe_lines.length
                  ? <ul>{entry.recipe_lines.map((line: string, i: number) => <li key={i}>{line}</li>)}</ul>
                  : String(recipe)}
              </Section>}
              {entry.description && entry.description !== entry.usage && entry.description !== obtainment &&
                <Section title="Description">{entry.description}</Section>}
            </> : section === "biomes" ? <>
              {biomeImages.length > 0 && <BiomePreview item={biomeImages[0]} lightweight={lightMedia} />}
              <div className="book-facts">
                {entry.spawn_chance && <Fact label="Spawn" value={entry.spawn_chance} />}
                {entry.duration && <Fact label="Duration" value={entry.duration} />}
                {entry.chat_message && <Fact label="Chat message" value={entry.chat_message} />}
              </div>
              {overview && <Section title="Overview">{overview}</Section>}
              {entry.how_to_get && entry.how_to_get !== entry.description && <Section title="How to enter">{entry.how_to_get}</Section>}
              {nativeAuras.length > 0 && <Section title={`Biome rolls (${nativeAuras.length} available)`}>
                <div className="book-rolls">
                {nativeAuras.map((a: Entry, i: number) => <div key={i}>
                  <span>{prettyName(a.name)}</span>
                  <span>{a.native_rarity ? "1 in " + fmtNum(a.native_rarity) : ""}
                    {a.phase === "day" ? " · " + t("Daytime") : a.phase === "night" ? " · " + t("Nighttime") : ""}
                    {a.exclusive_only ? " · Exclusive" : a.breakthrough_rarity ? " · 1 in " + fmtNum(a.breakthrough_rarity) + " elsewhere" : ""}
                  </span>
                </div>)}
                </div>
              </Section>}
              {Array.isArray(entry.exclusive_auras) && entry.exclusive_auras.length > 0 &&
                <Section title="Exclusive auras">{entry.exclusive_auras.map(prettyName).join(", ")}</Section>}
              {biomeMusicUrl && <Section title="Theme music"><AudioPlayer lightweight={lightMedia} url={biomeMusicUrl} accent={accent} source="biome" sourceName={title} /></Section>}
            </> : section === "npcs" ? <>
              {entry.image_url && (
                <div className="book-panel" style={{ display: "grid", placeItems: "center", padding: 12, marginBottom: 12 }}>
                  <CachedThumb requireStill={lightMedia} staticOnly={lightMedia} url={String(entry.image_url)} alt={String(entry.name || selected)} style={{ maxWidth: "min(100%, 220px)", maxHeight: 220, objectFit: "contain" }} />
                </div>
              )}
              {entry.summary && <Section title="Overview"><p style={{ whiteSpace: "pre-wrap", lineHeight: 1.7, color: "var(--text-secondary)", fontSize: 13 }}>{entry.summary}</p></Section>}
              {(Array.isArray(entry.sections) ? entry.sections : []).map((sec: any, i: number) => (
                <Section key={i} title={String(sec?.title || "Section")}>
                  {Array.isArray(sec?.blocks) && sec.blocks.length ? sec.blocks.map((b: any, j: number) => {
                    if (b?.type === "table") {
                      return (
                        <div key={j} style={{ overflowX: "auto", margin: "8px 0 12px" }}>
                          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
                            {Array.isArray(b.headers) && b.headers.length > 0 && (
                              <thead><tr>{b.headers.map((h: string, k: number) => (
                                <th key={k} style={{ textAlign: "left", padding: "6px 10px", borderBottom: "1px solid var(--border)", color: "#c4b5fd", fontWeight: 600 }}>{h}</th>
                              ))}</tr></thead>
                            )}
                            <tbody>{(b.rows || []).map((row: string[], r: number) => (
                              <tr key={r}>{row.map((cell: string, c: number) => (
                                <td key={c} style={{ padding: "6px 10px", borderBottom: "1px solid rgba(255,255,255,0.06)", verticalAlign: "top", color: "var(--text-secondary)" }}>{cell}</td>
                              ))}</tr>
                            ))}</tbody>
                          </table>
                        </div>
                      );
                    }
                    if (b?.type === "list") {
                      return <ul key={j} style={{ margin: "6px 0 10px 18px", lineHeight: 1.7, fontSize: 13, color: "var(--text-secondary)" }}>
                        {(b.items || []).map((item: string, k: number) => <li key={k}>{item}</li>)}
                      </ul>;
                    }
                    if (b?.type === "heading") {
                      return <h5 key={j} style={{ margin: "14px 0 6px", fontSize: 12, letterSpacing: "0.04em", textTransform: "uppercase", color: "#a78bfa" }}>{b.text}</h5>;
                    }
                    return <p key={j} style={{ whiteSpace: "pre-wrap", lineHeight: 1.7, color: "var(--text-secondary)", fontSize: 13, margin: "0 0 10px" }}>{String(b?.text || "")}</p>;
                  }) : (
                    <p style={{ whiteSpace: "pre-wrap", lineHeight: 1.7, color: "var(--text-secondary)", fontSize: 13 }}>{String(sec?.text || "")}</p>
                  )}
                </Section>
              ))}
              {wikiPage(entry.page) && <Section title="Source"><a href={wikiPage(entry.page)} target="_blank" rel="noopener noreferrer" style={{ color: "var(--accent)", fontSize: 13 }}>Fandom page</a></Section>}
            </> : section === "achievements" ? <>
              {entry.reward && <Fact label="Reward" value={entry.reward} />}
              {entry.obtainment && <Section title="How to unlock">{entry.obtainment}</Section>}
              {entry.description && entry.description !== entry.obtainment && <Section title="Description">{entry.description}</Section>}
            </> : <>
              {auraImages.length > 0 && <HeroMedia item={auraImages[0]} lightweight={lightMedia} />}
              {entry.lore && (
                <div style={{
                  marginBottom: 14, padding: "10px 16px", borderLeft: "2px solid rgba(167,139,250,0.5)",
                  background: "linear-gradient(90deg, rgba(124,58,237,0.10), rgba(56,189,248,0.04) 60%, transparent)",
                  color: "#c4b5fd", fontSize: 13.5, fontStyle: "italic", lineHeight: 1.6,
                }}>
                  “{String(entry.lore)}”
                </div>
              )}
              <div className="book-facts">
                <Fact label={t("Rarity class")} value={t(entryRarityType(entry))} />
                <Fact label={t("Rarity")} value={t(auraRarityText(entry))} />
              </div>
              {auraHowToGet && (
                <Section title={groupOf(entry) === "unavailable" ? "Past availability" : "How to get it"}>
                  <p style={{ color: "var(--text-secondary)", lineHeight: 1.7, fontSize: 13 }}>{auraHowToGet}</p>
                </Section>
              )}
              {isCraftableAura(entry) && <Section title={t("Crafting recipe")}>
                {Array.isArray(entry.recipe_lines) && entry.recipe_lines.length
                  ? <ul className="book-recipe">{entry.recipe_lines.map((line: string, i: number) => {
                      const [amount, ...name] = line.split(" × ");
                      return <li key={i}>{name.length ? <><b>{amount} ×</b><span>{name.join(" × ")}</span></> : line}</li>;
                    })}</ul>
                  : recipe || t("No verified recipe is available for this aura yet.")}
              </Section>}
              {(entry.description || entry.notes) && (
                <Section title="Profile"><p style={{ color: "var(--text-secondary)", lineHeight: 1.7, fontSize: 13 }}>{String(entry.description || entry.notes)}</p></Section>
              )}
              {entry.appearance && (
                <Section title="Appearance">
                  <p style={{ color: "var(--text-secondary)", lineHeight: 1.7, fontSize: 13 }}>{String(entry.appearance)}</p>
                </Section>
              )}
              {entry.ability && (
                <Section title="Abilities">
                  <p style={{ color: "var(--text-secondary)", whiteSpace: "pre-line", lineHeight: 1.7, fontSize: 13 }}>{String(entry.ability)}</p>
                </Section>
              )}
            </>}
          </>}
        </div>
      </div>
      </div>
    </div>
  </div>;
}

function mediaFileName(url: string): string {
  try {
    const path = url.split("?")[0].split("#")[0];
    const name = decodeURIComponent(path.replace(/\/revision\/latest$/i, "").replace(/\/$/, "").split("/").pop() || "");
    return name || "media";
  } catch { return "media"; }
}

/** What kind of media a Fandom file is — guessed from its file name + video_kind. */
function mediaRole(url: string, videoKind?: string): MediaRole {
  const name = mediaFileName(url).toLowerCase();
  if (videoKind === "aftermath") return "aftermath";
  if (videoKind === "opening" || name.includes("opening")) return "opening";
  if (name.includes("ingame") || name.includes("in_game") || name.includes("in-game")) return "ingame";
  if (name.includes("collection")) return "collection";
  if (name.includes("cutscene")) return "cutscene";
  return "art";
}

const ROLE_LABELS: Record<MediaRole, string> = {
  art: "Artwork",
  ingame: "In-game",
  collection: "Collection icon",
  cutscene: "Cutscene",
  opening: "Opening cutscene",
  aftermath: "Aftermath",
  music: "Theme music",
};

function trustedMedia(url: string) {
  try {
    const link = new URL(url);
    if (link.username || link.password || url.length > 4096) return false;
    if (/[\x00-\x1f\\]/.test(url) || /%2e%2e|%25(?:2e|2f|5c)|\/\.\.?\//i.test(url)) return false;
    const path = decodeURIComponent(link.pathname);
    if (/[\\\x00-\x1f]/.test(path) || path.split("/").includes("..")) return false;
    if (!/\.(?:gif|png|jpe?g|webp|bmp|avif|mp4|webm|mov|ogv|ogg|oga|mp3|wav)(?:\/revision\/(?:latest|\d+)(?:\/(?:scale-to-width-down|scale-to-width|scale-to-height-down)\/\d+)?)?$/i.test(path)) return false;
    if (link.origin === location.origin && link.hostname === "127.0.0.1") return true;
    if (link.protocol !== "https:" || link.port) return false;
    if (link.hostname === "sol-rng.fandom.com") return path.startsWith("/wiki/Special:FilePath/");
    if (link.hostname === "static.wikia.nocookie.net") return path.startsWith("/sol-rng/images/");
    return link.hostname === "cdn.jsdelivr.net" && path.startsWith("/gh/MiraxKito/EndSol-Macro@main/assets/biome_icons/");
  } catch { return false; }
}

function cachedSource(url: string) {
  if (trustedMedia(url)) return true;
  try {
    const link = new URL(url);
    if (link.username || link.password || link.search || link.hash) return false;
    const localHTTP = link.protocol === "http:" && link.hostname === "127.0.0.1" && !!link.port && link.pathname.startsWith("/media/");
    const localFile = location.protocol === "file:" && link.protocol === "file:" && !link.host && link.pathname.includes("/media_cache/");
    if (!localHTTP && !localFile) return false;
    return /\/[a-f0-9]{40}(?:_t\d+)?\.(?:gif|png|jpe?g|webp|bmp|avif|mp4|webm|mov|ogv|ogg|oga|mp3|wav)$/i.test(link.pathname);
  } catch { return false; }
}

async function saveMedia(url: string, setStatus: (s: string) => void) {
  if (!trustedMedia(url)) { setStatus("File unavailable"); return; }
  setStatus("Saving…");
  try {
    const res = await window.pywebview?.api?.download_media?.(url, mediaFileName(url));
    if (res?.success) setStatus(`Saved → ${res.path}`);
    else if (res?.cancelled) setStatus("Save cancelled");
    else setStatus(res?.error || "Save failed");
  } catch (e) { setStatus(`Save failed: ${e}`); }
}

type MediaResult = { success?: boolean; local_url?: string; error?: string; static_preview?: boolean };
type MediaLoad = { key: string; src: string; state: "idle" | "loading" | "ready" | "failed"; error?: string };

const mediaRequests = new Map<string, Promise<MediaResult>>();

function useCachedMedia(remoteUrl?: string, thumbnail = false, size = 288, requireStill = false) {
  const requestKey = remoteUrl ? (thumbnail ? `thumb:${size}:` : "full:") + remoteUrl : "";
  const key = requestKey ? `${requireStill}:${requestKey}` : "";
  const [load, setLoad] = useState<MediaLoad>({ key: "", src: "", state: "idle" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!remoteUrl) return;
    if (!trustedMedia(remoteUrl)) {
      setLoad({ key, src: "", state: "failed", error: "Unsupported media address" });
      return;
    }
    let alive = true;
    setLoad({ key, src: "", state: "loading" });
    let request = mediaRequests.get(requestKey);
    if (!request) {
      const api = window.pywebview?.api;
      request = Promise.resolve().then(() => thumbnail ? api?.ensure_media_thumbnail?.(remoteUrl, size) : api?.ensure_media_cached?.(remoteUrl)).then((res: MediaResult | undefined) => res || {});
      mediaRequests.set(requestKey, request);
      void request.finally(() => mediaRequests.delete(requestKey)).catch(() => {});
    }
    void request.then(result => {
      if (!alive) return;
      if (result.success && result.local_url && cachedSource(result.local_url) && (!requireStill || result.static_preview === true)) {
        setLoad({ key, src: result.local_url, state: "ready" });
      } else {
        setLoad({ key, src: "", state: "failed", error: result.error });
      }
    }).catch(() => {
      if (alive) setLoad({ key, src: "", state: "failed" });
    });
    return () => { alive = false; };
  }, [key, requestKey, remoteUrl, thumbnail, size, requireStill, attempt]);
  const current = key === load.key ? load : { key, src: "", state: key ? "loading" as const : "idle" as const, error: undefined };
  return { ...current, retry: () => setAttempt(a => a + 1) };
}

function CachedImage({ url, alt, style, onClick, placeholder, thumbnail = false, staticOnly = false, previewSize = 288, requireStill = false, onSettled }: {
  url?: string; alt?: string; style?: React.CSSProperties; onClick?: () => void;
  placeholder?: React.ReactNode; thumbnail?: boolean; staticOnly?: boolean; previewSize?: number; requireStill?: boolean; onSettled?: () => void;
}) {
  const { src, state, error, retry } = useCachedMedia(url, thumbnail, previewSize, requireStill || staticOnly);
  const [failedSource, setFailedSource] = useState("");
  useEffect(() => { setFailedSource(""); }, [url]);
  const loading = state === "loading";
  useEffect(() => {
    if (state === "ready" || state === "failed") onSettled?.();
  }, [state, onSettled]);
  const effective = src !== failedSource ? src : "";
  const failed = state === "failed" || (!!src && failedSource === src);
  if (!url || !effective) {
    if (placeholder) return <span title={loading ? "Loading image…" : failed ? error || "Image unavailable" : undefined}>{placeholder}</span>;
    return <div style={{ ...style, display: "grid", placeItems: "center", minHeight: 48, textAlign: "center", color: "var(--text-secondary)" }}
      role={loading ? "status" : undefined}>
      {loading ? "Loading image…" : failed && !thumbnail ? (
        <div>
          <div>{error || "Image unavailable"}</div>
          <button className="btn" onClick={e => { e.stopPropagation(); setFailedSource(""); retry(); }}>Retry</button>
        </div>
      ) : <span title={error || (failed ? "Image unavailable" : undefined)}>✧</span>}
    </div>;
  }
  return <img
    src={effective} alt={alt} onClick={onClick} loading={thumbnail ? "lazy" : "eager"}
    decoding="async" draggable={false} referrerPolicy="no-referrer"
    onError={() => setFailedSource(effective)}
    style={{ display: "block", ...style }}
  />;
}

function CachedThumb({ url, alt, style, placeholder, staticOnly, requireStill }: {
  url?: string; alt?: string; style?: React.CSSProperties; placeholder?: React.ReactNode; staticOnly?: boolean; requireStill?: boolean;
}) {
  const container = useRef<HTMLSpanElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const element = container.current;
    if (!element || visible) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        setVisible(true);
        observer.disconnect();
      }
    }, { rootMargin: "100px" });
    observer.observe(element);
    return () => observer.disconnect();
  }, [visible]);
  return <span ref={container} style={{ display: "grid", placeItems: "center", width: style?.width ?? "100%", height: style?.height, minHeight: 16 }}>
    <CachedImage key={url} url={visible ? url : undefined} alt={alt} style={style} placeholder={placeholder}
      thumbnail staticOnly={staticOnly} requireStill={requireStill} />
  </span>;
}

/* Volume slider styled like the seek bar (flat track, small angular thumb)
   so the player uses one visual language instead of native red knobs. */
const AUDIO_VOL_CSS = `
.audio-vol{-webkit-appearance:none;appearance:none;width:72px;height:6px;border-radius:4px;background:rgba(255,255,255,.10);border:1px solid rgba(255,255,255,.12);outline:none;cursor:pointer}
.audio-vol::-webkit-slider-thumb{-webkit-appearance:none;appearance:none;width:10px;height:12px;border-radius:2px;background:var(--audio-accent,#a78bfa);border:none;cursor:pointer}
.audio-vol::-moz-range-thumb{width:10px;height:12px;border-radius:2px;background:var(--audio-accent,#a78bfa);border:none;cursor:pointer}
`;

function AudioPlayer({ url, fileLabel, accent, source, sourceName }: {
  lightweight: boolean;
  url: string;
  fileLabel?: string;
  accent?: string;
  source?: string;
  sourceName?: string;
}) {
  const [requestedTrack, setRequestedTrack] = useState("");
  const needsLoad = requestedTrack !== url;
  const { src, state, error, retry } = useCachedMedia(needsLoad ? undefined : url);
  const [audioFailed, setAudioFailed] = useState(false);
  const playOnceReady = useRef(false);
  const audioSrc = audioFailed ? "" : src;
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const loadedSrc = useRef<string>("");
  const prevUrl = useRef<string>("");
  const [playing, setPlaying] = useState(false);
  const [current, setCurrent] = useState(0);
  const [duration, setDuration] = useState(0);
  const [volume, setVolume] = useState(1);
  const [loop, setLoop] = useState(false);
  const [saveState, setSaveState] = useState("");
  // Track title: the wiki file name when the entry carries none — the player
  // used to show an empty header whenever music_file was missing.
  const title = fileLabel ? prettyName(fileLabel) : prettyName(mediaFileName(url));
  // The built-in player: the track can be added to it from here.
  const player = useMusicPlayer();
  const trackId = fileLabel || url;
  const ownerId = useMemo(() => `${BOOK_MUSIC_OWNER}:${++audioOwnerSeq}`, []);
  useEffect(() => () => releaseAudio(ownerId), [ownerId]);

  // A tab/entry switch swaps the src under the same element: the browser
  // silently stops playback while the old "playing" flag survived, so the
  // button kept lying (and the first click seemed dead). Reset on track
  // change and keep the icon in sync with the real element state.
  useEffect(() => {
    const el = audioRef.current;
    if (el && loadedSrc.current) {
      el.pause();
      el.removeAttribute("src");
      el.load();
      loadedSrc.current = "";
    }
    setAudioFailed(false);
    playOnceReady.current = false;
    setPlaying(false);
    setCurrent(0);
    setDuration(0);
  }, [url]);

  useEffect(() => {
    if (audioRef.current) audioRef.current.loop = loop;
  }, [loop]);

  // The source is set by hand instead of through the src attribute: React
  // would reload the file every time the local cache finished downloading,
  // and the track jumped back to the beginning in the middle of the song.
  // The position is carried over to the cached copy of the same track.
  useEffect(() => {
    const el = audioRef.current;
    if (!el || !audioSrc) return;
    if (loadedSrc.current === audioSrc) return;
    // Same track, new file (the cache finished) — keep the position. A
    // different track starts from the top.
    const sameTrack = prevUrl.current === url;
    prevUrl.current = url;
    loadedSrc.current = audioSrc;
    const wasPlaying = (sameTrack && !el.paused) || playOnceReady.current;
    playOnceReady.current = false;
    const at = wasPlaying ? (el.currentTime || 0) : 0;
    try {
      el.src = audioSrc;
      el.load();
    } catch { /* ignore */ }
    if (!wasPlaying) return;
    const resume = () => {
      if (at > 0) { try { el.currentTime = at; } catch { /* ignore */ } }
      void el.play().catch(() => {});
    };
    el.addEventListener("loadedmetadata", resume, { once: true });
    return () => el.removeEventListener("loadedmetadata", resume);
  }, [audioSrc, url]);

  const fmtTime = (t: number) => {
    if (!Number.isFinite(t) || t < 0) return "0:00";
    const m = Math.floor(t / 60);
    const s = Math.floor(t % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  };
  const toggle = () => {
    if (needsLoad) { playOnceReady.current = true; setRequestedTrack(url); return; }
    const el = audioRef.current;
    if (!el) return;
    if (el.paused) void el.play().catch(() => {});
    else el.pause();
  };
  const seek = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = audioRef.current;
    if (!el || !Number.isFinite(el.duration) || el.duration <= 0) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
    el.currentTime = ratio * el.duration;
    setCurrent(el.currentTime);
  };
  const progress = duration > 0 ? Math.min(100, (current / duration) * 100) : 0;

  // Only one sound at a time: when the built-in player starts, this one
  // stops — otherwise the book music and the player music overlap.
  useEffect(() => onAudioOwnerChange((id) => {
    if (!id || id === ownerId) return;
    const el = audioRef.current;
    if (el && !el.paused) {
      try { el.pause(); } catch { /* ignore */ }
    }
    setPlaying(false);
  }), []);

  useEffect(() => {
    if (audioRef.current) audioRef.current.volume = volume;
  }, [volume]);

  if (!trustedMedia(url)) return null;
  return (
    <div>
      <div className="book-audio-row" style={{ justifyContent: "space-between", marginBottom: 8, fontSize: 12, color: "var(--text-secondary)" }}>
        <span style={{ overflowWrap: "anywhere", minWidth: 0 }}>{title}</span>
        <span className="book-audio-row" style={{ fontSize: 11 }}>
          {state === "loading" ? "Loading…" : ""}
          {saveState ? <span>{saveState}</span> : null}
          {!player.isFavorite(trackId, url) && <button
            className="btn"
            style={{ padding: "3px 10px", fontSize: 12, borderRadius: "4px" }}
            onClick={() => {
              player.addTrack({ id: trackId, title, url, source, source_name: sourceName });
            }}
            title="Add this track to the music player"
          >
            ＋
          </button>}
          <button className="btn" style={{ padding: "3px 10px", fontSize: 12, borderRadius: "4px" }} onClick={() => void saveMedia(url, setSaveState)} title="Save music to disk">Save</button>
        </span>
      </div>
      <div className="book-audio-row">
        <button
          className="btn btn-accent"
          onClick={toggle}
          disabled={!needsLoad && !audioSrc}
          title={needsLoad ? "Load audio" : playing ? "Pause" : "Play"}
          style={{ borderRadius: "4px", padding: "5px 14px", fontWeight: 600, minWidth: 50, flex: "0 0 auto" }}
        >
          {playing ? "❚❚" : "▶"}
        </button>
        <button
          className="btn"
          onClick={() => setLoop(v => !v)}
          title={loop ? "Repeat: on" : "Repeat: off"}
          style={{
            borderRadius: "4px", padding: "5px 10px", flex: "0 0 auto", fontWeight: 600,
            opacity: loop ? 1 : 0.55,
            borderColor: loop ? (accent || "#a78bfa") : undefined,
            color: loop ? (accent || "#a78bfa") : undefined,
          }}
        >
          ↻
        </button>
        <div onClick={seek} title="Seek" style={{ flex: "1 1 88px", height: 8, borderRadius: 4, background: "rgba(255,255,255,.10)", border: "1px solid rgba(255,255,255,.12)", cursor: "pointer", position: "relative", overflow: "hidden" }}>
          <div style={{ position: "absolute", top: 0, left: 0, bottom: 0, width: `${progress}%`, background: accent || "#a78bfa", transition: "width .12s linear" }} />
        </div>
        <div style={{ fontSize: 11, color: "var(--text-secondary)", fontVariantNumeric: "tabular-nums", minWidth: 78, textAlign: "right", flex: "0 0 auto" }}>
          {fmtTime(current)} / {duration > 0 ? fmtTime(duration) : "-:--"}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 5, flex: "0 0 auto" }} title="Volume">
          <style>{AUDIO_VOL_CSS}</style>
          <span style={{ fontSize: 11 }}>Vol.</span>
          <input
            aria-label="Volume"
            className="audio-vol"
            type="range" min={0} max={100} step={1}
            value={Math.round(volume * 100)}
            onChange={(e) => {
              const v = Number(e.target.value) / 100;
              setVolume(v);
              if (audioRef.current) audioRef.current.volume = v;
            }}
            style={{ ["--audio-accent" as string]: accent || "#a78bfa" } as React.CSSProperties}
          />
        </div>
      </div>
      <audio
        ref={audioRef}
        preload="metadata"
        onError={() => { if (src) { setPlaying(false); setAudioFailed(true); releaseAudio(ownerId); } }}
        onPlay={() => { setPlaying(true); claimAudio(ownerId); }}
        onPause={() => { setPlaying(false); releaseAudio(ownerId); }}
        onEnded={() => { setPlaying(false); setCurrent(0); releaseAudio(ownerId); }}
        onTimeUpdate={(e) => {
          setCurrent(e.currentTarget.currentTime);
          if (e.currentTarget.duration && Number.isFinite(e.currentTarget.duration)) setDuration(e.currentTarget.duration);
        }}
        onLoadedMetadata={(e) => setDuration(e.currentTarget.duration || 0)}
        onDurationChange={(e) => setDuration(e.currentTarget.duration || 0)}
        style={{ display: "none" }}
      />
      {(state === "failed" || audioFailed) && <div className="form-hint" role="status">
        {error || "Couldn’t play this track."} <button type="button" className="btn"
          onClick={() => { loadedSrc.current = ""; setAudioFailed(false); playOnceReady.current = true; retry(); }}>Retry</button>
      </div>}
    </div>
  );
}

/** Small banner shown at the top of the Info tab — one cached still per entry.
 *  `contain` keeps the full biome scene visible (cover used to crop wide
 *  in-game shots into abstract close-ups). */
function HeroMedia({ item, lightweight }: { item: ImageItem; lightweight: boolean }) {
  return (
    <div className="book-panel" style={{ position: "relative", height: 200, borderRadius: 0, overflow: "hidden", marginBottom: 16, background: "rgba(0,0,0,.35)" }}>
      <CachedImage url={item.url} alt={item.caption || ""} thumbnail staticOnly={lightweight} requireStill previewSize={lightweight ? 512 : 1024} style={{ width: "100%", height: "100%", objectFit: "contain", objectPosition: "center" }} />
      <div style={{ position: "absolute", inset: 0, background: "linear-gradient(180deg, rgba(0,0,0,0) 45%, rgba(10,8,20,.82) 100%)" }} />
      {item.caption && (
        <div style={{ position: "absolute", bottom: 8, left: 12, right: 12, fontSize: 11, color: "#e2e8f0", letterSpacing: ".03em", textShadow: "0 1px 3px rgba(0,0,0,.7)" }}>
          {item.caption}
        </div>
      )}
    </div>
  );
}

/** Biome preview: a wide cinematic strip (the in-game screenshot cropped to
 *  a letterbox) with softly blurred top/bottom edges. Hold the mouse still on
 *  it for 2 seconds and it unfolds until the whole image fits; move the mouse
 *  away and 2 seconds later it folds back. */
function BiomePreview({ item, lightweight }: { item: ImageItem; lightweight: boolean }) {
  const [expanded, setExpanded] = useState(false);
  const holdTimer = useRef(0);
  const clearHold = () => {
    if (holdTimer.current) { window.clearTimeout(holdTimer.current); holdTimer.current = 0; }
  };
  useEffect(() => () => clearHold(), []);
  return (
    <div
      className="book-panel"
      onMouseEnter={!lightweight ? () => { clearHold(); holdTimer.current = window.setTimeout(() => setExpanded(true), 2000); } : undefined}
      onMouseLeave={!lightweight ? () => { clearHold(); holdTimer.current = window.setTimeout(() => setExpanded(false), 2000); } : undefined}
      style={{ position: "relative", borderRadius: 0, overflow: "hidden", marginBottom: 16, background: "rgba(0,0,0,.35)", cursor: "pointer" }}
    >
      <CachedImage
        url={item.url}
        thumbnail staticOnly={lightweight} requireStill previewSize={lightweight ? 512 : 1024}
        alt={item.caption || ""}
        placeholder={<div style={{ width: "100%", height: expanded && !lightweight ? 420 : 150, display: "grid", placeItems: "center", background: "rgba(255,255,255,.04)", color: "rgba(226,232,240,.55)", fontSize: 22 }}>☁</div>}
        style={{
          width: "100%",
          height: expanded && !lightweight ? 420 : 150,
          objectFit: expanded ? "contain" : "cover",
          objectPosition: "center",
          display: "block",
        }}
      />
      {/* soft dark gradient on the top and bottom edges while folded */}
      <div style={{
        position: "absolute", left: 0, right: 0, top: 0, height: expanded ? 0 : 46, pointerEvents: "none",
        background: "linear-gradient(to bottom, rgba(8,8,14,.55), rgba(8,8,14,0))",
      }} />
      <div style={{
        position: "absolute", left: 0, right: 0, bottom: 26, height: expanded ? 0 : 46, pointerEvents: "none",
        background: "linear-gradient(to top, rgba(8,8,14,.55), rgba(8,8,14,0))",
      }} />
      <div style={{ position: "absolute", inset: 0, background: "linear-gradient(180deg, rgba(0,0,0,0) 45%, rgba(10,8,20,.82) 100%)", pointerEvents: "none" }} />
      {item.caption && (
        <div style={{ position: "absolute", bottom: 8, left: 12, right: 12, fontSize: 11, color: "#e2e8f0", letterSpacing: ".03em", textShadow: "0 1px 3px rgba(0,0,0,.7)" }}>
          {item.caption}
        </div>
      )}
    </div>
  );
}

function AuraMediaViewer({ lightweight, images, videoUrl, videoKind, aftermathVideos = [], cutsceneNote, musicUrl, musicFile, name, accent, source }: { lightweight: boolean; images: ImageItem[]; videoUrl?: string; videoKind?: string; aftermathVideos?: { url: string; file?: string }[]; cutsceneNote?: string; musicUrl?: string; musicFile?: string; name: string; accent: string; source?: string }) {
  type MediaItem = { kind: "image" | "video"; url: string; remoteUrl?: string; role: MediaRole; caption: string };
  const [videoFailed, setVideoFailed] = useState(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  useEffect(() => {
    const pauseOnHide = () => { if (document.hidden) videoRef.current?.pause(); };
    document.addEventListener("visibilitychange", pauseOnHide);
    return () => document.removeEventListener("visibilitychange", pauseOnHide);
  }, []);

  // The cutscene takes the single audio slot: when it starts, the music
  // player of the book and the built-in player stop.
  useEffect(() => onAudioOwnerChange((id) => {
    if (!id || id === VIDEO_OWNER) return;
    const el = videoRef.current;
    if (el && !el.paused) {
      try { el.pause(); } catch { /* ignore */ }
    }
  }), []);
  const items: MediaItem[] = [
    ...images.map(im => {
      const role = mediaRole(im.url);
      return { kind: "image" as const, url: im.url, role, caption: im.caption || ROLE_LABELS[role] };
    }),
    ...(videoUrl ? [{
      kind: "video" as const,
      url: videoUrl,
      remoteUrl: videoUrl,
      role: mediaRole(videoUrl, videoKind),
      caption: videoKind === "opening" ? "Opening cutscene" : "Cutscene video",
    }] : []),
    ...aftermathVideos.filter(video => typeof video?.url === "string" && video.url && video.url !== videoUrl)
      .map(video => ({ kind: "video" as const, url: video.url, remoteUrl: video.url, role: "aftermath" as const, caption: "Aftermath" })),
  ];
  const [idx, setIdx] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [isFull, setIsFull] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const dragRef = useRef<{ x: number; y: number; panX: number; panY: number } | null>(null);
  const panFrame = useRef(0);
  const pendingPan = useRef<{ x: number; y: number } | null>(null);
  useEffect(() => () => { if (panFrame.current) cancelAnimationFrame(panFrame.current); }, []);
  const listKey = items.map(item => item.url).join("|");
  const [saveState, setSaveState] = useState("");

  useEffect(() => { setIdx(0); setZoom(1); setPan({ x: 0, y: 0 }); setIsFull(false); setVideoFailed(false); }, [listKey]);

  // Keyboard: ←/→ cycle the media, Esc closes fullscreen. Keys typed into
  // form fields (the search box, selects) are never stolen.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || !!target?.isContentEditable;
      if (e.key === "Escape") { setIsFull(false); return; }
      if (typing || tag === "VIDEO" || tag === "AUDIO" || items.length < 2) return;
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        setIdx(i => e.key === "ArrowLeft" ? (i - 1 + items.length) % items.length : (i + 1) % items.length);
        setZoom(1);
        setPan({ x: 0, y: 0 });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [items.length]);

  const active = items[Math.min(idx, Math.max(0, items.length - 1))];
  const activeVideoUrl = active?.kind === "video" ? active.url : "";
  const [original, setOriginal] = useState("");
  useEffect(() => { setOriginal(""); }, [active?.url]);
  const originalRequested = !lightweight || (!!active && original === active.url);
  // JPEGs are always still. GIF, WebP and PNG can contain animation: keep
  // their originals in Full instead of silently turning them into a photo.
  const fittedPhoto = !lightweight && active?.kind === "image" && /[.]jpe?g$/i.test(mediaFileName(active.url))
    && !isFull && zoom <= 1 && original !== active.url;
  const stillImage = !originalRequested || fittedPhoto;
  const videoCached = useCachedMedia(originalRequested ? activeVideoUrl || undefined : undefined);
  useEffect(() => () => releaseAudio(VIDEO_OWNER), []);
  useEffect(() => { releaseAudio(VIDEO_OWNER); }, [activeVideoUrl, originalRequested]);
  useEffect(() => { setVideoFailed(false); }, [activeVideoUrl]);
  const videoSrc = videoFailed ? "" : videoCached.src;
  const imageKey = active?.kind === "image" ? `${stillImage}:${active.url}` : "";
  const [settledImage, setSettledImage] = useState("");
  const onImageSettled = useCallback(() => setSettledImage(imageKey), [imageKey]);
  const showThumbs = !imageKey || imageKey === settledImage;

  if (!items.length && !musicUrl) {
    return <div className="form-hint" style={{ padding: 18 }}>No media available for this entry.</div>;
  }

  const onWheel = (e: React.WheelEvent) => {
    if (active?.kind !== "image" || !isFull) return;
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.15 : 0.87;
    setZoom(z => Math.max(0.5, Math.min(4, Number((z * factor).toFixed(2)))));
  };

  const onDragStart = (e: React.MouseEvent) => {
    if (active?.kind !== "image" || zoom <= 1 || (e.target as Element).closest("button")) return;
    setIsDragging(true);
    dragRef.current = { x: e.clientX, y: e.clientY, panX: pan.x, panY: pan.y };
  };
  const onDragMove = (e: React.MouseEvent) => {
    if (!isDragging || !dragRef.current) return;
    pendingPan.current = {
      x: dragRef.current.panX + (e.clientX - dragRef.current.x),
      y: dragRef.current.panY + (e.clientY - dragRef.current.y),
    };
    if (panFrame.current) return;
    panFrame.current = requestAnimationFrame(() => {
      panFrame.current = 0;
      if (pendingPan.current) setPan(pendingPan.current);
      pendingPan.current = null;
    });
  };
  const endDrag = () => {
    setIsDragging(false);
    dragRef.current = null;
    if (panFrame.current) cancelAnimationFrame(panFrame.current);
    panFrame.current = 0;
    if (pendingPan.current) setPan(pendingPan.current);
    pendingPan.current = null;
  };

  const mediaEl = () => !active ? null : active.kind === "video" && !originalRequested ? (
    <div style={{ display: "grid", placeItems: "center", height: "100%" }}>
      <button type="button" className="btn btn-accent" onClick={() => setOriginal(active.url)}>Load video</button>
    </div>
  ) : active.kind === "video" ? (
    <video
      key={active.url}
      src={videoSrc || undefined}
      controls
      preload="metadata"
      ref={(el) => { videoRef.current = el; }}
      onPlay={() => { claimAudio(VIDEO_OWNER); }}
      onPause={() => { releaseAudio(VIDEO_OWNER); }}
      onError={() => { if (videoCached.src) { setVideoFailed(true); releaseAudio(VIDEO_OWNER); } }}
      style={{ width: "100%", height: "100%", objectFit: "contain", background: "rgba(0,0,0,.4)" }}
    />
  ) : (
    <CachedImage
      key={active.url}
      url={active.url}
      thumbnail={stillImage} staticOnly={!originalRequested} requireStill={stillImage} previewSize={lightweight ? 512 : 1024}
      alt={`${name} media ${idx + 1}`}
      onSettled={onImageSettled}
      style={{
        width: "100%",
        height: "100%",
        objectFit: "contain",
        transform: zoom === 1 && pan.x === 0 && pan.y === 0 ? undefined : `translate(${pan.x}px, ${pan.y}px) scale(${zoom})`,
        transformOrigin: "center center",
        transition: isDragging || lightweight ? "none" : "transform .12s ease-out",
        userSelect: "none",
      }}
    />
  );

  const controlsRow = (fullscreen: boolean) => (
    <div style={{
      position: "absolute", top: 10, right: 10, maxWidth: "calc(100% - 20px)", flexWrap: "wrap", display: "flex", gap: 6, zIndex: 10,
      background: "#151123", padding: "4px 6px", borderRadius: 4,
    }}>
      {active?.kind === "image" && stillImage && <button className="btn" type="button"
        style={{ padding: "2px 8px", fontSize: 12 }} onClick={() => setOriginal(active.url)}>Load original</button>}
      {active?.kind === "image" && <>
        <button className="btn" style={{ padding: "2px 8px", fontSize: 12 }} onClick={() => setZoom(z => Math.max(0.5, Number((z - 0.25).toFixed(2))))}>−</button>
        <button className="btn" style={{ padding: "2px 8px", fontSize: 12 }} onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }); }}>{Math.round(zoom * 100)}%</button>
        <button className="btn" style={{ padding: "2px 8px", fontSize: 12 }} onClick={() => setZoom(z => Math.min(4, Number((z + 0.25).toFixed(2))))}>+</button>
      </>}
      {active && <button className="btn" style={{ padding: "2px 8px", fontSize: 12 }} onClick={() => void saveMedia(active.remoteUrl || active.url, setSaveState)} title="Save file to disk">Save</button>}
      <button className="btn" style={{ padding: "2px 8px", fontSize: 12 }} onClick={() => setIsFull(!fullscreen)} title={fullscreen ? "Exit fullscreen" : "Fullscreen"}>
        {fullscreen ? "✕" : "⛶"}
      </button>
    </div>
  );

  const captionRow = () => !items.length ? null : (
    <div style={{
      position: "absolute", bottom: 10, left: 10, right: 10, display: "flex", justifyContent: "space-between",
      alignItems: "center", background: "#151123", padding: "4px 10px", borderRadius: 4, fontSize: 12,
       color: "var(--text-secondary)", pointerEvents: "auto",
    }}>
      <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
        <b style={{ color: accent }}>{ROLE_LABELS[active.role]}</b>
        {` · ${idx + 1} of ${items.length}`}
      </span>
      {items.length > 1 && (
        <div style={{ display: "flex", gap: 6 }}>
          <button className="btn" style={{ padding: "2px 8px", fontSize: 12 }} onClick={() => { setIdx((idx - 1 + items.length) % items.length); setZoom(1); setPan({ x: 0, y: 0 }); }}>‹ Prev</button>
          <button className="btn" style={{ padding: "2px 8px", fontSize: 12 }} onClick={() => { setIdx((idx + 1) % items.length); setZoom(1); setPan({ x: 0, y: 0 }); }}>Next ›</button>
        </div>
      )}
    </div>
  );

  return (
    <div>
      {items.length > 0 && (
        <div style={{ height: 340 }}>
          <div className="book-panel book-media-stage" data-video={active.kind === "video" || undefined} data-fullscreen={isFull || undefined}
            style={{ cursor: active.kind === "image" && zoom > 1 ? "grab" : "default" }}
            onWheel={onWheel} onMouseDown={onDragStart} onMouseMove={onDragMove} onMouseUp={endDrag} onMouseLeave={endDrag}>
            {mediaEl()}
            {controlsRow(isFull)}
            {captionRow()}
          </div>
        </div>
      )}

      {active?.caption && active.caption !== ROLE_LABELS[active.role] && <div className="form-hint">{active.caption}</div>}
      {activeVideoUrl && videoCached.state === "loading" && <div role="status" className="form-hint">Loading video…</div>}
      {activeVideoUrl && (videoCached.state === "failed" || videoFailed) && <div className="form-hint">
        {videoCached.error || "Couldn’t play this video."} <button type="button" className="btn"
          onClick={() => { setVideoFailed(false); videoCached.retry(); }}>Retry</button>
      </div>}
      {saveState && <div className="form-hint" role="status">{saveState}</div>}

      {cutsceneNote && (
        <div style={{ marginTop: 6, fontSize: 12, color: "var(--text-secondary)", lineHeight: 1.5 }}>
          {cutsceneNote}
        </div>
      )}

      {musicUrl && (
        <div className="book-panel" style={{ marginTop: 12, padding: "10px 12px", borderRadius: 0 } as React.CSSProperties}>
          <AudioPlayer lightweight={lightweight} url={musicUrl} fileLabel={musicFile} accent={accent} source={source} sourceName={String(name || "")} />
        </div>
      )}

      {items.length > 1 && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(136px, 1fr))", gap: 8, marginTop: 12 }}>
          {items.map((item, i) => (
            <button
              key={item.kind + item.url}
              onClick={() => { setIdx(i); setZoom(1); setPan({ x: 0, y: 0 }); }}
              onDoubleClick={() => { setIdx(i); setZoom(1); setPan({ x: 0, y: 0 }); setIsFull(true); }}
              title={item.caption}
              style={{ padding: 0, position: "relative", border: i === idx ? `2px solid ${accent}` : "2px solid transparent", background: "rgba(255,255,255,.06)", cursor: "pointer", lineHeight: 0, borderRadius: "4px", overflow: "hidden" }}
            >
              {item.kind === "video" ? <div style={{ width: "100%", height: 84, background: "rgba(0,0,0,.55)" }} /> : <CachedThumb url={showThumbs ? item.url : undefined} alt={item.caption} staticOnly requireStill={lightweight}
                placeholder={<div style={{ width: "100%", height: 84, background: "rgba(0,0,0,.55)" }} />}
                style={{ width: "100%", height: 84, objectFit: "cover", background: "rgba(255,255,255,.05)" }} />}
              <span style={{ position: "absolute", top: 3, left: 3, fontSize: 8.5, letterSpacing: ".05em", textTransform: "uppercase", padding: "1px 5px", borderRadius: 3, background: "rgba(10,8,20,.78)", color: accent, fontWeight: 600, lineHeight: 1.5 }}>
                {ROLE_LABELS[item.role]}
              </span>
              {item.kind === "video" && (
                <span style={{ position: "absolute", inset: 0, display: "grid", placeItems: "center", fontSize: 20, color: "#fff", background: "rgba(0,0,0,.35)" }}>▶</span>
              )}
              <span style={{ display: "block", fontSize: 11, padding: "5px", color: "#cbd5e1", whiteSpace: "normal", overflowWrap: "anywhere", lineHeight: 1.4 }}>
                {item.caption}
              </span>
            </button>
          ))}
        </div>
      )}

    </div>
  );
}

type ListRow =
  | { kind: "heading"; group: Group; count: number }
  | { kind: "entry"; name: string; info: Entry };

const BookRow = memo(function BookRow({ name, info, active, section, onSelect }: {
  name: string; info: Entry; active: boolean; section: string; onSelect: (name: string) => void;
}) {
  const color = entryAccent(info, section);
  const style = {
    "--item-color": color, "--item-bg": color + "1a", "--item-border": color + "66",
  } as React.CSSProperties;
  return <button type="button" onClick={() => onSelect(name)} aria-current={active}
    className={active ? "book-item book-item--active" : "book-item"} style={style}>
    <span aria-hidden="true" />
    <span>{entryDisplayName(name, info)}</span>
  </button>;
});

function BookList({ entries, section, selected, onSelect, loading }: {
  entries: [string, Entry][]; section: string; selected: string | null; onSelect: (name: string) => void; loading?: boolean;
}) {
  const t = useT();
  const scrollRef = useRef<HTMLDivElement>(null);
  const measurements = useRef(new Map<string, number>());
  const [revision, measure] = useState(0);
  const [scroll, setScroll] = useState(0);
  const scrollRaf = useRef(0);

  const rows = useMemo(() => {
    const rows: ListRow[] = [];
    if (!grouped(section)) {
      for (const [name, info] of entries) rows.push({ kind: "entry", name, info });
    } else {
      for (const group of groups) {
        const members = entries.filter(([, info]) => groupOf(info) === group);
        if (!members.length) continue;
        rows.push({ kind: "heading", group, count: members.length });
        for (const [name, info] of members) rows.push({ kind: "entry", name, info });
      }
    }
    return rows;
  }, [entries, section]);
  // Row heights depend on the name and the current panel width. Measure
  // only rows on screen, and use an estimate for the rest of the index.
  const offsets = useMemo(() => {
    const positions = [0];
    for (const row of rows) {
      const height = row.kind === "entry" ? measurements.current.get(row.name) ?? 42 : 38;
      positions.push(positions[positions.length - 1] + height);
    }
    return positions;
  }, [rows, revision]);
  const start = Math.max(0, offsets.findIndex(p => p >= scroll) - 6);
  const end = Math.min(rows.length, start + 34);
  const onScroll = useCallback(() => {
    if (scrollRaf.current) return;
    scrollRaf.current = window.requestAnimationFrame(() => {
      scrollRaf.current = 0;
      setScroll(scrollRef.current?.scrollTop ?? 0);
    });
  }, []);
  useEffect(() => () => { if (scrollRaf.current) window.cancelAnimationFrame(scrollRaf.current); }, []);
  useLayoutEffect(() => {
    const parent = scrollRef.current;
    if (!parent || !window.ResizeObserver) return;
    const observer = new ResizeObserver(changes => {
      let changed = false;
      for (const change of changes) {
        const name = (change.target as HTMLElement).dataset.entry;
        const height = change.borderBoxSize?.[0]?.blockSize ?? change.target.getBoundingClientRect().height;
        if (!name || height <= 0 || measurements.current.get(name) === height) continue;
        measurements.current.set(name, height);
        changed = true;
      }
      if (changed) measure(n => n + 1);
    });
    parent.querySelectorAll("[data-entry]").forEach(node => observer.observe(node));
    return () => observer.disconnect();
  }, [rows, start, end]);

  return <aside className="book-index">
    <div className="book-catalog" ref={scrollRef} onScroll={onScroll}>
      {!rows.length && <div className="form-hint">{t(loading ? "Loading…" : "No matching entries.")}</div>}
      <div style={{ height: offsets[start] || 0 }} aria-hidden="true" />
      {rows.slice(start, end).map(row => row.kind === "heading"
        ? <h4 key={"heading:" + row.group} data-book-group={row.group}>{t(groupTitles[row.group])}<span>{row.count}</span></h4>
        : <div key={row.name} data-entry={row.name}>
          <BookRow name={row.name} info={row.info} active={row.name === selected} section={section} onSelect={onSelect} />
        </div>)}
      <div style={{ height: Math.max(0, offsets[rows.length] - offsets[end]) }} aria-hidden="true" />
    </div>
  </aside>;
}

function Fact({ label, value }: { label: string; value: any }) {  // No inline background/borderRadius: .book-panel draws the panel's own
  // sharp corners and bracket accents — rounded overrides used to hide them.
  return <div className="book-panel" style={{ padding: "10px 12px" }}>
    <div style={{ color: "#a78bfa", fontSize: 10.5, textTransform: "uppercase", letterSpacing: ".08em", marginBottom: 4, fontWeight: 600 }}>{label}</div>
    <div style={{ color: "#f8fafc", lineHeight: 1.4, fontSize: 13, fontWeight: 500 }}>{String(value ?? "Not listed")}</div>
  </div>;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <div className="book-section" style={{ marginTop: 16 }}>
    <h4 style={{ color: "#a78bfa", margin: "0 0 6px", letterSpacing: ".06em", fontSize: 12, textTransform: "uppercase", fontWeight: 600 }}>{title}</h4>
    <div className="book-panel" style={{ padding: "12px 14px" }}>{children}</div>
  </div>;
}
