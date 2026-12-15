/**
 * Thin client for the VillageCycle API (/api/v1/).
 *
 * - Authentication is the HttpOnly session cookie. Every write sends the CSRF token from the `csrftoken` cookie.
 * - Errors always arrive as {"error": {code, message, request_id, details}} and are raised as ApiError.
 * - Money arrives as strings and is never converted to floats here.
 */

export const API_BASE = '/api/v1'

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly requestId: string | null
  readonly details: Record<string, unknown>

  constructor(status: number, code: string, message: string, requestId: string | null = null, details: Record<string, unknown> = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.requestId = requestId
    this.details = details
  }

  /** Field-level messages from a VALIDATION_ERROR, e.g. {phone: "Enter a valid mobile number"}. */
  get fieldErrors(): Record<string, string> {
    const fields = (this.details.fields ?? {}) as Record<string, unknown>
    const out: Record<string, string> = {}
    for (const [name, value] of Object.entries(fields)) {
      out[name] = Array.isArray(value) ? value.map(String).join(' ') : typeof value === 'string' ? value : JSON.stringify(value)
    }
    return out
  }
}

/** Errors that mean "send the user somewhere else", not "show a message". */
export const SIGNED_OUT = new Set(['NOT_AUTHENTICATED', 'AUTHENTICATION_FAILED'])
export const TERMS_REQUIRED = 'TERMS_ACCEPTANCE_REQUIRED'

export async function parseError(response: Response): Promise<ApiError> {
  let body: unknown = null
  try {
    body = await response.json()
  } catch {
    // not JSON: a proxy error page, an offline response, etc.
  }
  const error = (body as { error?: { code?: string; message?: string; request_id?: string; details?: Record<string, unknown> } } | null)?.error
  if (error?.code) {
    return new ApiError(response.status, error.code, error.message || 'Something went wrong', error.request_id ?? null, error.details ?? {})
  }
  if (response.status >= 500) {
    return new ApiError(response.status, 'SERVER_ERROR', 'The server had a problem. Please try again in a moment.')
  }
  return new ApiError(response.status, 'ERROR', `Request failed (${response.status})`)
}

function readCookie(name: string): string | null {
  const match = document.cookie.split('; ').find((part) => part.startsWith(`${name}=`))
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null
}

let csrfPromise: Promise<void> | null = null

async function ensureCsrf(): Promise<string> {
  let token = readCookie('csrftoken')
  if (!token) {
    csrfPromise ??= fetch(`${API_BASE}/auth/csrf/`, { credentials: 'same-origin' }).then(() => undefined)
    await csrfPromise
    csrfPromise = null
    token = readCookie('csrftoken')
  }
  return token ?? ''
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  /** Sent as Idempotency-Key on financial writes, so a retried tap never records the same money twice. */
  idempotencyKey?: string
  signal?: AbortSignal
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? (options.body === undefined ? 'GET' : 'POST')
  const headers: Record<string, string> = { Accept: 'application/json' }
  let body: BodyInit | undefined

  if (options.body instanceof FormData) {
    body = options.body // the browser sets the multipart boundary
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }
  if (method !== 'GET') {
    headers['X-CSRFToken'] = await ensureCsrf()
  }
  if (options.idempotencyKey) {
    headers['Idempotency-Key'] = options.idempotencyKey
  }

  let response: Response
  try {
    response = await fetch(`${API_BASE}${path}`, { method, headers, body, credentials: 'same-origin', signal: options.signal })
  } catch (err) {
    if ((err as Error).name === 'AbortError') throw err
    throw new ApiError(0, 'OFFLINE', 'No connection. Check your internet and try again.')
  }
  if (!response.ok) {
    throw await parseError(response)
  }
  if (response.status === 204 || response.status === 202) {
    return undefined as T
  }
  return (await response.json()) as T
}

export function newKey(): string {
  return crypto.randomUUID()
}
