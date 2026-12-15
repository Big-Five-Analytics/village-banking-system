import { describe, expect, it } from 'vitest'

import type { Cycle, Period } from '../api/types'
import { resolveTheme } from '../lib/theme'
import { declarablePeriod } from './declarations'

const period = (number: number, deadline: string, status = 'open'): Period => ({
  id: `p${number}`, number, start_date: '', end_date: '', declaration_deadline: deadline, due_date: '', status,
})
const cycle = (periods: Period[], status = 'active') => ({ status, periods } as unknown as Cycle)

describe('declarablePeriod', () => {
  const periods = [period(1, '2027-01-08', 'closed'), period(2, '2027-02-08'), period(3, '2027-03-08')]

  it('is the first open period whose deadline has not passed', () => {
    expect(declarablePeriod(cycle(periods), '2027-02-01')?.number).toBe(2)
    expect(declarablePeriod(cycle(periods), '2027-02-08')?.number).toBe(2) // the deadline day still counts
    expect(declarablePeriod(cycle(periods), '2027-02-09')?.number).toBe(3)
  })

  it('is nothing when every deadline has passed or the cycle is not running', () => {
    expect(declarablePeriod(cycle(periods), '2027-04-01')).toBeUndefined()
    expect(declarablePeriod(cycle(periods, 'closing'), '2027-02-01')).toBeUndefined()
    expect(declarablePeriod(null)).toBeUndefined()
  })
})

describe('resolveTheme', () => {
  it('follows the phone only when the choice is "system"', () => {
    expect(resolveTheme('system', true)).toBe('dark')
    expect(resolveTheme('system', false)).toBe('light')
    expect(resolveTheme('light', true)).toBe('light')
    expect(resolveTheme('dark', false)).toBe('dark')
  })
})
