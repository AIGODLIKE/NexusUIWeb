const liveChip = document.querySelector(".status-chip.is-hot");
const tabButtons = document.querySelectorAll(".tab-button");
const pressableButtons = document.querySelectorAll(".tab-button, .icon-button, .primary-button");
const nativeSelects = document.querySelectorAll("select.native-select");
const drawnSelects = document.querySelectorAll(".drawn-select");
const nativeInputs = document.querySelectorAll("input");
const suggestInputs = document.querySelectorAll(".drawn-suggest");
const contextProbe = document.querySelector(".context-probe");
let fallbackPopup = null;
let fallbackOwner = null;
let fallbackActiveOption = null;
let fallbackCloseHandlers = [];
let suppressedSuggestPopupInput = null;
let i18nMessages = Object.create(null);

function t(key, values = {}, fallback = key) {
  let text = String(i18nMessages[key] ?? fallback);
  Object.entries(values).forEach(([name, value]) => {
    text = text.replaceAll(`{${name}}`, String(value));
  });
  return text;
}

function applyI18n(snapshot) {
  const item = snapshot?.item || {};
  i18nMessages = item.messages || Object.create(null);
  document.documentElement.lang = item.locale || "en";
  document.title = t("page.title", {}, "Nexus UI Web · Floating UI");

  document.querySelectorAll("[data-i18n]").forEach((element) => {
    element.textContent = t(element.dataset.i18n, {}, element.textContent);
  });
  document.querySelectorAll("[data-i18n-aria-label]").forEach((element) => {
    element.setAttribute(
      "aria-label",
      t(element.dataset.i18nAriaLabel, {}, element.getAttribute("aria-label")),
    );
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((element) => {
    element.setAttribute(
      "placeholder",
      t(element.dataset.i18nPlaceholder, {}, element.getAttribute("placeholder")),
    );
  });

  closeFallbackPopup();
  drawnSelects.forEach((control) => {
    setDrawnSelectLabel(control, selectedDrawnOption(control, selectOptions(control)));
  });
}

function setStatus(text) {
  liveChip.textContent = text;
}

function press(button) {
  button.classList.add("is-pressed");
  window.setTimeout(() => button.classList.remove("is-pressed"), 150);
}

function closeFallbackPopup({ restoreFocus = false } = {}) {
  const owner = fallbackOwner;

  if (fallbackPopup) {
    fallbackPopup.remove();
  }

  fallbackCloseHandlers.forEach((release) => release());
  fallbackCloseHandlers = [];

  if (owner) {
    owner.setAttribute("aria-expanded", "false");
    owner.removeAttribute("aria-controls");
    owner.removeAttribute("aria-activedescendant");
  }

  fallbackPopup = null;
  fallbackOwner = null;
  fallbackActiveOption = null;

  if (restoreFocus && owner) {
    owner.focus();
  }
}

function positionFallbackPopup(control, popup) {
  const viewportWidth = document.documentElement.clientWidth || window.innerWidth;
  const viewportHeight = document.documentElement.clientHeight || window.innerHeight;
  const anchor = control.getBoundingClientRect();
  const edge = 8;
  const gap = 4;
  const width = Math.min(Math.max(anchor.width, 180), Math.max(120, viewportWidth - edge * 2));

  popup.style.width = `${Math.round(width)}px`;
  popup.style.maxHeight = `${Math.round(Math.min(260, viewportHeight - edge * 2))}px`;
  popup.style.left = "0";
  popup.style.top = "0";
  popup.style.visibility = "hidden";
  document.body.appendChild(popup);

  const popupHeight = popup.offsetHeight;
  const below = anchor.bottom + gap;
  const top =
    below + popupHeight <= viewportHeight - edge
      ? below
      : Math.max(edge, anchor.top - gap - popupHeight);
  const left = Math.min(
    Math.max(edge, anchor.left),
    Math.max(edge, viewportWidth - width - edge),
  );

  popup.style.left = `${Math.round(left)}px`;
  popup.style.top = `${Math.round(top)}px`;
  popup.style.visibility = "visible";
}

function openFallbackPopup(control, popup, options = {}) {
  if (fallbackOwner === control && options.toggle) {
    closeFallbackPopup({ restoreFocus: true });
    return false;
  }

  closeFallbackPopup();
  fallbackOwner = control;
  fallbackPopup = popup;
  control.setAttribute("aria-expanded", "true");
  control.setAttribute("aria-controls", popup.id);
  positionFallbackPopup(control, popup);

  const closeOnPointerDown = (event) => {
    if (event.target === control || popup.contains(event.target)) {
      return;
    }
    closeFallbackPopup();
  };
  const closeOnKeyDown = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeFallbackPopup({ restoreFocus: true });
    }
  };
  const closeOnResize = () => closeFallbackPopup();

  document.addEventListener("pointerdown", closeOnPointerDown, true);
  document.addEventListener("keydown", closeOnKeyDown);
  window.addEventListener("resize", closeOnResize);
  fallbackCloseHandlers = [
    () => document.removeEventListener("pointerdown", closeOnPointerDown, true),
    () => document.removeEventListener("keydown", closeOnKeyDown),
    () => window.removeEventListener("resize", closeOnResize),
  ];
  return true;
}

