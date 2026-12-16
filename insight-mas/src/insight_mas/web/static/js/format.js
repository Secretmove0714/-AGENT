export function formatInteger(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return "—";
  }
  return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }).format(number);
}

export function trimDecimal(value) {
  return String(Number(value.toFixed(1)));
}

export function formatCompact(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) {
    return "—";
  }
  const sign = number < 0 ? "-" : "";
  const absolute = Math.abs(number);
  if (absolute >= 100000000) {
    return `${sign}${trimDecimal(absolute / 100000000)}亿`;
  }
  if (absolute >= 10000) {
    return `${sign}${trimDecimal(absolute / 10000)}万`;
  }
  if (absolute >= 1000) {
    return `${sign}${new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 }).format(absolute)}`;
  }
  return `${sign}${trimDecimal(absolute)}`;
}

export function formatDuration(milliseconds) {
  const value = Number(milliseconds);
  if (!Number.isFinite(value)) {
    return "—";
  }
  if (value < 1000) {
    return `${Math.max(1, Math.round(value))} ms`;
  }
  if (value < 60000) {
    return `${(value / 1000).toFixed(2)} s`;
  }
  const minutes = Math.floor(value / 60000);
  const seconds = Math.round((value % 60000) / 1000);
  return `${minutes}m ${seconds}s`;
}

export function formatClock(timestamp) {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(date);
  } catch {
    return date.toLocaleTimeString();
  }
}

export function truncate(value, length) {
  const chars = Array.from(String(value || ""));
  if (chars.length <= length) {
    return chars.join("");
  }
  return `${chars.slice(0, Math.max(1, length - 1)).join("")}…`;
}

export function parseNumericCell(value) {
  const cleaned = String(value ?? "")
    .replace(/[,%¥￥\s]/g, "")
    .trim();
  if (!cleaned || cleaned === "—") {
    return null;
  }
  const number = Number(cleaned);
  return Number.isFinite(number) ? number : null;
}

export function compareTableRows(left, right, columnIndex, column, direction) {
  const leftValue = left.row[columnIndex] ?? "";
  const rightValue = right.row[columnIndex] ?? "";
  let comparison = 0;
  if (column.kind === "number" || column.kind === "percent") {
    const leftNumber = parseNumericCell(leftValue);
    const rightNumber = parseNumericCell(rightValue);
    if (leftNumber !== null && rightNumber !== null) {
      comparison = leftNumber - rightNumber;
    } else if (leftNumber !== null) {
      comparison = -1;
    } else if (rightNumber !== null) {
      comparison = 1;
    } else {
      comparison = String(leftValue).localeCompare(String(rightValue), "zh-CN", {
        numeric: true,
        sensitivity: "base",
      });
    }
    if (comparison !== 0) {
      return comparison * (direction === "asc" ? 1 : -1);
    }
    return left.index - right.index;
  }
  comparison = String(leftValue).localeCompare(String(rightValue), "zh-CN", {
    numeric: true,
    sensitivity: "base",
  });
  if (comparison !== 0) {
    return comparison * (direction === "asc" ? 1 : -1);
  }
  return left.index - right.index;
}

export function escapeCsvCell(value, kind = "text") {
  let text = String(value ?? "");
  const numeric = kind === "number" || kind === "percent";
  if (!numeric && /^[=+\-@\t\r]/.test(text)) {
    text = `'${text}`;
  }
  if (/[",\r\n]/.test(text)) {
    text = `"${text.replace(/"/g, '""')}"`;
  }
  return text;
}

export function niceScale(values) {
  const safeValues = Array.isArray(values) && values.length ? values : [0];
  const rawMin = Math.min(0, ...safeValues);
  const rawMax = Math.max(0, ...safeValues);
  const span = Math.max(rawMax - rawMin, Math.abs(rawMax), Math.abs(rawMin), 1);
  const roughStep = span / 4;
  const magnitude = 10 ** Math.floor(Math.log10(roughStep || 1));
  const residual = roughStep / magnitude;
  let stepFactor;
  if (residual <= 1) {
    stepFactor = 1;
  } else if (residual <= 2) {
    stepFactor = 2;
  } else if (residual <= 2.5) {
    stepFactor = 2.5;
  } else if (residual <= 5) {
    stepFactor = 5;
  } else {
    stepFactor = 10;
  }
  const step = stepFactor * magnitude;
  let yMin = rawMin < 0 ? Math.floor(rawMin / step) * step : 0;
  let yMax = rawMax > 0 ? Math.ceil(rawMax / step) * step : 0;
  if (yMax === yMin) {
    yMax = yMin + step;
  }
  const intervalCount = Math.max(1, Math.round((yMax - yMin) / step));
  const ticks = [];
  for (let index = 0; index <= intervalCount; index += 1) {
    ticks.push(Number((yMin + index * step).toPrecision(12)));
  }
  return { yMin, yMax, ticks, step };
}

export function resolvePreferredScrollBehavior(prefersReducedMotion = false) {
  return prefersReducedMotion ? "auto" : "smooth";
}

