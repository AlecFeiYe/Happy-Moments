"use strict";

const trend = document.querySelector("[data-feeling-trend]");
if (trend) {
  const days = JSON.parse(trend.querySelector("[data-trend-values]").textContent)
    .map(([date, value, count]) => ({date, value: BigInt(value), count}));
  const plot = trend.querySelector(".feeling-trend-plot");
  const svg = plot.querySelector("svg");
  const calendar = plot.querySelector(".feeling-trend-day");
  const calendarUrl = new URL(calendar.href);
  const periods = trend.querySelector(".feeling-trend-periods");
  const exact = new Intl.NumberFormat("zh-CN");
  const compact = new Intl.NumberFormat("zh-CN", {notation: "compact", maximumFractionDigits: 1});
  let series = [];
  let frame, cursor, dot, readout;
  let chosen = -1;

  function mark(type, attributes, text) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", type);
    for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
    if (text !== undefined) element.textContent = text;
    svg.append(element);
    return element;
  }

  function dayLabel(date) {
    const [, month, day] = date.split("-");
    return Number(month) + "月" + Number(day) + "日";
  }

  function draw() {
    const width = svg.clientWidth;
    const height = svg.clientHeight;
    if (!width || !height) return;
    const maximum = series.reduce((peak, day) => day.value > peak ? day.value : peak, 0n);
    const roughStep = (maximum + 3n) / 4n || 1n;
    const place = 10n ** BigInt(roughStep.toString().length - 1);
    const step = [1n, 2n, 5n, 10n].map(value => value * place).find(value => value >= roughStep);
    const topValue = maximum ? ((maximum + step - 1n) / step) * step : 4n;
    const edge = Math.max(34, compact.format(topValue).length * 9 + 10);
    const right = width - 12;
    const top = 44;
    const bottom = height - 30;
    const x = index => edge + (right - edge) * index / (series.length - 1);
    const y = value => bottom - (bottom - top) * Number(value) / Number(topValue);
    frame = {edge, right, x, y};
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.replaceChildren();

    for (let tick = 0n; tick <= topValue; tick += step) {
      const position = y(tick);
      mark("line", {class: "trend-gridline", x1: edge, y1: position, x2: right, y2: position});
      mark("text", {class: "trend-tick", x: edge - 8, y: position + 4, "text-anchor": "end"},
           tick < 10000n ? exact.format(tick) : compact.format(tick));
    }
    const ticks = width < 470 ? 3 : (series.length === 7 ? 7 : 6);
    for (let i = 0; i < ticks; i++) {
      const index = Math.round(i * (series.length - 1) / (ticks - 1));
      const anchor = i === 0 ? "start" : i === ticks - 1 ? "end" : "middle";
      mark("text", {class: "trend-tick", x: x(index), y: bottom + 21, "text-anchor": anchor},
           dayLabel(series[index].date));
    }
    const points = series.map((day, i) => x(i).toFixed(2) + " " + y(day.value).toFixed(2));
    const line = "M" + points.join(" L");
    mark("path", {class: "trend-fill", d: line + " L" + right + " " + bottom + " L" + edge + " " + bottom + " Z"});
    mark("path", {class: "trend-stroke", d: line, fill: "none"});
    const labels = [];
    const candidates = series.map((day, index) => ({...day, index}))
      .filter(day => day.count || series.length === 7)
      .sort((a, b) => a.value !== b.value ? (a.value > b.value ? -1 : 1) : Number(Boolean(b.count)) - Number(Boolean(a.count)));
    for (const day of candidates) {
      const text = day.value < 10000n ? exact.format(day.value) : compact.format(day.value);
      const labelWidth = text.length * 8 + 10;
      const center = Math.min(right - labelWidth / 2, Math.max(edge + labelWidth / 2, x(day.index)));
      if (labels.some(other => Math.abs(center - other.center) < (labelWidth + other.width) / 2)) continue;
      labels.push({center, width: labelWidth});
      mark("text", {class: "trend-number", x: center, y: y(day.value) - 8, "text-anchor": "middle"}, text);
    }
    readout = mark("text", {class: "trend-readout", x: edge, y: 17});
    cursor = mark("line", {class: "trend-cursor", y1: top, y2: bottom});
    dot = mark("circle", {class: "trend-dot", r: 4.5});
    showDay(chosen, true);
  }

  function showDay(index, redraw = false) {
    if (!frame || (!redraw && chosen === index)) return;
    chosen = index;
    const day = series[index];
    const x = frame.x(index);
    cursor.setAttribute("x1", x);
    cursor.setAttribute("x2", x);
    dot.setAttribute("cx", x);
    dot.setAttribute("cy", frame.y(day.value));
    const text = day.count ? "幸福感 " + exact.format(day.value) : "当天没有记录";
    const label = day.date + " · " + text;
    readout.textContent = label;
    const room = svg.clientWidth - frame.edge - 8;
    readout.removeAttribute("textLength");
    if (readout.getComputedTextLength() > room) {
      readout.setAttribute("textLength", room);
      readout.setAttribute("lengthAdjust", "spacingAndGlyphs");
    }
    calendar.setAttribute("aria-label", label + "，打开当天");
    calendarUrl.searchParams.set("view", "month");
    calendarUrl.searchParams.set("date", day.date);
    calendarUrl.searchParams.set("day", day.date);
    calendarUrl.hash = "day-records";
    calendar.href = calendarUrl.href;
  }

  function choosePeriod(button) {
    const dayCount = Number(button.dataset.days);
    series = days.slice(-dayCount);
    for (const option of periods.querySelectorAll("button")) {
      option.setAttribute("aria-pressed", option === button);
    }
    const recent = series.findLastIndex(day => day.count);
    chosen = recent < 0 ? series.length - 1 : recent;
    draw();
  }

  function selectOnPlot(event) {
    if (!frame) return;
    const x = event.clientX - svg.getBoundingClientRect().left;
    const ratio = (x - frame.edge) / (frame.right - frame.edge);
    showDay(Math.round(Math.min(1, Math.max(0, ratio)) * (series.length - 1)));
  }

  periods.hidden = plot.hidden = false;
  choosePeriod(periods.querySelector('[aria-pressed="true"]'));
  periods.addEventListener("click", event => {
    const button = event.target.closest("[data-days]");
    if (button && button.getAttribute("aria-pressed") !== "true") choosePeriod(button);
  });
  calendar.addEventListener("pointermove", event => {
    if (event.pointerType === "mouse") selectOnPlot(event);
  });
  calendar.addEventListener("click", event => { if (event.detail) selectOnPlot(event); });
  calendar.addEventListener("keydown", event => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const offset = event.key === "ArrowLeft" ? -1 : 1;
    showDay(Math.min(series.length - 1, Math.max(0, chosen + offset)));
  });
  new ResizeObserver(draw).observe(svg);
}
