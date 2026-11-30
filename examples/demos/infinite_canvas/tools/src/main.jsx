import './environment.js'
import React, { useCallback, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Excalidraw,
  MainMenu,
  convertToExcalidrawElements,
  viewportCoordsToSceneCoords,
} from '@excalidraw/excalidraw'
import './style.css'

const IMAGE_MIME_BY_EXTENSION = {
  gif: 'image/gif',
  jpeg: 'image/jpeg',
  jpg: 'image/jpeg',
  png: 'image/png',
  svg: 'image/svg+xml',
  webp: 'image/webp',
}
const ACCEPTED_IMAGE_MIMES = new Set(Object.values(IMAGE_MIME_BY_EXTENSION))
const CANVAS_BACKGROUND = 'transparent'
const INITIAL_DATA = {
  appState: {
    theme: 'dark',
    viewBackgroundColor: CANVAS_BACKGROUND,
  },
}
let i18nLocale = 'en'
let i18nMessages = Object.create(null)
let i18nStarted = false
const i18nListeners = new Set()

function t(key, values = {}, fallback = key) {
  let result = String(i18nMessages[key] ?? fallback)
  for (const [name, value] of Object.entries(values)) {
    result = result.replaceAll(`{${name}}`, String(value))
  }
  return result
}

async function waitForNexusWebUI(timeoutMs = 5000) {
  const startedAt = Date.now()
  while (Date.now() - startedAt < timeoutMs) {
    const acquire = window.acquireNexusWebUI
    const webui = typeof acquire === 'function' ? acquire() : null
    if (webui) return webui
    await new Promise((resolve) => window.setTimeout(resolve, 16))
  }
  return null
}

function applyI18n(snapshot) {
  const item = snapshot?.item || {}
  i18nMessages = item.messages || Object.create(null)
  i18nLocale = item.locale === 'zh-CN' ? 'zh-CN' : 'en'
  document.documentElement.lang = i18nLocale
  document.title = t('page.title', {}, 'Nexus UI Web · Infinite Canvas')
  i18nListeners.forEach((listener) => listener(i18nLocale))
}

async function startI18n() {
  if (i18nStarted) return
  i18nStarted = true
  try {
    const webui = await waitForNexusWebUI()
    if (!webui) return
    await webui.ready()
    await webui.state.subscribe('plugin.i18n', {}, applyI18n)
  } catch (_error) {
    // The standalone preview intentionally remains usable in English.
  }
}

function useI18n() {
  const [locale, setLocale] = useState(i18nLocale)
  useEffect(() => {
    i18nListeners.add(setLocale)
    void startI18n()
    return () => i18nListeners.delete(setLocale)
  }, [])
  return locale
}

function Titlebar() {
  return (
    <header className="titlebar" data-nexus-drag>
      <div className="titlebar__title">{t('title', {}, 'Infinite Canvas')}</div>
      <div className="titlebar__drop-status" data-nexus-drop-status data-tone="idle">
        {t('drop.ready', {}, 'Drop images anywhere')}
      </div>
      <div className="titlebar__drag-fill" data-nexus-drag aria-hidden="true" />
    </header>
  )
}

function emitDropStatus(message, tone = 'info', extra = {}) {
  const detail = { message, tone, ...extra, time: Date.now() }
  window.__nexusExternalDropStatus = detail

  const element = document.querySelector('[data-nexus-drop-status]')
  if (element) {
    element.textContent = message
    element.dataset.tone = tone
    element.title = message
  }
}

function describeError(error) {
  if (error instanceof Error && error.message) return error.message
  if (typeof error === 'string' && error) return error
  return t('error.unknown', {}, 'Unknown error')
}

function installCtrlWheelZoom() {
  const canvasRoot = document.querySelector('.canvas-shell .excalidraw')
  if (!canvasRoot) return () => {}

  let controlPressed = false

  const handleKeyDown = (event) => {
    if (event.key === 'Control') controlPressed = true
  }
  const handleKeyUp = (event) => {
    if (event.key === 'Control') controlPressed = false
  }
  const clearControl = () => {
    controlPressed = false
  }
  const handleWheel = (event) => {
    if (!controlPressed || event.ctrlKey) return

    const target =
      event.target instanceof Element
        ? event.target
        : document.elementFromPoint(event.clientX, event.clientY)
    if (!target) return

    event.preventDefault()
    event.stopImmediatePropagation()
    target.dispatchEvent(
      new WheelEvent('wheel', {
        altKey: event.altKey,
        bubbles: true,
        cancelable: true,
        clientX: event.clientX,
        clientY: event.clientY,
        composed: true,
        ctrlKey: true,
        deltaMode: event.deltaMode,
        deltaX: event.deltaX,
        deltaY: event.deltaY,
        deltaZ: event.deltaZ,
        metaKey: event.metaKey,
        screenX: event.screenX,
        screenY: event.screenY,
        shiftKey: event.shiftKey,
        view: window,
      })
    )
  }

  window.addEventListener('keydown', handleKeyDown, true)
  window.addEventListener('keyup', handleKeyUp, true)
  window.addEventListener('blur', clearControl)
  canvasRoot.addEventListener('wheel', handleWheel, { capture: true, passive: false })

  return () => {
    window.removeEventListener('keydown', handleKeyDown, true)
    window.removeEventListener('keyup', handleKeyUp, true)
    window.removeEventListener('blur', clearControl)
    canvasRoot.removeEventListener('wheel', handleWheel, true)
  }
}

