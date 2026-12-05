/* DeepFind — background snowfall
   A quiet canvas drift: layered flakes, gentle wind, pauses when hidden. */
(() => {
  "use strict";

  const canvas = document.getElementById("snow");
  if (!canvas) return;

  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  if (reduced.matches) return;

  const ctx = canvas.getContext("2d", { alpha: true });
  if (!ctx) return;

  let width = 0;
  let height = 0;
  let dpr = 1;
  let raf = 0;
  let last = 0;
  let running = false;
  let flakes = [];
  let pointerX = 0;
  let pointerY = 0;
  let pointerActive = false;

  const rand = (min, max) => min + Math.random() * (max - min);

  function resize() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    width = window.innerWidth;
    height = window.innerHeight;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    buildFlakes();
  }

  function buildFlakes() {
    const target = Math.max(34, Math.min(150, Math.round((width * height) / 16000)));
    flakes = Array.from({ length: target }, () => makeFlake(true));
  }

  function makeFlake(spread) {
    const depth = Math.random();
    const radius = 0.55 + depth * 1.85;
    return {
      x: rand(-20, width + 20),
      y: spread ? rand(-height, height) : rand(-40, -8),
      r: radius,
      vy: 12 + depth * 34,
      vx: -6 + depth * 9,
      drift: rand(0.25, 1.1),
      phase: rand(0, Math.PI * 2),
      alpha: 0.16 + depth * 0.5,
      depth,
    };
  }

  function frame(now) {
    if (!running) return;
    if (!last) last = now;
    const dt = Math.min((now - last) / 1000, 0.05);
    last = now;

    ctx.clearRect(0, 0, width, height);

    const time = now / 1000;

    for (const flake of flakes) {
      const sway = Math.sin(time * flake.drift + flake.phase) * (5 + flake.depth * 14);
      let vx = flake.vx + sway * 0.18;

      if (pointerActive) {
        const dx = flake.x - pointerX;
        const dy = flake.y - pointerY;
        const dist = Math.hypot(dx, dy);
        if (dist < 190 && dist > 0.001) {
          const push = (1 - dist / 190) * 26 * (0.4 + flake.depth);
          vx += (dx / dist) * push;
        }
      }

      flake.x += (vx + sway) * dt;
      flake.y += flake.vy * dt;

      if (flake.y - flake.r > height + 10) {
        Object.assign(flake, makeFlake(false));
        flake.y = rand(-30, -6);
      }
      if (flake.x < -30) flake.x = width + 24;
      if (flake.x > width + 30) flake.x = -24;

      ctx.beginPath();
      ctx.globalAlpha = flake.alpha;
      ctx.fillStyle = flake.depth > 0.72 ? "#eaf6fb" : "#cfe6f0";
      ctx.arc(flake.x, flake.y, flake.r, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.globalAlpha = 1;
    raf = requestAnimationFrame(frame);
  }

  function start() {
    if (running || document.hidden) return;
    running = true;
    last = 0;
    raf = requestAnimationFrame(frame);
  }

  function stop() {
    running = false;
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
  }

  function onVisibility() {
    if (document.hidden) stop();
    else start();
  }

  let resizeTimer = 0;
  function onResize() {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(resize, 140);
  }

  function onPointerMove(event) {
    pointerActive = true;
    pointerX = event.clientX;
    pointerY = event.clientY;
  }

  function onPointerLeave() {
    pointerActive = false;
  }

  window.addEventListener("resize", onResize, { passive: true });
  document.addEventListener("visibilitychange", onVisibility);
  window.addEventListener("pointermove", onPointerMove, { passive: true });
  window.addEventListener("pointerleave", onPointerLeave, { passive: true });

  reduced.addEventListener?.("change", (event) => {
    if (event.matches) {
      stop();
      ctx.clearRect(0, 0, width, height);
    } else {
      start();
    }
  });

  resize();
  start();
})();
