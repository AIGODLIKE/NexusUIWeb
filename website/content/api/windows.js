"use strict";

const SITE_API_WINDOWS = {
  id: "api-windows",
  render({ escape, link }) {
    const { code } = SITE_DOCUMENT.tools(escape);
    const definition = (name) =>
      code(name, SITE_I18N.text("公开定义"), SITE_API_SOURCES.definitions[name]);
    const types = (names) =>
      SITE_I18N.template`<details><summary>查看返回类型的完整字段</summary>${names.map(definition).join("")}</details>`;
    return /* HTML */ SITE_I18N.template` <section class="article-section">
        <h2 id="overview">声明与打开是两个步骤</h2>
        <p>
          <code>web</code>
          创建页面、尺寸和位置声明；这些调用本身不开窗。绑定后的
          <code>plugin.open_window</code>
          才请求显示。先查下面的声明，再查打开结果；完整入门见${link(
            "windows",
            SITE_I18N.text("窗口的位置、尺寸与开关"),
          )}。
        </p>
        ${code(
          SITE_I18N.text("声明一个本地工具窗口"),
          "python",
          'from .nexus_web import web\n\nspec = web.window(\n    web.local_app("web/index.html"),\n    size=web.window_size((640, 420), minimum=(360, 260)),\n    title="我的工具",\n    placement=web.window_placement("top_right", margin=(24, 24)),\n    transparent=True,\n)',
        )}
        <p>
          定义展示中的类型是返回对象和参数的准确结构，不是另一条导入内部模块的建议。优先使用
          web 声明函数；不要从类型的内部来源路径复制实现。
        </p>
      </section>
      <section class="article-section">
        <h2 id="sources">页面来源：本地、开发服务与远程页面</h2>
        ${definition("local_app")}
        <p>
          <code>path</code> 是相对于资源根的入口路径，例如 web/index.html；root
          默认 None；省略时使用 bind(..., root=...) 提供的客户端默认资源根。页面和绑定至少有一处必须提供资源根，两处都缺失会拒绝开窗。返回
          WebLocalApp，本地受信任页面可以使用框架通信。资源必须遵守插件本地资源边界，见${link(
            "page-resources",
            SITE_I18N.text("本地资源与页面限制"),
          )}。
        </p>
        <p>
          <code>auto_reload=False</code> 默认关闭。开发时 True
          会观察资源根中的改动，在写入稳定后整页刷新；不是模块热替换，没有固定刷新延迟承诺，会重置页面内存、输入或滚动状态。构建型前端应让声明指向实际可运行输出。
        </p>
        ${definition("dev_server")}
        <p>
          接受已运行的本机回环 HTTP(S) 服务地址，返回 WebDevServerApp。可调试页面交互和本机服务请求。调用 Blender 动作或订阅 Blender 状态需要在可信本地页面验收。
        </p>
        ${definition("remote_page")}
        <p>
          使用非回环 HTTPS 网址声明远程网页，返回 WebRemotePageApp。用 open_window 在 Blender 中打开后，可以操作网站本身。外部网页无法通过框架读写 Blender。
        </p>
        ${types([
          "WebLocalApp",
          "WebDevServerApp",
          "WebRemotePageApp",
          "WebWindowApp",
        ])}
      </section>
      <section class="article-section">
        <h2 id="size">window_size：大小与约束</h2>
        ${definition("window_size")}
        <p>
          initial 必填，格式为正整数的 (宽, 高)，每一维不超过 4096；minimum 和
          maximum 的尺寸也受此上限约束，默认 None，须与初始大小及彼此上下界一致。
          resizable 默认 False；只有作者明确开启 True 才允许用户从四边和四角调整窗口。返回 WebWindowSize。
        </p>
        <p>
          调整区域为整个窗口矩形，包含透明留白；上下界约束网页视口，相等时锁定对应轴。
          框架改变同一页面的可用空间，不刷新、不缩放整页；文字与按钮尺寸及响应式布局由网页负责。
          重开按声明重新规划尺寸。旧框架副本保持不可调整，作者须升级内嵌框架后明确开启。
        </p>
        <p>
          auto_fit 默认 False；明确开启 True 后，首次显示及编辑区、侧栏或显示缩放稳定变化时，按可用空间调整视口。它与 resizable 独立，不缩放页面字号。期望尺寸、空间恢复、上下限与越界限制见${link(
            "windows",
            SITE_I18N.text("动态适应编辑区空间"),
            "auto-fit",
          )}。
        </p>
        <p>avoid_side_panels 按窗口设置。True 避开与编辑区重叠的 T 工具栏和 N 面板，False 使用完整的编辑器窗口区域。省略或传 None 时，固定窗口沿用原来的位置规则，可拖边或自动适配的窗口沿用原来的避让规则。此选项只改变可用范围，窗口大小和边距仍由原声明决定。</p>
        ${definition("window_fill")}
        <p>
          window_fill 声明铺满目标编辑区的尺寸策略，默认 avoid_side_panels=False 且紧贴编辑区显示，不与 placement、resizable=True 或 auto_fit=True 混用。全屏切换、调整区域大小、开关侧栏和缩放变化都会在原地更新窗口视口，不关闭或重载页面。
        </p>
        ${types(["WebWindowSize"])}
      </section>
      <section class="article-section">
        <h2 id="placement">初始位置：九宫格与精确坐标</h2>
        ${definition("window_placement")}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="窗口位置参数"
        >
          <table>
            <thead>
              <tr>
                <th>参数</th>
                <th>默认值与含义</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>placement</td>
                <td>
                  必填：top_left、top、top_right、left、center、right、bottom_left、bottom、bottom_right，分别对应九宫格方位。
                </td>
              </tr>
              <tr>
                <td>margin</td>
                <td>
                  0；距离对应边的非负留白，单个数同时用于两轴，也可传 (x, y)。
                </td>
              </tr>
              <tr>
                <td>offset</td>
                <td>(0, 0)；在方位结果上做两轴微调，必须是有限数值。</td>
              </tr>
              <tr>
                <td>padding</td>
                <td>8；shift 越界修正使用的非负安全距离，属于宿主界面单位。</td>
              </tr>
              <tr>
                <td>overflow</td>
                <td>shift 会把越界位置移回区域；none 保留越界行为。</td>
              </tr>
              <tr>
                <td>stick</td>
                <td>
                  False；必须是布尔值。当前保存该值，不承诺持续贴边或自动重排。
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        ${definition("window_position")}
        <p>
          x、y 为宿主编辑器内容区域的局部坐标，不是显示器全局坐标，也不是网页
          CSS 坐标。其 padding、overflow、stick 与上面含义相同。两种函数均返回
          WebWindowPlacement。
        </p>
        <p>
          placement 决定初始位置。默认越界策略下，普通固定窗口按需上下平移，让标题栏可达。启用 resizable 或 auto_fit 时也可横向移回可用区域，auto_fit 还会按空间调整视口大小。overflow="none" 保留显式越界。未指定目标且无法取得区域矩形时，位置声明不会生效。
        </p>
        ${types(["WebWindowPlacement"])}
      </section>
      <section class="article-section">
        <h2 id="spec">window：组合窗口声明</h2>
        ${definition("window")}
        <div
          class="table-scroll"
          role="region"
          tabindex="0"
          aria-label="窗口声明参数"
        >
          <table>
            <thead>
              <tr>
                <th>参数</th>
                <th>用途</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>app、size</td>
                <td>
                  必填。分别来自页面来源函数和 window_size；不是字符串 URL
                  与任意字典的组合。
                </td>
              </tr>
              <tr>
                <td>title</td>
                <td>可选窗口标题，默认 None。</td>
              </tr>
              <tr>
                <td>placement</td>
                <td>可选位置声明，默认 None；需要初始方位时明确传入。</td>
              </tr>
              <tr>
                <td>browser_state</td>
                <td>可选存储范围声明，默认使用插件范围；见下一节。</td>
              </tr>
              <tr>
                <td>transparent</td>
                <td>
                  默认 None，允许本地页面提示决定；明确传 True / False
                  时以此为准。透明视觉和点击穿透是两件事，另需${link(
                    "transparent",
                    SITE_I18N.text("页面交互标记"),
                  )}。
                </td>
              </tr>
              <tr>
                <td>external_files、resource_io</td>
                <td>
                  默认
                  None；二者互斥，只用于本地页面的用户文件交互。声明不是文件路径，见${link(
                    "file-import",
                    SITE_I18N.text("文件导入"),
                  )}及${link("file-export", SITE_I18N.text("文件导出"))}，工具细节见${link(
                    "api-page-files",
                    SITE_I18N.text("网页文件工具参考"),
                  )}。
                </td>
              </tr>
              <tr>
                <td>debug_label</td>
                <td>可选诊断标签，默认 None；不决定窗口键或插件身份。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p>
          返回
          WebWindowSpec。无效页面、尺寸、位置或同时声明两种文件交互会失败，先修正声明再开窗；不能靠忽略异常获得部分有效的窗口。
        </p>
        ${types(["WebWindowSpec"])}
      </section>
      <section class="article-section">
        <h2 id="storage">browser_state：浏览器配置复用范围</h2>
        ${definition("browser_state")}
        <p>
          返回 WebBrowserStateSpec。kind 默认 plugin，决定浏览器配置与缓存的复用范围；cookie 和 localStorage 仍遵守浏览器的域与来源规则，不扩大资源、动作或页面访问权限。
        </p>
        <ul class="check-list">
          <li><code>plugin</code>：同一插件复用浏览器配置，是默认行为。</li>
          <li><code>client</code>：按客户端分开。</li>
          <li>
            <code>window</code
            >：按真实窗口实例分开，多区域实例需要独立存储时选用。
          </li>
          <li>
            <code>ephemeral</code>：临时浏览状态，不作为需要持续复用的命名存储。
          </li>
          <li>
            <code>named</code>：同一插件内的显式命名范围，必须提供非空
            name；其它 kind 不接受 name。
          </li>
        </ul>
        <p>本地页面的默认来源包含真实窗口身份。同一窗口关闭重开可复用其来源与存储，不同窗口即使使用同一目录，也不会因此共享 localStorage。跨窗口数据请用业务状态等公开接口传递，不能靠选择同一个浏览器配置范围实现。</p>
        ${types(["WebBrowserStateSpec"])}
      </section>
      <section class="article-section">
        <h2 id="target">area_target：选择编辑器区域</h2>
        ${definition("area_target")}
        <p>
          返回 WebAreaTarget，传给 open_window 的
          target，不能塞进窗口声明。scope 默认
          current，面向当前上下文区域；same_type 匹配当前 Blender
          进程所有可见窗口内同类且可绑定的编辑器区域。
        </p>
        <p>
          same_type 会从当前区域推断省略的筛选项。在着色器编辑器省略 tree_type 会匹配 ShaderNodeTree。从没有节点树类型的区域发起时，将 area_type 和 space_type 都设为 NODE_EDITOR 并省略 tree_type，可跨树匹配可绑定的节点编辑器。接口没有忽略已推断树类型的开关。
        </p>
        <p>
          existing 默认 error，遇到已有实例冲突报告失败；reuse
          只复用同一客户端、逻辑窗口键和区域中仍存在的实例。传 target 时
          replace_existing 必须保持 False，复用策略交给
          existing，不混用两种开窗策略。
        </p>
        ${types(["WebAreaTarget"])}
      </section>
      <section class="article-section">
        <h2 id="open">open_window：打开并判断结果</h2>
        <p>
          <code
            >plugin.open_window(window_key, spec, *, target=None,
            replace_existing=False)</code
          >
          返回 WebWindowOpenResult。window_key 必须非空且稳定；无 target
          时，同键已存在默认失败，replace_existing=True
          仅替换本客户端拥有的窗口，不是开关。
        </p>
        ${code(
          SITE_I18N.text("放在已有操作器 execute 内；plugin 与 spec 已准备"),
          "python",
          'result = plugin.open_window("main", spec)\nif not result.ok:\n    self.report({"ERROR"}, result.message or "窗口未能打开")\n    if result.hint:\n        self.report({"WARNING"}, result.hint)\n    return {"CANCELLED"}\nreturn {"FINISHED"}',
        )}
        <p>
          成功表示必要的宿主窗口入口已经激活；网页脚本和业务仍需检查实际状态。多实例预检失败时一个都不开；预检通过后若执行中途失败，已经成功的实例会保留，因此总体失败不代表一个窗口都没有。
        </p>
        ${types(["WebWindowOpenResult", "WebWindowInstance", "WebAreaSummary"])}
        <ul class="check-list">
          <li>
            <code>ok</code>：多实例时是所有实例成功的合取；不能只查看主实例
            state。
          </li>
          <li>
            <code>window_key / state</code>：主实例的真实键与状态；<code
              >logical_window_key</code
            >
            是逻辑组键。
          </li>
          <li>
            <code>error / message / hint</code
            >：失败分类、整体说明与可选建议。多实例时 error 优先取逐项结果中首个非空错误分类，message 是整体说明；具体失败原因检查各 instances 项的 message。
          </li>
          <li>
            <code>instances</code>：逐实例的 ok、真实键、state、target_index 和
            target 摘要。action 为 opened 或 reused，也可能为
            None；逐项处理，不假定每项都有 state。
          </li>
          <li>
            <code>target</code> 摘要仅含区域类型、空间类型、节点树类型及
            is_current，不是 Blender 区域对象。
          </li>
        </ul>
        <p>
          多实例业务记录使用返回的真实键，不自行拼接键，也不承诺它跨重启稳定。要看开关入口的完整行为，阅读${link(
            "entry-points",
            SITE_I18N.text("选择界面打开入口"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="layout">set_window_layout：原地调整窗口布局</h2>
        <p>
          <code>plugin.set_window_layout(window_key, *, size=None, placement=None)</code>
          在不关闭、不重载页面的前提下更新已打开窗口的布局，返回更新后的 WebWindowState。size 和 placement 至少传入一项。
        </p>
        <p>
          size 可传 (宽, 高) 元组、web.window_size(...) 或 web.window_fill(...)；用于原地改大小、换位置，或在浮动窗口与铺满编辑区之间无缝互切。处于铺满模式时，须传入 web.window_size(...) 才能切回浮动窗口，不能单独应用元组尺寸或 placement。
        </p>
      </section>
      <section class="article-section">
        <h2 id="close">close_window 与 close_windows</h2>
        <p>
          <code>plugin.close_window(window_key, *, reason="window_close")</code>
          关闭一个真实窗口；<code
            >plugin.close_windows(logical_window_key, *,
            reason="window_close")</code
          >
          关闭本客户端的整个逻辑组。reason
          是关闭原因字符串，一般保留默认值。两者均返回 WebWindowCloseResult。
        </p>
        ${types(["WebWindowCloseResult", "WebWindowCloseInstance"])}
        <p>
          先看 ok，再看 closed。<code>ok=True, closed=False</code>
          可以表示没有已登记窗口可关闭；<code>ok=False</code>
          是关闭失败，不能接着当作“没打开”而创建新窗口。整组结果要继续检查
          instances 中的 ok、closed、error、message 和 hint，避免遗漏部分失败。
        </p>
        <p>
          窗口键的归属受客户端限制；close_window
          不会把逻辑组键自动解释成整组，也不能关闭其他客户端的窗口。关闭窗口不释放整个插件客户端，停用时仍需${link(
            "api-entry",
            SITE_I18N.text("客户端清理"),
          )}。
        </p>
      </section>
      <section class="article-section">
        <h2 id="image-drag">通用图片拖放</h2>
        <p>
          plugin.begin_drag(window_key, preview=..., mode="release") 从本客户端的真实窗口开始图片拖放。preview 使用 WebDragPreview，开始时复制本地图片；size 和 offset 使用 CSS 像素，opacity 在 0 到 1 之间。
        </p>
        ${types(["WebDragPreview", "WebDragState", "WebDragTarget"])}
        <p>
          release 模式须接续从该网页窗口开始且仍按住的左键手势，松开时结束；异步准备后已经松开会拒绝。click 模式在下一次左键按下时结束。按 Esc、右键或窗口失焦会取消。活动范围限于开始时的同一 Blender 窗口，不承诺跨系统窗口或桌面拖放。
        </p>
        <p>
          begin_drag 返回 WebDragState；后续用 plugin.drag_state(drag_id) 查询，plugin.cancel_drag(drag_id) 取消。phase 为 dragging、dropped 或 cancelled；未知或已清理的标识返回 None。dropped 只表示手势结束，目标接收、数据复制和 Blender 修改仍由插件实现。
        </p>
        <p>
          target 可能为空。x、y 是目标编辑器内容区的物理像素坐标，原点左下；网页坐标 web_x、web_y 使用 CSS 像素，原点左上。over_web 表示命中网页，只有本客户端自己的网页才提供 window_key 和网页坐标。窗口与区域指针是瞬时定位信息，不应持久保存。
        </p>
        <p>
          全进程同时只有一次此类拖放；每客户端保留活动或最近终态，下一次开始会替换它。终态只处理一次并停止查询，避免重复创建业务对象。所属窗口关闭、宿主重载、切换文件或客户端释放会取消并清理预览。此接口不同于网页内部的数值变换，也不同于外部文件导入。
        </p>
      </section>
      <section class="article-section">
        <h2 id="browser">WebBrowser 与窗口状态</h2>
        <p>
          <code>plugin.browser(window_key)</code> 返回
          WebBrowser，使用真实窗口键。取得控制对象不代表窗口存在；具体调用仍可能失败。
        </p>
        ${definition("WebBrowser")}
        <p>
          state 查询当前状态，back 和 forward 切换历史记录，reload 重载页面，stop 停止加载。navigate 在已打开的窗口中访问 HTTP(S) 地址，从本地页面跳到外站后，外部文档无权通过框架操作 Blender。
        </p>
        ${definition("WebWindowState")}
        <p>
          所有这些方法返回 WebWindowState：status 为状态字符串，url 与 title
          可能为 None，loading 表示加载中，can_go_back / can_go_forward
          表示历史能力；error、message、hint
          用于检查失败。状态来自当前已收到的页面事件，不是等待全部脚本执行完毕的承诺。
        </p>
        <p>
          浏览器控制可能抛出 WebOperationError；返回状态也要检查
          error。参数与结果的完整客户端签名见${link(
            "api-entry",
            SITE_I18N.text("框架入口与生命周期"),
          )}，不要访问内部会话对象来替代公开状态。
        </p>
      </section>`;
  },
};