function createFallbackPopup(control) {
  const popup = document.createElement("div");
  popup.id = `${control.id}-listbox`;
  popup.className = "fallback-popup";
  popup.setAttribute("role", "listbox");
  popup.setAttribute("aria-label", control.getAttribute("aria-label") || "");
  popup.setAttribute("data-nexus-window", "");
  popup.setAttribute("data-nexus-hit", "rect");
  popup.setAttribute("data-nexus-no-drag", "");
  return popup;
}

function fallbackOptions(popup) {
  return Array.from(popup.querySelectorAll(".fallback-option"));
}

function setActiveFallbackOption(control, popup, activeOption, { moveFocus = false } = {}) {
  const optionElements = fallbackOptions(popup);
  const focusMovesToOption = control.matches(".drawn-select");

  optionElements.forEach((option) => {
    const isActive = option === activeOption;
    option.setAttribute("aria-selected", String(isActive));
    option.tabIndex = focusMovesToOption && isActive ? 0 : -1;
  });

  fallbackActiveOption = activeOption;
  if (!activeOption) {
    control.removeAttribute("aria-activedescendant");
    return;
  }

  if (focusMovesToOption) {
    control.removeAttribute("aria-activedescendant");
    if (moveFocus) {
      activeOption.focus();
    }
  } else {
    control.setAttribute("aria-activedescendant", activeOption.id);
  }
  activeOption.scrollIntoView({ block: "nearest" });
}

function moveActiveFallbackOption(control, popup, offset, { moveFocus = false } = {}) {
  const optionElements = fallbackOptions(popup);
  if (!optionElements.length) {
    return;
  }

  const activeIndex = optionElements.indexOf(fallbackActiveOption);
  let nextIndex = offset < 0 ? optionElements.length - 1 : 0;
  if (activeIndex !== -1) {
    nextIndex = (activeIndex + offset + optionElements.length) % optionElements.length;
  }
  setActiveFallbackOption(control, popup, optionElements[nextIndex], { moveFocus });
}

