const app = document.getElementById("app");

app.innerHTML = `
  <section class="panel">
    <h1>Scene Overview</h1>
    <p>This is the application content area; the outer host handles window hit testing, dragging, and closing.</p>
    <button id="ping" type="button">Get Scene Info</button>
    <pre id="output">Not called yet</pre>
  </section>
`;

document.getElementById("ping").addEventListener("click", async () => {
  const output = document.getElementById("output");
  output.textContent = "Calling…";
  try {
    const webui = window.acquireNexusWebUI();
    const result = await webui.action.call("plugin.nexus_starter.scene_info");
    output.textContent = JSON.stringify(result, null, 2);
  } catch (error) {
    output.textContent = "Call failed: " + (error && error.message ? error.message : String(error));
  }
});
