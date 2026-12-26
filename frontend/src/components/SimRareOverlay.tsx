import { useEffect, useRef, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import type { ActivePanelEffectQuality } from "../contexts/PanelEffectsContext";
import "./SimRareOverlay.css";

const GLITCH_COLORS = ["#ff3b6b", "#ffd93d", "#3ddc97", "#4fc3f7", "#c77dff", "#ff8a3d", "#00ffc8"];

function GlitchSquares() {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;

    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    type Block = { x: number; y: number; width: number; height: number; age: number; life: number; color: string };
    const blocks: Block[] = [];
    let width = 1;
    let height = 1;
    let frame = 0;
    let last = 0;

    const resize = () => {
      const dpr = Math.min(1.25, window.devicePixelRatio || 1);
      width = Math.max(1, canvas.clientWidth);
      height = Math.max(1, canvas.clientHeight);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      blocks.length = 0;
    };

    const spawn = () => {
      const size = 8 + Math.random() * 30;
      blocks.push({
        x: Math.random() * Math.max(1, width - size),
        y: Math.random() * Math.max(1, height - size),
        width: size, height: size * (0.35 + Math.random() * 1.3),
        age: 0, life: 360 + Math.random() * 680,
        color: GLITCH_COLORS[Math.floor(Math.random() * GLITCH_COLORS.length)],
      });
    };

    const draw = (now: number) => {
      const dt = now - last;
      frame = requestAnimationFrame(draw);
      if (dt < 50) return;
      last = now;
      ctx.clearRect(0, 0, width, height);
      while (blocks.length < 16) spawn();

      for (let i = blocks.length - 1; i >= 0; i--) {
        const block = blocks[i];
        block.age += Math.min(100, dt);
        if (block.age >= block.life) {
          blocks.splice(i, 1);
          continue;
        }
        const fade = Math.sin(Math.PI * block.age / block.life);
        ctx.globalAlpha = .65 * fade;
        ctx.fillStyle = block.color;
        ctx.fillRect(block.x, block.y, block.width, block.height);
      }
      ctx.globalAlpha = 1;
    };

    const syncMotion = () => {
      cancelAnimationFrame(frame);
      ctx.clearRect(0, 0, width, height);
      if (!motion.matches) {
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

  return <canvas ref={ref} className="sim-fx-glitch-squares" aria-hidden="true" />;
}

const glitchBlocks = [
  [7, 12, 12, 19], [19, 38, 29, 8], [35, 18, 18, 10], [52, 48, 9, 20],
  [73, 16, 25, 16], [89, 39, 21, 10], [11, 76, 20, 12], [34, 88, 30, 8],
  [72, 81, 11, 24], [94, 65, 16, 13],
];

function Glitch({ full }: { full: boolean }) {
  return <>
    <div className="sim-fx-glitch-static">
      {glitchBlocks.map(([x, y, width, height], i) => <i key={i} style={{
        left: x + "%", top: y + "%", width, height, background: GLITCH_COLORS[i % GLITCH_COLORS.length],
      }} />)}
    </div>
    {full && <GlitchSquares />}
  </>;
}

function Dreamspace() {
  return <>
    <div className="sim-dream-glow" />
    {Array.from({ length: 28 }, (_, i) => <i key={i} className={"sim-dream-particle" + (i % 7 === 0 ? " sim-dream-spark" : "")}
      style={{
        "--fx-x": ((i * 43 + 8) % 97) + "%",
        "--fx-y": ((i * 31 + 12) % 95) + "%",
        "--fx-size": (i % 7 === 0 ? 8 : 3 + i % 4) + "px",
        "--fx-delay": -(i % 8) + "s",
        "--fx-time": (6 + i % 5) + "s",
      } as CSSProperties} />)}
  </>;
}

function Cyberspace() {
  return <>
    <div className="sim-cyber-grid" />
    <div className="sim-cyber-beam" />
    <div className="sim-cyber-beam sim-cyber-beam--vertical" />
    {[12, 25, 38, 54, 72, 83].map((x, i) => <i key={x} className="sim-cyber-node" style={{
      left: x + "%", top: ((i * 29 + 15) % 83) + "%",
    }} />)}
  </>;
}

function Singularity() {
  return <div className="sim-sing-scene">
    {[0, 1, 2].map(i => <div key={i} className="sim-sing-wave"
      style={{ "--wave-scale": 1.24 + i * .38, "--fx-delay": -(i * 1.8) + "s" } as CSSProperties} />)}
    <div className="sim-sing-core" />
    <div className="sim-sing-disk" />
  </div>;
}

const effects = {
  GLITCHED: "glitch",
  DREAMSPACE: "dream",
  CYBERSPACE: "cyber",
  SINGULARITY: "sing",
} as const;

export default function SimRareOverlay({ biome, quality }: { biome: string; quality: ActivePanelEffectQuality }) {
  const effect = effects[biome as keyof typeof effects];
  const host = document.getElementById("page-effects");
  if (!effect || !host) return null;

  return createPortal(
    <div className={"sim-fx sim-fx-" + effect} data-quality={quality} aria-hidden="true">
      {effect === "glitch" && <Glitch full={quality === "full"} />}
      {effect === "dream" && <Dreamspace />}
      {effect === "cyber" && <Cyberspace />}
      {effect === "sing" && <Singularity />}
    </div>,
    host,
  );
}

