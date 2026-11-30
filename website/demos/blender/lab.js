"use strict";

const SITE_LAB = {
  mount(root) {
    const section = root.querySelector(".play-section"),
      q = (s) => section.querySelector(s),
      all = (s) => [...section.querySelectorAll(s)];
    const abort = new AbortController(),
      on = (el, event, fn) =>
        el.addEventListener(event, fn, { signal: abort.signal });
    const fit = q(".lab-fit"),
      spread = q(".lab-spread");
    function fitSpread() {
      const width = Math.max(1060, fit.clientWidth),
        scale = fit.clientWidth / width;
      spread.style.width = `${width}px`;
      spread.style.transform = `scale(${scale})`;
      fit.style.height = `${spread.offsetHeight * scale}px`;
    }
    const fitting = new ResizeObserver(fitSpread);
    fitting.observe(fit);
    fitting.observe(spread);
    fitSpread();
    const canvas = q("#lab-canvas"),
      renderer = LAB_RENDERER(canvas);
    if (!renderer) {
      q(".lab-gl-error").hidden = false;
      all("input,button").forEach((e) => (e.disabled = true));
      return () => {
        abort.abort();
        fitting.disconnect();
      };
    }
    const objects = [
      {
        id: "knot",
        mesh: "box",
        x: 0,
        y: 0,
        z: 0,
        rx: 0,
        ry: 0,
        sx: 1,
        sy: 1,
        sz: 1,
        scale: 1,
        rotation: 0,
        color: [0.57, 0.57, 0.57],
        colorIndex: null,
      },
      {
        id: "sphere",
        mesh: "sphere",
        x: 2.7,
        y: 0,
        z: -1.3,
        rx: 0,
        ry: 0,
        sx: 1,
        sy: 1,
        sz: 1,
        scale: 0.7,
        rotation: 0,
        color: [0.64, 0.63, 0.58],
        colorIndex: null,
      },
    ];
    let mode = spread.dataset.mode,
      selected = "knot",
      compare = false;
    let material = { kind: 1, density: 1, bump: 0.45, rough: 0.35 },
      applied = null,
      shape = "sphere",
      raf = 0;
    let idle = true,
      visible = false,
      spinFrame = 0,
      lastSpin = 0;
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const palette = [];
    const sceneColors = [0, 1, 4];
    const refreshPalette = () => {
      const theme = getComputedStyle(document.documentElement);
      palette.splice(
        0,
        palette.length,
        ...SITE_FLOATING.colors.map(([color]) =>
          theme
            .getPropertyValue(`--model-${color}`)
            .trim()
            .split(/\s+/)
            .map((v) => Number(v) / 255),
        ),
      );
    };
    refreshPalette();
    const floatingObject = {
      ...objects[0],
      id: "floating",
      mesh: "knot",
      x: 0.25,
      y: 0.45,
      scale: 1.12,
      form: "knot",
      thickness: 1,
      openness: 1,
      grid: true,
      color: palette[0],
      colorIndex: 0,
    };
    const floatingTools = SITE_FLOATING.mount(
      section,
      floatingObject,
      palette,
      renderer,
      sync,
      feedback,
      abort.signal,
    );
    const previewObject = {
      ...objects[0],
      id: "preview",
      mesh: "sphere",
      x: 0.1,
      y: 0.1,
      scale: 1.35,
    };
    const texturePalette = {
      1: [0.57, 0.61, 0.64],
      2: [0.74, 0.39, 0.23],
      3: [0.62, 0.55, 0.39],
    };
    const active = () =>
      mode === "floating"
        ? floatingObject
        : mode === "material"
          ? previewObject
          : objects.find((o) => o.id === selected);
    let axisPose = "";
    function syncAxis() {
      const { yaw, pitch } = renderer.camera;
      const pose = `${yaw}:${pitch}`;
      if (pose === axisPose) return;
      axisPose = pose;
      const right = [Math.cos(yaw), 0, -Math.sin(yaw)],
        up = [
          -Math.sin(yaw) * Math.sin(pitch),
          Math.cos(pitch),
          -Math.cos(yaw) * Math.sin(pitch),
        ],
        back = [
          Math.sin(yaw) * Math.cos(pitch),
          Math.sin(pitch),
          Math.cos(yaw) * Math.cos(pitch),
        ];
      const axes = [
        ["X", 0, "#e34e64"],
        ["Y", 2, "#83b82a"],
        ["Z", 1, "#3287d5"],
      ].flatMap(([label, i, color]) =>
        [1, -1].map((sign) => ({
          label: sign > 0 ? label : "",
          x: 45 + right[i] * sign * 29,
          y: 45 - up[i] * sign * 29,
          depth: back[i] * sign,
          color,
        })),
      );
      q(".lab-axis svg").innerHTML = axes
        .sort((a, b) => a.depth - b.depth)
        .map(
          (a) =>
            `<g><path d="M45 45L${a.x} ${a.y}" stroke="${a.color}" opacity=".6"/><circle cx="${a.x}" cy="${a.y}" r="${a.label ? 9 : 7}" fill="${a.label ? a.color : "var(--bl-bg)"}" stroke="${a.color}" stroke-width="1.5"/>${a.label ? `<text x="${a.x}" y="${a.y + 4}" fill="#18232c" text-anchor="middle" font-size="11" font-weight="bold">${a.label}</text>` : ""}</g>`,
        )
        .join("");
    }
    function paint() {
      raf = 0;
      if (document.hidden) return;
      let items = objects;
      if (mode === "floating") items = [floatingObject];
      if (mode === "material")
        items = [
          {
            ...previewObject,
            mesh: shape,
            color: compare ? [0.57, 0.61, 0.64] : texturePalette[material.kind],
            ...(compare ? { kind: 0, rough: 0.35 } : material),
          },
          {
            id: "result",
            mesh: "cube",
            x: 2.1,
            y: -0.4,
            scale: 0.65,
            rotation: 25,
            color: applied ? texturePalette[applied.kind] : [0.43, 0.43, 0.4],
            ...(applied || { kind: 0 }),
          },
        ];
      renderer.render(
        items,
        mode === "scene" ? selected : null,
        document.documentElement.dataset.theme,
        mode === "scene",
      );
      const cursor = renderer.project([0, 0, 0]);
      q(".lab-cursor").hidden = !cursor;
      if (cursor) {
        q(".lab-cursor").style.left = `${cursor[0]}px`;
        q(".lab-cursor").style.top = `${cursor[1]}px`;
      }
      syncAxis();
    }
    const draw = () => {
      if (!raf) raf = requestAnimationFrame(paint);
    };
    function feedback(text) {
      q(".lab-feedback").textContent = text;
    }
    const rangeBounds = new Map(
      all("[data-field]").map((input) => [
        input,
        [Number(input.min), Number(input.max)],
      ]),
    );
    function sync() {
      const o = active();
      all("[data-native-field]").forEach((input) => {
        if (document.activeElement !== input)
          input.value = Number(
            (
              (o[input.dataset.nativeField] ?? 0) *
              (["sx", "sy", "sz"].includes(input.dataset.nativeField)
                ? o.scale
                : 1)
            ).toFixed(3),
          );
      });
      const dimensions = renderer.dimensions(o);
      all("[data-dimension]").forEach(
        (out) =>
          (out.textContent = `${dimensions[Number(out.dataset.dimension)].toFixed(2)} m`),
      );
      all("[data-field]").forEach((input) => {
        const value = ["x", "rotation", "scale"].includes(input.dataset.field)
          ? o[input.dataset.field]
          : material[input.dataset.field];
        const [min, max] = rangeBounds.get(input);
        input.min = Math.min(min, value);
        input.max = Math.max(max, value);
        input.value = value;
      });
      all("[data-readout]").forEach((out) => {
        const key = out.dataset.readout,
          val = ["x", "rotation", "scale"].includes(key)
            ? o[key]
            : material[key];
        out.textContent =
          key === "rotation"
            ? `${Math.round(val)}°`
            : key === "scale"
              ? `${val.toFixed(2)}×`
              : val.toFixed(2);
      });
      all("[data-active-name]").forEach(
        (e) => (e.textContent = o.id === "knot" ? SITE_I18N.text("立方体") : SITE_I18N.text("圆球")),
      );
      all("[data-object]").forEach((e) =>
        e.setAttribute("aria-pressed", String(e.dataset.object === selected)),
      );
      all("[data-color]").forEach((e) =>
        e.setAttribute(
          "aria-pressed",
          String(Number(e.dataset.color) === o.colorIndex),
        ),
      );
      draw();
    }
    all("[data-native-field]").forEach((input) =>
      on(input, "input", () => {
        if (input.value === "" || input.validity.badInput) return;
        const value = Number(input.value),
          key = input.dataset.nativeField;
        if (!Number.isFinite(value)) return;
        active()[key] = ["sx", "sy", "sz"].includes(key)
          ? value / active().scale
          : value;
        feedback(SITE_I18N.text("变换已更新，网页工具与场景保持同步。"));
        sync();
      }),
    );
    all("[data-native-field]").forEach((input) => on(input, "blur", sync));
    all("[data-field]").forEach((input) =>
      on(input, "input", () => {
        const key = input.dataset.field;
        if (["x", "rotation", "scale"].includes(key)) {
          active()[key] = Number(input.value);
          feedback(
            mode === "scene"
              ? SITE_I18N.text("网页工具与场景参数已同步。")
              : SITE_I18N.text("作品角度已更新。"),
          );
        } else {
          material[key] = Number(input.value);
          setCompare(false);
          feedback(SITE_I18N.text("预览已更新。应用后，右侧演示物体才会改变。"));
        }
        sync();
      }),
    );
    all("[data-object]").forEach((button) =>
      on(button, "click", () => {
        selected = button.dataset.object;
        if (mode !== "scene") setMode("scene");
        feedback(
          SITE_I18N.template`已选中物体：${selected === "knot" ? SITE_I18N.text("立方体") : SITE_I18N.text("圆球")}，网页工具与场景同步。`,
        );
        sync();
      }),
    );
    all("[data-color]").forEach((button) =>
      on(button, "click", () => {
        const i = Number(button.dataset.color);
        active().color = palette[sceneColors[i]];
        active().colorIndex = i;
        feedback(SITE_I18N.text("表面颜色已更新。"));
        sync();
      }),
    );
    all("[data-native]").forEach((button) =>
      on(button, "click", () => {
        all("[data-native]").forEach((b) =>
          b.setAttribute("aria-pressed", String(b === button)),
        );
        all("[data-native-page]").forEach(
          (p) => (p.hidden = p.dataset.nativePage !== button.dataset.native),
        );
      }),
    );
    function setCompare(value) {
      compare = value;
      q("[data-action=compare]").setAttribute("aria-pressed", String(value));
      q("[data-action=compare]").textContent = value
        ? SITE_I18N.text("返回当前效果")
        : SITE_I18N.text("查看原始效果");
      draw();
    }
    all("[data-texture]").forEach((button) =>
      on(button, "click", () => {
        material.kind = Number(button.dataset.texture);
        all("[data-texture]").forEach((b) =>
          b.setAttribute("aria-pressed", String(b === button)),
        );
        setCompare(false);
        feedback(SITE_I18N.text("纹理已切换，试着调节凹凸与粗糙度。"));
        sync();
      }),
    );
    all("[data-shape]").forEach((button) =>
      on(button, "click", () => {
        shape = button.dataset.shape;
        all("[data-shape]").forEach((b) =>
          b.setAttribute("aria-pressed", String(b === button)),
        );
        draw();
      }),
    );
    const modeInfo = {
      scene: [
        SITE_I18N.text("一次操作，两边同步。"),
        SITE_I18N.text("点击模型或按钮选择物体，再用场景工具调整参数。"),
        SITE_I18N.text("场景工具"),
        "action-state",
        SITE_I18N.text("界面与 Blender 联动"),
      ],
      floating: [
        SITE_I18N.text("界面有形，创作无界。"),
        SITE_I18N.text("选择造型，拖动控制点塑形，再把颜色拖到作品上。"),
        SITE_I18N.text("悬浮工具"),
        "transparent",
        SITE_I18N.text("透明形状与拖动"),
      ],
      material: [
        SITE_I18N.text("从一张纹理，到一种质感。"),
        SITE_I18N.text("选择纹理，调节表面。将当前效果应用到右侧的演示物体。"),
        SITE_I18N.text("贴图工作台"),
        "resources",
        SITE_I18N.text("图片、文件与网格资源"),
      ],
    };
    function setMode(value) {
      mode = value;
      q(".lab-reopen").hidden = true;
      idle = true;
      lastSpin = 0;
      const info = modeInfo[value];
      q(".lab-spread").dataset.mode = value;
      floatingTools.cancelDrag();
      q(".lab-floating-launcher").hidden = value !== "floating";
      q(".lab-native-open").hidden = value === "floating";
      all("[data-demo]").forEach((b) =>
        b.setAttribute("aria-pressed", String(b.dataset.demo === value)),
      );
      all("[data-tool]").forEach((t) => (t.hidden = t.dataset.tool !== value));
      root.querySelector(".lab-caption-title").textContent = info[0];
      root.querySelector(".lab-caption-description").textContent = info[1];
      q(".lab-native-open").textContent = SITE_I18N.template`打开${info[2]}`;
      root.querySelector(".lab-example-link").textContent =
        SITE_I18N.template`阅读${info[4]}教程 ↗`;
      root.querySelector(".lab-example-link").href = `#/guide/${info[3]}`;
      q(".lab-object-caption").hidden = value !== "scene";
      q(".lab-canvas-hint").textContent =
        value === "scene"
          ? SITE_I18N.text("左键选择 · 中键旋转 · Shift + 中键平移 · 滚轮缩放")
          : SITE_I18N.text("中键旋转 · Shift + 中键平移 · 滚轮缩放");
      renderer.camera.target = [0, 0.2, 0];
      renderer.camera.yaw = 0.65;
      renderer.camera.pitch = 0.55;
      renderer.camera.distance = value === "scene" ? 11 : 9;
      q("[data-native=object]").hidden = value === "material";
      all("[data-native-page]").forEach(
        (p) =>
          (p.hidden =
            p.dataset.nativePage !== (value === "scene" ? "object" : "nexus")),
      );
      all("[data-native]").forEach((p) =>
        p.setAttribute(
          "aria-pressed",
          String(p.dataset.native === (value === "scene" ? "object" : "nexus")),
        ),
      );

      all(".lab-native-object").forEach((b) => (b.hidden = value !== "scene"));
      q(".lab-native-divider").hidden = value !== "scene";
      q(
        "[data-native-page=nexus] .lab-native-divider + .lab-native-title",
      ).hidden = value !== "scene";
      q(".lab-native-note").textContent =
        value === "material"
          ? SITE_I18N.text("先预览，再将材质应用到演示物体。")
          : SITE_I18N.text("工具里的操作，即时呈现在场景里。");
      feedback(info[1]);
      sync();
      syncSpin();
    }
    all("[data-demo]").forEach((b) =>
      on(b, "click", () => setMode(b.dataset.demo)),
    );
    all("[data-close]").forEach((b) =>
      on(b, "click", () => {
        q(`[data-tool=${b.dataset.close}]`).hidden = true;
        const reopen = q(".lab-reopen");
        reopen.hidden = false;
        reopen.querySelector("button").textContent =
          SITE_I18N.template`重新打开${mode === "scene" ? SITE_I18N.text("场景工具") : SITE_I18N.text("贴图工作台")} ↗`;
        feedback(SITE_I18N.text("工具已关闭，点击视图左上方的按钮可重新打开。"));
        reopen.querySelector("button").focus({ preventScroll: true });
        draw();
      }),
    );
    all("[data-action]").forEach((button) =>
      on(button, "click", () => {
        switch (button.dataset.action) {
          case "open": {
            const t = q(`[data-tool=${mode}]`);
            t.hidden = false;
            t.style.left = "";
            t.style.top = "";
            t.style.bottom = "";
            t.style.right = "";
            q(".lab-reopen").hidden = true;
            t.querySelector("[data-close]").focus({ preventScroll: true });
            feedback(SITE_I18N.text("工具已打开，拖动顶部可以调整位置。"));
            break;
          }
          case "sidebar":
            q(".lab-sidebar").hidden = !q(".lab-sidebar").hidden;
            button.setAttribute(
              "aria-expanded",
              String(!q(".lab-sidebar").hidden),
            );
            break;
          case "compare":
            setCompare(!compare);
            break;
          case "apply":
            applied = { ...material };
            setCompare(false);
            feedback(SITE_I18N.text("当前材质已应用到右侧演示物体。"));
            break;
        }
        draw();
      }),
    );
    all("[data-drag]").forEach((handle) => {
      let drag = null;
      const tool = handle.closest("[data-tool]");
      on(handle, "pointerdown", (e) => {
        if (e.target.closest("button") || e.button !== 0) return;
        const box = tool.getBoundingClientRect(),
          parent = tool.parentElement.getBoundingClientRect(),
          scale = parent.width / tool.parentElement.clientWidth;
        drag = {
          x: e.clientX,
          y: e.clientY,
          left: (box.left - parent.left) / scale,
          top: (box.top - parent.top) / scale,
          scale,
        };
        handle.setPointerCapture(e.pointerId);
        tool.classList.add("is-dragging");
        e.preventDefault();
      });
      on(handle, "pointermove", (e) => {
        if (!drag) return;
        tool.style.bottom = "auto";
        tool.style.right = "auto";
        tool.style.left = `${Math.max(0, Math.min(tool.parentElement.clientWidth - tool.offsetWidth, drag.left + (e.clientX - drag.x) / drag.scale))}px`;
        tool.style.top = `${Math.max(0, Math.min(tool.parentElement.clientHeight - 44, drag.top + (e.clientY - drag.y) / drag.scale))}px`;
      });
      on(handle, "lostpointercapture", () => {
        drag = null;
        tool.classList.remove("is-dragging");
      });
    });
    SITE_VIEWPORT_CONTROLS.mount({
      section,
      canvas,
      renderer,
      getMode: () => mode,
      active,
      select: (id) => {
        selected = id;
      },
      sync,
      draw,
      feedback,
      interacted: () => {
        idle = false;
        syncSpin();
      },
      signal: abort.signal,
    });
    function spin(time) {
      spinFrame = 0;
      if (
        !visible ||
        document.hidden ||
        reduced.matches ||
        !idle ||
        mode === "scene"
      )
        return;
      if (time - lastSpin > 40) {
        const dt = lastSpin ? Math.min(time - lastSpin, 80) : 0;
        lastSpin = time;
        active().rotation = (active().rotation + dt * 0.004) % 360;
        sync();
      }
      spinFrame = requestAnimationFrame(spin);
    }
    function syncSpin() {
      cancelAnimationFrame(spinFrame);
      spinFrame = 0;
      lastSpin = 0;
      if (
        visible &&
        !document.hidden &&
        !reduced.matches &&
        idle &&
        mode !== "scene"
      )
        spinFrame = requestAnimationFrame(spin);
    }
    on(q(".lab-workspace"), "pointerdown", () => {
      idle = false;
      syncSpin();
    });
    on(q(".lab-workspace"), "keydown", () => {
      idle = false;
      syncSpin();
    });
    on(reduced, "change", syncSpin);
    const visibility = new IntersectionObserver((entries) => {
      visible = entries[0].isIntersecting;
      syncSpin();
    });
    visibility.observe(canvas);
    on(window, "site-theme-change", () => {
      refreshPalette();
      floatingObject.color = palette[floatingObject.colorIndex];
      objects.forEach((o) => {
        if (o.colorIndex !== null) o.color = palette[sceneColors[o.colorIndex]];
      });
      draw();
    });
    on(document, "visibilitychange", () => {
      draw();
      syncSpin();
    });
    on(canvas, "webglcontextlost", (e) => {
      e.preventDefault();
      q(".lab-gl-error").hidden = false;
      q(".lab-gl-error").textContent =
        SITE_I18N.text("三维绘制已中断，请刷新页面重新进入演示。");
      idle = false;
      syncSpin();
      all("input,button").forEach((e) => (e.disabled = true));
    });
    const resize = new ResizeObserver(() => {
      all("[data-tool]").forEach((t) => {
        if (t.style.left)
          t.style.left = `${Math.max(0, Math.min(parseFloat(t.style.left), t.parentElement.clientWidth - t.offsetWidth))}px`;
        if (t.style.top)
          t.style.top = `${Math.max(0, Math.min(parseFloat(t.style.top), t.parentElement.clientHeight - 44))}px`;
      });
      draw();
    });
    resize.observe(q(".lab-viewport"));

    setMode(mode);
    return () => {
      abort.abort();
      resize.disconnect();
      fitting.disconnect();
      visibility.disconnect();
      cancelAnimationFrame(raf);
      cancelAnimationFrame(spinFrame);
      floatingTools.dispose();
      renderer.dispose();
    };
  },
};
