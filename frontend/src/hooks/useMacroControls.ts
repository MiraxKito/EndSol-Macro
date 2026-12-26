import { useCallback, useEffect, useRef, useState } from "react";
import { useConfig } from "../contexts/ConfigContext";

type BridgeWindow = Window & {
    isSafeMode?: boolean;
    onMacroStatus?: (state: string) => void;
    onShortcutEvent?: (key: string) => void;
};
type Pending = "start" | "stop" | null;

export function useMacroControls(ready: boolean) {
    const { config, isMacroRunning, setMacroRunning, waitForSaves } = useConfig();
    const [pauseLabel, setPauseLabel] = useState("");
    const [starting, setStarting] = useState(false);
    const [pending, setPending] = useState<Pending>(null);
    const [problem, setProblem] = useState("");
    const revision = useRef(0);
    const request = useRef<Pending>(null);
    const startSent = useRef(false);
    const running = useRef(isMacroRunning);

    const change = useCallback((action: Pending) => {
        request.current = action;
        setPending(action);
    }, []);

    const applyStatus = useCallback((value?: string) => {
        if (value !== "RUNNING" && value !== "STOPPED" && value !== "OFFLINE" && value !== "REJOIN_WAIT" && value !== "STARTING") return;
        setStarting(value === "STARTING");
        running.current = value !== "STOPPED";
        setPauseLabel(value === "OFFLINE" ? "Waiting for network" : value === "REJOIN_WAIT" ? "Waiting for Roblox" : "");
        setMacroRunning(value === "RUNNING" || value === "OFFLINE" || value === "REJOIN_WAIT");
    }, [setMacroRunning]);

    useEffect(() => {
        if (!ready) return;
        const bridge = window as BridgeWindow;
        let active = true;
        let push = 0;
        bridge.onMacroStatus = status => { push++; applyStatus(status); };
        const sync = async () => {
            const at = push;
            const id = revision.current;
            try {
                const state = await window.pywebview?.api?.get_macro_status?.();
                if (active && push === at && revision.current === id && !request.current) applyStatus(state);
            } catch { /* The next status event comes from the macro. */ }
        };
        // Global shortcuts have already run in Python. Never start a second
        // cycle or assume that a hotkey means the username check passed.
        bridge.onShortcutEvent = key => {
            if (key === "STOP") {
                revision.current++;
                change(null);
                applyStatus("STOPPED");
            }
            void sync();
        };
        void sync();
        window.addEventListener("focus", sync);
        // Browser fallback has no push events. In desktop mode the bridge
        // normally pushes status, but reconcile a missed start transition too.
        const poll = bridge.isSafeMode || starting ? window.setInterval(sync, 2000) : undefined;
        return () => {
            window.removeEventListener("focus", sync);
            if (poll !== undefined) window.clearInterval(poll);
            active = false;
            delete bridge.onMacroStatus;
            delete bridge.onShortcutEvent;
        };
    }, [ready, applyStatus, change, starting]);

    const start = useCallback(async () => {
        if (!ready || !config || running.current || request.current) return;
        if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
        const user = String(config.roblox_username || "").trim();
        if (!/^[A-Za-z0-9_]{3,20}$/.test(user)) {
            setProblem("Check your Roblox username on the Webhook tab. Use 3–20 letters, digits or underscores.");
            return;
        }

        const id = ++revision.current;
        startSent.current = false;
        change("start");
        setProblem("");
        try {
            if (!await waitForSaves() || id !== revision.current) return;
            startSent.current = true;
            const result = await window.pywebview!.api.set_biome_detection(true);
            if (id !== revision.current || result?.cancelled) return;
            if (result?.pending || result?.starting) {
                const status = await window.pywebview?.api.get_macro_status?.();
                if (id === revision.current) applyStatus(status);
                return;
            }
            if (result?.success === false) {
                setProblem(result.error || "Could not start the macro. Check the log in Status.");
                return;
            }
            applyStatus(result?.offline ? "OFFLINE" : "RUNNING");
        } catch {
            if (id === revision.current) setProblem("Could not start the macro. Check the log in Status.");
        } finally {
            if (id === revision.current) change(null);
        }
    }, [ready, config, waitForSaves, applyStatus, change]);

    const stop = useCallback(async () => {
        if (!ready || request.current === "stop" || (!running.current && !request.current)) return;
        const id = ++revision.current;
        if (request.current === "start" && !startSent.current && !running.current) {
            change(null);
            return;
        }
        change("stop");
        setProblem("");
        try {
            const result = await window.pywebview!.api.set_biome_detection(false);
            if (id !== revision.current || result?.cancelled) return;
            if (result?.success === false) setProblem(result.error || "Could not stop the macro. Try F2 again.");
            else applyStatus("STOPPED");
        } catch {
            if (id === revision.current) setProblem("Could not stop the macro. Try F2 again.");
        } finally {
            if (id === revision.current) change(null);
        }
    }, [ready, applyStatus, change]);

    useEffect(() => {
        if (!ready || (window as BridgeWindow).isSafeMode) return;
        const onKey = (event: KeyboardEvent) => {
            if (event.key !== "F1" && event.key !== "F2") return;
            event.preventDefault();
            if (event.repeat) return;
            if (event.key === "F1") void start();
            else void stop();
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [ready, start, stop]);

    return {
        running: isMacroRunning || starting || !!pending,
        pauseLabel, pending: pending ?? (starting ? "start" as const : null), problem,
        clearProblem: () => setProblem(""),
        toggleMacro: () => running.current || request.current ? void stop() : void start(),
    };
}
