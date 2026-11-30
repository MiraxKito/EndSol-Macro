import { useEffect, useRef } from "react";
import type { ActivePanelEffectQuality } from "../contexts/PanelEffectsContext";

const RIBBONS = [
  { level: .16, amplitude: .075, width: .013, phase: .4, speed: .85, opacity: .60 },
  { level: .25, amplitude: .10, width: .009, phase: 1.4, speed: 1.02, opacity: .82 },
  { level: .33, amplitude: .088, width: .016, phase: 2.2, speed: .68, opacity: .68 },
  { level: .49, amplitude: .11, width: .011, phase: 4.1, speed: 1.10, opacity: .94 },
  { level: .54, amplitude: .115, width: .016, phase: 5.6, speed: .80, opacity: .80 },
  { level: .71, amplitude: .085, width: .008, phase: 3.5, speed: .98, opacity: .78 },
  { level: .81, amplitude: .091, width: .018, phase: 5.1, speed: .59, opacity: .64 },
];

const GLOW_BANDS = [
  { width: 3.1, opacity: .035 },
  { width: 2.6, opacity: .05 },
  { width: 2.1, opacity: .06 },
  { width: 1.7, opacity: .08 },
  { width: 1.35, opacity: .09 },
  { width: 1, opacity: .10 },
  { width: .71, opacity: .085 },
  { width: .46, opacity: .067 },
  { width: .23, opacity: .041 },
];

const LIGHT_GLOW_BANDS = [
  { width: 3.0, opacity: .055 },
  { width: 2.1, opacity: .10 },
  { width: 1.45, opacity: .16 },
  { width: .88, opacity: .145 },
  { width: .40, opacity: .085 },
];

const FULL_DETAIL = { segments: 56, stops: 18, bands: GLOW_BANDS, width: 1300, height: 760, interval: 1000 / 30 };
const LIGHT_DETAIL = { segments: 24, stops: 8, bands: LIGHT_GLOW_BANDS, width: 620, height: 360, interval: 50 };
const TAU = 2 * Math.PI;

function drawWaves(ctx: CanvasRenderingContext2D, time: number, centers: Float32Array, widths: Float32Array, detail: typeof FULL_DETAIL) {
  const { width, height } = ctx.canvas;
  const { segments, stops, bands } = detail;
  const spread = Math.min(1, width / height / 1.55);
  ctx.clearRect(0, 0, width, height);

  for (const [index, ribbon] of RIBBONS.entries()) {
    const phase = ribbon.phase - time * ribbon.speed;
    const drift = .026 * Math.sin(time * .43 + ribbon.phase);
    for (let point = 0; point <= segments; point++) {
      const x = point / segments;
      const wave = ribbon.amplitude * Math.sin(TAU * (1.02 + index * .044) * x + phase);
      const ripple = .027 * Math.sin(14.5 * x + phase * 1.23 + ribbon.phase);
      centers[point] = height * (ribbon.level + drift + (wave + ripple) * spread);
      widths[point] = height * ribbon.width * (1 + .38 * Math.sin(8.4 * x + phase + .6) + .12 * Math.cos(18 * x - phase));
    }

    const light = ctx.createLinearGradient(0, 0, width, 0);
    for (let stop = 0; stop <= stops; stop++) {
      const x = stop / stops;
      const pulse = (.5 + .5 * Math.cos(TAU * (1.18 * x - time * .24) + ribbon.phase)) ** 4;
      const shimmer = (.5 + .5 * Math.cos(TAU * (2.2 * x + time * .16) - ribbon.phase * 1.4)) ** 3;
      const brightness = .68 * pulse + .32 * shimmer;
      const edge = .42 + .58 * Math.sin(Math.PI * x) ** .56;
      const alpha = (.22 + .78 * brightness) * edge;
      light.addColorStop(x, `rgba(${Math.round(62 + 88 * brightness)}, ${Math.round(94 + 106 * brightness)}, 255, ${alpha})`);
    }
    ctx.fillStyle = light;
    for (const band of bands) {
      ctx.globalAlpha = band.opacity * ribbon.opacity;
      ctx.beginPath();
      ctx.moveTo(0, centers[0] - widths[0] * band.width);
      for (let point = 1; point <= segments; point++) {
        ctx.lineTo(point * width / segments, centers[point] - widths[point] * band.width);
      }
      for (let point = segments; point >= 0; point--) {
        ctx.lineTo(point * width / segments, centers[point] + widths[point] * band.width);
      }
      ctx.closePath();
      ctx.fill();
    }
  }
  ctx.globalAlpha = 1;
}

export default function AdoEventOverlay({ quality }: {
  quality: ActivePanelEffectQuality;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const time = useRef(0);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;

    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const detail = quality === "full" ? FULL_DETAIL : LIGHT_DETAIL;
    const centers = new Float32Array(detail.segments + 1);
    const widths = new Float32Array(detail.segments + 1);
    let frame = 0;
    let lastPaint = 0;

    const paint = () => drawWaves(ctx, time.current, centers, widths, detail);
    function animate(now: number) {
      const elapsed = now - lastPaint;
      if (!lastPaint || elapsed >= detail.interval - 2) {
        if (lastPaint) time.current += Math.min(elapsed, 100) / 1000;
        paint();
        lastPaint = now;
      }
      frame = requestAnimationFrame(animate);
    }

    const syncAnimation = () => {
      cancelAnimationFrame(frame);
      lastPaint = 0;
      if (quality !== "static" && !motion.matches && !document.hidden) frame = requestAnimationFrame(animate);
    };

    const resize = () => {
      const { clientWidth, clientHeight } = canvas;
      if (!clientWidth || !clientHeight) return;
      const scale = Math.min(window.devicePixelRatio, detail.width / clientWidth, detail.height / clientHeight);
      canvas.width = Math.max(1, Math.round(clientWidth * scale));
      canvas.height = Math.max(1, Math.round(clientHeight * scale));
      paint();
    };

    const observer = new ResizeObserver(resize);
    observer.observe(canvas);
    motion.addEventListener("change", syncAnimation);
    document.addEventListener("visibilitychange", syncAnimation);
    resize();
    syncAnimation();
    return () => {
      observer.disconnect();
      motion.removeEventListener("change", syncAnimation);
      document.removeEventListener("visibilitychange", syncAnimation);
      cancelAnimationFrame(frame);
    };
  }, [quality]);

  return (
    <div className="ado-event-overlay" aria-hidden="true">
      <span className="ado-theme-rose" />
      <canvas className="ado-event-waves" ref={canvasRef} />
    </div>
  );
}