function parseJsonList(value) {
  try {
    const parsed = JSON.parse(value || "[]");
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function selectOptions(control) {
  return parseJsonList(control.dataset.options).map((option) => ({
    value: String(option.value || ""),
    label: t(option.labelKey, {}, option.label || option.value || ""),
    status: t(option.statusKey, {}, option.status || ""),
  }));
}

function selectedDrawnOption(control, options) {
  return options.find((option) => option.value === control.dataset.value) || options[0] || null;
}

function setDrawnSelectLabel(control, option) {
  const label = control.querySelector(".drawn-select-label");
  if (label && option) {
    label.textContent = option.label;
  }
}

function commitDrawnSelectOption(control, option) {
  control.dataset.value = option.value;
  setDrawnSelectLabel(control, option);
  closeFallbackPopup({ restoreFocus: true });
  control.dispatchEvent(new Event("input", { bubbles: true }));
  control.dispatchEvent(new Event("change", { bubbles: true }));
}

function openSelectPopup(control) {
  const options = selectOptions(control);
  const selected = selectedDrawnOption(control, options);
  if (!options.length) {
    closeFallbackPopup();
    return;
  }

  const popup = createFallbackPopup(control);

  options.forEach((option, index) => {
    const item = document.createElement("button");
    item.id = `${popup.id}-option-${index}`;
    item.type = "button";
    item.tabIndex = -1;
    item.className = "fallback-option";
    item.textContent = option.label;
    item.setAttribute("role", "option");
    item.setAttribute("aria-selected", "false");
    let committed = false;

    const commit = (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (committed) {
        return;
      }
      committed = true;
      commitDrawnSelectOption(control, option);
    };

    item.addEventListener("pointerdown", commit);
    item.addEventListener("click", commit);

    popup.appendChild(item);
  });

  if (!openFallbackPopup(control, popup, { toggle: true })) {
    return;
  }

  const optionElements = fallbackOptions(popup);
  const selectedIndex = Math.max(
    0,
    options.findIndex((option) => option.value === selected?.value),
  );
  setActiveFallbackOption(control, popup, optionElements[selectedIndex], { moveFocus: true });

  popup.addEventListener("keydown", (event) => {
    if (fallbackOwner !== control || fallbackPopup !== popup) {
      return;
    }

    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      moveActiveFallbackOption(control, popup, event.key === "ArrowDown" ? 1 : -1, {
        moveFocus: true,
      });
      return;
    }

    if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      const targetIndex = event.key === "Home" ? 0 : optionElements.length - 1;
      setActiveFallbackOption(control, popup, optionElements[targetIndex], { moveFocus: true });
      return;
    }

    if ((event.key === "Enter" || event.key === " ") && fallbackActiveOption) {
      event.preventDefault();
      fallbackActiveOption.click();
    }
  });
}

function suggestOptionsForInput(input) {
  const suggestions = parseJsonList(input.dataset.suggestionKeys).map((key) => t(key));
  const query = input.value.trim().toLowerCase();
  return suggestions.filter((value) => {
    return !query || value.toLowerCase().includes(query);
  });
}

function commitSuggestOption(input, option) {
  suppressedSuggestPopupInput = input;
  input.value = option;
  closeFallbackPopup();
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.dispatchEvent(new Event("change", { bubbles: true }));
  input.focus();
  window.setTimeout(() => {
    if (suppressedSuggestPopupInput === input) {
      suppressedSuggestPopupInput = null;
    }
  }, 0);
}

function openSuggestPopup(input) {
  if (suppressedSuggestPopupInput === input) {
    return;
  }
  const options = suggestOptionsForInput(input);
  if (!options.length) {
    closeFallbackPopup();
    return;
  }

  const popup = createFallbackPopup(input);

  options.forEach((option, index) => {
    const item = document.createElement("button");
    item.id = `${popup.id}-option-${index}`;
    item.type = "button";
    item.tabIndex = -1;
    item.className = "fallback-option";
    item.textContent = option;
    item.setAttribute("role", "option");
    item.setAttribute("aria-selected", "false");
    let committed = false;

    const commit = (event) => {
      event.preventDefault();
      event.stopPropagation();
      if (committed) {
        return;
      }
      committed = true;
      commitSuggestOption(input, option);
    };

    item.addEventListener("pointerdown", commit);
    item.addEventListener("click", commit);

    popup.appendChild(item);
  });

  openFallbackPopup(input, popup);
  setActiveFallbackOption(input, popup, null);
}

tabButtons.forEach((button) => {
  button.addEventListener("click", () => {
    tabButtons.forEach((tab) => {
      tab.classList.remove("is-active");
      tab.setAttribute("aria-selected", "false");
    });

    button.classList.add("is-active");
    button.setAttribute("aria-selected", "true");
    setStatus(button.textContent);
  });
});

drawnSelects.forEach((control) => {
  const options = selectOptions(control);
  setDrawnSelectLabel(control, selectedDrawnOption(control, options));

  control.addEventListener("pointerdown", (event) => {
    if (event.button === 0) {
      event.preventDefault();
      openSelectPopup(control);
    }
    setStatus(t("status.selectDown", {}, "Pressed"));
  });

  control.addEventListener("mousedown", (event) => {
    if (event.button === 0) {
      event.preventDefault();
    }
    setStatus(t("status.selectMouse", {}, "Pointer Input"));
  });

  control.addEventListener("click", (event) => {
    event.preventDefault();
    setStatus(t("status.selectClick", {}, "Selected"));
  });

  control.addEventListener("keydown", (event) => {
    if (
      event.key === " " ||
      event.key === "Enter" ||
      event.key === "ArrowDown" ||
      event.key === "ArrowUp"
    ) {
      event.preventDefault();
      openSelectPopup(control);
    }
  });

  control.addEventListener("focus", () => {
    const selected = selectedDrawnOption(control, selectOptions(control));
    setStatus(selected?.status || t("status.select", {}, "Select"));
  });

  control.addEventListener("change", () => {
    const selected = selectedDrawnOption(control, selectOptions(control));
    setStatus(selected?.status || selected?.label || t("status.mode", {}, "Mode"));
  });
});

