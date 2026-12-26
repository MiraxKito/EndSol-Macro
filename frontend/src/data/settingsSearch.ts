import { isLinuxDesktop } from "../utils/desktop.ts";
import { BIOME_SELECTOR_VISIBLE } from "./biomeSelector.ts";

export type SettingsResult = {
  title: string;
  tab: string;
  keywords: string;
  target?: string;
};

const settingsIndex: SettingsResult[] = [
  { title: "Notice", tab: "notice", keywords: "news updates changelog новости изменения" },
  { title: "Webhook", tab: "webhook", keywords: "discord ping notification role multiple IDs enable disable mute private server join server rare biomes only link username logs вебхук уведомления отключить несколько id роли ссылка на сервер редкие биомы" },
  { title: "Stats", tab: "stats", keywords: "statistics reset counts totals biome count aura count merchant count daily session статистика сброс" },
  { title: "Concerts", tab: "stats", target: "concert-stats", keywords: "Ado Show Odo Usseewa Vivarium Monstruo concert stats biome концерты концертов статистика" },
  { title: "Status", tab: "status", keywords: "diagnostics active modules schedules log clock internet connection offline reconnect latency ping статус сеть логи" },
  { title: "Automated Actions", tab: "misc", keywords: "inventory delay OCR failsafe biome randomizer strange controller daily check-in quest claim eden portable crack limbo auto reconnect wait for game to load время ожидания входа в игру auto-roll disable biome screenshot inventory aura screenshot record автоматизация реконнект перезаход скриншот" },
  ...(BIOME_SELECTOR_VISIBLE ? [{ title: "Biome Selector (BS)", tab: "misc", keywords: "drive biome selector cooldown fishing bs" }] : []),
  { title: "Memory Match", tab: "misc", keywords: "memory pairs tiles match minigame memory match cooldown память пары" },
  { title: "Quest Board", tab: "misc", keywords: "quest board accept dismiss claim delivery hunt biome fishing preferences квест доска принять отклонить" },
  { title: "Macro Calibrations", tab: "calibrations", keywords: "calibrate presets positions screen window fullscreen resolution dpi import export crop pixel OCR region grid roblox chat Here tab merchant second item slot fishing close catch result X калибровка монитор разрешение пресет чат вкладка мерчант второй слот рыбалка закрыть окно улова" },
  { title: "Remote Control", tab: "remoteaccess", keywords: "discord bot token permissions commands remote access screenshot screenshots equip aura check merchant reroll удалённое управление бот скриншот" },
  { title: "Fishing", tab: "fishing", keywords: "fish rod merchant teleporter auto-buy purchase chat webhook fishing OCR fish sells fish count Flarg rejoin failsafe missed routes fishing spot aura equip BR SC memory match quest board fish shops рыбалка продажа улов фейлсейф перезаход закупка мерчант чат вебхук" },
  { title: "Fish in place", tab: "fishing", target: "fish-in-place", keywords: "on spot only cast catch manual no routes no selling second monitor рыбалка на месте без маршрута продажи второй монитор" },
  { title: "Reverse Fishing", tab: "fishing", target: "reverse-fishing", keywords: "sell fish first start with selling начинать с продажи рыбалка" },
  { title: "Merchant", tab: "merchant", keywords: "merchant shop buy teleporter OCR Jester exchange Mari Rin merchant in limbo portable crack quantity max мерчант торговец обмен лимбо" },
  { title: "Auto Pop Buff", tab: "autopopbuff", keywords: "auto pop potions biome order amount fortune haste luck heavenly oblivion runes custom item автозелья бафф биом порядок" },
  { title: "Auras", tab: "auras", keywords: "global aura record min rarity alert clip screenshot cooldown keybind high rarity pings ауры запись пинг редкость" },
  { title: "Movements", tab: "movements", keywords: "walk jump obby basic path non-vip movement speed движение маршрут ходьба" },
  { title: "Custom Functions", tab: "custompaths", keywords: "custom paths custom functions keyboard mouse schedule trigger order record playback replay route assign fishing crafting station potion station memory match quest board путь запись маршрута" },
  { title: "Potion Crafting", tab: "potioncraft", keywords: "craft potions brew Stella cauldron simple recording recipes full partial scheduled occupancy interval switching crafting delays add cancel cooldown крафт зелья рецепт паузы задержка" },
  { title: "Auto Jake Craft", tab: "jakecraft", keywords: "workshop forge gear glove aura item recipe scheduled full busy add everything craft jake джейк кузница крафт ауры перчатка рецепт" },
  { title: "Other Features", tab: "otherfeatures", keywords: "system settings language config profiles reset character limbo anti-afk idle auto start auto update wiki data hardware GPU acceleration fullscreen AZERTY daily stats webhook appdata clear logs язык профиль обновление фуллскрин" },
  { title: "Scheduled Rejoin", tab: "otherfeatures", target: "scheduled-rejoin", keywords: "timed rejoin interval daily restart private server join Roblox local device time перезаход по расписанию интервал времени время устройства каждый день сброс" },
  { title: "Panel GPU acceleration", tab: "otherfeatures", target: "panel-gpu-acceleration", keywords: "hardware software rendering graphics windows dedicated integrated видеокарта аппаратное ускорение графика процессор дискретная" },
  { title: "Panel effect quality", tab: "otherfeatures", target: "panel-effect-quality", keywords: "performance lag fps low end graphics animation waves static light gpu cpu качество эффектов анимация производительность лаги видеокарта слабый слабых" },
  { title: "Sol's Book media cache limit", tab: "otherfeatures", target: "sol-book-cache-limit", keywords: "cache size storage limit media images audio video MB GB Sols Book размер кэша лимит кеш место память медиа настройка" },
  { title: "Multiple-Instances", tab: "multiinstances", keywords: "multi instance accounts launcher Roblox windows main pid secondary alerts anti-afk несколько окон мультиаккаунт роблокс" },
  { title: "Discord Webhook Customization", tab: "customization", keywords: "embed title description image URL biome aura preview color дискорд уведомление оформление" },
  { title: "Panel Customization", tab: "panelcustomization", keywords: "my palette font tabs theme CSS background gradients color labels appearance панель цвета палитра шрифт оформление" },
  { title: "Macro Theme", tab: "theme", keywords: "event themes seasonal overlay winter snow new year зима снег новый год theme presets midnight solar switch appearance тема сезонная ивентовая тематика пресеты" },
  { title: "Sol's Book", tab: "solbook", keywords: "sols book wiki NPC aura item biome achievements gauntlets gallery preview GIF music cutscene opening aftermath download вики галерея музыка ауры" },
  { title: "Sol’s Sim", tab: "solsim", keywords: "sols sim simulator sandbox honest roll speed auto roll radiant forest tomorrow remember seven radiant moons clock daytime nighttime luck collection reset effects target odds goals journal talisman gauntlet background auto roll limit rune simulation симулятор время часы ночь ночи день дня луны лес песочница цели шансы журнал снаряжение талисман руна в фоне лимит роллов" },
  { title: "Instructions", tab: "instructions", keywords: "guide setup tutorial how to start инструкция помощь настройка" },
  { title: "Credits", tab: "credits", keywords: "credits contributors developer about автор разработчик" },
  { title: "Donations <3", tab: "donations", keywords: "support donate boosts boosty robux Roblox profile gift donations поддержка рубли донат робуксы профиль" },
  { title: "Music player", tab: "music", keywords: "playlist audio soundtrack songs starred favourites reorder move track seek playback repeat volume autoplay background music плеер музыка плейлист избранное переставить порядок" },
];

const normalize = (value: string) => value.toLowerCase().replace(/[’']/g, "").replace(/ё/g, "е").replace(/[^\p{L}\p{N}]+/gu, " ").trim();

export function searchSettings(query: string, translate: (label: string) => string) {
  const phrase = normalize(query);
  if (!phrase) return [];
  const words = phrase.split(" ");
  return settingsIndex.flatMap(result => {
    if (isLinuxDesktop && (result.tab === "multiinstances" || result.target === "panel-gpu-acceleration")) return [];
    const title = normalize(result.title);
    const localized = normalize(translate(result.title));
    const labels = `${title} ${localized}`;
    const search = `${labels} ${normalize(result.tab + " " + result.keywords)}`;
    if (!words.every(word => search.includes(word))) return [];
    const score = title === phrase || localized === phrase ? 4
      : title.startsWith(phrase) || localized.startsWith(phrase) ? 3
        : search.includes(phrase) ? 2 : 1;
    return [{ result, score }];
  }).sort((a, b) => b.score - a.score).slice(0, 10).map(match => match.result);
}
