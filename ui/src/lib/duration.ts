// Korean durations for the screen. Same rule as the Python side (browser_credentials/timeouts.py duration_ko);
// both are checked against tests/fixtures/duration_ko_cases.json.

/** Whole seconds as Korean text: up to 60 s in seconds, whole minutes in minutes, else minutes and seconds. */
export function formatDurationKo(seconds: number): string {
  const s = Math.floor(seconds)
  if (s <= 60) return `${s}초`
  const m = Math.floor(s / 60)
  const r = s % 60
  return r === 0 ? `${m}분` : `${m}분 ${r}초`
}

/**
 * Seconds left at which the page warns once and the clock turns urgent. 60 s for a submit window of
 * 120 s or more; a shorter window warns at half, so the page does not open already warning.
 */
export function warnAt(submitDeadlineS: number): number {
  return submitDeadlineS >= 120 ? 60 : Math.max(1, Math.floor(submitDeadlineS / 2))
}
