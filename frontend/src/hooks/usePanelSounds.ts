import { useEffect, useRef } from "react";
import { PanelSoundPlayer, panelTone } from "../utils/panelSounds";

export function usePanelSounds(enabled: boolean, volume: unknown) {
    const player = useRef<PanelSoundPlayer | null>(null);
    if (!player.current) player.current = new PanelSoundPlayer();

    useEffect(() => {
        player.current?.configure(enabled, volume);
    }, [enabled, volume]);

    useEffect(() => {
        const sound = player.current!;
        const handle = (event: Event) => {
            const tone = panelTone(event);
            if (tone) void sound.play(tone);
        };
        document.addEventListener("click", handle, true);
        document.addEventListener("change", handle, true);
        return () => {
            document.removeEventListener("click", handle, true);
            document.removeEventListener("change", handle, true);
            sound.dispose();
        };
    }, []);
}
