import { useContext, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { RADIANT_MOON_AURAS, type RadiantMoon } from "../data/radiantForest";
import { PanelEffectsContext } from "../contexts/PanelEffectsContext";
import { useT } from "../i18n";
import "./RadiantForestOverlay.css";

function FallingStars() {
    const ref = useRef<HTMLCanvasElement>(null);

    useEffect(() => {
        const canvas = ref.current;
        const ctx = canvas?.getContext("2d");
        if (!canvas || !ctx) return;

        const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
        let width = 1;
        let height = 1;
        let frame = 0;
        let last = 0;
        let stars: { x: number; y: number; radius: number; speed: number; opacity: number }[] = [];

        const resize = () => {
            const dpr = Math.min(2, window.devicePixelRatio || 1);
            width = canvas.clientWidth || 1;
            height = canvas.clientHeight || 1;
            canvas.width = Math.round(width * dpr);
            canvas.height = Math.round(height * dpr);
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
            stars = Array.from({ length: Math.max(16, Math.round(width * height / 22000)) }, () => ({
                x: Math.random() * width,
                y: Math.random() * height,
                radius: 0.5 + Math.random() * 1.4,
                speed: 14 + Math.random() * 40,
                opacity: 0.35 + Math.random() * 0.5,
            }));
        };

        const draw = (now: number) => {
            const dt = Math.min(0.05, (now - last) / 1000);
            last = now;
            ctx.clearRect(0, 0, width, height);
            ctx.fillStyle = "#ece0ff";
            for (const star of stars) {
                star.y += star.speed * dt;
                if (star.y >= height) {
                    star.y = 0;
                    star.x = Math.random() * width;
                }
                ctx.globalAlpha = star.opacity * Math.min(1, star.y / (height * 0.15), (height - star.y) / (height * 0.25));
                ctx.beginPath();
                ctx.arc(star.x, star.y, star.radius, 0, 2 * Math.PI);
                ctx.fill();
            }
            frame = requestAnimationFrame(draw);
        };

        const syncMotion = () => {
            cancelAnimationFrame(frame);
            if (motion.matches) ctx.clearRect(0, 0, width, height);
            else {
                last = performance.now();
                frame = requestAnimationFrame(draw);
            }
        };

        resize();
        syncMotion();
        const observer = new ResizeObserver(resize);
        observer.observe(canvas);
        motion.addEventListener("change", syncMotion);
        return () => {
            cancelAnimationFrame(frame);
            observer.disconnect();
            motion.removeEventListener("change", syncMotion);
        };
    }, []);

    return <canvas ref={ref} className="radiant-stars" aria-hidden="true" />;
}

function Moon({ name, collected }: { name: RadiantMoon; collected: boolean }) {
    const t = useT();
    const [alreadyLit] = useState(collected);
    return (
        <li className="radiant-moon" data-collected={collected} data-ignite={collected && !alreadyLit}>
            <span className="radiant-moon__label">{name} · {t(collected ? "Moon collected" : "Moon not collected")}</span>
            <span className="radiant-moon__shape" aria-hidden="true" />
        </li>
    );
}

export default function RadiantForestOverlay({
    moons, ready, remembering, claimed,
}: { moons: readonly RadiantMoon[]; ready: boolean; remembering: boolean; claimed: boolean }) {
    const t = useT();
    const effectQuality = useContext(PanelEffectsContext);
    const host = document.getElementById("page-effects");
    if (!host) return null;

    return createPortal(
        <div className="radiant-overlay" data-ready={ready} data-effect-quality={effectQuality}>
            {effectQuality === "full" && <FallingStars />}
            {remembering && effectQuality !== "static" && <div className="radiant-overlay__remember" aria-hidden="true" />}
            <ul className="radiant-moons" aria-label={t("Seven Radiant Moons")}>
                {RADIANT_MOON_AURAS.map(name => <Moon key={name} name={name} collected={moons.includes(name)} />)}
            </ul>
            <div className="radiant-moon__label radiant-moons-status" role="status">
                {claimed ? t("Tomorrow obtained") : ready ? t("Remember is ready") : `${moons.length} / ${RADIANT_MOON_AURAS.length}`}
            </div>
        </div>,
        host,
    );
}
