  var DEFAULT_IMAGE_EXTENSIONS = ['.png', '.jpg', '.jpeg', '.gif', '.webp'];

  // Narrows the native file dialog filter only -- see the module docstring:
  // this is a display hint, never a security boundary (the window's declared
  // resource_io.imports.accept is what the host actually enforces).
  function globFromAccept(accept, fallback) {
    if (!accept) { return fallback ? globFromAccept(fallback) : '*'; }
    var list = (Array.isArray(accept) ? accept : String(accept).split(/[,;]+/))
      .map(function (token) { return String(token || '').trim().toLowerCase(); }).filter(Boolean);
    if (!list.length) { return fallback ? globFromAccept(fallback) : '*'; }
    var parts = [];
    list.forEach(function (trimmed) {
      if (trimmed === '*' || trimmed === '*/*') { parts.push('*'); return; }
      if (trimmed === 'image/jpeg') { parts.push('*.jpg', '*.jpeg'); return; }
      if (trimmed === 'text/plain') { parts.push('*.txt', '*.text'); return; }
      if (trimmed === 'image/*') {
        DEFAULT_IMAGE_EXTENSIONS.forEach(function (ext) { parts.push('*' + ext); });
        return;
      }
      if (trimmed.charAt(0) === '.') { parts.push('*' + trimmed); return; }
      var slash = trimmed.indexOf('/');
      if (slash > 0) {
        var suffix = trimmed.slice(slash + 1).replace('+xml', '');
        if (suffix && suffix !== '*') { parts.push('*.' + suffix); }
        return;
      }
      parts.push('*.' + trimmed.replace(/^\*?\.?/, ''));
    });
    return parts.join(';') || '*';
  }
