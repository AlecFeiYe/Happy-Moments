"use strict";

// Refresh a restored page so history cannot bring back an earlier privacy state.
window.addEventListener("pageshow", event => {
  if (event.persisted) window.location.reload();
});

if ("BroadcastChannel" in window) {
  const privacyChannel = new BroadcastChannel("happiness-journal-privacy");
  privacyChannel.onmessage = event => {
    if (event.data === "locked" && document.querySelector('.privacy-toggle[aria-pressed="false"]')) {
      document.documentElement.hidden = true;
      window.location.reload();
    }
  };
  if (document.querySelector("[data-privacy-locked]")) privacyChannel.postMessage("locked");
}

const reflection = document.querySelector("[data-daily-reflection]");
if (reflection) {
  let midnightTimer;
  function refreshReflection() {
    const now = new Date();
    const today = [now.getFullYear(), now.getMonth() + 1, now.getDate()]
      .map(value => String(value).padStart(2, "0")).join("-");
    if (today !== reflection.dataset.dailyReflection) {
      window.location.reload();
      return;
    }
    const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
    clearTimeout(midnightTimer);
    midnightTimer = setTimeout(refreshReflection, midnight - now + 100);
  }
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refreshReflection();
  });
  refreshReflection();
}

for (const hint of document.querySelectorAll(".rule-hint")) {
  const trigger = hint.querySelector(".rule-trigger");
  trigger.addEventListener("click", () => {
    const wasOpen = trigger.getAttribute("aria-expanded") === "true";
    hint.toggleAttribute("data-dismissed", wasOpen);
    trigger.setAttribute("aria-expanded", String(!wasOpen));
  });
  hint.addEventListener("pointerleave", () => hint.removeAttribute("data-dismissed"));
  trigger.addEventListener("blur", () => {
    trigger.setAttribute("aria-expanded", "false");
    hint.removeAttribute("data-dismissed");
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !hint.matches(":hover, :focus-within")) return;
    trigger.setAttribute("aria-expanded", "false");
    hint.setAttribute("data-dismissed", "");
  });
}

const entryForm = document.querySelector("[data-entry-form]");
if (entryForm) {
  const participants = entryForm.querySelector("[data-participants]");
  const template = entryForm.querySelector("[data-participant-template]");
  const addButton = entryForm.querySelector("[data-add-participant]");
  const solitude = entryForm.querySelector("[data-solitude]");
  const soloField = entryForm.querySelector("[data-solo-field]");
  const soloInput = soloField?.querySelector("input");
  const warmthScale = Number(entryForm.dataset.warmthScale) || 10;
  const page = document.body;
  page.classList.add("journal-writing");

  function valueForColor(field) {
    const text = field.value.trim();
    return /^[0-9]{1,19}$/.test(text) ? Number(text) : 0;
  }

  function updateParticipants() {
    let hasPeople = false;
    let total = 0;
    const names = new Set();
    const rows = participants.querySelectorAll("[data-participant]");
    solitude.hidden = rows.length !== 0;
    for (const row of rows) {
      const name = row.querySelector("[name=participant_name]");
      const feeling = row.querySelector("[name=participant_score]");
      const note = row.querySelector("[name=participant_note]");
      const normalized = name.value.normalize("NFKC").trim().toLowerCase();
      name.setCustomValidity("");
      const remove = row.querySelector("[data-remove-participant]");
      remove.hidden = false;
      remove.setAttribute("aria-label", name.value.trim() ? "移除" + name.value.trim() : "移除这位在场的人");
      if (!normalized) {
        if (feeling.value || note.value.trim()) name.setCustomValidity("先写下名字，再记下和这个人有关的感受。");
        continue;
      }
      if (names.has(normalized)) name.setCustomValidity("这个人已在本次记录中。");
      names.add(normalized);
      hasPeople = true;
      total += valueForColor(feeling);
    }
    if (soloInput) {
      soloField.hidden = hasPeople;
      soloInput.disabled = hasPeople;
    }
    const amount = hasPeople ? total : soloInput ? valueForColor(soloInput) : 0;
    const percent = amount / (amount + warmthScale) * 100;
    page.style.setProperty("--journal-warmth", percent + "%");
  }

  addButton.hidden = false;
  addButton.addEventListener("click", () => {
    const row = template.content.firstElementChild.cloneNode(true);
    participants.append(row);
    updateParticipants();
    row.querySelector("[name=participant_name]").focus();
  });
  participants.addEventListener("click", event => {
    const remove = event.target.closest("[data-remove-participant]");
    if (!remove) return;
    const row = remove.closest("[data-participant]");
    const neighbor = row.nextElementSibling || row.previousElementSibling;
    row.remove();
    updateParticipants();
    (neighbor?.querySelector("[name=participant_name]") || addButton).focus();
  });
  entryForm.addEventListener("input", updateParticipants);
  // Recheck restored values when revisiting the form through browser history.
  window.addEventListener("pageshow", updateParticipants);
  updateParticipants();
}

