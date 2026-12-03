"use strict";

const SITE_VIEWPORT_CONTROLS = {
  mount({
    section,
    canvas,
    renderer,
    getMode,
    active,
    select,
    sync,
    draw,
    feedback,
    interacted,
    signal,
  }) {
    const q = (selector) => section.querySelector(selector);
    const all = (selector) => [...section.querySelectorAll(selector)];
    const on = (node, type, callback) =>
      node.addEventListener(type, callback, { signal });
    let viewTool = "select";
    const toolInfo = {
      select: [SITE_I18N.text("选择"), "tool-select", SITE_I18N.text("点击选择场景中的物体。")],
      move: [SITE_I18N.text("移动"), "tool-move", SITE_I18N.text("按住左键拖动，调整当前物体的位置。")],
      rotate: [SITE_I18N.text("旋转"), "tool-rotate", SITE_I18N.text("按住左键左右拖动，旋转当前物体。")],
      scale: [SITE_I18N.text("缩放"), "tool-scale", SITE_I18N.text("按住左键左右拖动，调整当前物体的大小。")],
      orbit: [SITE_I18N.text("环绕观察"), "view_perspective", SITE_I18N.text("在视图中拖动，围绕场景观察。")],
    };
    all("[data-view-tool]").forEach((button) =>
      on(button, "click", () => {
        viewTool = button.dataset.viewTool;
        const [title, icon, help] = toolInfo[viewTool];
        q("[data-active-tool-icon]").src = `assets/blender-icons/${icon}.svg`;
        q("[data-active-tool-title]").textContent = title;
        q("[data-active-tool-help]").textContent = help;
        all("[data-view-tool]").forEach((b) =>
          b.setAttribute("aria-pressed", String(b === button)),
        );
        feedback(
          ["move", "rotate", "scale"].includes(viewTool)
            ? SITE_I18N.text("在视图中拖动，调整当前物体；右侧数值会同步。")
            : SITE_I18N.text("左键选择物体，中键拖动旋转视角。"),
        );
      }),
    );
    let orbit = null;
    function ownsPointer(event) {
      return orbit && event.pointerId === orbit.pointerId;
    }
    function endGesture(cancel = false) {
      if (!orbit) return;
      if (cancel) {
        if (orbit.action === "transform")
          Object.assign(active(), orbit.original);
        else {
          renderer.camera.yaw = orbit.yaw;
          renderer.camera.pitch = orbit.pitch;
          renderer.camera.distance = orbit.distance;
          renderer.camera.target = [...orbit.target];
        }
        sync();
      }
      const pointerId = orbit.pointerId;
      orbit = null;
      canvas.style.cursor = "";
      if (canvas.hasPointerCapture(pointerId))
        canvas.releasePointerCapture(pointerId);
    }
    on(canvas, "pointerdown", (e) => {
      if (orbit || ![0, 1].includes(e.button)) return;
      e.preventDefault();
      canvas.focus({ preventScroll: true });
      const action =
        e.button === 1
          ? e.shiftKey
            ? "pan"
            : e.ctrlKey
              ? "zoom"
              : "orbit"
          : viewTool === "orbit"
            ? "orbit"
            : getMode() === "scene" &&
                ["move", "rotate", "scale"].includes(viewTool)
              ? "transform"
              : "select";
      orbit = {
        action,
        button: e.button,
        pointerId: e.pointerId,
        pointerType: e.pointerType,
        x: e.clientX,
        y: e.clientY,
        yaw: renderer.camera.yaw,
        pitch: renderer.camera.pitch,
        distance: renderer.camera.distance,
        target: [...renderer.camera.target],
        moved: false,
        original: { ...active() },
      };
      canvas.setPointerCapture(e.pointerId);
      canvas.style.cursor =
        action === "select"
          ? "default"
          : action === "zoom"
            ? "ns-resize"
            : "grabbing";
    });
    on(canvas, "pointermove", (e) => {
      if (!ownsPointer(e)) return;
      const dx = e.clientX - orbit.x,
        dy = e.clientY - orbit.y;
      if (Math.hypot(dx, dy) > 4) orbit.moved = true;
      if (!orbit.moved) return;
      if (orbit.action === "transform") {
        const o = active();
        if (viewTool === "move") {
          const step =
            (2 * orbit.distance * Math.tan(0.55 / 2)) /
            canvas.getBoundingClientRect().height;
          const right = [Math.cos(orbit.yaw), 0, -Math.sin(orbit.yaw)],
            up = [
              -Math.sin(orbit.yaw) * Math.sin(orbit.pitch),
              Math.cos(orbit.pitch),
              -Math.cos(orbit.yaw) * Math.sin(orbit.pitch),
            ];
          ["x", "y", "z"].forEach(
            (key, i) =>
              (o[key] =
                orbit.original[key] + (dx * right[i] - dy * up[i]) * step),
          );
        }
        if (viewTool === "rotate")
          o.rotation = orbit.original.rotation + dx * 0.5;
        if (viewTool === "scale")
          o.scale = Math.max(
            0.2,
            Math.min(3, orbit.original.scale + dx * 0.005),
          );
        sync();
        return;
      }
      if (orbit.action === "orbit") {
        renderer.camera.yaw = orbit.yaw - dx * 0.008;
        renderer.camera.pitch = Math.max(
          -Math.PI / 2 + 0.01,
          Math.min(Math.PI / 2 - 0.01, orbit.pitch + dy * 0.006),
        );
      }
      if (orbit.action === "pan") {
        const step =
          (2 * orbit.distance * Math.tan(0.55 / 2)) /
          canvas.getBoundingClientRect().height;
        const right = [Math.cos(orbit.yaw), 0, -Math.sin(orbit.yaw)];
        const up = [
          -Math.sin(orbit.yaw) * Math.sin(orbit.pitch),
          Math.cos(orbit.pitch),
          -Math.cos(orbit.yaw) * Math.sin(orbit.pitch),
        ];
        renderer.camera.target = orbit.target.map(
          (v, i) => v + (-dx * right[i] + dy * up[i]) * step,
        );
      }
      if (orbit.action === "zoom")
        renderer.camera.distance = Math.max(
          3,
          Math.min(24, orbit.distance * Math.exp(-dy * 0.008)),
        );
      draw();
    });
    on(canvas, "pointerup", (e) => {
      if (!ownsPointer(e) || e.button !== orbit.button) return;
      if (orbit.action === "select" && !orbit.moved && getMode() === "scene") {
        const r = canvas.getBoundingClientRect(),
          id = renderer.pick(
            ((e.clientX - r.left) * canvas.clientWidth) / r.width,
            ((e.clientY - r.top) * canvas.clientHeight) / r.height,
          );
        if (id) {
          select(id);
          feedback(SITE_I18N.template`已选中物体：${id === "knot" ? SITE_I18N.text("立方体") : SITE_I18N.text("圆球")}。`);
          sync();
        }
      }
      endGesture();
    });
    on(canvas, "pointercancel", (e) => {
      if (ownsPointer(e)) endGesture(true);
    });
    on(canvas, "lostpointercapture", (e) => {
      if (ownsPointer(e)) endGesture();
    });
    on(canvas, "contextmenu", (e) => {
      e.preventDefault();
      if (ownsPointer(e) || (e.pointerId == null && orbit?.pointerType === "mouse")) endGesture(true);
    });
    on(canvas, "auxclick", (e) => {
      if (e.button === 1) e.preventDefault();
    });
    on(canvas, "mousedown", (e) => {
      if (e.button === 1) e.preventDefault();
      if (e.button === 2 && orbit?.pointerType === "mouse") endGesture(true);
    });
    on(window, "blur", () => endGesture(true));
    q(".lab-workspace").addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        const delta =
          e.deltaY *
          (e.deltaMode === 1
            ? 16
            : e.deltaMode === 2
              ? canvas.clientHeight
              : 1);
        renderer.camera.distance = Math.max(
          3,
          Math.min(
            24,
            renderer.camera.distance *
              Math.exp(Math.max(-240, Math.min(240, delta)) * 0.0015),
          ),
        );
        interacted();
        draw();
      },
      { passive: false, signal },
    );
    on(canvas, "keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        endGesture(true);
        return;
      }
      if (
        ![
          "ArrowLeft",
          "ArrowRight",
          "ArrowUp",
          "ArrowDown",
          "+",
          "-",
          "=",
        ].includes(e.key)
      )
        return;
      e.preventDefault();
      if (e.key === "ArrowLeft") renderer.camera.yaw -= 0.12;
      if (e.key === "ArrowRight") renderer.camera.yaw += 0.12;
      if (e.key === "ArrowUp")
        renderer.camera.pitch = Math.min(
          Math.PI / 2 - 0.01,
          renderer.camera.pitch + 0.1,
        );
      if (e.key === "ArrowDown")
        renderer.camera.pitch = Math.max(
          -Math.PI / 2 + 0.01,
          renderer.camera.pitch - 0.1,
        );
      if (["+", "-", "="].includes(e.key))
        renderer.camera.distance = Math.max(
          3,
          Math.min(24, renderer.camera.distance + (e.key === "-" ? 0.5 : -0.5)),
        );
      draw();
    });
  },
};
