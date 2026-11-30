window.EXCALIDRAW_ASSET_PATH = './assets/'
for (const [target, names] of [
  [window, ['showOpenFilePicker', 'showSaveFilePicker', 'showDirectoryPicker']],
  [Window.prototype, ['showOpenFilePicker', 'showSaveFilePicker', 'showDirectoryPicker']],
  [HTMLInputElement.prototype, ['showPicker']],
]) {
  for (const name of names) {
    try { delete target[name] } catch (_error) { /* use the available browser capability */ }
  }
}
