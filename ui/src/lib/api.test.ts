import { describe, expect, it } from 'vitest'

import { ApiError } from './api'

describe('ApiError.openDeadlineS (the open window of a 410 expired reply, protocol 3.1)', () => {
  it('carries a positive whole number of seconds', () => {
    expect(new ApiError(410, 'expired', undefined, { open_deadline_s: 90 }).openDeadlineS).toBe(90)
  })

  it('treats anything else as absent: an older server, or another path', () => {
    for (const v of [undefined, null, 0, -5, 1.5, '90', true]) {
      expect(new ApiError(410, 'expired', undefined, { open_deadline_s: v }).openDeadlineS, String(v)).toBeUndefined()
    }
    expect(new ApiError(410, 'expired').openDeadlineS).toBeUndefined()
  })
})
