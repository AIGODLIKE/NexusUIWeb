(function () {
  "use strict";

  const button = document.getElementById("scene-info");
  const output = document.getElementById("output");

  function missingResources() {
    const bad = [];
    document.querySelectorAll("img").forEach((im) => {
      if (im.complete && im.naturalWidth === 0) bad.push(im.currentSrc || im.src);
    });
    performance.getEntriesByType("resource").forEach((entry) => {
      if (entry.responseStatus && entry.responseStatus >= 400) bad.push(entry.name);
    });
    return bad;
  }

  async function callSceneInfo(payload) {
    output.textContent = "Calling…";
    try {
      const webui = window.acquireNexusWebUI();
      const result = await webui.action.call("plugin.nexus_starter.scene_info", payload);
      output.textContent = JSON.stringify(result, null, 2);
    } catch (error) {
      output.textContent = "Call failed: " + (error && error.message ? error.message : String(error));
    }
  }

  button.addEventListener("click", () => callSceneInfo());

  window.addEventListener("load", () => {
    callSceneInfo({ missingResources: missingResources() });
  });
})();
