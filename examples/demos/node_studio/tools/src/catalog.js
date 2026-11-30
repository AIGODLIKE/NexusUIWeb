// Socket types (Blender-ish colors), node categories, and the node catalog.
// Everything a node shows is data-driven from here.

import { t } from './i18n.js'

export const SOCKETS = {
  geometry: { color: '#00c9a7', label: 'Geometry' },
  vector: { color: '#6c6cd6', label: 'Vector' },
  float: { color: '#a6a6a6', label: 'Float' },
  int: { color: '#3aa856', label: 'Integer' },
  bool: { color: '#cc6aa8', label: 'Boolean' },
  color: { color: '#d0c93f', label: 'Color' },
  any: { color: '#c0c0c0', label: 'Any' },
}

export const CATEGORY = {
  input: { color: '#4a78c4', label: 'Input' },
  primitive: { color: '#2f9e8f', label: 'Mesh Primitives' },
  geometry: { color: '#7a5cc4', label: 'Geometry Operations' },
  instance: { color: '#d08636', label: 'Instances' },
  utility: { color: '#5b7a99', label: 'Utilities' },
  material: { color: '#c45a7a', label: 'Material' },
  output: { color: '#2f9e6f', label: 'Output' },
}

// key -> { label, category, icon, in:[socketType...], out:[socketType...] }
export const NODES = {
  group_input: { label: 'Group Input', category: 'input', icon: '▸', in: [], out: ['geometry'] },
  value: { label: 'Value', category: 'input', icon: '#', in: [], out: ['float'] },
  vector: { label: 'Vector', category: 'input', icon: '⋮', in: [], out: ['vector'] },
  color: { label: 'Color', category: 'input', icon: '◆', in: [], out: ['color'] },

  cube: { label: 'Cube', category: 'primitive', icon: '▢', in: ['vector'], out: ['geometry'] },
  uv_sphere: { label: 'UV Sphere', category: 'primitive', icon: '◯', in: ['float'], out: ['geometry'] },
  grid: { label: 'Grid', category: 'primitive', icon: '▦', in: ['float', 'float'], out: ['geometry'] },
  cylinder: { label: 'Cylinder', category: 'primitive', icon: '⬭', in: ['float'], out: ['geometry'] },
  cone: { label: 'Cone', category: 'primitive', icon: '△', in: ['float'], out: ['geometry'] },
  ico_sphere: { label: 'Ico Sphere', category: 'primitive', icon: '⬡', in: ['float'], out: ['geometry'] },

  transform: { label: 'Transform Geometry', category: 'geometry', icon: '✦', in: ['geometry', 'vector'], out: ['geometry'] },
  set_position: { label: 'Set Position', category: 'geometry', icon: '⇲', in: ['geometry', 'vector'], out: ['geometry'] },
  extrude: { label: 'Extrude Mesh', category: 'geometry', icon: '⇪', in: ['geometry', 'float'], out: ['geometry'] },
  subdivide: { label: 'Subdivision Surface', category: 'geometry', icon: '⊞', in: ['geometry', 'int'], out: ['geometry'] },
  join: { label: 'Join Geometry', category: 'geometry', icon: '⋈', in: ['geometry', 'geometry', 'geometry'], out: ['geometry'] },
  merge: { label: 'Merge by Distance', category: 'geometry', icon: '⤳', in: ['geometry', 'float'], out: ['geometry'] },
  bounding_box: { label: 'Bounding Box', category: 'geometry', icon: '▧', in: ['geometry'], out: ['geometry'] },

  instance_pts: { label: 'Instance on Points', category: 'instance', icon: '⁂', in: ['geometry', 'geometry'], out: ['geometry'] },
  realize: { label: 'Realize Instances', category: 'instance', icon: '❖', in: ['geometry'], out: ['geometry'] },

  math: { label: 'Math', category: 'utility', icon: '∑', in: ['float', 'float'], out: ['float'] },
  combine_xyz: { label: 'Combine XYZ', category: 'utility', icon: '⊕', in: ['float', 'float', 'float'], out: ['vector'] },
  separate_xyz: { label: 'Separate XYZ', category: 'utility', icon: '⊗', in: ['vector'], out: ['float', 'float', 'float'] },

  set_material: { label: 'Set Material', category: 'material', icon: '●', in: ['geometry'], out: ['geometry'] },

  group_output: { label: 'Group Output', category: 'output', icon: '◂', in: ['geometry'], out: [] },
}

// Order shown in the add-node menu, grouped by category.
export const MENU_GROUPS = [
  { key: 'input', items: ['group_input', 'value', 'vector', 'color'] },
  { key: 'primitive', items: ['cube', 'uv_sphere', 'grid', 'cylinder', 'cone', 'ico_sphere'] },
  { key: 'geometry', items: ['transform', 'set_position', 'extrude', 'subdivide', 'join', 'merge', 'bounding_box'] },
  { key: 'instance', items: ['instance_pts', 'realize'] },
  { key: 'utility', items: ['math', 'combine_xyz', 'separate_xyz'] },
  { key: 'material', items: ['set_material'] },
  { key: 'output', items: ['group_output'] },
]

// Handle id encodes the socket type so connection validation can read it back.
// tgt:<type>:<index> for inputs, src:<type>:<index> for outputs.
export function parseSocketType(handleId) {
  if (!handleId) return 'any'
  if (handleId.startsWith('src:') || handleId.startsWith('tgt:')) return handleId.split(':')[1]
  return 'any'
}

// Houdini tints the wires (not the sockets) by data type.
export const WIRE_COLORS = {
  geometry: '#5b9bd5',
  vector: '#8a7ad6',
  float: '#9aa3af',
  int: '#5fa86a',
  bool: '#cc6aa8',
  color: '#d0c93f',
  any: '#8b93a3',
}

export function wireColor(handleId) {
  return WIRE_COLORS[parseSocketType(handleId)] || WIRE_COLORS.any
}

export function buildNodeData(key) {
  const def = NODES[key]
  return {
    key,
    label: t(`node.${key}`, def.label),
    category: def.category,
    accent: CATEGORY[def.category].color,
    icon: def.icon,
    inputs: def.in.map((t, i) => ({ hid: `tgt:${t}:${i}`, type: t })),
    outputs: def.out.map((t, i) => ({ hid: `src:${t}:${i}`, type: t })),
  }
}
