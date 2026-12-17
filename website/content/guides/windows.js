"use strict";

const SITE_GUIDE_WINDOWS = {
  id: "windows",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="declare">先声明页面、大小与初始位置</h2>
        <p>
          在起步模板操作器中替换 spec
          的声明部分，保留原有关闭结果、异常和打开结果处理。下面创建右上角透明窗口，大小不是整个操作系统桌面的尺寸。
        </p>
        ${code(
          SITE_I18N.text("声明右上角窗口"),
          "python",
          'spec = web.window(\n    web.local_app("web/index.html"),\n    title="我的工具",\n    size=web.window_size((640, 420), minimum=(360, 260)),\n    placement=web.window_placement("top_right", margin=(24, 24)),\n    transparent=True,\n)',
        )}
        <p>想让工具窗口避开 Blender 两侧面板，在 web.window_size 中设置 avoid_side_panels=True。要让预览窗口也能放在侧栏覆盖的范围内，可设为 False。两种窗口可以同时打开，侧栏上的点击仍交给 Blender。</p>
        <p>窗口默认大小固定。需要拖边时设置 resizable=True，并按页面需要设置最小和最大尺寸。拖动时会保留上一张完整画面，收到新尺寸的完整画面后再切换。旧插件拖边时出现黑条，请同时更新内嵌框架和本机运行组件。这项修复从框架 0.2.13、Windows 组件 0.2.26 和 macOS 组件 0.2.28 开始提供。</p>
      </section>
      <section class="article-section">
        <h2 id="placement">窗口属于 Blender 的编辑器区域</h2>
        <p>
          placement 支持九宫格方位；需要固定坐标时使用
          web.window_position。开窗必须能解析到有效的 Blender
          窗口和编辑器区域。后台脚本或没有上下文的定时器，不能假定屏幕上一定存在可用目标。
        </p>
        <p>
          拖动后保留手动位置。默认越界策略下，普通固定窗口会按需上下移动，让标题栏可达。启用 resizable 或 auto_fit 时也可能横向调整位置。auto_fit 还会按可用空间调整视口大小，页面应响应尺寸变化。
        </p>
      </section>
      <section class="article-section">
        <h2 id="auto-fit">动态适应编辑区空间</h2>
        <p>
          在窗口的 size 声明中设置 auto_fit=True，可在首次显示前及编辑区、侧栏、显示缩放或所在屏幕稳定变化后，分别按可用空间限制宽高。默认关闭，与 resizable 独立；单窗口和多区域实例均可使用。页面应响应视口变化，不靠整体缩放改变文字与按钮大小。
        </p>
        ${code(
          SITE_I18N.text("替换窗口声明中的 size"),
          "python",
          "size=web.window_size((960, 640), minimum=(640, 400), auto_fit=True, resizable=True),",
        )}
        <p>
          initial 是期望大小，不是手动拖大的上限。自动收小不改变期望，空间恢复后可恢复原大小；成功的手动调整更新相应方向的期望，主动调小后不会因空间变大而自行放大。移动窗口不改变期望；复用实例保留原策略，关闭后重开按新声明规划。
        </p>
        <p>
          minimum 和 maximum 同时约束自动与手动调整。空间小于 minimum 时保留下限与标题可达性，允许必要溢出，不能保证所有按钮可见。auto_fit=True 与显式 overflow="none" 不能一起使用；首次开窗没有有效目标编辑区也会失败。跨屏指移动 Blender 主窗口，多个 Web 窗口不会自动排列。
        </p>
      </section>
      <section class="article-section">
        <h2 id="fill-and-layout">铺满编辑区与原地调整布局</h2>
        <p>
          需要画布类全编辑区界面时，使用 web.window_fill() 代替估算尺寸后关闭重开。窗口会按编辑区当前尺寸直接贴齐首帧，并在切换全屏、拖动编辑区分隔线、开关侧栏或切换缩放时原地跟随更新，不重新加载页面也不重新复制已发布媒体。
        </p>
        ${code(
          SITE_I18N.text("声明铺满当前编辑区的窗口"),
          "python",
          'spec = web.window(\n    web.local_app("web/index.html"),\n    title="画布工作区",\n    size=web.window_fill(minimum=(640, 400), avoid_side_panels=False),\n)',
        )}
        <p>
          已打开的窗口可通过 plugin.set_window_layout(window_key, size=..., placement=...) 原地修改尺寸、位置，或在浮动窗口与铺满编辑区模式之间直接切换。所有变化都作用在同一页面实例上，保留页面内存状态与已加载资源。
        </p>
      </section>
      <section class="article-section">
        <h2 id="close">打开、关闭与重复打开</h2>
        <p>
          单窗口使用固定键。同键再次 open_window 默认失败，replace_existing=True
          会替换原窗口，并不等于开关。侧栏按关闭结果决定下一步，页面关闭后不会与独立布尔变量失去同步。
        </p>
        <p>
          页面关闭按钮的外部脚本调用
          <code>await window.acquireNexusWebUI().window.close()</code>，只能关闭当前窗口。应呈现失败原因。完整实现与验收见${link(
            "entry-points",
            SITE_I18N.text("界面打开入口"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="multiple">多个窗口和多个编辑器实例</h2>
        <p>
          设置与预览使用不同键即可形成不同窗口。希望相同工具出现在多个同类编辑器中时，把
          area_target 传给 open_window，而不是写入窗口声明。
        </p>
        ${code(
          SITE_I18N.text("在多个编辑器区域打开窗口"),
          "python",
          'result = plugin.open_window(\n    "studio", spec,\n    target=web.area_target(scope="same_type", existing="reuse"),\n)',
        )}
        <p>
          省略筛选时会根据当前编辑器推断类型，着色器编辑器不等于所有节点编辑器。逐实例结果读取
          result.instances；单个关闭使用返回的真实键，整组关闭使用
          close_windows("studio")。真实键不保证跨重启稳定。
        </p>
      </section>
      <section class="article-section">
        <h2 id="storage">窗口存储与界面大小是不同设置</h2>
        <p>
          默认同一插件复用浏览器配置，但网页本地存储还按页面来源隔离。同一窗口重开可复用其存储；不同本地窗口的默认来源随真实窗口身份区分，即使用同一磁盘资源目录，也不会因此共享 localStorage。跨窗口同步设置或预览数据应使用业务状态等公开接口。需要进一步隔离每窗浏览器配置时可声明 <code>browser_state=web.browser_state(kind="window")</code>；不要只为不同位置而改变范围。
        </p>
        <ul class="check-list">
          <li>检查小区域、界面缩放后标题和关闭入口是否仍可操作。</li>
          <li>打开两个实例，确认修改与关闭作用到预期的实例。</li>
          <li>
            透明窗口另需正确的点击与拖动标记，见${link(
              "transparent",
              SITE_I18N.text("透明形状与拖动区域"),
            )}。
          </li>
        </ul>
      </section>`;
  },
};
