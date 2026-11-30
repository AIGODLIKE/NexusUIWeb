import { buildNodeData } from './catalog.js'

// Pre-placed nodes so the demo has content the moment it opens.
// Three primitives converge into a 3-input join to show multiple wires.
function n(id, key, x, y) {
  return { id, type: 'houdini', position: { x, y }, data: buildNodeData(key) }
}

function e(source, sourceHandle, target, targetHandle) {
  return {
    id: `e_${source}_${target}_${targetHandle}`,
    source,
    sourceHandle,
    target,
    targetHandle,
    type: 'houdini',
  }
}

export const initialNodes = [
  n('cube', 'cube', 40, 40),
  n('sphere', 'uv_sphere', 340, 40),
  n('cyl', 'cylinder', 640, 40),
  n('join', 'join', 340, 250),
  n('sub', 'subdivide', 340, 400),
  n('mat', 'set_material', 340, 550),
  n('out', 'group_output', 340, 700),
]

export const initialEdges = [
  e('cube', 'src:geometry:0', 'join', 'tgt:geometry:0'),
  e('sphere', 'src:geometry:0', 'join', 'tgt:geometry:1'),
  e('cyl', 'src:geometry:0', 'join', 'tgt:geometry:2'),
  e('join', 'src:geometry:0', 'sub', 'tgt:geometry:0'),
  e('sub', 'src:geometry:0', 'mat', 'tgt:geometry:0'),
  e('mat', 'src:geometry:0', 'out', 'tgt:geometry:0'),
]
