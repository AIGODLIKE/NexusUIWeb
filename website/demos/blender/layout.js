"use strict";

const SITE_LAB_LAYOUT = {
  render() {
    const range = (field, label, min, max, step, value) =>
      `<label class="lab-range">${label}<output data-readout="${field}">${value}</output><input aria-label="${label}" data-field="${field}" type="range" min="${min}" max="${max}" step="${step}" value="${value}"></label>`;
    const icon = (name) =>
      `<img class="lab-bl-icon" src="assets/blender-icons/${name}.svg" alt="">`;
    const nativeGroup = (label, fields, unit) =>
      `<div class="lab-transform-group"><p>${label}:</p>${fields.map(([axis, key]) => `<label><span>${axis}</span><input type="number" data-native-field="${key}" aria-label="${label} ${axis}" step="any" value="0"><small>${unit}</small><span class="lab-lock" aria-hidden="true">${icon("unlocked")}</span></label>`).join("")}</div>`;
    return /* HTML */ SITE_I18N.template`<section class="play-section" aria-label="创作实验室">
      <div class="lab-intro">
        <p class="lab-eyebrow"><span aria-hidden="true"></span>创作实验室</p>
        <h2>你的界面，<span>开启新的可能。</span></h2>
        <p class="lab-intro-description">
          选一个场景，直接上手。感受界面、空间与质感之间的连接。
        </p>
      </div>
      <div class="demo-switch" role="group" aria-label="选择网页演示">
        <button data-demo="scene" aria-pressed="false">
          <strong>场景联动</strong><small>改变参数，看场景即时回应</small>
        </button>
        <button data-demo="floating" aria-pressed="true">
          <strong>悬浮界面</strong><small>拖动窗口，探索自由的形状</small>
        </button>
        <button data-demo="material" aria-pressed="false">
          <strong>贴图工作台</strong><small>调整纹理，让表面拥有质感</small>
        </button>
      </div>
      <div class="lab-fit">
        <div class="lab-spread" data-mode="floating">
          <div class="lab-screen">
            <div class="lab-titlebar">
              <span class="lab-window-dots" aria-hidden="true"
                ><i></i><i></i><i></i></span
              ><strong>未命名 - Blender</strong
              ><span class="lab-simulation">浏览器交互演示</span>
            </div>
            <div class="lab-chrome">
              <span class="lab-app-symbol" aria-hidden="true"
                >${icon("blender")}</span
              ><span>文件</span><span>编辑</span><span>渲染</span
              ><span>窗口</span><span>帮助</span>
              <div class="lab-workspaces" aria-hidden="true">
                <b>Layout</b><span>Modeling</span><span>Sculpting</span
                ><span>UV Editing</span><span>Texture Paint</span
                ><span>Shading</span><span>Animation</span><span>Rendering</span
                ><span>Compositing</span><span>＋</span>
              </div>
            </div>
            <div class="lab-viewbar">
              <span class="lab-mode-label"
                >${icon("object_datamode")} 物体模式 ⌄</span
              ><span>视图　选择　添加　物体</span
              ><span class="lab-transform-menu"
                ><span>${icon("orientation_global")} 全局 ⌄</span
                ><span>${icon("pivot_median")} ⌄</span
                ><span>${icon("snap_off")}</span></span
              >
              <div class="lab-view-actions">
                <span class="lab-gizmo-toggle" aria-hidden="true"
                  >${icon("gizmo")}</span
                ><span class="lab-shading" aria-hidden="true"
                  >${[
                    "shading_wire",
                    "shading_solid",
                    "shading_texture",
                    "shading_rendered",
                  ]
                    .map(
                      (name) =>
                        `<span class="${name === "shading_solid" ? "active" : ""}">${icon(name)}</span>`,
                    )
                    .join("")}</span
                ><button
                  data-action="sidebar"
                  aria-label="显示或隐藏 N 面板"
                  aria-expanded="true"
                >
                  N
                </button>
              </div>
            </div>
            <div class="lab-workspace">
              <div class="lab-viewport">
                <canvas
                  id="lab-canvas"
                  tabindex="0"
                  aria-label="交互式三维场景：左键选择物体，中键拖动旋转视角，Shift 加中键平移，滚轮或 Ctrl 加中键缩放"
                ></canvas>
                <div class="lab-gl-error" role="status" hidden>
                  浏览器未能启用三维绘制。请在支持 WebGL 的浏览器中查看此演示。
                </div>
                <div class="lab-left-tools" role="group" aria-label="视图工具">
                  ${[
                    ["select", SITE_I18N.text("选择"), "tool-select"],
                    ["move", SITE_I18N.text("移动"), "tool-move"],
                    ["rotate", SITE_I18N.text("旋转"), "tool-rotate"],
                    ["scale", SITE_I18N.text("缩放"), "tool-scale"],
                    ["orbit", SITE_I18N.text("环绕观察"), "view_perspective"],
                  ]
                    .map(
                      ([key, label, name]) =>
                        `<button data-view-tool="${key}" aria-label="${label}" title="${label}" aria-pressed="${key === "select"}">${name.startsWith("tool-") ? `<img class="lab-tool-icon" src="assets/blender-icons/${name}.svg" alt="">` : icon(name)}</button>`,
                    )
                    .join("")}
                </div>
                <div class="lab-axis" aria-hidden="true">
                  <svg viewBox="0 0 90 90"></svg>
                </div>
                <div class="lab-navigation" aria-hidden="true">
                  ${["view_zoom", "view_pan", "view_camera", "view_perspective"]
                    .map((name) => `<span>${icon(name)}</span>`)
                    .join("")}
                </div>
                <div class="lab-cursor" aria-hidden="true">
                  <svg viewBox="0 0 32 32">
                    <path class="cursor-outline" d="M16 1v30M1 16h30" />
                    <path class="cursor-cross" d="M16 1v30M1 16h30" />
                    <circle class="cursor-outline-ring" cx="16" cy="16" r="9" />
                    <circle class="cursor-white" cx="16" cy="16" r="9" />
                    <circle
                      class="cursor-red"
                      cx="16"
                      cy="16"
                      r="9"
                      pathLength="8"
                    />
                    <circle cx="16" cy="16" r="1.5" fill="#171717" />
                  </svg>
                </div>
                <div class="lab-object-caption" hidden>
                  <span>用户透视</span
                  ><small
                    >(1) Collection |
                    <span data-active-name>立方体</span></small
                  >
                </div>
                <div class="lab-canvas-hint">
                  中键旋转 · Shift + 中键平移 · 滚轮缩放
                </div>
                <div class="float-tool-launcher lab-reopen" hidden>
                  <button data-action="open">重新打开工具 ↗</button>
                </div>
                <div class="lab-tool scene-tool" data-tool="scene" hidden>
                  ${SITE_FLOATING.header(
                    "scene",
                    SITE_I18N.text("场景工具"),
                    "forms",
                    "data-close",
                  )}
                  <div class="lab-tool-body">
                    <div class="lab-tool-eyebrow">
                      选择物体，调整位置、旋转和大小。
                    </div>
                    <div
                      class="lab-object-list"
                      role="group"
                      aria-label="选择场景物体"
                    >
                      <button data-object="knot" aria-pressed="true">
                        立方体</button
                      ><button data-object="sphere" aria-pressed="false">
                        圆球
                      </button>
                    </div>
                    ${range("x", SITE_I18N.text("水平位置"), -2, 2, 0.01, 0.1)}${range(
                      "rotation",
                      SITE_I18N.text("旋转角度"),
                      0,
                      360,
                      1,
                      25,
                    )}${range("scale", SITE_I18N.text("大小"), 0.5, 1.35, 0.01, 1)}
                    <div class="lab-colors" role="group" aria-label="物体颜色">
                      ${["orange", "chalk", "graphite"]
                        .map(
                          (c, i) =>
                            `<button data-color="${i}" style="--swatch:rgb(var(--model-${c}))" aria-label="${[SITE_I18N.text("陶土橙"), SITE_I18N.text("米白"), SITE_I18N.text("石墨")][i]}" aria-pressed="${i === 0}"></button>`,
                        )
                        .join("")}
                    </div>
                  </div>
                  <div class="lab-tool-footer">
                    <span class="lab-status-dot"></span> 网页界面 · 场景联动
                  </div>
                </div>
                ${SITE_FLOATING.render()}
                <div class="lab-tool material-tool" data-tool="material" hidden>
                  ${SITE_FLOATING.header(
                    "material",
                    SITE_I18N.text("贴图工作台"),
                    "finish",
                    "data-close",
                  )}
                  <div class="lab-tool-body">
                    <p class="lab-tool-eyebrow">选择纹理，调出你想要的质感。</p>
                    <div
                      class="lab-textures"
                      role="group"
                      aria-label="选择纹理"
                    >
                      <button data-texture="1" aria-pressed="true">
                        <i class="texture-metal"></i>拉丝</button
                      ><button data-texture="2" aria-pressed="false">
                        <i class="texture-sand"></i>细砂</button
                      ><button data-texture="3" aria-pressed="false">
                        <i class="texture-weave"></i>织物
                      </button>
                    </div>
                    ${range("density", SITE_I18N.text("纹理尺度"), 0.3, 2.5, 0.05, 1)}${range(
                      "bump",
                      SITE_I18N.text("凹凸强度"),
                      0,
                      1,
                      0.01,
                      0.45,
                    )}${range("rough", SITE_I18N.text("粗糙度"), 0.05, 1, 0.01, 0.35)}
                    <div
                      class="lab-geometry"
                      role="group"
                      aria-label="材质预览形状"
                    >
                      <button data-shape="sphere" aria-pressed="true">
                        球体</button
                      ><button data-shape="cube" aria-pressed="false">
                        圆角方块
                      </button>
                    </div>
                    <button
                      class="lab-compare"
                      data-action="compare"
                      aria-pressed="false"
                    >
                      查看原始效果</button
                    ><button class="lab-apply" data-action="apply">
                      应用到演示物体 <span>↗</span>
                    </button>
                  </div>
                </div>
              </div>
              <aside class="lab-sidebar" aria-label="Blender N 面板">
                <div class="lab-sidebar-content">
                  <div data-native-page="nexus">
                    <p class="lab-native-title">⌄　Nexus UI Web</p>
                    <div class="lab-native-brand">
                      <img
                        src="assets/logo.svg"
                        alt=""
                        width="24"
                        height="24"
                      /><strong
                        >你的创作工具<small>在 Blender 中打开</small></strong
                      >
                    </div>
                    <button class="lab-native-open" data-action="open">
                      打开悬浮工具</button
                    >${SITE_FLOATING.launcher()}
                    <p class="lab-native-help">
                      从这里打开工具。<br />在视图里直接操作。
                    </p>
                    <div class="lab-native-divider" hidden></div>
                    <p class="lab-native-title" hidden>⌄　场景集合</p>
                    <button
                      class="lab-native-object"
                      hidden
                      data-object="knot"
                      aria-pressed="true"
                    >
                      ◇　立方体</button
                    ><button
                      class="lab-native-object"
                      hidden
                      data-object="sphere"
                      aria-pressed="false"
                    >
                      ○　圆球
                    </button>
                    <div class="lab-native-note">
                      工具里的操作，<br />即时呈现在场景里。
                    </div>
                  </div>
                  <div data-native-page="object" hidden>
                    <p class="lab-native-title">⌄　变换 <span>⠿</span></p>
                    ${nativeGroup(
                      SITE_I18N.text("位置"),
                      [
                        ["X", "x"],
                        ["Y", "z"],
                        ["Z", "y"],
                      ],
                      "m",
                    )}
                    ${nativeGroup(
                      SITE_I18N.text("旋转"),
                      [
                        ["X", "rx"],
                        ["Y", "ry"],
                        ["Z", "rotation"],
                      ],
                      "°",
                    )}
                    <div class="lab-euler">XYZ 欧拉 <span>⌄</span></div>
                    ${nativeGroup(
                      SITE_I18N.text("缩放"),
                      [
                        ["X", "sx"],
                        ["Y", "sz"],
                        ["Z", "sy"],
                      ],
                      "",
                    )}
                    <div class="lab-transform-group lab-dimensions">
                      <p>尺寸:</p>
                      ${["X", "Y", "Z"]
                        .map(
                          (axis, i) =>
                            `<div><span>${axis}</span><output data-dimension="${i}">2 m</output></div>`,
                        )
                        .join("")}
                    </div>
                  </div>
                  <div data-native-page="tool" hidden>
                    <p class="lab-native-title">⌄　活动工具</p>
                    <div class="lab-active-tool">
                      <img
                        data-active-tool-icon
                        src="assets/blender-icons/tool-select.svg"
                        alt=""
                      /><strong data-active-tool-title>选择</strong>
                    </div>
                    <div class="lab-native-section">
                      <p>变换</p>
                      <div class="lab-static-row">
                        <span>坐标系</span><b>全局</b>
                      </div>
                      <div class="lab-static-row">
                        <span>轴心点</span><b>质心点</b>
                      </div>
                    </div>
                    <p class="lab-native-help" data-active-tool-help>
                      点击选择场景中的物体。<br />在左侧工具栏切换活动工具。
                    </p>
                  </div>
                  <div data-native-page="view" hidden>
                    <p class="lab-native-title">⌄　视图</p>
                    <div class="lab-static-row">
                      <span>视图</span><b>用户透视</b>
                    </div>
                    <div class="lab-native-section">
                      <p>视图导航</p>
                      <div class="lab-static-row">
                        <span>缩放</span><b>鼠标滚轮</b>
                      </div>
                      <div class="lab-static-row">
                        <span>环绕</span><b>中键拖动</b>
                      </div>
                    </div>
                    <div class="lab-static-row">
                      <span>平移</span><b>Shift + 中键</b>
                    </div>
                    <div class="lab-static-row">
                      <span>连续缩放</span><b>Ctrl + 中键</b>
                    </div>
                    <div class="lab-native-section">
                      <p>三维游标</p>
                      ${["X", "Y", "Z"]
                        .map(
                          (axis) =>
                            `<div class="lab-static-row"><span>${axis}</span><b>0 m</b></div>`,
                        )
                        .join("")}
                    </div>
                    <p class="lab-native-help">
                      滚轮向前拉近，向后拉远。<br />这些栏目用于展示视图信息。
                    </p>
                  </div>
                </div>
                <div class="lab-native-tabs" role="group" aria-label="侧栏分类">
                  <button data-native="object" aria-pressed="false">物体</button
                  ><button data-native="tool" aria-pressed="false">工具</button
                  ><button data-native="view" aria-pressed="false">视图</button
                  ><button data-native="nexus" aria-pressed="true">
                    Nexus
                  </button>
                </div>
              </aside>
            </div>
            <div class="lab-statusbar">
              <span class="lab-status-dot"></span
              ><span class="lab-feedback" role="status"
                >选择造型，拖动控制点塑形，再把颜色拖到作品上。</span
              ><span class="lab-status-end">NEXUS / WEB → SCENE</span>
            </div>
          </div>
        </div>
      </div>
      <div class="demo-foot">
        <span>在浏览器中模拟插件使用过程，不连接本机 Blender。</span
        ><a href="#/guide">阅读框架使用指南 ↗</a>
      </div>
    </section>`;
  },
};
