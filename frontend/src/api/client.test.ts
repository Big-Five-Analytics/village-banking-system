import { describe, expect, it } from 'vitest'

import { ApiError, parseError } from './client'

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

describe('parseError', () => {
  it('reads the backend error contract', async () => {
    const err = await parseError(json(409, {
      error: { code: 'DUPLICATE_REFERENCE', message: 'This reference was already used', request_id: 'abc123', details: {} },
    }))
    expect(err).toBeInstanceOf(ApiError)
    expect(err.status).toBe(409)
    expect(err.code).toBe('DUPLICATE_REFERENCE')
    expect(err.message).toBe('This reference was already used')
    expect(err.requestId).toBe('abc123')
  })

  it('exposes field errors from validation failures', async () => {
    const err = await parseError(json(400, {
      error: { code: 'VALIDATION_ERROR', message: 'Some fields need attention', details: { fields: { phone: ['Enter a valid mobile number'], amount: ['Too big.', 'Too precise.'] } } },
    }))
    expect(err.fieldErrors).toEqual({ phone: 'Enter a valid mobile number', amount: 'Too big. Too precise.' })
  })

  it('gives a plain message when the server sends no JSON', async () => {
    const err = await parseError(new Response('<html>Bad gateway</html>', { status: 502 }))
    expect(err.code).toBe('SERVER_ERROR')
    expect(err.message).toMatch(/try again/)
  })
})