function normalizeExternalClientPoint(clientPoint) {
  if (!clientPoint) return { point: null, mode: 'center:no-point' }

  const x = Number(clientPoint.x)
  const y = Number(clientPoint.y)
  if (!Number.isFinite(x) || !Number.isFinite(y)) {
    return { point: null, mode: 'center:invalid-point' }
  }

  const width = Math.max(1, document.documentElement.clientWidth, window.innerWidth || 0)
  const height = Math.max(1, document.documentElement.clientHeight, window.innerHeight || 0)
  if (x >= 0 && y >= 0 && x <= width && y <= height) {
    return { point: { x, y }, mode: 'css' }
  }

  const devicePixelRatio = Math.max(1, Number(window.devicePixelRatio) || 1)
  const scaled = { x: x / devicePixelRatio, y: y / devicePixelRatio }
  if (
    devicePixelRatio > 1 &&
    scaled.x >= 0 &&
    scaled.y >= 0 &&
    scaled.x <= width &&
    scaled.y <= height
  ) {
    return { point: scaled, mode: 'device-to-css' }
  }

  return { point: null, mode: 'center:out-of-range' }
}

function viewportCenterClientPoint() {
  const canvas = document.querySelector('.canvas-shell')
  const bounds = canvas?.getBoundingClientRect()
  if (bounds?.width && bounds?.height) {
    return { x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2 }
  }
  return {
    x: Math.max(1, window.innerWidth || document.documentElement.clientWidth) / 2,
    y: Math.max(1, window.innerHeight || document.documentElement.clientHeight) / 2,
  }
}

function externalImportScenePoint(api, clientPoint) {
  const normalized = normalizeExternalClientPoint(clientPoint)
  const point = normalized.point || viewportCenterClientPoint()
  return {
    mode: normalized.mode,
    scenePoint: viewportCoordsToSceneCoords(
      { clientX: point.x, clientY: point.y },
      api.getAppState()
    ),
  }
}

function fileNameForImport(item) {
  const name = typeof item.name === 'string' ? item.name.trim() : ''
  return name || 'image'
}

function mimeForImport(item) {
  let mime = String(item.mime || item.resourceRef?.mime || '')
    .split(';', 1)[0]
    .trim()
    .toLowerCase()
  if (mime === 'image/jpg') mime = 'image/jpeg'
  if (ACCEPTED_IMAGE_MIMES.has(mime)) return mime

  const extension = fileNameForImport(item).split('.').pop()?.toLowerCase() || ''
  return IMAGE_MIME_BY_EXTENSION[extension] || ''
}

async function dataUrlFromArrayBuffer(buffer, mime) {
  return await new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(reader.error || new Error(t('error.read', {}, 'Could not read image data.')))
    reader.onload = () => {
      if (typeof reader.result === 'string' && reader.result) {
        resolve(reader.result)
      } else {
        reject(new Error(t('error.emptyData', {}, 'Image data is empty.')))
      }
    }
    reader.readAsDataURL(new Blob([buffer], { type: mime }))
  })
}

async function imageSizeFromDataUrl(src) {
  return await new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => {
      resolve({
        width: image.naturalWidth || image.width || 320,
        height: image.naturalHeight || image.height || 240,
      })
    }
    image.onerror = () => reject(new Error(t('error.decode', {}, 'Image decoding failed.')))
    image.src = src
  })
}

function fittedImageSize(size) {
  const maxWidth = Math.max(320, Math.min(760, window.innerWidth * 0.65))
  const maxHeight = Math.max(240, Math.min(540, window.innerHeight * 0.65))
  const scale = Math.min(1, maxWidth / size.width, maxHeight / size.height)
  return {
    width: Math.max(1, size.width * scale),
    height: Math.max(1, size.height * scale),
  }
}

function safeIdPart(value) {
  const text = typeof value === 'string' ? value.trim() : ''
  return text ? text.replace(/[^A-Za-z0-9_-]/g, '_') : ''
}

