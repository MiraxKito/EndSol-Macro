import { makeCatalog, type Sources } from "./simCatalog.ts";
import { SimWriter, type SimSave } from "./simSave.ts";
import { SimSession, type SimAlert } from "./simSession.ts";

type Result = { success?: boolean; data?: unknown };
type SimAPI = {
  get_full_biome_data(): Promise<Sources["biomes"]>;
  get_full_aura_data(): Promise<Sources["auras"]>;
  get_full_gauntlet_data(): Promise<Sources["gauntlets"]>;
  get_full_item_data?(): Promise<Sources["items"]>;
  sim_load_save(): Promise<Result>;
  sim_save_state(data: SimSave): Promise<Result>;
  sim_notify_discord?(url: string, title: string, body: string, color: number): Promise<Result>;
};

type Runtime = {
  now(): number;
  random?: () => number;
  later(fn: () => void, delay: number): number;
  cancel(id: number): void;
  api(): SimAPI | undefined;
};

const browser: Runtime = {
  now: () => Date.now(),
  later: (fn, delay) => window.setTimeout(fn, delay),
  cancel: id => window.clearTimeout(id),
  api: () => window.pywebview?.api,
};

function nonempty<T>(data: T): data is NonNullable<T> {
  return !!data && typeof data === "object" && !Array.isArray(data) && Object.keys(data).length > 0;
}

