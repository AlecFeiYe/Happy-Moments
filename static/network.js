"use strict";

(() => {
  const root = document.getElementById("memory-network");
  if (!root) return;
  const find = selector => root.querySelector(selector);
  const graph = JSON.parse(find("#network-data").textContent);
  const map = find("#network-map");
  const finder = find(".memory-finder");
  const reset = find("#network-reset");
  const networkUrl = reset.href;
  const nodes = new Map();
  const events = [];
  const people = [];
  const normalize = text => text.normalize("NFKC").toLocaleLowerCase().trim();

  function addNode(record, type) {
    const key = type + ":" + record.id;
    const name = type === "event" ? record.title : record.name;
    const node = {
      key, name, type, id: String(record.id), date: record.date || "",
      score: record.score, feeling: record.feeling || "", hidden: Boolean(record.hidden),
      url: record.url, links: new Map(), guestFeelings: new Map(),
      search: normalize(name + " " + (record.date || ""))
    };
    nodes.set(key, node);
    return node;
  }
  for (const record of graph.people) people.push(addNode(record, "person"));
  for (const record of graph.events) {
    const node = addNode(record, "event");
    events.push(node);
    for (const guest of record.participants) {
      const person = nodes.get("person:" + guest.id);
      if (!person) continue;
      node.links.set(person.key, guest.score);
      node.guestFeelings.set(person.key, guest.feeling);
      person.links.set(node.key, guest.score);
    }
  }
  events.sort((a, b) => b.date.localeCompare(a.date));
  const catalog = [...events, ...people];
  const globalMax = catalog.reduce((largest, node) => Math.max(largest, Number(node.score)), 1);
  const resultLimit = 8;
  let selected = null;
  let group = 0;
  let resultPage = 0;
  let resultMatches = catalog.filter(node => node.name);
  let lastWidth = 0;
  let lastHeight = 0;
  let world = null;
  let camera = {x: 0, y: 0, zoom: 1};
  let panorama = false;
  let renderVersion = 0;
  let pan = null;
  let ignoreClickUntil = 0;

  function href(node, groupIndex = 0) {
    const url = new URL(networkUrl);
    if (node) url.searchParams.set(node.type, node.id);
    if (groupIndex) url.searchParams.set("group", groupIndex + 1);
    return url.href;
  }
  function readLocation() {
    const params = new URL(window.location.href).searchParams;
    selected = nodes.get("event:" + params.get("event")) || nodes.get("person:" + params.get("person")) || null;
    const page = Number(params.get("group"));
    group = Number.isSafeInteger(page) && page >= 1 ? page - 1 : 0;
  }
  function navigate(node, groupIndex = 0, focusNode = true) {
    const target = href(node, groupIndex);
    if (window.location.href !== target) history.pushState(null, "", target);
    selected = node;
    group = groupIndex;
    if (!node && world) fitWorld();
    render();
    if (focusNode) {
      const links = [...map.querySelectorAll("a[data-node]")];
      (links.find(link => link.dataset.node === selected?.key) || links[0])?.focus({preventScroll: true});
    }
  }
  function graphLink(event) {
    const link = event.target.closest("a[data-node]");
    if (!link || event.ctrlKey || event.shiftKey || event.altKey || event.metaKey || event.button !== 0) return;
    if (performance.now() < ignoreClickUntil) { event.preventDefault(); return; }
    const next = nodes.get(link.dataset.node);
    if (next === selected && map.contains(link)) {
      if (!next.url) event.preventDefault();
      return;
    }
    event.preventDefault();
    if (finder.contains(link)) finder.open = false;
    navigate(next);
    if (map.getBoundingClientRect().bottom < 70) root.scrollIntoView({block: "start"});
  }
  root.addEventListener("click", graphLink);
  reset.addEventListener("click", event => {
    if (event.ctrlKey || event.shiftKey || event.altKey || event.metaKey) return;
    event.preventDefault();
    navigate(null);
  });
  function pageControls(pager, index, count) {
    pager.hidden = count <= 1;
    pager.querySelector('[data-step="-1"]').disabled = index <= 0;
    pager.querySelector('[data-step="1"]').disabled = index >= count - 1;
  }
  function svg(tag, attributes, parent) {
    const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    parent.append(element);
    return element;
  }
  function color(type, ratio) {
    const low = type === "event" ? [247, 218, 157] : [197, 219, 183];
    const high = type === "event" ? [193, 131, 50] : [70, 122, 82];
    return "rgb(" + low.map((v, i) => Math.round(v + (high[i] - v) * ratio)).join(",") + ")";
  }
  function localScore(node) {
    return selected?.type === "event" && node.type === "person" ? selected.links.get(node.key) : node.score;
  }
  function nodeFeeling(node) {
    if (node.hidden) return node.feeling;
    if (graph.show_values) {
      const value = localScore(node);
      if (value != null && value !== "0") {
        const isPersonTotal = node.type === "person" && selected?.type !== "event";
        return (isPersonTotal ? "总幸福感 " : "幸福感 ") + value;
      }
    }
    if (selected?.type === "event" && node.type === "person") {
      return selected.guestFeelings.get(node.key) || "在场";
    }
    return node.feeling;
  }
  function nodeLabel(node) {
    const identity = node.type === "event" ? "时刻 " + node.name + "，" + node.date :
      node.name ? "人物 " + node.name : "共同参与者";
    const feeling = nodeFeeling(node);
    return feeling ? identity + "，" + feeling : identity;
  }
  function compact(text, limit) {
    const chars = Array.from(text);
    return chars.length > limit ? chars.slice(0, limit - 1).join("") + "…" : text;
  }
  // Each connected component gets its own patch. Breadth-first order keeps people and
  // their memories near one another without simulating a force between every node pair.
  function buildWorld(aspect) {
    const seen = new Set();
    const patches = [];
    const priority = catalog.slice().sort((a, b) => b.links.size - a.links.size);
    let area = 0;
    for (const seed of priority) {
      if (seen.has(seed.key)) continue;
      const queue = [seed];
      seen.add(seed.key);
      for (let i = 0; i < queue.length; i++) {
        for (const key of queue[i].links.keys()) {
          if (seen.has(key)) continue;
          seen.add(key);
          queue.push(nodes.get(key));
        }
      }
      // Concentric rings have a minimum separation even for a very high-degree person.
      const dots = [{node: seed, x: 0, y: 0}];
      let radius = 0;
      for (let start = 1, ring = 1; start < queue.length; ring++) {
        radius = ring * 66;
        const count = Math.min(ring * 6, queue.length - start);
        for (let slot = 0; slot < count; slot++) {
          const angle = (slot + (ring % 2) * 0.45) * Math.PI * 2 / count - 2.1;
          dots.push({node: queue[start + slot], x: radius * Math.cos(angle), y: radius * Math.sin(angle)});
        }
        start += count;
      }
      const size = 2 * radius + 82;
      area += size * size;
      patches.push({dots, size});
    }
    patches.sort((a, b) => b.size - a.size);
    const rowWidth = Math.max(patches[0].size, Math.sqrt(area * aspect));
    const points = new Map();
    let left = 0, top = 0, rowHeight = 0, width = 0;
    for (const {dots, size} of patches) {
      if (left && left + size > rowWidth) { top += rowHeight; left = 0; rowHeight = 0; }
      for (const point of dots) {
        point.x += left + size / 2;
        point.y += top + size / 2;
        points.set(point.node.key, point);
      }
      left += size;
      width = Math.max(width, left);
      rowHeight = Math.max(rowHeight, size);
    }
    return {points, width, height: top + rowHeight, aspect, priority};
  }
  let overviewLinks = new Map();
  let labels = [];
  let focusedKey = null;
  const zoomBar = find("#network-zoom");
  const fitScale = () => Math.min((lastWidth - 24) / world.width, (lastHeight - 58) / world.height);
  const maxZoom = () => Math.max(4, 2.4 / fitScale());
  function fitWorld() { camera = {x: world.width / 2, y: world.height / 2, zoom: 1}; }
  function positionCamera() {
    const scale = fitScale() * camera.zoom;
    const halfW = lastWidth / scale / 2, halfH = lastHeight / scale / 2;
    camera.x = Math.max(0, Math.min(world.width, camera.x));
    camera.y = Math.max(0, Math.min(world.height, camera.y));
    map.setAttribute("viewBox", [camera.x - halfW, camera.y - halfH, halfW * 2, halfH * 2].join(" "));
    zoomBar.querySelector('[data-zoom="out"]').disabled = camera.zoom <= 1;
    zoomBar.querySelector('[data-zoom="in"]').disabled = camera.zoom >= maxZoom();
    labels.forEach(label => label.remove());
    labels = [];
    const occupied = new Set();
    const addLabel = key => {
      const link = overviewLinks.get(key);
      if (!link) return;
      const point = world.points.get(key);
      if (!point.node.name) return;
      if (Math.abs(point.x - camera.x) > halfW * .95 || Math.abs(point.y - camera.y) > halfH * .94) return;
      const col = Math.floor((point.x - camera.x + halfW) * scale / 110);
      const row = Math.floor((point.y - camera.y + halfH) * scale / 46);
      const cell = col + ":" + row;
      if (occupied.has(cell)) return;
      occupied.add(cell);
      const text = svg("text", {x: point.x, y: point.y + point.radius + 15 / scale,
        class: "memory-overview-label", "font-size": 12 / scale, "stroke-width": 4 / scale}, link);
      text.textContent = compact(point.node.name, lastWidth < 500 ? 6 : 9);
      labels.push(text);
    };
    if (focusedKey) addLabel(focusedKey);
    const limit = Math.min(22, (lastWidth < 500 ? 2 : 5) + Math.floor(camera.zoom - 1));
    for (const node of world.priority) {
      if (labels.length >= limit) break;
      if (node.key !== focusedKey) addLabel(node.key);
    }
  }
  function zoomBy(factor, screenX = lastWidth / 2, screenY = lastHeight / 2) {
    const next = Math.min(maxZoom(), Math.max(1, camera.zoom * factor));
    const shift = (1 / camera.zoom - 1 / next) / fitScale();
    camera.x += (screenX - lastWidth / 2) * shift;
    camera.y += (screenY - lastHeight / 2) * shift;
    camera.zoom = next;
    if (next === 1) fitWorld();
    positionCamera();
  }
  function drawWorld() {
    const aspect = lastWidth / lastHeight;
    if (!world || Math.abs(Math.log(world.aspect / aspect)) > .3) {
      world = buildWorld(aspect);
      fitWorld();
    }
    map.replaceChildren();
    overviewLinks = new Map();
    labels = [];
    focusedKey = null;
    const wires = svg("g", {"aria-hidden": "true"}, map);
    let segments = [];
    const flush = () => {
      if (segments.length) svg("path", {class: "memory-web", d: segments.join(""), "data-edges": segments.length}, wires);
      segments = [];
    };
    for (const event of events) {
      const a = world.points.get(event.key);
      for (const key of event.links.keys()) {
        const b = world.points.get(key);
        segments.push("M" + Math.round(a.x) + "," + Math.round(a.y) + "L" + Math.round(b.x) + "," + Math.round(b.y));
        if (segments.length === 1200) flush();
      }
    }
    flush();
    const generation = renderVersion;
    let index = 0;
    function batch() {
      if (generation !== renderVersion) return;
      const end = Math.min(index + 450, catalog.length);
      while (index < end) {
        const node = catalog[index++];
        const pt = world.points.get(node.key);
        const ratio = Math.log1p(Number(node.score)) / Math.log1p(globalMax);
        pt.radius = Math.sqrt(56 + 430 * ratio);
        const title = nodeLabel(node);
        const link = svg("a", {class: "memory-node memory-overview-dot", "data-node": node.key,
          href: href(node), tabindex: index === 1 ? 0 : -1, "aria-label": title}, map);
        svg("title", {}, link).textContent = title;
        svg("circle", {cx: pt.x, cy: pt.y, r: Math.max(24, pt.radius + 4), class: "memory-hit"}, link);
        svg("circle", {cx: pt.x, cy: pt.y, r: pt.radius, fill: color(node.type, ratio), class: "memory-disc"}, link);
        overviewLinks.set(node.key, link);
      }
      positionCamera();
      if (index < catalog.length) requestAnimationFrame(batch);
      else map.setAttribute("aria-busy", "false");
    }
    map.setAttribute("aria-busy", "true");
    batch();
  }
  let cameraFrame = 0;
  function scheduleCamera() {
    if (!cameraFrame) cameraFrame = requestAnimationFrame(() => {
      cameraFrame = 0;
      if (panorama) positionCamera();
    });
  }
  zoomBar.addEventListener("click", event => {
    const button = event.target.closest("[data-zoom]");
    if (!panorama || !button || button.disabled) return;
    if (button.dataset.zoom === "fit") { fitWorld(); positionCamera(); }
    else zoomBy(button.dataset.zoom === "in" ? 1.6 : 1 / 1.6);
  });
  map.addEventListener("wheel", event => {
    if (!panorama || !event.ctrlKey) return;
    event.preventDefault();
    const bounds = map.getBoundingClientRect();
    zoomBy(event.deltaY < 0 ? 1.22 : 1 / 1.22, event.clientX - bounds.left, event.clientY - bounds.top);
  }, {passive: false});
  map.addEventListener("pointerdown", event => {
    if (panorama && event.button === 0 && !pan) {
      pan = {id: event.pointerId, x: event.clientX, y: event.clientY, startX: camera.x, startY: camera.y, moved: false};
    }
  });
  map.addEventListener("pointermove", event => {
    if (!panorama || !pan || pan.id !== event.pointerId) return;
    const dx = event.clientX - pan.x, dy = event.clientY - pan.y;
    if (!pan.moved && Math.hypot(dx, dy) < 5) return;
    if (!pan.moved) map.setPointerCapture(pan.id);
    pan.moved = true;
    camera.x = pan.startX - dx / (fitScale() * camera.zoom);
    camera.y = pan.startY - dy / (fitScale() * camera.zoom);
    scheduleCamera();
  });
  function endPan(event) {
    if (!pan || pan.id !== event.pointerId) return;
    if (pan.moved) ignoreClickUntil = performance.now() + 150;
    pan = null;
  }
  window.addEventListener("pointerup", endPan);
  window.addEventListener("pointercancel", endPan);
  map.addEventListener("pointerover", event => {
    const key = event.target.closest("a[data-node]")?.dataset.node;
    if (panorama && !pan && key && key !== focusedKey) { focusedKey = key; scheduleCamera(); }
  });
  map.addEventListener("focusin", event => {
    if (!panorama) return;
    const link = event.target.closest("a[data-node]");
    if (!link) return;
    map.querySelector('[tabindex="0"]')?.setAttribute("tabindex", "-1");
    link.setAttribute("tabindex", "0");
    focusedKey = link.dataset.node;
    const pt = world.points.get(focusedKey);
    const scale = fitScale() * camera.zoom;
    if (Math.abs(pt.x - camera.x) * scale > lastWidth * .44 || Math.abs(pt.y - camera.y) * scale > lastHeight * .42) {
      camera.x = pt.x; camera.y = pt.y;
    }
    positionCamera();
  });
  map.addEventListener("keydown", event => {
    if (!panorama) return;
    const link = event.target.closest("a[data-node]");
    if (!link) return;
    const index = catalog.indexOf(nodes.get(link.dataset.node));
    const offsets = {ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1};
    let next;
    if (Object.hasOwn(offsets, event.key)) next = (index + offsets[event.key] + catalog.length) % catalog.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = catalog.length - 1;
    else return;
    event.preventDefault();
    overviewLinks.get(catalog[next].key)?.focus({preventScroll: true});
  });
  function selectedSlice(limit) {
    const connected = [...selected.links.keys()];
    const pages = Math.max(1, Math.ceil(connected.length / limit));
    group = Math.min(group, pages - 1);
    const neighbors = connected.slice(group * limit, (group + 1) * limit).map(key => nodes.get(key));
    return {items: [selected, ...neighbors], pages, clipped: false};
  }
  function positionsFor(items, width, height) {
    const cx = width / 2;
    const cy = height * 0.47;
    const degree = node => items.reduce((n, other) => n + Number(node.links.has(other.key)), 0);
    const center = selected || items.reduce((best, node) => degree(node) > degree(best) ? node : best);
    const ordered = [];
    const visited = new Set([center.key]);
    function visit(node) {
      if (visited.has(node.key)) return;
      visited.add(node.key);
      ordered.push(node);
      for (const other of items) if (node.links.has(other.key)) visit(other);
    }
    items.forEach(visit);
    const positions = new Map([[center.key, {x: cx, y: cy}]]);
    const rx = Math.min(width * 0.37, 420);
    const ry = Math.min(height * 0.36, 137);
    ordered.forEach((node, index) => {
      const angle = -Math.PI * 0.72 + 2 * Math.PI * index / ordered.length;
      positions.set(node.key, {x: cx + rx * Math.cos(angle), y: cy + ry * Math.sin(angle)});
    });
    return positions;
  }
  function draw(items, width, height) {
    map.replaceChildren();
    map.setAttribute("viewBox", [0, 0, width, height].join(" "));
    if (!items.length) return;
    const points = positionsFor(items, width, height);
    for (const node of items) {
      if (node.type !== "event") continue;
      const start = points.get(node.key);
      for (const other of items) {
        if (!node.links.has(other.key)) continue;
        const end = points.get(other.key);
        svg("line", {class: "memory-wire", x1: start.x, y1: start.y, x2: end.x, y2: end.y}, map);
      }
    }
    const maximum = selected?.type === "event" ? Math.max(1, Number(selected.score)) : globalMax;
    const boxes = [];
    const circles = items.map(node => {
      const score = localScore(node);
      const ratio = Math.log1p(Number(score)) / Math.log1p(maximum);
      const radius = Math.sqrt(64 + 560 * ratio);
      return {node, score, ratio, radius, ...points.get(node.key)};
    });
    for (const {node, score, ratio, radius, x, y} of circles) {
      const isCenter = selected === node;
      const label = nodeLabel(node);
      const link = svg("a", {
        class: "memory-node" + (isCenter ? " memory-node-current" : "") + (score == null ? " unscored" : ""),
        transform: "translate(" + x + " " + y + ")", "data-node": node.key,
        "aria-label": label + (isCenter && node.url ? "，打开详情" : "，查看关联"),
        href: isCenter && node.url ? node.url : href(node)
      }, map);
      svg("title", {}, link).textContent = label;
      svg("circle", {r: Math.max(radius + 4, 22), class: "memory-hit"}, link);
      svg("circle", {r: radius + 4, class: "memory-ring"}, link);
      svg("circle", {r: radius, fill: score == null ? "#eef3e9" : color(node.type, ratio), class: "memory-disc"}, link);
      if (!node.name) continue;
      const text = compact(node.name, width < 470 ? 7 : 10);
      const labelWidth = Math.min(width - 12, Array.from(text).length * 13 + 6);
      const labelX = Math.max(4 + labelWidth / 2, Math.min(x, width - 4 - labelWidth / 2));
      function box(baseline) {
        return {left: labelX - labelWidth / 2, right: labelX + labelWidth / 2, top: baseline - 13, bottom: baseline + 4};
      }
      const candidates = [y + radius + 19, y - radius - 9];
      const free = candidates.find(baseline => {
        const b = box(baseline);
        return b.top >= 0 && b.bottom <= height &&
          !boxes.some(other => b.left < other.right && b.right > other.left && b.top < other.bottom && b.bottom > other.top) &&
          !circles.some(c => c.node !== node && b.left < c.x + c.radius && b.right > c.x - c.radius &&
            b.top < c.y + c.radius && b.bottom > c.y - c.radius);
      });
      const show = free !== undefined && (selected || items.length < 8 || boxes.length < 4);
      const baseline = free ?? candidates[0];
      if (show) boxes.push(box(baseline));
      svg("text", {
        x: labelX - x, y: baseline - y, "text-anchor": "middle",
        class: "memory-node-label" + (show ? "" : " quiet-label")
      }, link).textContent = text;
    }
  }
  function render() {
    renderVersion++;
    const width = Math.max(1, Math.round(map.clientWidth));
    const narrow = width < 500;
    panorama = !selected && catalog.length > (narrow ? 7 : 12);
    map.classList.toggle("memory-panorama", panorama);
    zoomBar.hidden = !panorama;
    const height = Math.max(1, Math.round(map.clientHeight));
    lastWidth = width;
    lastHeight = height;
    if (!selected) group = 0;
    const {items, pages} = selected ? selectedSlice(narrow ? 5 : 9) : {items: catalog, pages: 1};
    if (panorama) drawWorld();
    else {
      overviewLinks.clear();
      labels = [];
      map.setAttribute("aria-busy", "false");
      draw(items, width, height);
    }
    find("#network-heading").textContent = selected ? selected.name || "共同经历" : "全部关系";
    const isEvent = selected?.type === "event";
    find("#network-meta").textContent = selected
      ? (isEvent ? [selected.date, nodeFeeling(selected)].filter(Boolean).join(" · ") : nodeFeeling(selected) || "共同的时刻")
      : events.length + " 个时刻 · " + people.length + " 位人物";
    reset.hidden = !selected;
    const open = find("#network-open");
    open.hidden = !selected?.url;
    if (selected?.url) {
      open.href = selected.url;
      open.textContent = isEvent ? "读这篇日记" : "查看人物主页";
    }
    let status = "";
    if (selected) status = isEvent ? (selected.links.size ? "这次有 " + selected.links.size + " 位人物在场。" : "这是一个独处的时刻。") :
      "一起经历了 " + selected.links.size + " 个时刻。";
    find("#network-status").textContent = status;
    find("#network-page-number").textContent = (group + 1) + " / " + pages;
    pageControls(find("#network-pages"), group, pages);
  }
  find("#network-pages").addEventListener("click", event => {
    const step = event.target.closest("[data-step]");
    if (step && !step.disabled) navigate(selected, group + Number(step.dataset.step), false);
  });

  function renderResults() {
    const list = find("#network-results");
    list.replaceChildren();
    const pages = Math.max(1, Math.ceil(resultMatches.length / resultLimit));
    for (const node of resultMatches.slice(resultPage * resultLimit, (resultPage + 1) * resultLimit)) {
      const li = document.createElement("li");
      const link = document.createElement("a");
      link.dataset.node = node.key;
      link.href = href(node);
      const parts = [
        ["kind", node.type === "event" ? "时刻" : "人物"], ["title", node.name],
        ["context", node.date || node.links.size + " 个时刻"]
      ];
      for (const [role, value] of parts) {
        const span = document.createElement("span");
        span.className = "memory-result-" + role;
        span.textContent = value;
        link.append(span);
      }
      li.append(link);
      list.append(li);
    }
    find("#network-found").textContent = resultMatches.length ?
      resultMatches.length + " 个结果" + (pages > 1 ? " · 第 " + (resultPage + 1) + " / " + pages + " 页" : "") : "没有找到匹配的时刻或人物。";
    pageControls(find("#network-result-pages"), resultPage, pages);
  }
  function search() {
    const query = normalize(find("#network-query").value);
    const type = find("#network-type")?.value;
    resultMatches = catalog.filter(node => node.name && (!type || node.type === type) && node.search.includes(query));
    resultPage = 0;
    renderResults();
  }
  find("#network-query").addEventListener("input", search);
  find("#network-type")?.addEventListener("change", search);
  finder.addEventListener("toggle", () => { if (finder.open) search(); });
  find("#network-result-pages").addEventListener("click", event => {
    const step = event.target.closest("[data-step]");
    if (!step || step.disabled) return;
    resultPage += Number(step.dataset.step);
    renderResults();
  });
  window.addEventListener("popstate", () => { readLocation(); render(); });
  new ResizeObserver(() => {
    if (Math.round(map.clientWidth) !== lastWidth || Math.round(map.clientHeight) !== lastHeight) render();
  }).observe(map);
  readLocation();
  render();
})();
