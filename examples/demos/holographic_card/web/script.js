const card = document.querySelector(".card");
const rotator = document.querySelector(".card__rotator");
let i18nMessages = Object.create(null);

function t(key, fallback) {
  return String(i18nMessages[key] ?? fallback ?? key);
}

function applyI18n(snapshot) {
  const item = snapshot?.item || {};
  i18nMessages = item.messages || Object.create(null);
  document.documentElement.lang = item.locale || "en";
  document.title = t("page.title", "Nexus UI Web · Holographic Card");
  document.querySelectorAll("[data-i18n-aria-label]").forEach((element) => {
    element.setAttribute("aria-label", t(element.dataset.i18nAriaLabel, element.getAttribute("aria-label")));
  });
  document.querySelectorAll("[data-i18n-alt]").forEach((element) => {
    element.setAttribute("alt", t(element.dataset.i18nAlt, element.getAttribute("alt")));
  });
}

async function startI18n() {
  const startedAt = Date.now();
  while (Date.now() - startedAt < 5000) {
    const acquire = window.acquireNexusWebUI;
    const webui = typeof acquire === "function" ? acquire() : null;
    if (webui) {
      try {
        await webui.ready();
        await webui.state.subscribe("plugin.i18n", {}, applyI18n);
      } catch (_error) {
        // The standalone preview intentionally remains usable in English.
      }
      return;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 16));
  }
}

void startI18n();

const rotationSpring = createSpring({ x: 0, y: 0 });
const backgroundSpring = createSpring({ x: 50, y: 50 });
const pointerSpring = createSpring({ x: 50, y: 50, effectIntensity: 0.18 });
const springs = [rotationSpring, backgroundSpring, pointerSpring];

let frameId = null;
let lastTimestamp = 0;
let resetTimer = null;
let springSettings;

const springInteractSettings = {
  stiffness: 0.066,
  damping: 0.25,
};

const springReturnSettings = {
  stiffness: 0.012,
  damping: 0.062,
};

springSettings = springInteractSettings;

if (card && rotator) {
  card.addEventListener("pointermove", handlePointerMove);
  card.addEventListener("pointerleave", handlePointerLeave);
  card.addEventListener("pointercancel", handlePointerLeave);
}

function setRotation({ x, y }) {
  rotator.style.setProperty("--tilt-left-right", `${x}deg`);
  rotator.style.setProperty("--tilt-up-down", `${y}deg`);
}

function setShineBackground({ x, y }) {
  rotator.style.setProperty("--background-x", `${x}%`);
  rotator.style.setProperty("--background-y", `${y}%`);
}

function getPointerDistanceFromCenter(x, y) {
  const distance = Math.hypot(x - 50, y - 50) / 50;

  return round(clamp(distance, 0, 1));
}

function setPointer({ x, y, effectIntensity }) {
  const safeX = clamp(x);
  const safeY = clamp(y);
  const safeEffectIntensity = clamp(effectIntensity, 0, 1);

  rotator.style.setProperty("--pointer-x", `${safeX}%`);
  rotator.style.setProperty("--pointer-y", `${safeY}%`);
  rotator.style.setProperty("--sparkle-x", `${round((safeX - 50) * 0.18)}px`);
  rotator.style.setProperty("--sparkle-y", `${round((safeY - 50) * 0.18)}px`);
  rotator.style.setProperty(
    "--pointer-from-center",
    getPointerDistanceFromCenter(safeX, safeY),
  );
  rotator.style.setProperty("--effect-intensity", safeEffectIntensity);
}

function applyVisualState() {
  setRotation({
    x: round(rotationSpring.current.x),
    y: round(rotationSpring.current.y),
  });

  setShineBackground({
    x: round(backgroundSpring.current.x),
    y: round(backgroundSpring.current.y),
  });

  setPointer({
    x: round(pointerSpring.current.x),
    y: round(pointerSpring.current.y),
    effectIntensity: round(pointerSpring.current.effectIntensity),
  });
}

