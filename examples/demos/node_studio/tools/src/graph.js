import { buildNodeData } from './catalog.js'

let seq = 0

// Create a fresh Houdini node instance at a flow position.
export function makeNode(key, position) {
  return {
    id: `n_${Date.now().toString(36)}_${seq++}`,
    type: 'houdini',
    position,
    data: buildNodeData(key),
  }
}
