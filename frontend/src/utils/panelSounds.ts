export type PanelTone = "click" | "toggle" | "open" | "confirm" | "start" | "stop";

const tones: Record<PanelTone, [number, number, number]> = {
    click: [720, 440, 0.035],
    toggle: [500, 700, 0.055],
    open: [420, 600, 0.065],
    confirm: [550, 850, 0.075],
    start: [350, 800, 0.11],
    stop: [700, 300, 0.11],
};

export function normalizePanelSoundVolume(value: unknown): number {
    return typeof value === "number" && Number.isFinite(value)
        ? Math.min(100, Math.max(0, Math.round(value))) : 30;
}

export function panelTone(event: Event): PanelTone | undefined {
    if (!event.isTrusted || !(event.target instanceof Element)) return;
    if (event.target.closest("[data-ui-sound='none'], :disabled, [aria-disabled='true']")) return;
    if (event.type === "change") {
        const input = event.target;
        if (input.id === "panel-sounds-enabled") return;
        if (input.matches("select, input[type=checkbox], input[type=radio]")) return "toggle";
        return;
    }
    if (event.type !== "click") return;
    const target = event.target.closest("button, [role=button], [role=tab], summary, .sidebar-item");
    if (!target || target.matches(":disabled, [aria-disabled='true']")) return;
    const explicit = target.getAttribute("data-ui-sound");
    if (explicit && Object.prototype.hasOwnProperty.call(tones, explicit)) return explicit as PanelTone;
    if (target.matches("summary, .sidebar-item, [role=tab], [aria-haspopup]")) return "open";
    if (target.matches(".btn-primary")) return "confirm";
    if (target.matches("[aria-pressed], [role=switch]")) return "toggle";
    return "click";
}

export class PanelSoundPlayer {
    private context?: AudioContext;
    private active?: OscillatorNode;
    private revision = 0;
    private enabled = false;
    private volume = 30;
    private lastPlayed = -Infinity;

    private readonly createContext: () => AudioContext;
    private readonly now: () => number;

    constructor(createContext: () => AudioContext = () => new AudioContext(),
                now: () => number = () => performance.now()) {
        this.createContext = createContext;
        this.now = now;
    }

    configure(enabled: boolean, volume: unknown) {
        this.enabled = enabled;
        this.volume = normalizePanelSoundVolume(volume);
        if (!enabled || this.volume === 0) {
            ++this.revision;
            this.active?.stop();
            this.active = undefined;
        }
    }

    async play(tone: PanelTone) {
        if (!this.enabled || this.volume === 0) return;
        const now = this.now();
        if (now - this.lastPlayed < 100) return;
        this.lastPlayed = now;
        const revision = ++this.revision;
        try {
            const context = this.context ??= this.createContext();
            if (context.state === "suspended") await context.resume();
            if (!this.enabled || this.volume === 0 || revision !== this.revision || context.state !== "running") return;
            this.active?.stop();
            const [from, to, duration] = tones[tone];
            const start = context.currentTime;
            const oscillator = context.createOscillator();
            const gain = context.createGain();
            oscillator.type = "sine";
            oscillator.frequency.setValueAtTime(from, start);
            oscillator.frequency.exponentialRampToValueAtTime(to, start + duration);
            gain.gain.setValueAtTime(0.0001, start);
            gain.gain.linearRampToValueAtTime(0.10 * this.volume / 100, start + 0.005);
            gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
            oscillator.connect(gain).connect(context.destination);
            oscillator.onended = () => {
                oscillator.disconnect();
                gain.disconnect();
                if (this.active === oscillator) this.active = undefined;
            };
            this.active = oscillator;
            oscillator.start(start);
            oscillator.stop(start + duration);
        } catch {
            // Audio feedback must not block panel controls.
        }
    }

    dispose() {
        this.configure(false, 0);
        void this.context?.close().catch(() => undefined);
        this.context = undefined;
    }
}
