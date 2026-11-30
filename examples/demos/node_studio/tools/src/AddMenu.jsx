import { useEffect, useMemo, useRef, useState } from 'react'
import { NODES, CATEGORY, MENU_GROUPS } from './catalog.js'
import { t } from './i18n.js'

// Add-node menu, opened by Shift+A or the ＋ button. Lists Blender-style names.
export default function AddMenu({ x, y, onPick, onClose }) {
  const [q, setQ] = useState('')
  const boxRef = useRef(null)
  const inputRef = useRef(null)
  const [viewport, setViewport] = useState(() => ({ width: window.innerWidth, height: window.innerHeight }))

  useEffect(() => {
    const onResize = () => setViewport({ width: window.innerWidth, height: window.innerHeight })
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  useEffect(() => {
    function onDown(e) {
      if (boxRef.current && !boxRef.current.contains(e.target)) onClose()
    }
    window.addEventListener('mousedown', onDown)
    return () => window.removeEventListener('mousedown', onDown)
  }, [onClose])

  const groups = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return MENU_GROUPS.map((g) => ({
      ...g,
      items: g.items.filter((k) => !kw || t(`node.${k}`, NODES[k].label).toLowerCase().includes(kw) || k.includes(kw)),
    })).filter((g) => g.items.length)
  }, [q])

  const width = Math.min(232, viewport.width - 16)
  const height = Math.min(360, viewport.height - 16)
  const left = Math.max(8, Math.min(x, viewport.width - width - 8))
  const top = Math.max(8, Math.min(y, viewport.height - height - 8))

  return (
    <div className="nx-menu" style={{ left, top, width, maxHeight: height }} ref={boxRef}>
      <input
        ref={inputRef}
        className="nx-menu-search"
        placeholder={t('menu.search', 'Search nodes…')}
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Escape') onClose()
        }}
      />
      <div className="nx-menu-list">
        {groups.map((g) => (
          <div key={g.key} className="nx-menu-group">
            <div className="nx-menu-cat" style={{ color: CATEGORY[g.key].color }}>
              {t(`category.${g.key}`, CATEGORY[g.key].label)}
            </div>
            {g.items.map((k) => (
              <button key={k} className="nx-menu-item" onClick={() => onPick(k)}>
                <span className="nx-menu-icon" style={{ background: CATEGORY[NODES[k].category].color }} />
                {t(`node.${k}`, NODES[k].label)}
              </button>
            ))}
          </div>
        ))}
        {!groups.length && <div className="nx-menu-empty">{t('menu.empty', 'No matching nodes')}</div>}
      </div>
    </div>
  )
}
