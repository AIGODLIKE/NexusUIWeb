import { BaseEdge, EdgeLabelRenderer, getBezierPath, useReactFlow } from '@xyflow/react'
import { wireColor } from './catalog.js'
import { t, useI18n } from './i18n.js'

let rseq = 0

// Houdini-style wire: thin bezier tinted by the source socket type, with a
// small circle at its midpoint. Clicking the circle inserts a reroute dot.
export default function HoudiniEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  sourceHandleId,
  selected,
}) {
  useI18n()
  const { setNodes, setEdges } = useReactFlow()
  const [path, labelX, labelY] = getBezierPath({
    sourceX,
    sourceY,
    sourcePosition,
    targetX,
    targetY,
    targetPosition,
  })
  const stroke = selected ? '#f0a030' : wireColor(sourceHandleId)

  function insertReroute(evt) {
    evt.stopPropagation()
    const rid = `r_${Date.now().toString(36)}_${rseq++}`
    setNodes((nds) =>
      nds.concat({ id: rid, type: 'reroute', position: { x: labelX - 7, y: labelY - 7 }, data: {} }),
    )
    setEdges((eds) => {
      const cur = eds.find((x) => x.id === id)
      if (!cur) return eds
      const rest = eds.filter((x) => x.id !== id)
      return rest.concat(
        { id: `${id}__a`, source: cur.source, sourceHandle: cur.sourceHandle, target: rid, targetHandle: 'in', type: 'houdini' },
        { id: `${id}__b`, source: rid, sourceHandle: 'out', target: cur.target, targetHandle: cur.targetHandle, type: 'houdini' },
      )
    })
  }

  return (
    <>
      <BaseEdge id={id} path={path} style={{ stroke, strokeWidth: selected ? 2.6 : 2 }} />
      <EdgeLabelRenderer>
        <div
          className="nx-edge-dot nodrag nopan"
          title={t('edge.insert', 'Click to insert a reroute point')}
          style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)` }}
          onClick={insertReroute}
        />
      </EdgeLabelRenderer>
    </>
  )
}