function fileIdForImport(importId, index) {
  const stablePart = safeIdPart(importId)
  const uniquePart =
    stablePart ||
    window.crypto?.randomUUID?.() ||
    `${Date.now()}-${Math.random().toString(36).slice(2)}`
  return `nexus-${uniquePart}-${index}`
}

async function webFileToExcalidrawImage(webui, item, index, importId) {
  const mimeType = mimeForImport(item)
  if (!mimeType) {
    const name = fileNameForImport(item)
    throw new Error(t('error.unsupported', { name }, `Unsupported image format: ${name}`))
  }

  const buffer = await webui.resource.arrayBuffer(item.resourceRef)
  return arrayBufferToExcalidrawImage(buffer, item, mimeType, index, importId)
}

async function nativeFileToExcalidrawImage(file, index, importId) {
  const item = { name: file.name, mime: file.type }
  const mimeType = mimeForImport(item)
  if (!mimeType) {
    const name = fileNameForImport(item)
    throw new Error(t('error.unsupported', { name }, `Unsupported image format: ${name}`))
  }

  const buffer = await file.arrayBuffer()
  return arrayBufferToExcalidrawImage(buffer, item, mimeType, index, importId)
}

async function arrayBufferToExcalidrawImage(buffer, item, mimeType, index, importId) {
  if (!buffer?.byteLength) {
    const name = fileNameForImport(item)
    throw new Error(t('error.emptyImage', { name }, `Image content is empty: ${name}`))
  }

  const dataURL = await dataUrlFromArrayBuffer(buffer, mimeType)
  const size = fittedImageSize(await imageSizeFromDataUrl(dataURL))
  const id = fileIdForImport(importId, index)
  return {
    file: {
      id,
      mimeType,
      dataURL,
      created: Date.now(),
    },
    size,
  }
}

function insertImportedImages(api, imported, clientPoint) {
  const point = externalImportScenePoint(api, clientPoint)
  const skeletons = imported.map(({ file, size }, index) => ({
    type: 'image',
    fileId: file.id,
    x: point.scenePoint.x - size.width / 2 + index * 24,
    y: point.scenePoint.y - size.height / 2 + index * 24,
    width: size.width,
    height: size.height,
    status: 'saved',
  }))
  const createdElements = convertToExcalidrawElements(skeletons, { regenerateIds: true })
  if (!createdElements.length) {
    throw new Error(t('error.noNodes', {}, 'The canvas did not create image elements.'))
  }

  api.addFiles(imported.map(({ file }) => file))
  api.updateScene({
    elements: [...api.getSceneElements(), ...createdElements],
    appState: {
      selectedElementIds: Object.fromEntries(createdElements.map((element) => [element.id, true])),
    },
    commitToHistory: true,
  })
  return { shapeCount: createdElements.length, pointMode: point.mode }
}

async function insertImageImportItems(api, webui, event) {
  const items = (event.files || []).filter(
    (item) => item?.resourceRef && Boolean(mimeForImport(item))
  )
  const rejectedCount = event.rejected?.length || 0
  if (!items.length) {
    throw new Error(
      rejectedCount
        ? t('error.noImagesRejected', { count: rejectedCount }, `No importable images; ${rejectedCount} files were rejected.`)
        : t('error.noImages', {}, 'No importable images.')
    )
  }

  const imported = []
  for (const [index, item] of items.entries()) {
    const name = fileNameForImport(item)
    emitDropStatus(t('drop.reading', { name }, `Reading: ${name}`), 'info', {
      index,
      mime: mimeForImport(item),
    })
    imported.push(await webFileToExcalidrawImage(webui, item, index, event.importId))
  }

  return insertImportedImages(api, imported, event.clientPoint)
}

function dataTransferContainsFiles(dataTransfer) {
  if (!dataTransfer) return false
  return dataTransfer.files?.length > 0 || Array.from(dataTransfer.types || []).includes('Files')
}