const feelingSettings = document.querySelector("[data-feeling-settings]");
if (feelingSettings) {
  const list = feelingSettings.querySelector("[data-feeling-ranges]");
  const template = feelingSettings.querySelector("[data-range-template]");
  const add = feelingSettings.querySelector("[data-add-range]");
  function updateFeelingRanges() {
    let previous = 0n;
    for (const row of list.children) {
      const ceiling = row.querySelector('[name="ceiling"]');
      row.querySelector("[data-range-start]").textContent = previous === null ? "…" : String(previous + 1n);
      if (ceiling) {
        row.querySelector("[data-remove-range]").hidden = false;
        const value = /^[0-9]{1,19}$/.test(ceiling.value) ? BigInt(ceiling.value) : null;
        previous = value !== null && previous !== null && value > previous ? value : null;
      }
    }
  }
  add.hidden = false;
  add.addEventListener("click", () => {
    const row = template.content.firstElementChild.cloneNode(true);
    list.insertBefore(row, list.lastElementChild);
    updateFeelingRanges();
    row.querySelector('[name="ceiling"]').focus();
  });
  list.addEventListener("click", event => {
    const remove = event.target.closest("[data-remove-range]");
    if (!remove) return;
    const row = remove.closest("[data-feeling-range]");
    const next = row.nextElementSibling;
    row.remove();
    updateFeelingRanges();
    next.querySelector("input").focus();
  });
  list.addEventListener("input", updateFeelingRanges);
  updateFeelingRanges();
}

// Load a selected date's records into the current calendar without opening a page.
let calendarSection = document.querySelector(".calendar-section");
if (calendarSection) {
  let calendarRequest = 0;
  let dayClickTimer = null;

  const showDay = async (url, updateAddress = true) => {
    const requestNumber = ++calendarRequest;
    try {
      const response = await fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } });
      if (!response.ok) throw new Error("Could not load the selected date.");
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const nextPanel = page.querySelector("#day-records");
      if (requestNumber !== calendarRequest) return;
      const currentPanel = document.querySelector("#day-records");
      if (nextPanel) {
        if (currentPanel) currentPanel.replaceWith(nextPanel);
        else calendarSection.append(nextPanel);
        if (updateAddress) history.replaceState({ calendarDay: true }, "", url);
        nextPanel.focus({ preventScroll: true });
        nextPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
      } else if (currentPanel) {
        currentPanel.remove();
      }
    } catch (_error) {
      if (requestNumber === calendarRequest) window.location.assign(url);
    }
  };

  const showCalendar = async url => {
    const requestNumber = ++calendarRequest;
    try {
      const response = await fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } });
      if (!response.ok) throw new Error("Could not load the calendar view.");
      const page = new DOMParser().parseFromString(await response.text(), "text/html");
      const nextCalendar = page.querySelector(".calendar-section");
      if (requestNumber !== calendarRequest) return;
      if (!nextCalendar || !calendarSection?.isConnected) throw new Error("Calendar view is missing.");
      calendarSection.replaceWith(nextCalendar);
      calendarSection = nextCalendar;
      history.replaceState({ calendarView: true }, "", url);
    } catch (_error) {
      if (requestNumber === calendarRequest) window.location.assign(url);
    }
  };

  document.addEventListener("click", event => {
    const link = event.target.closest("[data-calendar-day], [data-calendar-dismiss], [data-calendar-nav]");
    if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (dayClickTimer) clearTimeout(dayClickTimer);
    dayClickTimer = null;
    if (link.hasAttribute("data-calendar-dismiss")) {
      calendarRequest += 1;
      document.querySelector("#day-records")?.remove();
      history.replaceState({ calendarDay: false }, "", link.href);
      return;
    }
    if (link.hasAttribute("data-calendar-nav")) showCalendar(link.href);
    else {
      if (event.detail === 0) {
        showDay(link.href);
      } else if (event.detail === 1) {
        const url = link.href;
        dayClickTimer = setTimeout(() => {
          dayClickTimer = null;
          showDay(url);
        }, 300);
      }
    }
  });

  document.addEventListener("dblclick", event => {
    const link = event.target.closest("[data-calendar-day]");
    if (!link || !link.dataset.calendarNewEntry) return;
    event.preventDefault();
    if (dayClickTimer) clearTimeout(dayClickTimer);
    dayClickTimer = null;
    calendarRequest += 1;
    window.location.assign(link.dataset.calendarNewEntry);
  });

  window.addEventListener("popstate", () => {
    const url = new URL(window.location.href);
    if (url.searchParams.has("day")) {
      showDay(url.href, false);
    } else {
      calendarRequest += 1;
      document.querySelector("#day-records")?.remove();
    }
  });
}
