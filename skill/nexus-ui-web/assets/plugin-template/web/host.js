(function () {
  "use strict";

  const closeButton = document.getElementById("close");
  if (!closeButton) {
    return;
  }
  closeButton.addEventListener("click", async () => {
    try {
      await window.acquireNexusWebUI().window.close();
    } catch (error) {
      closeButton.title = "Close failed: " + (error && error.message ? error.message : String(error));
    }
  });
})();
