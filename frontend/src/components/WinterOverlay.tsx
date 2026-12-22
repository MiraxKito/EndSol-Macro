import type { ActivePanelEffectQuality } from "../contexts/PanelEffectsContext";

// Keep most flakes out of the reading area. The pattern stays put across renders.
const flakes = Array.from({ length: 28 }, (_, i) => {
  const edge = (i * 13 % 19) + 1;
  const x = i % 5 === 4 ? 25 + i * 7 % 50 : i % 2 ? 100 - edge : edge;
  const size = i % 3 ? 10 + i * 7 % 9 : 4;
  return {
    left: x + "%",
    top: (i * 37 + 8) % 98 + "%",
    width: size,
    opacity: x > 20 && x < 80 ? .16 : .26 + (i % 5) * .065,
    animationDuration: 19 + i * 11 % 17 + "s",
    animationDelay: -(i * 17 % 31) + "s",
  };
});

export default function WinterOverlay({ quality }: { quality: ActivePanelEffectQuality }) {
  return (
    <div className="winter-snow" aria-hidden="true">
      {flakes.slice(0, quality === "full" ? flakes.length : 12).map((style, i) => (
        <svg key={i} style={style} viewBox="-12 -12 24 24" fill="currentColor">
          {style.width === 4 ? <circle r="9" /> :
            <path fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round"
              d="M0 -11V11 M-9.53 -5.5L9.53 5.5 M-9.53 5.5L9.53 -5.5
                 M-3 -8L0 -5L3 -8 M-3 8L0 5L3 8
                 M-8.43 -1.4L-4.33 -2.5L-5.43 -6.6 M8.43 1.4L4.33 2.5L5.43 6.6
                 M-8.43 1.4L-4.33 2.5L-5.43 6.6 M8.43 -1.4L4.33 -2.5L5.43 -6.6" />}
        </svg>
      ))}
    </div>
  );
}
