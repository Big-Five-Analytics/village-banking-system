/**
 * Money arrives from the API as exact decimal strings ("2150.00"). Display formatting works on the string
 * so that no amount ever passes through a floating-point number.
 */

export function formatMoney(amount: string | null | undefined, currency = 'ZMW'): string {
  if (amount === null || amount === undefined || amount === '') return '—'
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(String(amount).trim())
  if (!match) return String(amount)
  const [, sign, whole, fraction = ''] = match
  const grouped = whole.replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const cents = (fraction + '00').slice(0, 2)
  const symbol = currency === 'ZMW' ? 'K' : `${currency} `
  return `${sign}${symbol}${grouped}.${cents}`
}

/** Checks what a member typed before it is sent: positive, at most two decimal places. */
export function parseAmount(input: string): string | null {
  const cleaned = input.replace(/[,\sKk]/g, '')
  if (!/^\d+(\.\d{1,2})?$/.test(cleaned)) return null
  if (/^0+(\.0+)?$/.test(cleaned)) return null
  return cleaned
}

/** Exact arithmetic on decimal strings via whole cents (integers), never floating point. */
export function toCents(amount: string | null | undefined): number {
  const match = /^(-?)(\d+)(?:\.(\d{0,2}))?$/.exec(String(amount ?? '').trim())
  if (!match) return 0
  const cents = Number(match[2]) * 100 + Number((match[3] ?? '').padEnd(2, '0') || '0')
  return match[1] ? -cents : cents
}

export function fromCents(cents: number): string {
  const sign = cents < 0 ? '-' : ''
  const abs = Math.abs(Math.round(cents))
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, '0')}`
}

export function sumMoney(amounts: (string | null | undefined)[]): string {
  return fromCents(amounts.reduce((total, a) => total + toCents(a), 0))
}
