"use strict";

const SITE_GUIDE_INPUT = {
  id: "input",
  render({ link }) {
    return /* HTML */ SITE_I18N.template`<section class="article-section">
        <h2 id="focus">先记住焦点属于谁</h2>
        <p>
          点击网页窗口通常会让它获得焦点。聚焦期间可映射的键盘输入交给网页；想恢复
          Blender 操作，点击窗口外或穿透区域。不能假定某些快捷键始终留给
          Blender。
        </p>
        <p>
          另一个持续监听键盘的插件也可能影响输入归属。不要在网页里复制一整套
          Blender 快捷键来掩盖焦点问题。
        </p>
      </section>
      <section class="article-section">
        <h2 id="text">文字编辑与中文输入</h2>
        <ol class="article-steps">
          <li>
            先用普通 input 或 textarea
            验证输入、选择、删除和换行，再接入复杂编辑器。
          </li>
          <li>
            测试中文候选、确认和取消；确认输入后没有重复字符，候选位置靠近当前输入框。
          </li>
          <li>
            检查 Ctrl+A、Ctrl+C、Ctrl+V、Ctrl+X
            在实际输入框中的行为；不要拦截全部键盘事件。
          </li>
          <li>
            只在自己的快捷键确实被处理时阻止默认输入，避免在刚打开的输入框里多出触发快捷键的字符。
          </li>
        </ol>
        <p>
          普通展示文字需要选择时，检查选择标记和
          CSS；标题拖动区里的自定义输入组件要排除拖动。
        </p>
      </section>
      <section class="article-section">
        <h2 id="pointer">指针、滚轮与拖动</h2>
        <p>
          按钮按下后移动到窗口边缘、松开，再移回时，控件不应一直处于按下状态。滑块、画布拖动等连续操作需处理取消和组件卸载。网页内滚动容器应先检查自己的高度与
          overflow，不能只凭窗口声明推断滚动范围。
        </p>
        <p>
          桌面文件拖入由宿主转换为资源事件，不是普通 HTML5
          drop；见${link("file-import", SITE_I18N.text("拖入、粘贴与选择文件"))}。
        </p>
        <p>
          从插件网页向 Blender 编辑器拖放图片预览，使用插件侧的${link("api-windows", SITE_I18N.text("通用图片拖放"), "image-drag")}；目标接收和业务修改仍由插件处理。
        </p>
      </section>
      <section class="article-section">
        <h2 id="select">普通下拉控件与自定义下拉不同</h2>
        <p>
          macOS 可信本地页面中的普通单选 select，满足启用、非 multiple、size
          不超过 1、选项数为 1 至 256
          时，框架可自动转接为系统菜单。页面无需添加私有接口或平台判断。自定义组件的下拉仍由组件本身负责显示与交互。
        </p>
        <p>
          多选、展开列表、外部页面和非主页面框架不属于这条自动转接范围。不要为了调用内部系统菜单而依赖框架私有实现。
        </p>
      </section>
      <section class="article-section">
        <h2 id="accept">检查真实输入，不只看截图</h2>
        <ul class="check-list">
          <li>输入框：中文、复制粘贴、选择文本以及焦点转移。</li>
          <li>按钮：快速重复操作是否被正确处理，失败后是否恢复可用。</li>
          <li>弹出层：实际展开，内容可见且可点击。</li>
          <li>连续操作：拖出边界、取消、关闭窗口后不残留按下状态。</li>
          <li>缩放：文字仍可读，点击位置与控件一致。</li>
        </ul>
        <p>
          上述输入手感与连续行为需要在实际 Blender
          中体验。浏览器预览与静态页面检查不能替代它们。
        </p>
      </section>`;
  },
};
