import { describe, expect, it } from 'vitest'
import { format } from './api'
import type { Measurement } from './api'
import { mergeHistory } from './hooks'

const item = (id:string,timestamp:string,historical=false) => ({id,timestamp,historical} as Measurement)
describe('display formatting and stream reconciliation', () => {
  it('distinguishes measured zero from missing values', () => {
    expect(format(0)).toBe('0')
    expect(format(null)).toBe('—')
    expect(format(undefined)).toBe('—')
  })
  it('sorts samples and replaces duplicate saved samples with current stream values', () => {
    const previous = item('a','2026-01-01T00:00:01Z',true)
    const current = {...previous,historical:false}
    const older = item('b','2026-01-01T00:00:00Z')
    expect(mergeHistory([previous],[current,older])).toEqual([older,current])
  })
})
