"use strict";

// The floating study owns its three tools; Blender navigation stays in the lab.
const SITE_FLOATING = {
  forms: [
    ["knot", SITE_I18N.text("环结"), SITE_I18N.text("交织的曲线")],
    ["ring", SITE_I18N.text("圆环"), SITE_I18N.text("纯粹的轮廓")],
    ["wave", SITE_I18N.text("波环"), SITE_I18N.text("起伏的节奏")],
  ],
  windows: [
    ["forms", SITE_I18N.text("造型选择")],
    ["sculpt", SITE_I18N.text("形态调节")],
    ["finish", SITE_I18N.text("表面与显示")],
  ],
  colors: [
    ["orange", SITE_I18N.text("陶土橙")],
    ["chalk", SITE_I18N.text("瓷白")],
    ["sage", SITE_I18N.text("鼠尾草绿")],
    ["blue", SITE_I18N.text("雾蓝")],
    ["graphite", SITE_I18N.text("石墨")],
  ],
  thumbnail(form) {
    const path =
      form === "knot"
        ? "M44 17C12 17 10 65 39 66C68 67 80 26 54 26C28 26 24 79 52 77C80 75 74 17 44 17Z"
        : form === "ring"
          ? "M46 19C11 19 11 75 46 75C81 75 81 19 46 19Z"
          : "M46 15C58 15 58 30 70 34C84 39 76 53 68 61C63 69 57 83 44 77C29 70 12 74 15 57C19 42 7 30 23 25C34 23 35 12 46 15Z";
    return `<svg viewBox="0 0 92 92" aria-hidden="true"><path d="${path}" fill="none" stroke="currentColor" stroke-width="10" stroke-linecap="round"/><path d="${path}" fill="none" stroke="var(--paper)" stroke-opacity=".35" stroke-width="1"/></svg>`;
  },
  header(id, title, iconId = id, closeAttribute = "data-float-close") {
    const icons = {
      forms:
        '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9Z M4 7.5l8 5 8-5 M12 12.5V21"/>',
      sculpt:
        '<circle cx="12" cy="12" r="6"/><path d="M12 2v5m0 10v5M2 12h5m10 0h5"/><circle cx="12" cy="12" r="1"/>',
      finish:
        '<path d="M12 3a9 9 0 1 0 0 18h1.5a2 2 0 0 0 1-3.7 1.8 1.8 0 0 1 1-3.3H18a3 3 0 0 0 3-3 9 9 0 0 0-9-8Z"/><path d="M7 9h.01M11 6h.01M16 7h.01M6 14h.01"/>',
    };
    return SITE_I18N.template`<div class="lab-drag-handle" data-drag="${id}"><div class="float-title-pill"><span class="float-title-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${icons[iconId]}</svg></span><strong>${title}</strong><i class="float-title-pattern" aria-hidden="true"></i><span class="lab-grip" aria-hidden="true">⠿</span></div><button ${closeAttribute}="${id}" aria-label="关闭${title}"><svg viewBox="0 0 20 20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="m5 5 10 10M15 5 5 15"/></svg></button></div>`;
  },
  render() {
    return SITE_I18N.template`<div class="float-tool-launcher" data-tool="floating" role="group" aria-label="打开悬浮工具"><span>打开工具</span>${this.windows.map(([id, name]) => SITE_I18N.template`<button data-float-open="${id}" aria-label="打开${name}">${name}<span aria-hidden="true">↗</span></button>`).join("")}</div><div class="lab-tool float-forms" data-tool="floating" data-float-window="forms">
      ${this.header("forms", SITE_I18N.text("造型选择"))}
      <div class="float-form-body">
        <div class="float-section-label"><span>基础造型</span><small>03 款</small></div>
        <div class="float-form-list">${this.forms.map(([id, name, desc], i) => SITE_I18N.template`<button data-form="${id}" draggable="true" aria-pressed="${i === 0}" aria-label="选择${name}"><span class="float-form-art">${this.thumbnail(id)}</span><span class="float-form-copy"><strong>${name}</strong><small>${desc}</small></span><span class="float-form-number">0${i + 1}</span><span class="float-form-check" aria-hidden="true">✓</span></button>`).join("")}</div>
        <p class="float-hint"><span aria-hidden="true">↗</span> 点击选择，也可拖入场景</p>
      </div>
    </div>
    <div class="lab-tool float-sculpt" data-tool="floating" data-float-window="sculpt">
      ${this.header("sculpt", SITE_I18N.text("形态调节"))}
      <div class="float-sculpt-shell">
        <div class="float-section-label"><span>双轴塑形</span><small>实时联动</small></div>
        <div class="float-dial-bezel"><div class="float-pad" tabindex="0" role="group" aria-label="形态控制区：左右方向键调整粗细，上下方向键调整舒展程度"><div class="float-pad-rings" aria-hidden="true"></div><span class="float-pad-top">舒展</span><span class="float-pad-left">细</span><span class="float-pad-right">粗</span><span class="float-pad-bottom">紧凑</span><span class="float-pad-point" aria-hidden="true"></span></div></div>
        <div class="float-values"><span>粗细 <output data-sculpt-readout="thickness">1.00</output></span><span>舒展 <output data-sculpt-readout="openness">1.00</output></span></div>
        <button class="float-reset" data-sculpt-reset><span aria-hidden="true">↺</span> 还原形态</button>
        <p class="float-sculpt-caption">拖动控制点，探索不同形态</p>
      </div>
    </div>
    <div class="lab-tool float-finish" data-tool="floating" data-float-window="finish">
      ${this.header("finish", SITE_I18N.text("表面与显示"))}
      <div class="float-finish-body">
        <div class="float-swatches" role="group" aria-label="作品颜色">${this.colors.map(([color, name], i) => `<button data-float-color="${i}" draggable="true" style="--swatch:rgb(var(--model-${color}))" aria-label="${name}" aria-pressed="${i === 0}"><span class="float-swatch-orb" aria-hidden="true"></span></button>`).join("")}</div>
        <span class="float-finish-divider"></span><button class="float-grid" aria-pressed="true" data-float-grid><svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4"><path d="M4 4h16v16H4ZM4 9h16M4 15h16M9 4v16M15 4v16"/></svg>网格 <span>开</span></button>
      </div>
    </div><div class="float-drop-label" hidden aria-live="polite"></div>`;
  },
  launcher() {
    return SITE_I18N.template`<div class="lab-floating-launcher">${this.windows.map(([id, name]) => `<button data-float-open="${id}">${name}<span>↗</span></button>`).join("")}<button data-float-layout>恢复窗口位置</button></div>`;
  },
  mount(section, object, palette, renderer, changed, feedback, signal) {
    const q = (s) => section.querySelector(s),
      all = (s) => [...section.querySelectorAll(s)];
    const on = (node, event, fn) =>
      node.addEventListener(event, fn, { signal });
    const pad = q(".float-pad"),
      canvas = q("#lab-canvas"),
      viewport = q(".lab-viewport");
    let payload = null,
      draggingPad = false;
    const refresh = () => {
      all("[data-form]").forEach((b) =>
        b.setAttribute("aria-pressed", String(b.dataset.form === object.form)),
      );
      all("[data-float-color]").forEach((b) =>
        b.setAttribute(
          "aria-pressed",
          String(Number(b.dataset.floatColor) === object.colorIndex),
        ),
      );
      q("[data-float-grid]").setAttribute("aria-pressed", String(object.grid));
      q("[data-float-grid] span").textContent = object.grid ? SITE_I18N.text("开") : SITE_I18N.text("关");
      q(".float-pad-point").style.left =
        `${50 + ((object.thickness - 1) / 0.65) * 32}%`;
      q(".float-pad-point").style.top =
        `${50 - ((object.openness - 1) / 0.35) * 32}%`;
      all("[data-sculpt-readout]").forEach(
        (e) => (e.textContent = object[e.dataset.sculptReadout].toFixed(2)),
      );
    };
    const apply = (type, value) => {
      if (type === "form") {
        object.form = value;
        feedback(
          SITE_I18N.template`已切换为${this.forms.find((f) => f[0] === value)[1]}。试着拖动圆点改变形态。`,
        );
      } else {
        object.color = palette[Number(value)];
        object.colorIndex = Number(value);
        feedback(SITE_I18N.template`已为作品应用${this.colors[Number(value)][1]}。`);
      }
      refresh();
      changed();
    };
    const cancelDrag = () => {
      payload = null;
      q(".float-drop-label").hidden = true;
      viewport.classList.remove("float-drop-ready");
    };
    const canDrop = (e) => {
      if (!payload || q(".lab-spread").dataset.mode !== "floating")
        return false;
      if (payload.type === "form") return true;
      const r = canvas.getBoundingClientRect();
      return (
        renderer.pick(
          ((e.clientX - r.left) * canvas.clientWidth) / r.width,
          ((e.clientY - r.top) * canvas.clientHeight) / r.height,
        ) === "floating"
      );
    };
    for (const [selector, type, key] of [
      ["[data-form]", "form", "form"],
      ["[data-float-color]", "color", "floatColor"],
    ]) {
      all(selector).forEach((button) => {
        on(button, "click", () => apply(type, button.dataset[key]));
        on(button, "dragstart", (e) => {
          payload = { type, value: button.dataset[key] };
          e.dataTransfer.effectAllowed = "copy";
          e.dataTransfer.setData(
            "text/plain",
            button.getAttribute("aria-label"),
          );
          feedback(
            type === "form"
              ? SITE_I18N.text("将造型拖入场景，松手替换作品。")
              : SITE_I18N.text("将颜色拖到模型表面，松手应用。"),
          );
        });
        on(button, "dragend", cancelDrag);
      });
    }
    on(canvas, "dragover", (e) => {
      if (!payload) return;
      const valid = canDrop(e);
      e.preventDefault();
      e.dataTransfer.dropEffect = valid ? "copy" : "none";
      viewport.classList.toggle("float-drop-ready", valid);
      q(".float-drop-label").hidden = false;
      q(".float-drop-label").textContent = valid
        ? payload.type === "form"
          ? SITE_I18N.text("松手，换一个造型")
          : SITE_I18N.text("松手，应用这个颜色")
        : SITE_I18N.text("请拖到模型表面");
    });
    on(canvas, "dragleave", () => {
      q(".float-drop-label").hidden = true;
      viewport.classList.remove("float-drop-ready");
    });
    on(canvas, "drop", (e) => {
      if (!payload) return;
      e.preventDefault();
      if (canDrop(e)) apply(payload.type, payload.value);
      cancelDrag();
    });
    on(q("[data-float-grid]"), "click", () => {
      object.grid = !object.grid;
      refresh();
      changed();
      feedback(object.grid ? SITE_I18N.text("显示表面网格。") : SITE_I18N.text("隐藏网格，查看完整表面。"));
    });
    const sculpt = (x, y) => {
      const length = Math.hypot(x, y);
      if (length > 1) {
        x /= length;
        y /= length;
      }
      object.thickness = Number((1 + x * 0.65).toFixed(2));
      object.openness = Number((1 - y * 0.35).toFixed(2));
      refresh();
      changed();
    };
    const at = (e) => {
      const r = pad.getBoundingClientRect();
      sculpt(
        (e.clientX - r.left - r.width / 2) / (r.width * 0.32),
        (e.clientY - r.top - r.height / 2) / (r.height * 0.32),
      );
    };
    on(pad, "pointerdown", (e) => {
      if (e.button !== 0) return;
      draggingPad = true;
      pad.setPointerCapture(e.pointerId);
      pad.focus({ preventScroll: true });
      at(e);
      e.preventDefault();
    });
    on(pad, "pointermove", (e) => {
      if (draggingPad) at(e);
    });
    on(pad, "lostpointercapture", () => {
      draggingPad = false;
      feedback(SITE_I18N.text("形态已更新。继续选色，为作品完成最后一步。"));
    });
    on(pad, "keydown", (e) => {
      if (
        !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home"].includes(
          e.key,
        )
      )
        return;
      e.preventDefault();
      if (e.key === "Home") sculpt(0, 0);
      else
        sculpt(
          (object.thickness - 1) / 0.65 +
            (e.key === "ArrowLeft" ? -0.08 : e.key === "ArrowRight" ? 0.08 : 0),
          (1 - object.openness) / 0.35 +
            (e.key === "ArrowUp" ? -0.08 : e.key === "ArrowDown" ? 0.08 : 0),
        );
    });
    on(q("[data-sculpt-reset]"), "click", () => sculpt(0, 0));
    all("[data-float-close]").forEach((button) =>
      on(button, "click", () => {
        q(`[data-float-window=${button.dataset.floatClose}]`).hidden = true;
        q(
          `.float-tool-launcher [data-float-open=${button.dataset.floatClose}]`,
        ).focus({
          preventScroll: true,
        });
        feedback(SITE_I18N.text("窗口已关闭，点击视图上方的“打开工具”栏可重新打开。"));
      }),
    );
    all("[data-float-open]").forEach((button) =>
      on(button, "click", () => {
        const tool = q(`[data-float-window=${button.dataset.floatOpen}]`);
        tool.hidden = false;
        tool.style.left = "";
        tool.style.top = "";
        tool.style.bottom = "";
        tool.style.right = "";
        q(`[data-float-close=${button.dataset.floatOpen}]`).focus({
          preventScroll: true,
        });
        feedback(SITE_I18N.text("窗口已打开，拖动顶部握持区调整位置。"));
      }),
    );
    on(q("[data-float-layout]"), "click", () => {
      all("[data-float-window]").forEach((t) => {
        t.hidden = false;
        t.style.left = "";
        t.style.top = "";
        t.style.bottom = "";
        t.style.right = "";
      });
      feedback(SITE_I18N.text("三个窗口已恢复到初始位置。"));
    });
    all("[data-float-window]").forEach((tool) =>
      on(tool, "pointerdown", () => {
        all("[data-float-window]").forEach(
          (t) => (t.style.zIndex = t === tool ? "5" : "4"),
        );
      }),
    );
    refresh();
    return { cancelDrag, dispose: cancelDrag };
  },
};
