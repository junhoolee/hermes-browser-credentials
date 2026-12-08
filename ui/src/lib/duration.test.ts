import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

import { formatDurationKo, warnAt } from './duration'

// The cases are shared with the Python side (browser_credentials/timeouts.py duration_ko); they are not repeated here.
const CASES = JSON.parse(readFileSync(new URL('../../../tests/fixtures/duration_ko_cases.json', import.meta.url), 'utf8')) as {
  seconds: number
  text: string
}[]

describe('formatDurationKo', () => {
  it('matches every case of tests/fixtures/duration_ko_cases.json', () => {
    expect(CASES.length).toBeGreaterThan(5)
    for (const c of CASES) expect(formatDurationKo(c.seconds), String(c.seconds)).toBe(c.text)
  })

  it('floors a number that is not a whole second', () => {
    expect(formatDurationKo(90.9)).toBe(formatDurationKo(90))
    expect(formatDurationKo(59.5)).toBe(formatDurationKo(59))
  })
})

describe('warnAt (when the one-time time-left warning comes)', () => {
  it('is 60 for a submit window of 120 s or more, half the window below that, and never under 1', () => {
    const want: [number, number][] = [
      [3600, 60],
      [300, 60],
      [120, 60],
      [119, 59],
      [90, 45],
      [60, 30],
      [3, 1],
      [1, 1],
    ]
    for (const [total, at] of want) expect(warnAt(total), String(total)).toBe(at)
  })
})
