import { describe, expect, it } from 'vitest'

import { formatMoney, parseAmount } from './money'

describe('formatMoney', () => {
  it('formats kwacha from exact strings without floating point', () => {
    expect(formatMoney('2150.00')).toBe('K2,150.00')
    expect(formatMoney('1234567.5')).toBe('K1,234,567.50')
    expect(formatMoney('0.10')).toBe('K0.10')
    expect(formatMoney('-40.00')).toBe('-K40.00')
    expect(formatMoney('9007199254740993.01')).toBe('K9,007,199,254,740,993.01')
  })

  it('shows other currencies by code and a dash for missing values', () => {
    expect(formatMoney('10.00', 'USD')).toBe('USD 10.00')
    expect(formatMoney(null)).toBe('—')
  })
})

describe('parseAmount', () => {
  it('accepts what members type', () => {
    expect(parseAmount('150')).toBe('150')
    expect(parseAmount('K1,500.50')).toBe('1500.50')
    expect(parseAmount(' 20.5 ')).toBe('20.5')
  })

  it('refuses zero, negatives and more than two decimals', () => {
    expect(parseAmount('0')).toBeNull()
    expect(parseAmount('0.00')).toBeNull()
    expect(parseAmount('-5')).toBeNull()
    expect(parseAmount('1.234')).toBeNull()
    expect(parseAmount('abc')).toBeNull()
  })
})
