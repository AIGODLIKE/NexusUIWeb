"use strict";

const SITE_HERO_ANIMATION = {
  mount(brand) {
    const abort = new AbortController();
    const on = (node, type, callback) =>
      node.addEventListener(type, callback, { signal: abort.signal });
    const ctx = brand.getContext("2d");
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    let brandVisible = false;
    let frame = 0;
    let previousTime = 0;
    let phase = 0;
    function resize(canvas) {
      const dpr = Math.min(devicePixelRatio || 1, 1.5);
      const w = Math.round(canvas.clientWidth * dpr);
      const h = Math.round(canvas.clientHeight * dpr);
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
    }
    function drawBrand() {
      if (!brand.clientWidth || !brand.clientHeight) return;
      resize(brand);
      if (!ctx) return;
      const w = brand.width,
        h = brand.height;
      const isLight = document.documentElement.dataset.theme === "light";
      ctx.clearRect(0, 0, w, h);
      const scale = Math.min(w / 9.4, h / 3.9);
      const lines = 54,
        steps = 170;
      for (let row = 0; row < lines; row++) {
        const across = (row / (lines - 1)) * 2 - 1;
        const tone = row / (lines - 1);
        ctx.beginPath();
        for (let col = 0; col <= steps; col++) {
          const u = (col / steps) * Math.PI * 2;
          const taper = Math.pow(Math.sin(u / 2), 0.7);
          const twist = u * 1.3 + phase * 0.38;
          const x = (u - Math.PI) * 1.28;
          const y =
            Math.sin(u * 1.35 - phase * 0.55) * 0.68 +
            across * taper * Math.cos(twist) * 0.85;
          const z =
            Math.cos(u - phase * 0.35) * 0.45 +
            across * taper * Math.sin(twist) * 0.85;
          const perspective = 9 / (9 - z);
          const px = w * 0.52 + x * scale * perspective;
          const py = h * 0.5 + y * scale * perspective;
          col ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
        }
        const gradient = ctx.createLinearGradient(w * 0.05, 0, w * 0.95, 0);
        const hue = isLight ? 215 : 12 + tone * 18;
        const saturation = isLight ? 8 : 85 + tone * 5;
        const lightness = isLight ? 30 + tone * 20 : 47 + tone * 20;
        const color = `${hue},${saturation}%,${lightness}%`;
        gradient.addColorStop(0, `hsla(${color},0)`);
        gradient.addColorStop(0.32, `hsla(${color},${isLight ? 0.32 : 0.35})`);
        gradient.addColorStop(0.68, `hsla(${color},${isLight ? 0.72 : 0.85})`);
        gradient.addColorStop(1, `hsla(${color},0)`);
        ctx.strokeStyle = gradient;
        ctx.lineWidth = Math.max(0.65, w / 1600);
        ctx.stroke();
      }
    }
    function animate(time) {
      frame = 0;
      if (reduced.matches || !brandVisible || document.hidden) return;
      const elapsed = previousTime ? Math.min(time - previousTime, 50) : 0;
      previousTime = time;
      phase += elapsed * 0.0004;
      drawBrand();
      frame = requestAnimationFrame(animate);
    }
    function syncMotion() {
      cancelAnimationFrame(frame);
      frame = 0;
      previousTime = 0;
      if (ctx && !reduced.matches && brandVisible && !document.hidden)
        frame = requestAnimationFrame(animate);
    }
    on(reduced, "change", syncMotion);
    on(document, "visibilitychange", syncMotion);
    on(window, "site-theme-change", drawBrand);
    const observer = new IntersectionObserver((entries) => {
      brandVisible = entries[0].isIntersecting;
      syncMotion();
    });
    observer.observe(brand);
    const sizeObserver = new ResizeObserver(drawBrand);
    sizeObserver.observe(brand);
    drawBrand();
    syncMotion();
    return () => {
      abort.abort();
      observer.disconnect();
      sizeObserver.disconnect();
      cancelAnimationFrame(frame);
    };
  },
};
