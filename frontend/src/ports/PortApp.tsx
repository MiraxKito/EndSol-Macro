import { useCallback, useEffect, useRef, useState } from "react";
import type { PointerEvent } from "react";
import { I18nDomLanguage, translate } from "../i18n";
import { ConfigProvider } from "../contexts/ConfigContext";
import { MusicPlayerProvider } from "../contexts/MusicPlayerContext";
import SolsBookPage from "../pages/SolsBookPage";
import SolSimPage from "../pages/SolSimPage";
import { MobileBook } from "./MobileBook";
import { BiomeWatchPanel } from "./BiomeWatchPanel";
import type { BiomeStatus, BiomeWatch } from "./BiomeWatchPanel";
import { AndroidAutoPopPage } from "./AndroidAutoPopPage";
import { AndroidInventoryCalibration } from "./AndroidInventoryCalibration";
import type { InventoryCalibration } from "./AndroidInventoryCalibration";
import type { AutoPopBiomeMap } from "../pages/AutoPopBuffPage";
import "./port.css";

type Bridge = <T>(op: string, args?: object) => Promise<T>;
type Result<T> = { data: T; error?: string };
type Point = [number, number];
type Region = [number, number, number, number];
type Operation = "tap" | "swipe" | "key" | "wait" | "wait_text" | "wait_color" | "reel" | "watch_text" | "notify" | "when_text" | "memory" | "route" | "wait_equipped";
type Step = { op: Operation; title?: string; ms: number; point?: Point; end?: Point; region?: Region; text?: string; color?: string; marker?: string };
type Flow = { id: string; name: string; interval: number; enabled: boolean; recovery?: boolean; module?: "fishing" | "reconnect";
  width: number; height: number; rotation?: number; steps: Step[] };
type Settings = { language: "en" | "ru"; theme: string; accent: string; palette: Record<string, string>; webhook: string; joinUrl: string; flows: Flow[]; biomeWatch?: BiomeWatch;
  auto_pop_biomes?: AutoPopBiomeMap; custom_auto_pop_buffs?: string[]; autoPopCalibration?: InventoryCalibration; inventory_click_delay?: number };
type Frame = { image: string; width: number; height: number; rotation?: number };
type RunState = { phase: string; message: string; detail: string; target: string; completed: number; captureAvailable: boolean; inputAvailable: boolean; calibrationAvailable?: boolean; robloxInstalled?: boolean; biome?: BiomeStatus };
type Coordinate = "point" | "end" | "region";

const empty: Settings = { language: "en", theme: "midnight", accent: "#7c5bf5", palette: {}, webhook: "", joinUrl: "", flows: [] };
const stopped: RunState = { phase: "idle", message: "", detail: "", target: "", completed: 0, captureAvailable: false, inputAvailable: false };

export function getPortBridge(): Bridge | null {
  const native = (window as Window & { EndSolNative?: { call: (request: string) => string } }).EndSolNative;
  const token = document.querySelector<HTMLMetaElement>('meta[name="endsol-port-token"]')?.content;
  if (!native && !token) return null;
  return async <T,>(op: string, args: object = {}) => {
    const body = JSON.stringify({ op, args });
    const result: Result<T> = native
      ? JSON.parse(native.call(body))
      : await fetch("/port-api", { method: "POST", headers: { "Content-Type": "application/json", "X-EndSol-Port": token ?? "" }, body }).then(response => {
        if (!response.ok) throw new Error("The EndSol desktop service is unavailable.");
        return response.json();
      });
    if (result.error) throw new Error(result.error);
    return result.data;
  };
}