function installBrowserFileDropFallback(api) {
  const app = document.querySelector('.app')
  if (!app) return () => {}

  const handleDragOver = (event) => {
    if (!dataTransferContainsFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
    emitDropStatus(t('drop.release', {}, 'Release to import images'), 'info')
  }
  const handleDragLeave = (event) => {
    if (event.relatedTarget instanceof Node && app.contains(event.relatedTarget)) return
    emitDropStatus(t('drop.ready', {}, 'Drop images anywhere'), 'ready')
  }
  const handleDrop = async (event) => {
    if (!dataTransferContainsFiles(event.dataTransfer)) return
    event.preventDefault()
    event.stopPropagation()

    const files = Array.from(event.dataTransfer?.files || []).filter((file) =>
      Boolean(mimeForImport({ name: file.name, mime: file.type }))
    )
    if (!files.length) {
      emitDropStatus(t('drop.none', {}, 'No importable images'), 'error')
      return
    }

    const importId = window.crypto?.randomUUID?.() || `browser-${Date.now()}`
    emitDropStatus(t('drop.received', { count: files.length }, `Received ${files.length} files`), 'info', {
      importId,
      source: 'browser-drop',
    })
    try {
      const imported = []
      for (const [index, file] of files.entries()) {
        const name = file.name || 'image'
        emitDropStatus(t('drop.reading', { name }, `Reading: ${name}`), 'info', {
          importId,
          index,
          source: 'browser-drop',
        })
        imported.push(await nativeFileToExcalidrawImage(file, index, importId))
      }
      const result = insertImportedImages(api, imported, {
        x: event.clientX,
        y: event.clientY,
      })
      emitDropStatus(t('drop.inserted', { count: result.shapeCount }, `Inserted ${result.shapeCount} images`), 'success', result)
    } catch (error) {
      const message = describeError(error)
      emitDropStatus(t('drop.failed', { error: message }, `Import failed: ${message}`), 'error', {
        error: describeError(error),
        source: 'browser-drop',
      })
    }
  }

  app.addEventListener('dragover', handleDragOver, true)
  app.addEventListener('dragleave', handleDragLeave, true)
  app.addEventListener('drop', handleDrop, true)
  return () => {
    app.removeEventListener('dragover', handleDragOver, true)
    app.removeEventListener('dragleave', handleDragLeave, true)
    app.removeEventListener('drop', handleDrop, true)
  }
}

async function installNexusExternalFiles(api) {
  const webui = window.acquireNexusWebUI()
  const handle = await webui.externalFiles.onImport(async (event) => {
    const count = event.files?.length || 0
    emitDropStatus(t('drop.received', { count }, `Received ${count} files`), 'info', {
      importId: event.importId,
      rejected: event.rejected?.length || 0,
      clientPoint: event.clientPoint,
    })
    try {
      const result = await insertImageImportItems(api, webui, event)
      emitDropStatus(t('drop.inserted', { count: result.shapeCount }, `Inserted ${result.shapeCount} images`), 'success', result)
    } catch (error) {
      const message = describeError(error)
      emitDropStatus(t('drop.failed', { error: message }, `Import failed: ${message}`), 'error', {
        error: describeError(error),
      })
    }
  })
  emitDropStatus(t('drop.ready', {}, 'Drop images anywhere'), 'ready')

  const release = handle?.release || handle?.unsubscribe
  return async () => {
    if (release) await release.call(handle)
  }
}

function InfiniteCanvas() {
  const [api, setApi] = useState(null)
  const locale = useI18n()
  const captureApi = useCallback((refValue) => {
    if (!refValue) return
    if (refValue.ready) {
      setApi(refValue)
      return
    }
    refValue.readyPromise?.then(setApi)
  }, [])

  useEffect(() => installCtrlWheelZoom(), [])

  useEffect(() => {
    if (!api) return undefined
    let disposed = false
    let releaseNexusExternalFiles = null
    const removeBrowserFileDrop = installBrowserFileDropFallback(api)
    api.updateScene({
      appState: {
        theme: 'dark',
        viewBackgroundColor: CANVAS_BACKGROUND,
      },
      commitToHistory: false,
    })
    if (typeof window.acquireNexusWebUI === 'function') {
      installNexusExternalFiles(api)
        .then(async (release) => {
          if (disposed) {
            await release()
          } else {
            releaseNexusExternalFiles = release
          }
        })
        .catch((error) => {
          if (disposed) {
            window.reportError?.(error)
            return
          }
          const message = describeError(error)
          emitDropStatus(t('drop.unavailable', { error: message }, `Image drop unavailable: ${message}`), 'error', {
            error: describeError(error),
          })
          window.reportError?.(error)
        })
    } else {
      emitDropStatus(t('drop.ready', {}, 'Drop images anywhere'), 'ready')
    }
    return () => {
      disposed = true
      removeBrowserFileDrop()
      releaseNexusExternalFiles?.().catch((error) => window.reportError?.(error))
    }
  }, [api])

  return (
    <div className="app" data-nexus-window data-nexus-hit="rect">
      <Titlebar />
      <main className="canvas-shell" data-nexus-no-drag>
        <Excalidraw
          UIOptions={{
            canvasActions: { toggleTheme: false },
          }}
          initialData={INITIAL_DATA}
          langCode={locale}
          ref={captureApi}
          theme="dark"
        >
          <MainMenu>
            <MainMenu.DefaultItems.LoadScene />
            <MainMenu.DefaultItems.Export />
            <MainMenu.DefaultItems.SaveAsImage />
            <MainMenu.DefaultItems.ClearCanvas />
          </MainMenu>
        </Excalidraw>
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <InfiniteCanvas />
  </React.StrictMode>
)
