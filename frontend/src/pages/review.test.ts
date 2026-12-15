import { describe, expect, it } from 'vitest'

import { suggestAllocation } from './review'

type Kind = 'savings' | 'loan_interest' | 'loan_principal'
const line = (key: string, type: Kind, owed: number, dueNow = false) => ({ key, label: key, detail: '', type, owed, dueNow })

describe('suggestAllocation', () => {
  // Period 3 is due now; periods 4 and 5 are later. A K300 loan has K30 interest owed.
  const lines = [
    line('p3', 'savings', 20000, true), line('p4', 'savings', 20000), line('p5', 'savings', 20000),
    line('int', 'loan_interest', 3000), line('prin', 'loan_principal', 30000),
  ]

  it('pays savings due now, then interest, then the loan, before later savings', () => {
    expect(suggestAllocation(15000, lines)).toEqual({ p3: 15000 })
    expect(suggestAllocation(33000, lines)).toEqual({ p3: 20000, int: 3000, prin: 10000 })
    expect(suggestAllocation(60000, lines)).toEqual({ p3: 20000, int: 3000, prin: 30000, p4: 7000 })
  })

  it('puts anything left over on the next savings period', () => {
    const owedNothingYet = [line('p1', 'savings', 0, true), line('p2', 'savings', 0)]
    expect(suggestAllocation(15000, owedNothingYet)).toEqual({ p1: 15000 })
    expect(suggestAllocation(100000, lines)).toEqual({ p3: 20000, int: 3000, prin: 30000, p4: 20000, p5: 20000 + 7000 })
  })
})
