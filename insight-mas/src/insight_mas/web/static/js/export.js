import { SVG_NS, svgEl } from "./dom.js";
import { escapeCsvCell } from "./format.js";

function noop() {}

function triggerDownload(filename, blob) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function fallbackCopy(text) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.top = "-1000px";
  area.style.opacity = "0";
  document.body.append(area);
  area.select();
  const copied = document.execCommand("copy");
  area.remove();
  if (!copied) {
    throw new Error("copy command failed");
  }
}

export async function copyText(text, successMessage, notify = noop) {
  if (!text) {
    notify("当前没有可复制的内容", "warn");
    return;
  }
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      fallbackCopy(text);
    }
    notify(successMessage || "已复制", "info");
  } catch {
    notify("复制失败，请手动选择文本", "error");
  }
}

export function downloadText(filename, text, notify = noop) {
  const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
  triggerDownload(filename, blob);
  notify("报告已开始下载", "info");
}

export function downloadTableCsv(table, columns, rows, notify = noop) {
  if (!rows.length) {
    notify("当前视图没有可导出的数据", "warn");
    return;
  }
  const lines = [
    columns.map((column) => escapeCsvCell(column.label, "text")).join(","),
  ];
  for (const row of rows) {
    lines.push(
      columns
        .map((column, index) =>
          escapeCsvCell(row[index] ?? "", column.kind || "text")
        )
        .join(",")
    );
  }
  const safeId = String(table.evidence_id || "view").replace(
    /[^a-zA-Z0-9_-]/g,
    ""
  );
  const blob = new Blob([`\uFEFF${lines.join("\r\n")}\r\n`], {
    type: "text/csv;charset=utf-8",
  });
  triggerDownload(`insight-table-${safeId || "view"}.csv`, blob);
  notify(`已导出当前视图 ${rows.length} 行 CSV`, "info");
}

export function downloadChartSvg(svgNode, chart, notify = noop) {
  const clone = svgNode.cloneNode(true);
  clone.setAttribute("xmlns", SVG_NS);
  clone.setAttribute("width", "680");
  clone.setAttribute("height", "330");
  clone.setAttribute(
    "font-family",
    "Microsoft YaHei, PingFang SC, Noto Sans SC, sans-serif"
  );
  clone.removeAttribute("class");
  clone.removeAttribute("tabindex");
  clone.querySelectorAll("[tabindex]").forEach((node) => {
    node.removeAttribute("tabindex");
  });
  const background = svgEl("rect", {
    x: "0",
    y: "0",
    width: "680",
    height: "330",
    fill: "#ffffff",
  });
  const defs = clone.querySelector("defs");
  if (defs) {
    defs.after(background);
  } else {
    clone.prepend(background);
  }
  const source =
    '<?xml version="1.0" encoding="UTF-8"?>\n' +
    new XMLSerializer().serializeToString(clone);
  const safeId =
    String(chart.chart_id || "chart").replace(/[^a-zA-Z0-9_-]/g, "") ||
    "chart";
  triggerDownload(
    `insight-chart-${safeId}.svg`,
    new Blob([source], { type: "image/svg+xml;charset=utf-8" })
  );
  notify("图表 SVG 已开始下载", "info");
}

