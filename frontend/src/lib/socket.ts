import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'

/** Close codes the backend uses (apps/common/consumers.py). */
export const CLOSE_SIGNED_OUT = 4401
export const CLOSE_FORBIDDEN = 4403

export type SocketStatus = 'connecting' | 'open' | 'reconnecting' | 'closed'

interface Options {
  enabled?: boolean
  onMessage: (data: Record<string, unknown>) => void
  /** Called after every (re)connect, e.g. to fetch messages missed while offline. */
  onOpen?: () => void
  /** The server ended access for good (signed out, or no longer a member). No reconnect follows. */
  onEnded?: (code: number) => void
}

function socketUrl(path: string): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${window.location.host}${path}`
}

/**
 * A WebSocket that reconnects with backoff (1 s doubling to 30 s) on dropped mobile connections, and when
 * the phone comes back online. It stops for good on 4401/4403, which mean access has ended.
 */
export function useLiveSocket(path: string, { enabled = true, onMessage, onOpen, onEnded }: Options) {
  const [status, setStatus] = useState<SocketStatus>('connecting')
  const socketRef = useRef<WebSocket | null>(null)
  const handlers = useRef({ onMessage, onOpen, onEnded })
  useLayoutEffect(() => {
    handlers.current = { onMessage, onOpen, onEnded }
  })

  useEffect(() => {
    if (!enabled) return
    let attempt = 0
    let stopped = false
    let retryTimer: number | undefined
    let pingTimer: number | undefined

    const connect = () => {
      if (stopped) return
      setStatus(attempt === 0 ? 'connecting' : 'reconnecting')
      const ws = new WebSocket(socketUrl(path))
      socketRef.current = ws

      ws.onopen = () => {
        attempt = 0
        setStatus('open')
        handlers.current.onOpen?.()
        pingTimer = window.setInterval(() => ws.readyState === WebSocket.OPEN && ws.send('{"type":"ping"}'), 25_000)
      }
      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data as string) as Record<string, unknown>
          if (data.type !== 'pong') handlers.current.onMessage(data)
        } catch {
          // ignore anything that is not JSON
        }
      }
      ws.onclose = (event) => {
        window.clearInterval(pingTimer)
        if (socketRef.current === ws) socketRef.current = null
        if (stopped) return
        if (event.code === CLOSE_SIGNED_OUT || event.code === CLOSE_FORBIDDEN) {
          stopped = true
          setStatus('closed')
          handlers.current.onEnded?.(event.code)
          return
        }
        const delay = Math.min(30_000, 1000 * 2 ** attempt)
        attempt += 1
        setStatus('reconnecting')
        retryTimer = window.setTimeout(connect, delay)
      }
    }

    const reconnectNow = () => {
      if (stopped || socketRef.current) return
      window.clearTimeout(retryTimer)
      connect()
    }

    connect()
    window.addEventListener('online', reconnectNow)
    return () => {
      stopped = true
      window.removeEventListener('online', reconnectNow)
      window.clearTimeout(retryTimer)
      window.clearInterval(pingTimer)
      socketRef.current?.close(1000)
      socketRef.current = null
    }
  }, [path, enabled])

  const send = useCallback((data: Record<string, unknown>): boolean => {
    const ws = socketRef.current
    if (!ws || ws.readyState !== WebSocket.OPEN) return false
    ws.send(JSON.stringify(data))
    return true
  }, [])

  return { status, send }
}
