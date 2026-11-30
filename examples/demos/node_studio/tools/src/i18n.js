import { useEffect, useState } from 'react'

let locale = 'en'
let messages = Object.create(null)
let started = false
const listeners = new Set()

export function t(key, fallback = key) {
  return String(messages[key] ?? fallback)
}

function applyI18n(snapshot) {
  const item = snapshot?.item || {}
  messages = item.messages || Object.create(null)
  locale = item.locale === 'zh-CN' ? 'zh-CN' : 'en'
  document.documentElement.lang = locale
  document.title = t('page.title', 'Nexus UI Web · Node Studio')
  listeners.forEach((listener) => listener(locale))
}

async function startI18n() {
  if (started) return
  started = true
  const startedAt = Date.now()
  while (Date.now() - startedAt < 5000) {
    const acquire = window.acquireNexusWebUI
    const webui = typeof acquire === 'function' ? acquire() : null
    if (webui) {
      try {
        await webui.ready()
        await webui.state.subscribe('plugin.i18n', {}, applyI18n)
      } catch (_error) {
        // The standalone preview intentionally remains usable in English.
      }
      return
    }
    await new Promise((resolve) => window.setTimeout(resolve, 16))
  }
}

export function useI18n() {
  const [currentLocale, setCurrentLocale] = useState(locale)
  useEffect(() => {
    listeners.add(setCurrentLocale)
    void startI18n()
    return () => listeners.delete(setCurrentLocale)
  }, [])
  return currentLocale
}
