const log = document.getElementById('events');
for (const type of ['keydown', 'keyup']) {
  document.addEventListener(type, event => {
    const {key, code, location, altKey, ctrlKey, shiftKey, metaKey} = event;
    const row = {type, key, code, location, altKey, ctrlKey, shiftKey, metaKey};
    log.append(document.createTextNode(JSON.stringify(row) + '\n'));
    if (type === 'keydown' && ((altKey && code === 'KeyK') ||
        (event.target.id === 'choice' && ctrlKey && key === 'Enter'))) {
      event.preventDefault();
    }
  });
}
