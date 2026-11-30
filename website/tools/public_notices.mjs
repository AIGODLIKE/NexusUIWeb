import { escape } from "./article_pages.mjs";

const localSections = {
  "assets/blender-icons/来源.md": "icon-origins",
  "assets/blender-icons/COPYING": "blender-copying",
  "assets/blender-icons/GPL-license.txt": "blender-license",
  "NOTICE.md": "site-notices",
};
function paragraphs(source) {
  const inline = text => escape(text)
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, target) => {
      const id = localSections[target];
      if (id) return '<a href="#/guide/license?at=' + id + '">' + label + '</a>';
      if (/^https:\/\/(?:www\.blender\.org|projects\.blender\.org|raw\.githubusercontent\.com)\//.test(target))
        return '<a href="' + target + '">' + label + '</a>';
      throw Error("Unknown website notice reference: " + target);
    }).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return source.trim().replace(/^# [^\n]+\n+/, "").split(/\n\s*\n/).map(block => {
    if (block.startsWith("##")) return "<h3>" + inline(block.replace(/^#+ /, "")) + "</h3>";
    if (block.startsWith("- ")) return "<ul>" + block.split(/\n- /).map(s => "<li>" + inline(s.replace(/^- /, "")) + "</li>").join("") + "</ul>";
    return "<p>" + inline(block.replace(/\n/g, " ")) + "</p>";
  }).join("");
}
export function publicNotices(lang, read) {
  const zh = lang === "zh";
  const title = (cn, en) => zh ? cn : en;
  const section = (id, heading, body) => '<section class="article-section" style="overflow-wrap:anywhere"><h2 id="' + id + '">' + heading + '</h2>' + body + '</section>';
  const legal = text => '<p style="white-space:pre-wrap;overflow-wrap:anywhere">' + escape(text.trim()) + '</p>';
  const origin = read("assets/blender-icons/来源.md").replace(/源码快照 `[a-f0-9]{40}`/, "源码快照");
  return section("site-notices", title("网站声明", "Website notice"),
    "<p>" + title("网站界面、文档和交互模拟中的自有部分使用 Apache-2.0。图标归属和第三方许可单独列在下一节。", "Project-owned website UI, documentation and simulations use Apache-2.0. The next section lists third-party artwork and licenses.") + "</p>" + paragraphs(read("NOTICE.md"))) +
    section("third-party-notices", title("网站第三方说明", "Website third-party notices"), paragraphs(read("THIRD_PARTY_LICENSES.md")) +
      '<p><a href="#/guide/license?at=icon-origins">' + title("查看 Blender 图标的出处与转换说明", "Blender icon provenance and conversions") + '</a></p>') +
    section("icon-origins", title("Blender 图标来源", "Blender icon sources (Chinese original)"), '<div lang="zh-CN">' + paragraphs(origin) + '</div>') +
    section("blender-copying", title("Blender 版权说明", "Blender copyright notice"), legal(read("assets/blender-icons/COPYING"))) +
    section("blender-license", title("Blender 图标许可原文", "Blender icon license text"), legal(read("assets/blender-icons/GPL-license.txt"))) +
    section("apache-license", title("Apache-2.0 许可原文", "Apache License 2.0"), legal(read("LICENSE")));
}
