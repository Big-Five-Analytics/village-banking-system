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