export function validDiscordHook(input: string) {
  return /^https:\/\/(?:discordapp\.com|(?:canary\.|ptb\.)?discord\.com)\/api\/(?:v\d+\/)?webhooks\/\d+\/(?!\.{1,2}(?:\/|\?|$))[\w.-]+\/?(?:\?[^\s#\\]*)?$/i.test(input.trim());
}

export class SimRunner {
  session: SimSession | null = null;
  loading = false;
  attempt = 0;
  failed = false;
  saving: "busy" | "ok" | "error" | null = null;
  discordError = false;
  toast: SimAlert | null = null;
  away: { rolls: number; discovered: number } | null = null;
  visible = false;

  private tick = 0;
  private retry = 0;
  private delayedSave = 0;
  private hideToast = 0;
  private lastTick = 0;
  private lastSave = 0;
  private lastSent = -Infinity;
  private seq = 0;
  private saveSeq = 0;
  private startAway: { rolls: number; discovered: number } | null = null;
  private env: Runtime;
  private writer: SimWriter;
  private redraw: () => void;

  constructor(redraw: () => void, runtime = browser) {
    this.redraw = redraw;
    this.env = runtime;
    this.writer = new SimWriter(async data => (await runtime.api()?.sim_save_state(data))?.success === true);
  }

  private show() {
    if (this.visible) this.redraw();
  }

  setVisible(visible: boolean) {
    if (this.visible === visible) return;
    this.sync();
    this.visible = visible;
    const sim = this.session;
    if (visible) {
      if (!sim && !this.loading && !this.failed) void this.load();
      if (sim && this.startAway) {
        const rolls = sim.sessionRolls - this.startAway.rolls;
        const discovered = sim.sessionNew - this.startAway.discovered;
        this.away = rolls > 0 ? { rolls, discovered } : null;
      }
      this.startAway = null;
      this.show();
    } else {
      this.toast = null;
      this.env.cancel(this.hideToast);
      if (sim?.running) {
        this.startAway = { rolls: sim.sessionRolls, discovered: sim.sessionNew };
        if (this.delayedSave || this.env.now() - this.lastSave > 1000) this.saveNow(false);
      } else if (this.loading) {
        this.seq++;
        this.env.cancel(this.retry);
        this.loading = false;
      }
      this.redraw();
    }
    this.schedule();
  }

  dismissAway() {
    this.away = null;
    this.show();
  }

  dispose() {
    this.seq++;
    this.visible = this.loading = false;
    for (const id of [this.tick, this.retry, this.hideToast, this.delayedSave]) this.env.cancel(id);
    this.flush();
  }

  flush() {
    if (this.session?.running || this.delayedSave) this.saveNow(false);
  }

  async load() {
    if (this.loading || this.session?.running) return;
    const seq = ++this.seq;
    this.loading = true;
    this.failed = false;
    this.attempt = 0;
    this.show();
    let data: Partial<Sources> = {};
    let loaded: unknown = this.session?.save;
    const query = async () => {
      if (seq !== this.seq) return;
      const api = this.env.api();
      const [biomes, auras, gauntlets, items, save] = await Promise.all([
        Promise.resolve().then(() => data.biomes ?? api?.get_full_biome_data()).catch(() => undefined),
        Promise.resolve().then(() => data.auras ?? api?.get_full_aura_data()).catch(() => undefined),
        Promise.resolve().then(() => data.gauntlets ?? api?.get_full_gauntlet_data()).catch(() => undefined),
        Promise.resolve().then(() => data.items ?? api?.get_full_item_data?.()).catch(() => undefined),
        Promise.resolve().then(() => loaded !== undefined ? undefined : api?.sim_load_save()).catch(() => undefined),
      ]);
      if (seq !== this.seq) return;
      this.attempt++;
      if (save?.success && save.data && typeof save.data === "object" && !Array.isArray(save.data)) loaded = save.data;
      if (nonempty(auras)) data.auras = auras;
      if (nonempty(biomes)) data.biomes = biomes;
      if (nonempty(gauntlets)) data.gauntlets = gauntlets;
      if (nonempty(items)) data.items = items;
      if (data.auras && data.biomes && data.gauntlets && loaded !== undefined) {
        const catalog = makeCatalog({ auras: data.auras, biomes: data.biomes, gauntlets: data.gauntlets, items: data.items ?? {} });
        if (catalog.entries.length && catalog.biomes.size && catalog.gears.size) {
          this.session = new SimSession(catalog, loaded, this.env.random);
          this.loading = false;
          this.attempt = 0;
          this.show();
          return;
        }
        data = {};
      }
      if (this.attempt >= 30 || save?.success === false) {
        this.loading = false;
        this.failed = true;
      } else {
        this.retry = this.env.later(() => { void query(); }, 1500);
      }
      this.show();
    };
    await query();
  }

  private schedule() {
    this.env.cancel(this.tick);
    const wait = this.session?.nextWake(this.visible);
    if (wait == null) return;
    this.tick = this.env.later(() => {
      this.sync();
      this.schedule();
      this.show();
    }, wait);
  }

  private sync() {
    const sim = this.session;
    const now = this.env.now();
    const diff = Math.max(0, now - this.lastTick);
    this.lastTick = now;
    if (!sim?.running) return;
    const auto = sim.settings.auto_roll;
    sim.advance(diff, now);
    this.announce(sim);
    if (auto && !sim.settings.auto_roll || now - this.lastSave >= 30_000 || now < this.lastSave) this.saveNow(false);
  }

  private announce(sim: SimSession) {
    const alert = sim.alerts.pop();
    if (!alert) return;
    sim.alerts.length = 0;
    if (this.visible) {
      this.toast = alert;
      this.env.cancel(this.hideToast);
      this.hideToast = this.env.later(() => { this.toast = null; this.show(); }, 5000);
    }
    const settings = sim.settings;
    const hook = settings.discord_webhook_url.trim();
    const now = this.env.now();
    if (!settings.discord_enabled || !validDiscordHook(hook) || now - this.lastSent < 5000) return;
    this.lastSent = now;
    const title = alert.type === "aura" ? alert.drop.name : alert.biome.name;
    const body = alert.type === "aura"
      ? [alert.drop.rarity ? "1 in " + alert.drop.rarity.toLocaleString("en-US") : "Seven Radiant Moons", alert.drop.tier, alert.drop.biome].join(" · ")
      : alert.biome.chanceText;
    void Promise.resolve().then(() => this.env.api()?.sim_notify_discord?.(hook, "Sol's Sim · " + title, body, 0x8971cb))
      .catch(() => undefined).then(response => {
        if (settings.discord_webhook_url.trim() === hook && settings.discord_enabled) {
          this.discordError = !response?.success;
          this.show();
        }
      });
  }

  run(action: (sim: SimSession, now: number) => void, save = false) {
    const sim = this.session;
    if (!sim || this.loading) return;
    this.sync();
    const wasRunning = sim.running;
    const hook = sim.settings.discord_webhook_url;
    action(sim, this.lastTick);
    if (sim.settings.discord_webhook_url !== hook || !sim.settings.discord_enabled) this.discordError = false;
    if (save && this.saving === "ok") this.saving = null;
    if (!wasRunning && sim.running) {
      this.away = null;
      this.lastSave = this.lastTick;
    }
    if (wasRunning && !sim.running) {
      this.toast = this.away = null;
      this.env.cancel(this.hideToast);
      this.saveNow(false);
    } else if (save) {
      this.env.cancel(this.delayedSave);
      this.delayedSave = this.env.later(() => this.saveNow(false), 600);
    }
    this.announce(sim);
    this.schedule();
    this.show();
  }

  saveNow(manual = true) {
    if (!this.session) return;
    const seq = ++this.saveSeq;
    this.env.cancel(this.delayedSave);
    this.delayedSave = 0;
    this.lastSave = this.env.now();
    if (manual) {
      this.saving = "busy";
      this.show();
    }
    void this.writer.save(this.session.save).then(ok => {
      if (seq !== this.saveSeq) return;
      this.saving = ok ? (manual ? "ok" : null) : "error";
      this.show();
    });
  }
}