const tap = (title: string): Step => ({ op: "tap", title, ms: 1000 });
const wait = (ms: number): Step => ({ op: "wait", ms });
const text = (label: string, title?: string): Step => ({ op: "wait_text", ms: 8000, text: label, title });
const templates: Record<string, Step[]> = {
  "Single tap test": [tap("Test tap")],
  "Fishing": [
    tap("Cast"), { op: "wait_color", title: "Bite indicator", ms: 35000, color: "#ffffff" }, tap("Hook"),
    { op: "reel", title: "Reeling bar", ms: 20000, color: "#347a51", marker: "#39a5ff" }, wait(600), tap("Close catch result"),
  ],
  "Sell fish": [tap("Open fish shop"), text("Sell"), tap("Sell all"), wait(450), tap("Confirm")],
  "Potion Crafting": [tap("Open crafting"), text("Craft"), tap("Add Everything"), wait(450), tap("Craft")],
  "Auto Jake Craft": [tap("Open workshop"), text("Workshop"), tap("Open recipe"), wait(400), tap("Add Everything"), wait(450), tap("Craft")],
  "Merchant": [tap("Interact with merchant"), text("Jester", "Merchant dialogue"), text("", "Item name"), tap("Buy"), wait(450), tap("Confirm purchase")],
  "Merchant exchange": [tap("Interact with merchant"), text("Jester", "Merchant dialogue"), text("", "Item name"), tap("Exchange"), wait(450), tap("Confirm exchange")],
  "Quest Board": [tap("Open Quest Board"), text("Quest"), tap("Selected quest"), wait(400), tap("Accept")],
  "Daily Check-In": [text("Daily"), tap("Claim")],
  "Auto Pop Buff": [tap("Open inventory"), text("", "Buff name"), tap("Use item"), wait(450), tap("Confirm")],
  "Biome detection": [{ op: "watch_text", title: "Biome label", ms: 1000, text: "NORMAL|WINDY|RAINY|SNOWY|HELL|STARFALL|CORRUPTION|NULL|SAND STORM|HEAVEN|GLITCHED|DREAMSPACE|CYBERSPACE|SINGULARITY|THE RADIANT FOREST" }],
  "Memory Match": [tap("Open Memory Match"), text("Memory Match"), { op: "memory", title: "Entire 5×4 grid", ms: 55000 }],
  "Auto Reconnect": [{ op: "when_text", title: "Disconnect dialog", text: "Disconnected", ms: 1000 }, tap("Reconnect")],
  "Custom Paths": [],
};
const operations: Record<Operation, string> = {
  tap: "Tap", swipe: "Swipe", key: "Key press", wait: "Delay", wait_text: "Wait for English text",
  wait_color: "Wait for color", reel: "Reel", watch_text: "Notify on text change", notify: "Send notification",
  when_text: "Run only if text is visible", memory: "Solve Memory Match", route: "Play bundled route", wait_equipped: "Wait for Equipped",
};
const routes = ["eden", "fishing", "jake_workshop", "memory_match", "obby", "potion_station", "quest_board"];
const androidModules = { Fishing: "fishing", "Auto Reconnect": "reconnect" } as const;
type ModulePage = keyof typeof androidModules;
function isOldAutoPop(flow: Flow) {
  return flow.name === "Auto Pop Buff" || (flow.steps[0]?.title === "Open inventory" &&
    flow.steps[1]?.title === "Buff name" && flow.steps[2]?.title === "Use item");
}
const local: Record<string, string> = {
  "Workflows": "Сценарии", "Settings": "Настройки", "Add workflow": "Добавить сценарий", "Run once": "Выполнить один раз",
  "Start scheduler": "Запустить расписание", "Stop": "Остановить", "Open Roblox": "Открыть Roblox",
  "Enable accessibility": "Разрешить спецвозможности", "Share screen": "Разрешить захват экрана",
  "Capture calibration frame": "Снять кадр для калибровки", "Workflow name": "Имя сценария", "Interval (seconds)": "Интервал (секунды)",
  "Add step": "Добавить шаг", "Include in scheduler": "Включить в расписание", "Point": "Точка",
  "End point": "Конечная точка", "Region": "Область", "Duration / timeout (ms)": "Длительность / тайм-аут (мс)",
  "Tap": "Касание", "Swipe": "Свайп", "Key press": "Клавиша", "Delay": "Пауза", "Wait for English text": "Ждать английский текст",
  "Wait for color": "Ждать цвет", "Reel": "Вываживание", "Notify on text change": "Уведомлять при смене текста",
  "Send notification": "Отправить уведомление", "English label": "Английская надпись", "Discord webhook": "Вебхук Discord",
  "Roblox join link": "Ссылка для входа в Roblox", "Saved workflows": "Сохранённые сценарии", "Delete workflow": "Удалить сценарий",
  "Status": "Статус", "Completed": "Выполнено", "Save changes": "Сохранить", "Idle": "Ожидание",
  "Choose a calibrated step, then tap or drag on the frame.": "Выбери шаг и отметь точку или область на кадре.",
  "Switch back to Roblox now.": "Переключись в окно Roblox.", "Sell fish": "Продать рыбу", "Merchant exchange": "Обмен у мерчанта",
  "Biomes": "Биомы", "Enable biome detection": "Включить детект биомов", "Catalog": "Каталог",
  "Search": "Поиск", "Previous": "Назад", "Next": "Далее", "No entries found": "Ничего не найдено",
  "Biome detection is off.": "Детект биомов выключен.", "Waiting for a Roblox frame.": "Ожидается кадр Roblox.",
  "Game size or orientation changed. Capture a new frame.": "Размер или ориентация изменились. Сними новый кадр.",
  "No recognized biome in the marked region.": "В отмеченной области биом не распознан.",
  "Watching the marked region.": "Отслеживается отмеченная область.",
  "Biome detected. Webhook delivery could not be confirmed.": "Биом определён. Отправка вебхука не подтверждена.",
  "In Roblox, tap Frame while the English biome label is visible. Load the frame and mark only that label.": "В Roblox нажми Frame, когда видно английское название биома. Загрузи кадр и выдели только эту надпись.",
  "Open Server Message chat in Roblox. Capture and mark the part that shows English biome announcements.": "Открой в Roblox вкладку чата Server Message. Сними кадр и выдели область с английскими сообщениями о биомах.",
  "Detection source": "Источник детекта", "Biome name": "Название биома", "Server Message chat": "Чат Server Message",
  "Calibration preview": "Проверка калибровки", "Return to Roblox and tap Check.": "Вернись в Roblox и нажми Check.",
  "Changes saved.": "Изменения сохранены.",
  "Single tap test": "Проверка одного касания", "Test tap": "Пробное касание", "Prepare one run": "Подготовить разовый запуск",
  "Prepare scheduler": "Подготовить расписание", "Load saved game frame": "Открыть сохранённый кадр",
  "Install Roblox to test game workflows.": "Установи Roblox, чтобы проверить игровые сценарии.",
  "Return to Roblox and tap Start in the floating bar.": "Вернись в Roblox и нажми Start на плавающей панели.",
  "Calibration frame saved. Return to EndSol to mark the game controls.": "Кадр сохранён. Открой EndSol и отметь игровые элементы.",
  "Color": "Цвет", "Marker color": "Цвет маркера", "Game frame": "Кадр игры", "Import / export": "Импорт / экспорт",
  "Export": "Экспорт", "Import": "Импорт", "Make sure Roblox is visible when capture runs.": "При захвате окно Roblox должно быть видно.",
  "Start Macro": "Запустить макрос", "Stop Macro": "Остановить макрос",
  "Inventory calibration": "Калибровка инвентаря", "Close inventory": "Закрыть инвентарь", "Items tab": "Вкладка предметов",
  "Search bar": "Поле поиска", "First item slot": "Первый слот предмета", "Use button": "Кнопка Use",
  "Selected item name area": "Область названия выбранного предмета", "Amount box": "Поле количества", "Amount text area": "Область цифр в поле количества",
  "Capture the closed inventory, open Items tab and selected item in Roblox as needed. For each screen, tap Frame in Roblox and load it here.":
    "Для калибровки нужны кадры с закрытым инвентарём, открытой вкладкой Items и выбранным предметом. Для каждого экрана нажми Frame в Roblox и загрузи кадр сюда.",
  "Game control": "Элемент игры", "Tap the selected control on the frame.": "Нажми на выбранный элемент на кадре.",
  "Drag a box around only the selected text.": "Выдели рамкой только нужный текст.",
  "The new frame has a different size or orientation. Marking it starts a separate calibration.":
    "У нового кадра другой размер или ориентация. Отметка на нём начнёт калибровку заново.",
  "Auto Pop Buff needs the visible biome name. Calibrate it in Biomes and keep it visible while the inventory is open.":
    "Для авто-баффов откалибруй видимое название биома во вкладке «Биомы». Оно должно оставаться видимым при открытом инвентаре.",
  "Inventory click delay (ms)": "Дополнительная задержка в инвентаре (мс)",
  "Roblox text input": "Ввод текста в Roblox", "Enable EndSol Input": "Включить EndSol Input", "Choose keyboard": "Выбрать клавиатуру",
  "If Roblox does not expose its text fields, enable and select EndSol Input while testing Auto Pop Buff. Switch back to your keyboard for normal typing.":
    "Если Roblox не даёт ввести текст, включи и выбери EndSol Input для теста авто-баффов. Для обычного ввода верни свою клавиатуру.",
  "Enable detection of the visible biome name for Auto Pop Buff.": "Для авто-баффов включи детект видимого названия биома.",
  "Finish the inventory calibration in Auto Pop Buff.": "Закончи калибровку инвентаря во вкладке «Авто-баффы».",
  "Enable a module before starting the macro.": "Включи модуль перед запуском макроса.",
  "Waiting for a biome with Auto Pop Buff enabled.": "Ожидается биом с включёнными авто-баффами.",
  "Enable Fishing Mode": "Включить рыбалку", "Fishing action delay (ms)": "Задержка действий рыбалки (мс)",
  "Enable Auto Reconnect": "Включить автопереподключение", "Reconnect check interval (seconds)": "Интервал проверки отключения (с)",
  "Open the fishing area and calibrate the rod, bite indicator, reeling bar and catch popup.":
    "На месте ловли откалибруй заброс, индикатор поклёвки, шкалу вываживания и закрытие окна улова.",
  "Calibrate the disconnect dialog and a label that is visible only after you rejoin the game.":
    "Откалибруй окно отключения и надпись, которая видна только после входа в игру.",
};