nativeSelects.forEach((select) => {
  select.addEventListener("focus", () => {
    const selectedOption = select.selectedOptions[0];
    setStatus(
      t(selectedOption?.dataset.statusKey, {}, selectedOption?.textContent || t("status.select", {}, "Select")),
    );
  });

  select.addEventListener("change", () => {
    const selectedOption = select.selectedOptions[0];
    setStatus(
      t(selectedOption?.dataset.statusKey, {}, selectedOption?.textContent || t("status.mode", {}, "Mode")),
    );
  });
});

nativeInputs.forEach((input) => {
  const updateInputStatus = () => {
    setStatus(t(input.dataset.statusKey, {}, t("status.input", {}, "Input")));
  };

  input.addEventListener("focus", updateInputStatus);
  input.addEventListener("change", updateInputStatus);
  input.addEventListener("input", updateInputStatus);
});

suggestInputs.forEach((input) => {
  input.addEventListener("pointerdown", (event) => {
    if (event.button === 0) {
      window.setTimeout(() => openSuggestPopup(input), 0);
    }
  });

  input.addEventListener("focus", () => {
    openSuggestPopup(input);
  });

  input.addEventListener("input", () => {
    openSuggestPopup(input);
  });

  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (fallbackOwner !== input || !fallbackPopup) {
        openSuggestPopup(input);
      }
      if (fallbackOwner === input && fallbackPopup) {
        moveActiveFallbackOption(input, fallbackPopup, event.key === "ArrowDown" ? 1 : -1);
      }
      return;
    }

    if (event.key === "Enter" && fallbackOwner === input && fallbackActiveOption) {
      event.preventDefault();
      fallbackActiveOption.click();
      return;
    }

    if (event.key === "Escape" && fallbackOwner === input) {
      event.preventDefault();
      closeFallbackPopup({ restoreFocus: true });
    }
  });
});

if (contextProbe) {
  contextProbe.addEventListener("contextmenu", () => {
    setStatus(t(contextProbe.dataset.statusKey, {}, t("status.menu", {}, "Menu")));
  });
}

pressableButtons.forEach((button) => {
  button.addEventListener("click", () => {
    press(button);

    if (button.matches(".icon-button")) {
      const isPressed = button.getAttribute("aria-pressed") === "true";
      button.setAttribute("aria-pressed", String(!isPressed));
      setStatus(button.getAttribute("aria-label") || t("status.tool", {}, "Tool"));
      return;
    }

    if (button.dataset.action === "run") {
      button.classList.add("is-confirmed");
      window.setTimeout(() => button.classList.remove("is-confirmed"), 520);
    }

    if (button.hasAttribute("aria-pressed")) {
      const isPressed = button.getAttribute("aria-pressed") === "true";
      button.setAttribute("aria-pressed", String(!isPressed));
    }

    setStatus(
      button.dataset.action
        ? t(`action.${button.dataset.action}`, {}, button.textContent)
        : button.textContent || t("status.ready", {}, "Ready"),
    );
  });
});

async function waitForNexusWebUI(timeoutMs = 5000) {
  const startedAt = Date.now();
  while (Date.now() - startedAt < timeoutMs) {
    const acquire = window.acquireNexusWebUI;
    const webui = typeof acquire === "function" ? acquire() : null;
    if (webui) {
      return webui;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 50));
  }
  return null;
}

async function startI18n() {
  try {
    const webui = await waitForNexusWebUI();
    if (!webui) {
      return;
    }
    await webui.ready();
    await webui.state.subscribe("plugin.i18n", {}, applyI18n);
  } catch (_error) {
    // The standalone HTML preview intentionally remains usable in English.
  }
}

void startI18n();
