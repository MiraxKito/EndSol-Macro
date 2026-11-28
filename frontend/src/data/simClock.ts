const MINUTES_PER_DAY = 1440;
const CYCLE_SECONDS = 300;
const DAY_START = 6 * 60;
const NIGHT_START = 18 * 60 + 18;
const MINUTES_PER_SECOND = MINUTES_PER_DAY / CYCLE_SECONDS;
const NIGHT_OFFSET = NIGHT_START - DAY_START;

export function readSimClock(elapsedSeconds: number) {
  const offset = (Math.max(0, elapsedSeconds) % CYCLE_SECONDS) * MINUTES_PER_SECOND;
  const minute = (DAY_START + Math.floor(offset + 1e-7)) % MINUTES_PER_DAY;
  const day = offset + 1e-7 < NIGHT_OFFSET;
  return {
    minute,
    phase: day ? "day" as const : "night" as const,
  };
}

export const RADIANT_NIGHT = readSimClock(NIGHT_OFFSET / MINUTES_PER_SECOND);

export function formatSimClock(minute: number) {
  return [Math.floor(minute / 60), minute % 60].map(part => String(part).padStart(2, "0")).join(":");
}
