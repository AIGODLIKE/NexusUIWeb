// Only these original Blender drawings are part of the browser simulation.
const icons = [
  "blender", "gizmo", "object_datamode", "orientation_global", "pivot_median", "snap_off",
  "shading_rendered", "shading_solid", "shading_texture", "shading_wire", "unlocked",
  "view_camera", "view_pan", "view_perspective", "view_zoom",
  "tool-select", "tool-move", "tool-rotate", "tool-scale",
];
const originals = {
  "tool-select": "ops.generic.select_box.dat",
  "tool-move": "ops.transform.translate.dat",
  "tool-rotate": "ops.transform.rotate.dat",
  "tool-scale": "ops.transform.resize.dat",
};
export function buildPublicIcons(bytes) {
  const entries = icons.map(name => {
    let svg = bytes("assets/blender-icons/" + name + ".svg").toString("utf8");
    // Retain upstream credits and conversion dates without publishing an internal Git identifier.
    svg = svg.replace(/ in source snapshot [a-f0-9]{40};/, ";");
    if (/<(?:script|foreignObject)\b|\son\w+\s*=|(?:href|src)\s*=\s*["'](?:https?:|\/\/)/i.test(svg))
      throw Error("Unexpected active content in Blender artwork: " + name);
    const original = originals[name];
    if (original) {
      const data = bytes("assets/blender-icons/" + original).toString("base64");
      svg = svg.replace("</svg>", '<metadata data-original="' + original + '" data-encoding="base64">' + data + '</metadata></svg>');
    }
    return [name, "data:image/svg+xml;base64," + Buffer.from(svg).toString("base64")];
  });
  return Object.fromEntries(entries);
}
