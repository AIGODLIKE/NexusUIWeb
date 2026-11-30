"use strict";

// Small, self-contained WebGL renderer for the website's simulated workspace.
const LAB_RENDERER = (() => {
  const sub = (a, b) => a.map((v, i) => v - b[i]);
  const dot = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0);
  const cross = (a, b) => [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ];
  const norm = (a) => {
    const n = Math.hypot(...a) || 1;
    return a.map((v) => v / n);
  };
  const mul = (a, b) =>
    Array.from({ length: 16 }, (_, i) => {
      const r = i % 4,
        c = Math.floor(i / 4);
      return (
        a[r] * b[c * 4] +
        a[r + 4] * b[c * 4 + 1] +
        a[r + 8] * b[c * 4 + 2] +
        a[r + 12] * b[c * 4 + 3]
      );
    });
  const point = (m, p) =>
    [0, 1, 2, 3].map(
      (r) => m[r] * p[0] + m[r + 4] * p[1] + m[r + 8] * p[2] + m[r + 12],
    );
  function model(o) {
    const a = (-(o.rotation || 0) * Math.PI) / 180,
      c = Math.cos(a),
      t = Math.sin(a),
      rx = (-(o.rx || 0) * Math.PI) / 180,
      ry = (-(o.ry || 0) * Math.PI) / 180;
    const cx = Math.cos(rx),
      sx = Math.sin(rx),
      cy = Math.cos(ry),
      sy = Math.sin(ry);
    const m = mul(
      [c, 0, -t, 0, 0, 1, 0, 0, t, 0, c, 0, 0, 0, 0, 1],
      mul(
        [cy, sy, 0, 0, -sy, cy, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
        [1, 0, 0, 0, 0, cx, sx, 0, 0, -sx, cx, 0, 0, 0, 0, 1],
      ),
    );
    const scales = [o.sx ?? 1, o.sy ?? 1, o.sz ?? 1];
    for (let col = 0; col < 3; col++)
      for (let row = 0; row < 3; row++)
        m[col * 4 + row] *= o.scale * scales[col];
    m[12] = o.x || 0;
    m[13] = o.y || 0;
    m[14] = o.z || 0;
    return m;
  }
  function box() {
    const vertices = [],
      normals = [];
    for (let axis = 0; axis < 3; axis++)
      for (const sign of [-1, 1]) {
        const n = [0, 0, 0];
        n[axis] = sign;
        const u = [0, 0, 0];
        u[(axis + 1) % 3] = 1;
        const v = cross(n, u);
        const corners = [
          [-1, -1],
          [1, -1],
          [1, 1],
          [-1, 1],
        ].map(([a, b]) => n.map((x, i) => x + a * u[i] + b * v[i]));
        for (const i of [0, 1, 2, 0, 2, 3]) {
          vertices.push(...corners[i]);
          normals.push(...n);
        }
      }
    return { vertices, normals };
  }
  function surface(fn, rows, cols) {
    const vertices = [],
      normals = [],
      coordinates = [];
    const sample = (u, v) => {
      const p = fn(u, v),
        n = norm(
          cross(
            sub(fn(u + 0.00001, v), fn(u - 0.00001, v)),
            sub(fn(u, v + 0.00001), fn(u, v - 0.00001)),
          ),
        );
      return { p, n, uv: [u * rows, v * cols] };
    };
    for (let i = 0; i < rows; i++)
      for (let j = 0; j < cols; j++) {
        const a = sample(i / rows, j / cols),
          b = sample((i + 1) / rows, j / cols),
          c = sample((i + 1) / rows, (j + 1) / cols),
          d = sample(i / rows, (j + 1) / cols);
        for (const v of [a, b, c, a, c, d]) {
          vertices.push(...v.p);
          normals.push(...v.n);
          coordinates.push(...v.uv);
        }
      }
    return { vertices, normals, coordinates };
  }
  function knot(u, v, thickness = 1, openness = 1, shape = "knot") {
    const t = u * Math.PI * 2,
      p = -v * Math.PI * 2;
    const center = (t) =>
      (shape === "knot"
        ? [
            (2 + 0.6 * Math.cos(3 * t)) * Math.cos(2 * t),
            (2 + 0.6 * Math.cos(3 * t)) * Math.sin(2 * t),
            0.8 * Math.sin(3 * t),
          ]
        : [
            (2.2 + (shape === "wave" ? 0.32 * Math.cos(5 * t) : 0)) *
              Math.cos(t),
            (2.2 + (shape === "wave" ? 0.32 * Math.cos(5 * t) : 0)) *
              Math.sin(t),
            shape === "wave" ? 0.45 * Math.sin(3 * t) : 0,
          ]
      ).map((value) => value * openness);
    const c = center(t),
      tangent = norm(sub(center(t + 0.001), c)),
      n = norm([-tangent[1], tangent[0], 0]),
      b = cross(tangent, n);
    return c.map(
      (x, i) =>
        (x + 0.39 * thickness * (n[i] * Math.cos(p) + b[i] * Math.sin(p))) *
        0.38,
    );
  }
  function sphere(u, v) {
    const a = u * 2 * Math.PI,
      b = 0.00001 + v * (Math.PI - 0.00002);
    return [
      Math.sin(b) * Math.cos(a) * 0.85,
      Math.cos(b) * 0.85,
      Math.sin(b) * Math.sin(a) * 0.85,
    ];
  }
  function rounded(u, v) {
    return sphere(u, v).map(
      (x) => Math.sign(x) * Math.pow(Math.abs(x / 0.85), 0.27) * 0.68,
    );
  }
  const vertex = `attribute vec3 position; attribute vec3 normal; attribute vec2 coordinate; varying vec2 meshCoordinate; uniform mat4 vp; uniform mat4 model; uniform vec2 outlineOffset; varying vec3 world; varying vec3 local; varying vec3 n; void main(){meshCoordinate=coordinate;vec4 p=model*vec4(position,1.);world=p.xyz;local=position;mat3 basis=mat3(model);n=normalize(basis*(normal/max(vec3(dot(basis[0],basis[0]),dot(basis[1],basis[1]),dot(basis[2],basis[2])),vec3(.00000001))));gl_Position=vp*p;gl_Position.xy+=outlineOffset*gl_Position.w;}`;
  const fragment = `#extension GL_OES_standard_derivatives : enable
    precision highp float;
    varying vec3 world; varying vec3 local; varying vec3 n; varying vec2 meshCoordinate;
    uniform float meshGrid; uniform vec3 eye; uniform vec3 color; uniform float kind; uniform float density; uniform float bump; uniform float rough; uniform float lightTheme; uniform float solid;
    float hash(vec3 p){return fract(sin(dot(p,vec3(127.1,311.7,74.7)))*4375.5453);}
    float gridLine(vec2 coordinate,vec2 footprint,float width){
      vec2 distance=abs(fract(coordinate+.5)-.5)/footprint;
      vec2 coverage=1.-smoothstep(vec2(width*.5-.5),vec2(width*.5+.5),distance);
      vec2 resolved=1.-smoothstep(vec2(.08),vec2(.25),footprint);
      return max(coverage.x*resolved.x,coverage.y*resolved.y);
    }
    void main(){
      if(kind < -1.5){gl_FragColor=vec4(color,1.);return;}
      if(kind < -.5){
        // Measure line widths in screen pixels, then fade subpixel grid cells.
        vec2 footprint=max(fwidth(world.xz),vec2(.00001));
        float distanceFade=1.-smoothstep(12.,42.,length(eye-world));
        float fine=gridLine(world.xz*5.,footprint*5.,.8);
        float major=gridLine(world.xz,footprint,1.);
        vec3 bg=mix(vec3(.235),vec3(.66),lightTheme);
        float lines=max(fine*.032,major*.072)*distanceFade;
        bg+=mix(vec3(1.),vec3(-1.),lightTheme)*lines;
        vec2 axes=1.-smoothstep(vec2(.05),vec2(1.05),abs(world.xz)/footprint);
        bg=mix(bg,vec3(.46,.245,.25),axes.y*distanceFade*.72);
        bg=mix(bg,vec3(.34,.44,.22),axes.x*distanceFade*.72);
        gl_FragColor=vec4(bg,1.);return;
      }
      if(solid>.5){vec3 normal=normalize(n);float shade=.48+max(dot(normal,normalize(vec3(-3.,6.,4.))),0.)*.48;gl_FragColor=vec4(color*shade+vec3(.12),1.);return;}
      vec3 base=color; vec3 normal=normalize(n); float grain=0.;
      if(kind>.5 && kind<1.5){grain=sin(local.y*density*110.);normal=normalize(normal+vec3(0.,cos(local.y*density*110.)*bump*.28,0.));base*=.83+.17*grain;}
      if(kind>1.5 && kind<2.5){grain=hash(floor(local*density*130.));normal=normalize(normal+(vec3(grain,hash(local.yzx*93.),hash(local.zxy*78.))-.5)*bump*.65);base*=.83+grain*.22;}
      if(kind>2.5){vec3 q=local*density*75.;grain=sin(q.x)*sin(q.y);normal=normalize(normal+vec3(cos(q.x)*sin(q.y),sin(q.x)*cos(q.y),0.)*bump*.45);base*=.84+.16*grain;}
      vec3 view=normalize(eye-world),key=normalize(vec3(-3.,5.,4.)),fill=normalize(vec3(4.,1.,-2.));
      float diffuse=max(dot(normal,key),0.);float rim=pow(1.-max(dot(normal,view),0.),3.);
      float spec=pow(max(dot(normal,normalize(key+view)),0.),mix(180.,6.,rough));
      float second=pow(max(dot(normal,normalize(fill+view)),0.),mix(95.,3.,rough));
      vec3 result=base*(mix(.22,.46,lightTheme)+diffuse*mix(.72,.55,lightTheme)+max(dot(normal,fill),0.)*.2);
      result+=mix(vec3(.95,.86,.7),base,.3)*spec*(1.-rough*.75)+vec3(.42,.53,.67)*second*.3+base*rim*.13;
      result=pow(result,vec3(.88));
      if(meshGrid>.5){
        // Follow the surface's quad edges, with pixel-sized antialiasing and distance fade.
        vec2 footprint=max(fwidth(meshCoordinate),vec2(.00001));
        float wire=gridLine(meshCoordinate,footprint,.9);
        result=mix(result,result*mix(.25,.38,lightTheme),wire*mix(.72,.6,lightTheme));
      }
      gl_FragColor=vec4(result,1.);
    }`;
  return function create(canvas) {
    const gl = canvas.getContext("webgl", {
      antialias: true,
      alpha: true,
      stencil: true,
    });
    if (!gl) return null;
    const releaseContext = () =>
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    if (!gl.getExtension("OES_standard_derivatives")) {
      releaseContext();
      return null;
    }
    const shaders = [];
    function compile(type, source) {
      const shader = gl.createShader(type);
      if (!shader) return null;
      shaders.push(shader);
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      return gl.getShaderParameter(shader, gl.COMPILE_STATUS) ? shader : null;
    }
    const program = gl.createProgram();
    const vertexShader = compile(gl.VERTEX_SHADER, vertex),
      fragmentShader = compile(gl.FRAGMENT_SHADER, fragment);
    function releaseProgram() {
      shaders.forEach((s) => gl.deleteShader(s));
      if (program) gl.deleteProgram(program);
      releaseContext();
    }
    if (!program || !vertexShader || !fragmentShader) {
      releaseProgram();
      return null;
    }
    gl.attachShader(program, vertexShader);
    gl.attachShader(program, fragmentShader);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      releaseProgram();
      return null;
    }
    const attrs = ["position", "normal", "coordinate"].map((n) =>
      gl.getAttribLocation(program, n),
    );
    const uniforms = Object.fromEntries(
      [
        "vp",
        "model",
        "outlineOffset",
        "eye",
        "color",
        "kind",
        "density",
        "bump",
        "rough",
        "lightTheme",
        "solid",
        "meshGrid",
      ].map((n) => [n, gl.getUniformLocation(program, n)]),
    );
    const buffers = [];
    function upload(data) {
      const b = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, b);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW);
      buffers.push(b);
      return b;
    }
    const geometries = Object.fromEntries(
      Object.entries({
        box: box(),
        knot: surface(knot, 128, 18),
        sphere: surface(sphere, 56, 32),
        cube: surface(rounded, 56, 36),
        floor: {
          vertices: [
            -100, 0, 100, 100, 0, 100, 100, 0, -100, -100, 0, 100, 100, 0, -100,
            -100, 0, -100,
          ],
          normals: Array(6).fill([0, 1, 0]).flat(),
        },
      }).map(([key, g]) => [
        key,
        {
          ...g,
          dimensions: [0, 1, 2].map((axis) => {
            let min = Infinity,
              max = -Infinity;
            for (let i = axis; i < g.vertices.length; i += 3) {
              min = Math.min(min, g.vertices[i]);
              max = Math.max(max, g.vertices[i]);
            }
            return max - min;
          }),
          buffers: [upload(g.vertices), upload(g.normals)],
          coordinateBuffer: g.coordinates ? upload(g.coordinates) : null,
        },
      ]),
    );
    let vp,
      viewEye,
      viewRight,
      viewUp,
      viewBack,
      objects = [],
      camera = { yaw: 0.2, pitch: 0.28, distance: 7.5, target: [0, 0.2, 0] },
      disposed = false,
      sculptSignature = "";
    function prepareSculpt(sculpt) {
      if (disposed || gl.isContextLost()) return;
      if (sculpt) {
        const signature = `${sculpt.form}:${sculpt.thickness}:${sculpt.openness}`;
        if (signature !== sculptSignature) {
          const data = surface(
            (u, v) =>
              knot(u, v, sculpt.thickness, sculpt.openness, sculpt.form),
            128,
            18,
          );
          const geometry = geometries.knot;
          geometry.vertices = data.vertices;
          geometry.normals = data.normals;
          [data.vertices, data.normals].forEach((values, index) => {
            gl.bindBuffer(gl.ARRAY_BUFFER, geometry.buffers[index]);
            gl.bufferData(
              gl.ARRAY_BUFFER,
              new Float32Array(values),
              gl.DYNAMIC_DRAW,
            );
          });
          geometry.dimensions = [0, 1, 2].map((axis) => {
            let min = Infinity,
              max = -Infinity;
            for (let i = axis; i < data.vertices.length; i += 3) {
              min = Math.min(min, data.vertices[i]);
              max = Math.max(max, data.vertices[i]);
            }
            return max - min;
          });
          sculptSignature = signature;
        }
      }
    }
    function render(items, selected, theme, solid = false) {
      if (disposed || gl.isContextLost()) return;
      prepareSculpt(items.find((o) => o.id === "floating"));
      objects = items;
      const w = canvas.clientWidth,
        h = canvas.clientHeight;
      if (!w || !h) return;
      const dpr = Math.min(devicePixelRatio || 1, 1.75);
      if (
        canvas.width !== Math.round(w * dpr) ||
        canvas.height !== Math.round(h * dpr)
      ) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.clearColor(0, 0, 0, 0);
      gl.stencilMask(0xff);
      gl.clearStencil(0);
      gl.clear(
        gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT | gl.STENCIL_BUFFER_BIT,
      );
      gl.enable(gl.DEPTH_TEST);
      gl.useProgram(program);
      const eye = [
        Math.sin(camera.yaw) * Math.cos(camera.pitch) * camera.distance,
        Math.sin(camera.pitch) * camera.distance,
        Math.cos(camera.yaw) * Math.cos(camera.pitch) * camera.distance,
      ].map((v, i) => v + camera.target[i]);
      const z = norm(sub(eye, camera.target)),
        x = norm(cross([0, 1, 0], z)),
        y = cross(z, x);
      viewEye = eye;
      viewRight = x;
      viewUp = y;
      viewBack = z;
      const view = [
        x[0],
        y[0],
        z[0],
        0,
        x[1],
        y[1],
        z[1],
        0,
        x[2],
        y[2],
        z[2],
        0,
        -dot(x, eye),
        -dot(y, eye),
        -dot(z, eye),
        1,
      ];
      const f = 1 / Math.tan(0.55 / 2);
      vp = mul(
        [f / (w / h), 0, 0, 0, 0, f, 0, 0, 0, 0, -1.002, -1, 0, 0, -0.2002, 0],
        view,
      );
      gl.uniformMatrix4fv(uniforms.vp, false, vp);
      gl.uniform3fv(uniforms.eye, eye);
      gl.uniform1f(uniforms.lightTheme, theme === "light" ? 1 : 0);
      gl.uniform1f(uniforms.solid, solid ? 1 : 0);
      function draw(o, outline = false) {
        const g = geometries[o.mesh];
        g.buffers.forEach((b, i) => {
          gl.bindBuffer(gl.ARRAY_BUFFER, b);
          gl.enableVertexAttribArray(attrs[i]);
          gl.vertexAttribPointer(attrs[i], 3, gl.FLOAT, false, 0, 0);
        });
        if (g.coordinateBuffer) {
          gl.bindBuffer(gl.ARRAY_BUFFER, g.coordinateBuffer);
          gl.enableVertexAttribArray(attrs[2]);
          gl.vertexAttribPointer(attrs[2], 2, gl.FLOAT, false, 0, 0);
        } else {
          gl.disableVertexAttribArray(attrs[2]);
          gl.vertexAttrib2f(attrs[2], 0, 0);
        }
        gl.uniform1f(
          uniforms.meshGrid,
          o.mesh === "knot" && o.grid !== false ? 1 : 0,
        );
        gl.uniformMatrix4fv(uniforms.model, false, model(o));
        gl.uniform3fv(uniforms.color, outline ? [1, 0.43, 0.12] : o.color);
        gl.uniform1f(uniforms.kind, outline ? -2 : o.kind || 0);
        gl.uniform1f(uniforms.density, o.density || 1);
        gl.uniform1f(uniforms.bump, o.bump ?? 0.4);
        gl.uniform1f(uniforms.rough, o.rough ?? 0.42);
        gl.drawArrays(gl.TRIANGLES, 0, g.vertices.length / 3);
      }
      gl.uniform2f(uniforms.outlineOffset, 0, 0);
      gl.depthMask(false);
      draw({
        mesh: "floor",
        rotation: 0,
        scale: 1,
        x: 0,
        kind: -1,
        color: [0, 0, 0],
      });
      gl.depthMask(true);
      // Mark only visible selected pixels; foreground objects clear their covered pixels.
      gl.enable(gl.STENCIL_TEST);
      gl.stencilOp(gl.KEEP, gl.KEEP, gl.REPLACE);
      for (const o of items) {
        gl.stencilFunc(gl.ALWAYS, o.id === selected ? 1 : 0, 0xff);
        draw(o);
      }
      const selectedObject = items.find((o) => o.id === selected);
      if (selectedObject) {
        gl.stencilMask(0);
        gl.stencilFunc(gl.NOTEQUAL, 1, 0xff);
        gl.stencilOp(gl.KEEP, gl.KEEP, gl.KEEP);
        gl.depthMask(false);
        const bounds = canvas.getBoundingClientRect();
        // A one-screen-pixel silhouette stays fine at every object scale and camera distance.
        for (let i = 0; i < 8; i++) {
          const angle = (i * Math.PI) / 4;
          gl.uniform2f(
            uniforms.outlineOffset,
            (Math.cos(angle) * 2) / bounds.width,
            (Math.sin(angle) * 2) / bounds.height,
          );
          draw(selectedObject, true);
        }
        gl.depthMask(true);
        gl.stencilMask(0xff);
        gl.uniform2f(uniforms.outlineOffset, 0, 0);
      }
      gl.disable(gl.STENCIL_TEST);
    }
    function pick(px, py) {
      if (!vp) return null;
      const tx =
        ((((px / canvas.clientWidth) * 2 - 1) * canvas.clientWidth) /
          canvas.clientHeight) *
        Math.tan(0.55 / 2);
      const ty = (1 - (py / canvas.clientHeight) * 2) * Math.tan(0.55 / 2);
      const ray = norm(
        viewBack.map((v, i) => -v + viewRight[i] * tx + viewUp[i] * ty),
      );
      let hit = null,
        nearest = Infinity;
      for (const o of objects) {
        const m = model(o),
          vertices = geometries[o.mesh].vertices;
        for (let i = 0; i < vertices.length; i += 9) {
          const [a, b, c] = [0, 3, 6].map((k) =>
            point(m, vertices.slice(i + k, i + k + 3)).slice(0, 3),
          );
          const ab = sub(b, a),
            ac = sub(c, a),
            p = cross(ray, ac),
            det = dot(ab, p);
          if (Math.abs(det) < 1e-9) continue;
          const t = sub(viewEye, a),
            u = dot(t, p) / det;
          if (u < 0 || u > 1) continue;
          const q = cross(t, ab),
            v = dot(ray, q) / det;
          if (v < 0 || u + v > 1) continue;
          const distance = dot(ac, q) / det,
            depth = -distance * dot(ray, viewBack);
          if (depth >= 0.1 && depth <= 100 && distance < nearest) {
            nearest = distance;
            hit = o.id;
          }
        }
      }
      return hit;
    }
    return {
      render,
      pick,
      camera,
      project(p) {
        if (!vp) return [0, 0];
        const v = point(vp, p);
        if (v[3] <= 0 || Math.abs(v[2]) > v[3]) return null;
        return [
          ((v[0] / v[3] + 1) * canvas.clientWidth) / 2,
          ((1 - v[1] / v[3]) * canvas.clientHeight) / 2,
        ];
      },
      dimensions(o) {
        if (o.id === "floating") prepareSculpt(o);
        const d = geometries[o.mesh].dimensions;
        return [d[0] * (o.sx ?? 1), d[2] * (o.sz ?? 1), d[1] * (o.sy ?? 1)].map(
          (v) => Math.abs(v * o.scale),
        );
      },
      dispose() {
        disposed = true;
        buffers.forEach((b) => gl.deleteBuffer(b));
        releaseProgram();
      },
    };
  };
})();
