export const SVG_NS = "http://www.w3.org/2000/svg";

const ICONS = {
  menu: [["path", { d: "M4 7h16M4 12h16M4 17h16" }]],
  plus: [["path", { d: "M12 5v14M5 12h14" }]],
  arrowRight: [["path", { d: "M5 12h14M13 6l6 6-6 6" }]],
  arrowUpRight: [["path", { d: "M7 17L17 7M7 7h10v10" }]],
  check: [["path", { d: "M20 6L9 17l-5-5" }]],
  shield: [
    ["path", { d: "M12 3l7 3v5c0 4.4-2.8 7.9-7 10-4.2-2.1-7-5.6-7-10V6l7-3z" }],
    ["path", { d: "M9 12l2 2 4-4" }],
  ],
  spark: [
    ["path", { d: "M12 3l1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3z" }],
  ],
  copy: [
    ["rect", { x: 9, y: 9, width: 11, height: 11, rx: 2 }],
    ["path", { d: "M5 15V5a2 2 0 012-2h10" }],
  ],
  download: [["path", { d: "M12 3v12M7 11l5 5 5-5M5 21h14" }]],
  refresh: [
    ["path", { d: "M20 11a8 8 0 10-2.35 6.1" }],
    ["path", { d: "M20 4v7h-7" }],
  ],
  alert: [
    ["path", { d: "M12 3l10 18H2L12 3z" }],
    ["path", { d: "M12 9v4M12 17h.01" }],
  ],
  info: [
    ["circle", { cx: 12, cy: 12, r: 9 }],
    ["path", { d: "M12 11v5M12 8h.01" }],
  ],
  help: [
    ["circle", { cx: 12, cy: 12, r: 9 }],
    ["path", { d: "M9.8 9a2.3 2.3 0 114 1.4c-.9.7-1.8 1.2-1.8 2.6" }],
    ["path", { d: "M12 17h.01" }],
  ],
  chevronDown: [["path", { d: "M6 9l6 6 6-6" }]],
  barChart: [["path", { d: "M4 20V10M10 20V4M16 20v-7M22 20H2" }]],
  lineChart: [
    ["path", { d: "M3 18l6-6 4 3 7-8" }],
    ["path", { d: "M3 21h18" }],
  ],
  link: [
    ["path", { d: "M10 13a5 5 0 007.5.5l2-2a5 5 0 00-7-7l-1.1 1.1" }],
    ["path", { d: "M14 11a5 5 0 00-7.5-.5l-2 2a5 5 0 007 7l1.1-1.1" }],
  ],
  search: [
    ["circle", { cx: 11, cy: 11, r: 6.5 }],
    ["path", { d: "M16 16l4.5 4.5" }],
  ],
  message: [
    ["path", { d: "M21 15a4 4 0 01-4 4H8l-5 3V7a4 4 0 014-4h10a4 4 0 014 4v8z" }],
  ],
  printer: [
    ["path", { d: "M6 9V3h12v6" }],
    ["path", { d: "M6 18H4a2 2 0 01-2-2v-5a2 2 0 012-2h16a2 2 0 012 2v5a2 2 0 01-2 2h-2" }],
    ["rect", { x: 6, y: 14, width: 12, height: 7, rx: 1 }],
  ],
  close: [["path", { d: "M6 6l12 12M18 6L6 18" }]],
  sun: [
    ["circle", { cx: 12, cy: 12, r: 4 }],
    ["path", { d: "M12 2v2M12 20v2M4.93 4.93l1.42 1.42M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.42-1.42M17.66 6.34l1.41-1.41" }],
  ],
  moon: [["path", { d: "M20 15.2A8.5 8.5 0 018.8 4 8.5 8.5 0 1020 15.2z" }]],
  monitor: [
    ["rect", { x: 3, y: 4, width: 18, height: 12, rx: 2 }],
    ["path", { d: "M8 20h8M12 16v4" }],
  ],
  arrowUp: [["path", { d: "M12 19V5M6 11l6-6 6 6" }]],
  arrowDown: [["path", { d: "M12 5v14M6 13l6 6 6-6" }]],
};

export function $(selector, root = document) {
  return root.querySelector(selector);
}

export function appendChildren(parent, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) {
      continue;
    }
    parent.append(
      child instanceof Node ? child : document.createTextNode(String(child))
    );
  }
}

export function el(tag, options = {}, children = []) {
  const node = document.createElement(tag);
  if (options.className) {
    node.className = options.className;
  }
  if (options.text !== undefined && options.text !== null) {
    node.textContent = String(options.text);
  }
  if (options.attrs) {
    for (const [key, value] of Object.entries(options.attrs)) {
      if (value === false || value === null || value === undefined) {
        continue;
      }
      node.setAttribute(key, value === true ? "" : String(value));
    }
  }
  if (options.dataset) {
    for (const [key, value] of Object.entries(options.dataset)) {
      node.dataset[key] = String(value);
    }
  }
  appendChildren(node, children);
  return node;
}

export function svgEl(tag, attrs = {}, children = []) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === false || value === null || value === undefined) {
      continue;
    }
    node.setAttribute(key, String(value));
  }
  appendChildren(node, children);
  return node;
}

export function icon(name, size = 16) {
  const paths = ICONS[name] || ICONS.info;
  const svg = svgEl("svg", {
    viewBox: "0 0 24 24",
    width: size,
    height: size,
    fill: "none",
    stroke: "currentColor",
    "stroke-width": 1.8,
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
  });
  for (const [tag, attrs] of paths) {
    svg.append(svgEl(tag, attrs));
  }
  return svg;
}

export function buildPanelHead(kicker, title, subtitle, badgeText) {
  const head = el("div", { className: "panel-head" });
  const titleNode = el("h2", { className: "panel-title" }, [
    el("span", { className: "section-kicker", text: kicker }),
    title,
  ]);
  const copy = el("div", {}, [
    titleNode,
    subtitle ? el("p", { className: "panel-subtitle", text: subtitle }) : null,
  ]);
  head.append(copy, el("div", { className: "panel-head-spacer" }));
  if (badgeText) {
    head.append(el("span", { className: "count-badge", text: badgeText }));
  }
  return head;
}

