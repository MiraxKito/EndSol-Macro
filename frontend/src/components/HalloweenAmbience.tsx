import { useEffect, useRef } from "react";
import "./HalloweenAmbience.css";

// on while the event runs, flip to false when it is over
export const HALLOWEEN_ENABLED = true;

type Bat = {
  x: number;
  y: number;
  vx: number;
  phase: number;
  scale: number;
};

// webs in the corners, bats flying across
export default function HalloweenAmbience() {
  const ref = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!HALLOWEEN_ENABLED) return;
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const bats: Bat[] = [];
    let width = 0;
    let height = 0;

    const resize = () => {
      const dpr = Math.min(2, window.devicePixelRatio || 1);
      width = canvas.clientWidth || window.innerWidth;
      height = canvas.clientHeight || window.innerHeight;
      canvas.width = Math.max(1, Math.floor(width * dpr));
      canvas.height = Math.max(1, Math.floor(height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      bats.length = 0;
      for (let i = 0; i < 4; i++) {
        bats.push({
          x: Math.random() * width,
          y: height * (0.1 + Math.random() * 0.45),
          vx: (Math.random() < 0.5 ? -1 : 1) * (50 + Math.random() * 60),
          phase: Math.random() * Math.PI * 2,
          scale: 1.5 + Math.random() * 0.9,
        });
      }
    };
    resize();
    window.addEventListener("resize", resize);

    // a web is a quarter circle with spokes and rings
    const drawWeb = (cx: number, cy: number, r: number, flipX: boolean, flipY: boolean) => {
      ctx.save();
      ctx.translate(cx, cy);
      ctx.scale(flipX ? -1 : 1, flipY ? -1 : 1);
      ctx.strokeStyle = "rgba(226, 232, 240, 0.18)";
      ctx.lineWidth = 1;
      for (let i = 0; i <= 7; i++) {
        const a = (Math.PI / 2) * (i / 7);
        ctx.beginPath();
        ctx.moveTo(0, 0);
        ctx.lineTo(Math.cos(a) * r, Math.sin(a) * r);
        ctx.stroke();
      }
      for (let ring = 1; ring <= 4; ring++) {
        const rr = (r / 4) * ring;
        ctx.beginPath();
        for (let i = 0; i <= 8; i++) {
          const a = (Math.PI / 2) * (i / 7);
          const x = Math.cos(a) * rr;
          const y = Math.sin(a) * rr;
          if (i === 0) ctx.moveTo(x, y);
          else ctx.quadraticCurveTo(x * 0.86, y * 0.86, x, y);
        }
        ctx.stroke();
      }
      ctx.restore();
    };

    const drawBat = (x: number, y: number, t: number, scale: number) => {
      const flap = Math.sin(t * 9) * 0.6;
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(scale, scale);
      ctx.fillStyle = "rgba(14, 11, 19, 0.9)";
      ctx.beginPath();
      ctx.moveTo(0, 0);
      ctx.quadraticCurveTo(-8, -7 - flap * 8, -16, 1 - flap * 5);
      ctx.quadraticCurveTo(-7, -1 - flap * 3, -3.5, 1.6);
      ctx.quadraticCurveTo(-1.6, -1.5, 0, -3.8);
      ctx.quadraticCurveTo(1.6, -1.5, 3.5, 1.6);
      ctx.quadraticCurveTo(7, -1 - flap * 3, 16, 1 - flap * 5);
      ctx.quadraticCurveTo(8, -7 - flap * 8, 0, 0);
      ctx.fill();
      ctx.restore();
    };

    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      raf = requestAnimationFrame(tick);
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      const t = now / 1000;
      ctx.clearRect(0, 0, width, height);

      const webR = Math.min(width, height) * 0.28;
      drawWeb(0, 0, webR, false, false);
      drawWeb(width, 0, webR, true, false);
      drawWeb(0, height, webR, false, true);
      drawWeb(width, height, webR, true, true);

      for (const b of bats) {
        b.x += b.vx * dt;
        if (b.x < -30) {
          b.x = width + 30;
          b.y = height * (0.1 + Math.random() * 0.45);
        }
        if (b.x > width + 30) {
          b.x = -30;
          b.y = height * (0.1 + Math.random() * 0.45);
        }
        drawBat(b.x, b.y + Math.sin(t * 2 + b.phase) * 18, t + b.phase, b.scale);
      }
    };
    raf = requestAnimationFrame(tick);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
    };
  }, []);

  return <canvas ref={ref} className="halloween-ambience" />;
}