function preloadSettings(value: Partial<Settings>): Settings {
  if (!value || Array.isArray(value) || typeof value !== "object") throw new Error("Invalid port settings.");
  const flows = value.flows ?? [];
  if (!Array.isArray(flows) || !flows.every(flow => flow && typeof flow.id === "string" && Array.isArray(flow.steps) &&
      flow.steps.every(step => step && Object.hasOwn(operations, step.op)))) throw new Error("Invalid workflows.");
  return { ...empty, ...value, palette: value.palette ?? {}, flows };
}

export function PortApp({ call }: { call: Bridge }) {
  const [settings, setSettings] = useState(empty);
  const [status, setStatus] = useState(stopped);
  const [tab, setTab] = useState("Status");
  const [selected, setSelected] = useState("");
  const [template, setTemplate] = useState("Single tap test");
  const [frame, setFrame] = useState<Frame>();
  const [calibration, setCalibration] = useState<{ index: number; key: Coordinate }>();
  const [previewMark, setPreviewMark] = useState<Region>();
  const drag = useRef<Point | null>(null);
  const picture = useRef<HTMLImageElement>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [working, setWorking] = useState(false);
  const [exchange, setExchange] = useState("");
  const t = (value: string) => settings.language === "ru" ? local[value] ?? translate(value, "ru") : value;
  const android = status.target === "android";
  const modulePage = android && Object.hasOwn(androidModules, tab) ? tab as ModulePage : undefined;
  const customFlows = android ? settings.flows.filter(item => !isOldAutoPop(item) && !item.module) : settings.flows;
  const flow = modulePage ? settings.flows.find(item => item.module === androidModules[modulePage]) :
    customFlows.find(item => item.id === selected);
  const portalPreview = status.captureAvailable && !status.inputAvailable && !android;
  const active = status.phase === "running" || status.phase === "waiting" || status.phase === "armed";
  const updateFlow = (change: (current: Flow) => Flow) =>
    setSettings(current => ({ ...current, flows: current.flows.map(item => item.id === flow?.id ? change(item) : item) }));
  const updateStep = (index: number, patch: Partial<Step>) =>
    updateFlow(current => ({ ...current, steps: current.steps.map((step, position) => position === index ? { ...step, ...patch } : step) }));
  const updateSetting = <K extends keyof Settings>(key: K, value: Settings[K]) =>
    setSettings(current => ({ ...current, [key]: value }));
  const getBiomeCatalog = useCallback(() => call<Record<string, { display_name?: string; color?: string; category?: string }>>("catalog", { category: "biomes" }), [call]);

  useEffect(() => {
    call<Settings>("get_config").then(value => {
      const loaded = preloadSettings(value);
      setSettings(loaded);
      setSelected(loaded.flows[0]?.id ?? "");
    }).catch(reason => setError(String(reason)));
    const refresh = () => call<RunState>("status").then(setStatus).catch(reason => setError(String(reason)));
    void refresh();
    const timer = window.setInterval(refresh, 1200);
    return () => clearInterval(timer);
  }, [call]);

  async function perform(action: () => Promise<unknown>) {
    setError("");
    setNotice("");
    setWorking(true);
    try {
      await action();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setWorking(false);
    }
  }

  function addFlow() {
    const id = Date.now().toString(36);
    const steps = (templates[template] ?? []).map(step => ({ ...step }));
    if (template === "Auto Reconnect") {
      steps.push(android ? { ...text("", "Visible in-game label"), ms: 180000 } : { op: "wait_equipped", ms: 180000 });
    }
    updateSetting("flows", [...settings.flows, { id, name: template, interval: template === "Fishing" || template === "Biome detection" ? 2 : 60, enabled: false, recovery: template === "Auto Reconnect", width: 0, height: 0, steps }]);
    setSelected(id);
    setCalibration(undefined);
  }

  function openPage(page: string) {
    setTab(page);
    if (!android) return;
    setCalibration(undefined);
    setPreviewMark(undefined);
    if (!Object.hasOwn(androidModules, page)) return;
    const module = androidModules[page as ModulePage];
    setSettings(current => {
      if (current.flows.some(item => item.module === module)) return current;
      const previous = current.flows.find(item => !item.module && item.name === page);
      if (previous) return { ...current, flows: current.flows.map(item => item === previous ? { ...item, module } : item) };
      const steps = templates[page].map(step => ({ ...step }));
      if (module === "reconnect") steps.push({ ...text("", "Visible in-game label"), ms: 180000 });
      return { ...current, flows: [...current.flows, {
        id: `android-${module}`, name: page, module, enabled: false, recovery: module === "reconnect",
        width: 0, height: 0, interval: module === "reconnect" ? 30 : 1, steps,
      }] };
    });
  }

  function mapPoint(event: PointerEvent<HTMLImageElement>): Point {
    const bounds = event.currentTarget.getBoundingClientRect();
    return [Math.max(0, Math.min(frame!.width - 1, Math.floor((event.clientX - bounds.left) * frame!.width / bounds.width))),
      Math.max(0, Math.min(frame!.height - 1, Math.floor((event.clientY - bounds.top) * frame!.height / bounds.height)))];
  }

  function makeRegion(start: Point, end: Point): Region {
    return [Math.min(start[0], end[0]), Math.min(start[1], end[1]), Math.abs(end[0] - start[0]) + 1, Math.abs(end[1] - start[1]) + 1];
  }

  function setCoordinate(event: PointerEvent<HTMLImageElement>) {
    if (!calibration || !frame || !drag.current || !flow) return;
    const end = mapPoint(event);
    const value = calibration.key === "region" ? makeRegion(drag.current, end) : end;
    const oldGeometry = flow.width !== frame.width || flow.height !== frame.height ||
      (flow.rotation !== undefined && frame.rotation !== undefined && flow.rotation !== frame.rotation);
    updateFlow(current => ({
      ...current, width: frame.width, height: frame.height, rotation: frame.rotation,
      steps: current.steps.map((step, index) => {
        const kept = oldGeometry ? { ...step, point: undefined, end: undefined, region: undefined } : step;
        return index === calibration.index ? { ...kept, [calibration.key]: value } : kept;
      }),
    }));
    setPreviewMark(calibration.key === "region" ? value as Region : makeRegion(end, end));
    setCalibration(undefined);
    drag.current = null;
  }

  async function start(id: string) {
    await call("save_config", settings);
    await call("start", { id, delay: 5000 });
    setStatus(await call<RunState>("status"));
  }

  function button(label: string, action: () => Promise<unknown>, disabled = false) {
    return <button type="button" disabled={disabled || working} onClick={() => void perform(action)}>{t(label)}</button>;
  }

  return <main className="port-shell" data-platform={status.target} data-theme={settings.theme} style={settings.theme === "custom" ? { ...settings.palette, "--accent": settings.accent, "--accent-text": settings.accent } as React.CSSProperties : undefined}>
    {android && <I18nDomLanguage lang={settings.language} />}
    <header className="port-header">
      <img src="./endsol-macro.svg" alt="" />
      <h1>EndSol Macro</h1>
      <span>{android ? "Android" : status.target === "linux" ? "Linux" : ""}</span>
    </header>
    <nav aria-label={t("Navigation")}>
      {(android ? ["Status", "Auto Pop Buff", "Fishing", "Auto Reconnect", "Biomes", "Workflows", "Settings", "Sol's Book"] :
        ["Status", "Workflows", "Settings", "Sol's Book", "Sol's Sim"]).map(page =>
        <button key={page} type="button" aria-current={tab === page ? "page" : undefined} onClick={() => openPage(page)}>
          {t(android && page === "Workflows" ? "Custom Paths" : page)}
        </button>)}
    </nav>
    {error && <p role="alert" className="port-error">{error}</p>}
    {notice && <p role="status" className="port-error">{notice}</p>}
    {tab === "Status" && <section>
      <h2>{t("Status")}</h2>
      <p role="status">{t(status.message || "Idle")} · {t("Completed")} {status.completed}</p>
      {status.detail && <p>{t(status.detail)}</p>}
      {status.biome?.name && <p>{t("Biome detection")} · <strong>{status.biome.name}</strong></p>}
      {status.robloxInstalled === false && <p>{t("Install Roblox to test game workflows.")}</p>}
      <div className="port-row">
        {android && button("Enable accessibility", () => call("accessibility"))}
        {android && button("Share screen", () => call("share_screen"))}
        {android && status.captureAvailable && button("Stop screen sharing", () => call("stop_screen"))}
        {button("Open Roblox", async () => { await call("save_config", settings); await call("launch_game"); }, status.robloxInstalled === false)}
        {button(android ? "Start Macro" : "Start scheduler", async () => {
          await start("*");
          if (android) setNotice("Return to Roblox and tap Start in the floating bar.");
        }, active || !status.inputAvailable || !status.captureAvailable)}
        {button(android ? "Stop Macro" : "Stop", async () => { await call("stop"); setStatus(await call<RunState>("status")); }, !active)}
      </div>
    </section>}
    {android && tab === "Auto Pop Buff" && <section className="port-autopop">
      {(!settings.biomeWatch?.enabled || settings.biomeWatch?.source === "chat" || !settings.biomeWatch?.region) &&
        <div className="port-step">
          <p>{t("Auto Pop Buff needs the visible biome name. Calibrate it in Biomes and keep it visible while the inventory is open.")}</p>
          <button type="button" onClick={() => setTab("Biomes")}>{t("Biomes")}</button>
        </div>}
      <AndroidInventoryCalibration calibration={settings.autoPopCalibration}
        onChange={value => updateSetting("autoPopCalibration", value)}
        getFrame={() => call<Frame>("capture")} save={() => call("save_config", settings)}
        showPreview={value => call("preview", value)} t={t} />
      <label>{t("Inventory click delay (ms)")} <input type="number" min={0} max={5000}
        value={settings.inventory_click_delay ?? 0}
        onChange={event => updateSetting("inventory_click_delay", Math.max(0, Math.min(5000, Number(event.target.value))))}
        onBlur={() => void perform(() => call("save_config", settings))} /></label>
      <details>
        <summary>{t("Roblox text input")}</summary>
        <p>{t("If Roblox does not expose its text fields, enable and select EndSol Input while testing Auto Pop Buff. Switch back to your keyboard for normal typing.")}</p>
        <div className="port-row">
          {button("Enable EndSol Input", () => call("input_method_settings"))}
          {button("Choose keyboard", () => call("choose_input_method"))}
        </div>
      </details>
      <AndroidAutoPopPage loadouts={settings.auto_pop_biomes} customItems={settings.custom_auto_pop_buffs}
        getCatalog={getBiomeCatalog} save={async (loadouts, customItems) => {
          const next = { ...settings, auto_pop_biomes: loadouts, custom_auto_pop_buffs: customItems };
          setSettings(next);
          await call("save_config", next);
        }} />
    </section>}
    {android && tab === "Biomes" && <BiomeWatchPanel settings={settings.biomeWatch ?? { enabled: false }} status={status.biome}
      change={value => updateSetting("biomeWatch", value)} save={() => call("save_config", settings)}
      capture={() => call<Frame>("capture")} frameAvailable={!!status.calibrationAvailable}
      preview={() => call("preview", { ...settings.biomeWatch, marks: [{ box: settings.biomeWatch?.region }] })} t={t} />}
    {(tab === "Workflows" || modulePage) && <section>
      {modulePage ? <>
        <h2>{t(modulePage)}</h2>
        <p>{t(modulePage === "Fishing"
          ? "Open the fishing area and calibrate the rod, bite indicator, reeling bar and catch popup."
          : "Calibrate the disconnect dialog and a label that is visible only after you rejoin the game.")}</p>
      </> : <>
      <div className="port-row">
        <label>{t("Add workflow")} <select value={template} onChange={event => setTemplate(event.target.value)}>{Object.keys(templates)
          .filter(name => !android || !["Biome detection", "Auto Pop Buff", "Fishing", "Auto Reconnect"].includes(name))
          .map(name => <option key={name} value={name}>{t(name)}</option>)}</select></label>
        <button type="button" onClick={addFlow}>{t("Add workflow")}</button>
      </div>
      <label>{t("Saved workflows")} <select value={selected} onChange={event => { setSelected(event.target.value); setCalibration(undefined); }}>
        <option value="">—</option>{customFlows.map(item => <option key={item.id} value={item.id}>{t(item.name)}</option>)}
      </select></label>
      </>}
      {flow && <>
        <div className="port-row">
          {!modulePage && <label>{t("Workflow name")} <input value={flow.name} onChange={event => updateFlow(current => ({ ...current, name: event.target.value }))} /></label>}
          {modulePage !== "Fishing" && <label>{t(modulePage ? "Reconnect check interval (seconds)" : "Interval (seconds)")} <input type="number" min={1} max={86400} value={flow.interval} onChange={event => updateFlow(current => ({ ...current, interval: Number(event.target.value) }))} /></label>}
          <label><input type="checkbox" checked={flow.enabled} onChange={event => updateFlow(current => ({ ...current, enabled: event.target.checked }))} />
            {t(modulePage === "Fishing" ? "Enable Fishing Mode" : modulePage ? "Enable Auto Reconnect" : "Include in scheduler")}</label>
        </div>
        <div className="port-row">
          {button(android ? "Load saved game frame" : "Capture calibration frame", async () => {
            if (!android && !portalPreview) setStatus(current => ({ ...current, message: t("Switch back to Roblox now.") }));
            setFrame(await call<Frame>("capture", { delay: android || portalPreview ? 0 : 5000 }));
            setPreviewMark(undefined);
          }, (android ? !status.calibrationAvailable : !status.captureAvailable) || active)}
          {button("Save changes", () => call("save_config", settings))}
          {android && button("Calibration preview", async () => {
            const marks = flow.steps.flatMap(step => [step.point, step.end, step.region].filter(Boolean).map(box => ({ box })));
            await call("preview", { width: flow.width, height: flow.height, rotation: flow.rotation, marks });
            setNotice(t("Return to Roblox and tap Check."));
          }, !flow.width || active)}
          {!modulePage && button(android ? "Prepare one run" : "Run once", () => start(flow.id), active || !status.inputAvailable || !status.captureAvailable)}
          {button("Stop", async () => { await call("stop"); setStatus(await call<RunState>("status")); }, !active)}
        </div>
        {working && !android && !portalPreview && <p role="status">{t("Make sure Roblox is visible when capture runs.")}</p>}
        {frame && <>
          <p>{frame.width} × {frame.height} · {t("Choose a calibrated step, then tap or drag on the frame.")}</p>
          <div className="port-frame">
            <img src={frame.image} alt={t("Game frame")} draggable={false} ref={picture}
              onPointerDown={event => { if (calibration) { drag.current = mapPoint(event); event.currentTarget.setPointerCapture(event.pointerId); } }}
              onPointerMove={event => { if (drag.current && calibration?.key === "region") setPreviewMark(makeRegion(drag.current, mapPoint(event))); }}
              onPointerUp={setCoordinate} onPointerCancel={() => { drag.current = null; }} />
            {previewMark && <span className="port-mark" style={{ left: `${100 * previewMark[0] / frame.width}%`, top: `${100 * previewMark[1] / frame.height}%`,
              width: `${100 * previewMark[2] / frame.width}%`, height: `${100 * previewMark[3] / frame.height}%` }} />}
          </div>
        </>}
        {flow.steps.map((step, index) => {
          if (modulePage && step.op === "wait") return null;
          const point = ["tap", "swipe", "wait_color", "reel"].includes(step.op);
          const region = ["wait_text", "watch_text", "reel", "memory", "when_text"].includes(step.op);
          const coordinate = (key: Coordinate, title: string) => <button type="button" disabled={!frame} aria-pressed={calibration?.index === index && calibration.key === key}
            onClick={() => { setCalibration({ index, key }); picture.current?.scrollIntoView({ block: "nearest" }); }}>{t(title)} {step[key]?.join(", ") ?? ""}</button>;
          return <div key={index} className="port-step">
            {modulePage ? <h3>{t(step.title ?? operations[step.op])}</h3> : <div className="port-row">
              <select aria-label={t("Add step")} value={step.op} onChange={event => updateStep(index, { op: event.target.value as Operation })}>
                {Object.entries(operations).filter(([op]) => !android || !["key", "route", "wait_equipped"].includes(op)).map(([op, name]) => <option key={op} value={op}>{t(name)}</option>)}
              </select>
              <input aria-label={t("Workflow name")} value={step.title ?? ""} placeholder={t(operations[step.op])} onChange={event => updateStep(index, { title: event.target.value })} />
              <button type="button" aria-label="Remove step" onClick={() => { setCalibration(undefined); updateFlow(current => ({ ...current, steps: current.steps.filter((_, position) => position !== index) })); }}>×</button>
            </div>}
            <div className="port-row">
              {point && coordinate("point", "Point")}
              {step.op === "swipe" && coordinate("end", "End point")}
              {region && coordinate("region", "Region")}
              {["wait_text", "watch_text", "notify", "key", "when_text"].includes(step.op) && <label>{t(step.op === "key" ? "Key press" : "English label")}
                <input value={step.text ?? ""} onChange={event => updateStep(index, { text: event.target.value })} /></label>}
              {step.op === "route" && <select aria-label={t("Play bundled route")} value={step.text ?? ""} onChange={event => updateStep(index, { text: event.target.value })}>
                <option value="">—</option>{routes.map(route => <option key={route}>{route}</option>)}
              </select>}
              {!modulePage && !["tap", "watch_text", "notify", "when_text", "route"].includes(step.op) && <label>{t("Duration / timeout (ms)")}
                <input min={30} max={step.op === "swipe" && android ? 5000 : 180000} type="number" value={step.ms} onChange={event => updateStep(index, { ms: Number(event.target.value) })} /></label>}
              {["wait_color", "reel"].includes(step.op) && <label>{t("Color")} <input type="color" value={step.color ?? "#ffffff"} onChange={event => updateStep(index, { color: event.target.value })} /></label>}
              {step.op === "reel" && <label>{t("Marker color")} <input type="color" value={step.marker ?? "#39a5ff"} onChange={event => updateStep(index, { marker: event.target.value })} /></label>}
            </div>
          </div>;
        })}
        {!modulePage && <div className="port-row">
          <button type="button" onClick={() => updateFlow(current => ({ ...current, steps: [...current.steps, tap("")] }))}>{t("Add step")}</button>
          <button type="button" onClick={() => { updateSetting("flows", settings.flows.filter(item => item.id !== selected)); setSelected(""); }}>{t("Delete workflow")}</button>
        </div>}
      </>}
    </section>}
    {tab === "Settings" && <section>
      <h2>{t("Settings")}</h2>
      <div className="port-row">
        <label>{t("Language")} <select value={settings.language} onChange={event => updateSetting("language", event.target.value === "ru" ? "ru" : "en")}><option value="en">English</option><option value="ru">Русский</option></select></label>
        <label>{t("Theme")} <select value={settings.theme} onChange={event => updateSetting("theme", event.target.value)}>
          {["midnight", "solar", "arctic", "neon", "sunset", "ocean", "forest", "cyberpunk", "lavender", "custom"].map(theme => <option key={theme} value={theme}>{theme === "custom" ? t("My Palette") : theme}</option>)}
        </select></label>
        {settings.theme === "custom" && <label>{t("Color")} <input type="color" value={settings.accent} onChange={event => updateSetting("accent", event.target.value)} /></label>}
      </div>
      {settings.theme === "custom" && <div className="port-row">
        {Object.entries({ "--bg-main": ["Background", "#0d0d11"], "--bg-sidebar": ["Navigation", "#0f0f14"],
          "--bg-card": ["Card", "#15151e"], "--text-primary": ["Text", "#e4e4e7"] }).map(([key, [label, fallback]]) =>
          <label key={key}>{t(label)} <input type="color" value={settings.palette[key] ?? fallback}
            onChange={event => updateSetting("palette", { ...settings.palette, [key]: event.target.value })} /></label>)}
      </div>}
      <label>{t("Discord webhook")} <input type="password" autoComplete="off" value={settings.webhook} onChange={event => updateSetting("webhook", event.target.value)} /></label>
      <label>{t("Roblox join link")} <input type="url" value={settings.joinUrl} onChange={event => updateSetting("joinUrl", event.target.value)} /></label>
      {button("Save changes", () => call("save_config", settings))}
      <h3>{t("Import / export")}</h3>
      <textarea aria-label={t("Import / export")} rows={5} value={exchange} onChange={event => setExchange(event.target.value)} />
      <div className="port-row">
        <button type="button" onClick={() => setExchange(JSON.stringify({ ...settings, webhook: "", joinUrl: "" }, null, 2))}>{t("Export")}</button>
        {button("Import", async () => {
          const imported = preloadSettings(JSON.parse(exchange));
          await call("save_config", imported);
          setSettings(imported);
          setSelected(imported.flows[0]?.id ?? "");
        }, !exchange.trim())}
      </div>
    </section>}
    {android && tab === "Sol's Book" && <MobileBook call={call} t={t} />}
    {!android && (tab === "Sol's Book" || tab === "Sol's Sim") && <section className="port-reference">
      <ConfigProvider><MusicPlayerProvider>
        {tab === "Sol's Book" ? <SolsBookPage active /> : <SolSimPage active />}
      </MusicPlayerProvider></ConfigProvider>
    </section>}
  </main>;
}
