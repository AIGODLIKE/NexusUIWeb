import { Handle, Position } from '@xyflow/react'
import { SOCKETS } from './catalog.js'

// Spread N connector dots evenly along a bar edge.
function portLeft(i, n) {
  return `${(100 * (i + 1)) / (n + 1)}%`
}

function ClockIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="#6fbf73" strokeWidth="2.4" strokeLinecap="round">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7.5v5l3 2" />
    </svg>
  )
}

function LockIcon() {
  return (
    <svg width="10" height="11" viewBox="0 0 24 24">
      <rect x="4" y="10.5" width="16" height="10.5" rx="2" fill="#8b93a3" />
      <path d="M8 10.5V7a4 4 0 0 1 8 0v3.5" fill="none" stroke="#8b93a3" strokeWidth="2.2" />
    </svg>
  )
}

export default function HoudiniNode({ data, selected }) {
  return (
    <div className={`nx-node cat-${data.category} ${selected ? 'is-sel' : ''}`}>
      {data.inputs.map((s, i) => (
        <Handle
          key={s.hid}
          id={s.hid}
          type="target"
          position={Position.Top}
          className="nx-port"
          style={{ left: portLeft(i, data.inputs.length), background: SOCKETS[s.type].color }}
        />
      ))}

      <div className="nx-bar">
        <div className="nx-ic" style={{ background: data.accent }} />
      </div>

      {data.outputs.map((s, i) => (
        <Handle
          key={s.hid}
          id={s.hid}
          type="source"
          position={Position.Bottom}
          className="nx-port"
          style={{ left: portLeft(i, data.outputs.length), background: SOCKETS[s.type].color }}
        />
      ))}

      <div className="nx-label">
        <div className="nx-name">{data.label}</div>
        <div className="nx-status">
          <ClockIcon />
          <LockIcon />
        </div>
      </div>
    </div>
  )
}
