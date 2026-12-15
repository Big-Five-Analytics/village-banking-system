/**
 * Light or dark appearance. The choice is kept on this device only (it is a display preference, not
 * account data). "system" follows the phone's own setting and changes with it, e.g. at sunset.
 *
 * index.html applies the saved choice before the app loads, so a dark screen never flashes white.
 * Keep THEME_KEY and the resolution rule there in step with this file.
 */
import { useSyncExternalStore } from 'react'

export type ThemeChoice = 'system' | 'light' | 'dark'
export const THEME_KEY = 'vc-theme'

/** The colour of the browser's own bar (Android) for each theme: the top bar's green. */
const BAR_COLOUR = { light: '#1f6f50', dark: '#1b5f45' } as const

const darkQuery = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null
const listeners = new Set<() => void>()

export function getThemeChoice(): ThemeChoice {
  try {
    const saved = localStorage.getItem(THEME_KEY)
    return saved === 'light' || saved === 'dark' ? saved : 'system'
  } catch {
    return 'system' // storage can be blocked (private mode); fall back to the phone's setting
  }
}

export function resolveTheme(choice: ThemeChoice, systemDark: boolean): 'light' | 'dark' {
  return choice === 'system' ? (systemDark ? 'dark' : 'light') : choice
}

export function applyTheme(): void {
  const theme = resolveTheme(getThemeChoice(), Boolean(darkQuery?.matches))
  document.documentElement.dataset.theme = theme
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', BAR_COLOUR[theme])
}

export function setThemeChoice(choice: ThemeChoice): void {
  try {
    if (choice === 'system') localStorage.removeItem(THEME_KEY)
    else localStorage.setItem(THEME_KEY, choice)
  } catch {
    // Not saved, but still applied for this visit.
  }
  applyTheme()
  listeners.forEach((l) => l())
}

/** Re-applies when the phone switches between light and dark while the app is open. */
export function watchSystemTheme(): void {
  darkQuery?.addEventListener('change', () => {
    applyTheme()
    listeners.forEach((l) => l())
  })
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useThemeChoice(): ThemeChoice {
  return useSyncExternalStore(subscribe, getThemeChoice, () => 'system')
}