function animateCard(timestamp) {
  if (!lastTimestamp) {
    lastTimestamp = timestamp;
  }

  const deltaTime = Math.min((timestamp - lastTimestamp) / 16.666, 4);
  lastTimestamp = timestamp;

  springs.forEach((spring) => {
    updateSpring(spring, deltaTime);
  });

  if (springs.every(isCloseToTarget)) {
    springs.forEach(finishSpringAtTarget);
    applyVisualState();
    frameId = null;
    lastTimestamp = 0;
    return;
  }

  applyVisualState();
  frameId = requestAnimationFrame(animateCard);
}

function startAnimation() {
  if (frameId === null) {
    frameId = requestAnimationFrame(animateCard);
  }
}

function handlePointerMove(event) {
  clearTimeout(resetTimer);
  resetTimer = null;
  springSettings = springInteractSettings;

  const rect = card.getBoundingClientRect();
  const pointerPosition = {
    x: event.clientX - rect.left,
    y: event.clientY - rect.top,
  };

  const pointer = {
    x: round(clamp((pointerPosition.x / rect.width) * 100)),
    y: round(clamp((pointerPosition.y / rect.height) * 100)),
  };

  const center = {
    x: pointer.x - 50,
    y: pointer.y - 50,
  };

  setSpringTarget(rotationSpring, {
    x: round(-(center.x / 3.4)),
    y: round(center.y / 3.4),
  });

  setSpringTarget(backgroundSpring, {
    x: mapRange(pointer.x, 0, 100, 36, 64),
    y: mapRange(pointer.y, 0, 100, 32, 68),
  });

  setSpringTarget(pointerSpring, {
    x: pointer.x,
    y: pointer.y,
    effectIntensity: 1,
  });

  startAnimation();
}

function handlePointerLeave(_event, delay = 500) {
  clearTimeout(resetTimer);

  resetTimer = setTimeout(() => {
    springSettings = springReturnSettings;
    setSpringTarget(rotationSpring, { x: 0, y: 0 });
    setSpringTarget(backgroundSpring, { x: 50, y: 50 });
    setSpringTarget(pointerSpring, { x: 50, y: 50, effectIntensity: 0.18 });
    resetTimer = null;
    startAnimation();
  }, delay);
}

function mapRange(value, fromMin, fromMax, toMin, toMax) {
  const progress = (value - fromMin) / (fromMax - fromMin);

  return round(toMin + progress * (toMax - toMin));
}

function clamp(value, min = 0, max = 100) {
  return Math.min(Math.max(value, min), max);
}

function round(value, precision = 3) {
  return Number(value.toFixed(precision));
}

function createSpring(initialValue) {
  const axes = Object.keys(initialValue);

  return {
    axes,
    current: { ...initialValue },
    target: { ...initialValue },
    velocity: Object.fromEntries(axes.map((axis) => [axis, 0])),
  };
}

function setSpringTarget(spring, value) {
  Object.assign(spring.target, value);
}

function resetSpringVelocity(spring) {
  spring.axes.forEach((axis) => {
    spring.velocity[axis] = 0;
  });
}

function updateSpring(spring, deltaTime) {
  spring.axes.forEach((axis) => {
    const distance = spring.target[axis] - spring.current[axis];

    spring.velocity[axis] += distance * springSettings.stiffness * deltaTime;
    spring.velocity[axis] *= Math.pow(1 - springSettings.damping, deltaTime);
    spring.current[axis] += spring.velocity[axis] * deltaTime;
  });
}

const STOP_THRESHOLD = 0.001;

function isCloseToTarget(spring) {
  return spring.axes.every((axis) => {
    const distance = Math.abs(spring.target[axis] - spring.current[axis]);
    const speed = Math.abs(spring.velocity[axis]);

    return distance < STOP_THRESHOLD && speed < STOP_THRESHOLD;
  });
}

function finishSpringAtTarget(spring) {
  spring.current = { ...spring.target };
  resetSpringVelocity(spring);
}
