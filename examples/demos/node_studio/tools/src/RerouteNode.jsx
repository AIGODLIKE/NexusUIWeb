import { Handle, Position } from '@xyflow/react'

// A tiny pass-through dot, created from a wire's midpoint circle.
// Dragging it bends the wire, so connections can run at different angles.
export default function RerouteNode({ selected }) {
  return (
    <div className={`nx-reroute ${selected ? 'is-sel' : ''}`}>
      <Handle type="target" id="in" position={Position.Top} className="nx-reroute-h" />
      <Handle type="source" id="out" position={Position.Bottom} className="nx-reroute-h" />
    </div>
  )
}
