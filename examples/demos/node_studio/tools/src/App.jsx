import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ReactFlow,
  Background,
  MiniMap,
  Controls,
  SelectionMode,
  addEdge,
  useNodesState,
  useEdgesState,
  useReactFlow,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import './styles.css'

import HoudiniNode from './HoudiniNode.jsx'
import RerouteNode from './RerouteNode.jsx'
import HoudiniEdge from './HoudiniEdge.jsx'
import AddMenu from './AddMenu.jsx'
import { initialNodes, initialEdges } from './initialGraph.js'
import { makeNode } from './graph.js'
import { parseSocketType } from './catalog.js'
import { t, useI18n } from './i18n.js'

const nodeTypes = { houdini: HoudiniNode, reroute: RerouteNode }
const edgeTypes = { houdini: HoudiniEdge }

export default function App() {
  const locale = useI18n()
  const [nodes, setNodes, onNodesChange] = useNodesState(initialNodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(initialEdges)
  const rf = useReactFlow()
  const wrapRef = useRef(null)
  const mouse = useRef({ x: window.innerWidth / 2, y: window.innerHeight / 2 })
  const [menu, setMenu] = useState(null) // { x, y } in client coords, or null
  const [grabbing, setGrabbing] = useState(false)
  const grabbingRef = useRef(false)
  const grabRef = useRef(null) // { start:{x,y}, origins: Map<id,{x,y}> }

  useEffect(() => {
    setNodes((current) => current.map((node) => node.data?.key
      ? { ...node, data: { ...node.data, label: t(`node.${node.data.key}`, node.data.label) } }
      : node))
  }, [locale, setNodes])

  const onConnect = useCallback(
    (params) => setEdges((eds) => addEdge({ ...params, type: 'houdini' }, eds)),
    [setEdges],
  )

  // Strict type check: sockets must match (reroute dots count as "any").
  const isValidConnection = useCallback((c) => {
    if (c.source === c.target) return false
    const a = parseSocketType(c.sourceHandle)
    const b = parseSocketType(c.targetHandle)
    return a === b || a === 'any' || b === 'any'
  }, [])

  // Double-click a wire to remove it.
  const onEdgeDoubleClick = useCallback(
    (_, edge) => setEdges((eds) => eds.filter((x) => x.id !== edge.id)),
    [setEdges],
  )

  // Blender-style grab: press G, selected nodes follow the mouse until a
  // click / Enter / G confirms, or Escape cancels and restores positions.
  const startGrab = useCallback(() => {
    const sel = rf.getNodes().filter((n) => n.selected)
    if (!sel.length) return
    grabRef.current = {
      start: null, // set on the first mouse move so the node never jumps
      origins: new Map(sel.map((n) => [n.id, { ...n.position }])),
    }
    grabbingRef.current = true
    setGrabbing(true)
  }, [rf])

  const endGrab = useCallback(
    (confirm) => {
      const g = grabRef.current
      if (!confirm && g) {
        setNodes((nds) =>
          nds.map((n) => (g.origins.has(n.id) ? { ...n, position: { ...g.origins.get(n.id) } } : n)),
        )
      }
      grabRef.current = null
      grabbingRef.current = false
      setGrabbing(false)
    },
    [setNodes],
  )

  const openMenuAt = useCallback((x, y) => setMenu({ x, y }), [])
  const closeMenu = useCallback(() => setMenu(null), [])

  const addNode = useCallback(
    (key) => {
      const at = menu ?? { x: mouse.current.x, y: mouse.current.y }
      const pos = rf.screenToFlowPosition({ x: at.x, y: at.y })
      setNodes((nds) => nds.concat(makeNode(key, pos)))
      closeMenu()
    },
    [menu, rf, setNodes, closeMenu],
  )

  useEffect(() => {
    function onKey(e) {
      const tag = (e.target?.tagName || '').toLowerCase()
      if (tag === 'input' || tag === 'textarea') return
      if (grabbingRef.current) {
        if (e.key === 'Escape') {
          e.preventDefault()
          endGrab(false)
        } else if (e.key === 'Enter' || e.key === 'g' || e.key === 'G') {
          e.preventDefault()
          endGrab(true)
        }
        return
      }
      if (e.shiftKey && (e.key === 'A' || e.key === 'a')) {
        e.preventDefault()
        openMenuAt(mouse.current.x, mouse.current.y)
      } else if (e.key === 'g' || e.key === 'G') {
        e.preventDefault()
        startGrab()
      } else if (e.key === 'Escape') {
        closeMenu()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [openMenuAt, closeMenu, startGrab, endGrab])

  // Disable the browser's native right-click menu across the page.
  useEffect(() => {
    const block = (e) => e.preventDefault()
    window.addEventListener('contextmenu', block)
    return () => window.removeEventListener('contextmenu', block)
  }, [])

  // While grabbing, move selected nodes with the mouse; a click confirms.
  useEffect(() => {
    if (!grabbing) return
    function onMove(e) {
      mouse.current = { x: e.clientX, y: e.clientY }
      const g = grabRef.current
      if (!g) return
      const cur = rf.screenToFlowPosition({ x: e.clientX, y: e.clientY })
      if (!g.start) {
        g.start = cur
        return
      }
      const dx = cur.x - g.start.x
      const dy = cur.y - g.start.y
      setNodes((nds) =>
        nds.map((n) =>
          g.origins.has(n.id)
            ? { ...n, position: { x: g.origins.get(n.id).x + dx, y: g.origins.get(n.id).y + dy } }
            : n,
        ),
      )
    }
    function onDown(e) {
      e.preventDefault()
      e.stopPropagation()
      endGrab(true)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mousedown', onDown, true)
    return () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mousedown', onDown, true)
    }
  }, [grabbing, rf, setNodes, endGrab])

  function onMouseMove(e) {
    mouse.current = { x: e.clientX, y: e.clientY }
  }

  function addAtCenter() {
    const r = wrapRef.current?.getBoundingClientRect()
    if (r) openMenuAt(r.left + r.width / 2, r.top + r.height / 3)
  }

  return (
    <div
      className={`nx-app ${grabbing ? 'is-grabbing' : ''}`}
      data-nexus-window
      data-nexus-hit="rounded"
    >
      <header className="nx-topbar" data-nexus-drag>
        <div className="nx-brand">
          Nexus UI Web · <span>{t('brand.suffix', 'Node Studio')}</span>
        </div>
        <div className="nx-tools" data-nexus-no-drag>
          <button onClick={addAtCenter}>{t('toolbar.add', 'Add Node')}</button>
          <button onClick={() => rf.fitView({ padding: 0.25 })}>{t('toolbar.fit', 'Fit View')}</button>
          <button
            onClick={() => {
              setNodes([])
              setEdges([])
            }}
          >
            {t('toolbar.clear', 'Clear')}
          </button>
        </div>
        <div className="nx-tip">{t('tip', 'G Move · Drag Select · Middle-drag Pan · Shift+A Add · Drag Sockets to Connect · Double-click Wires to Remove · Del/X Delete')}</div>
      </header>

      <div className="nx-canvas" ref={wrapRef} onMouseMove={onMouseMove}>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={onConnect}
          onEdgeDoubleClick={onEdgeDoubleClick}
          isValidConnection={isValidConnection}
          nodeTypes={nodeTypes}
          edgeTypes={edgeTypes}
          defaultEdgeOptions={{ type: 'houdini' }}
          connectionRadius={30}
          deleteKeyCode={['Delete', 'Backspace', 'x', 'X']}
          selectionOnDrag
          selectionMode={SelectionMode.Partial}
          panOnDrag={[1]}
          colorMode="dark"
          fitView
          fitViewOptions={{ padding: 0.25 }}
          minZoom={0.2}
          maxZoom={2.5}
          attributionPosition="top-right"
          onPaneClick={closeMenu}
        >
          <Background variant="dots" gap={22} size={1.2} color="#333a46" />
          <MiniMap
            pannable
            zoomable
            nodeColor={(n) => n.data?.accent || '#5b7a99'}
            nodeStrokeWidth={0}
            maskColor="rgba(10,12,16,0.6)"
          />
          <Controls />
        </ReactFlow>

        {menu && <AddMenu x={menu.x} y={menu.y} onPick={addNode} onClose={closeMenu} />}
      </div>
    </div>
  )
}
