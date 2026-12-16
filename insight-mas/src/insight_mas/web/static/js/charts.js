import { svgEl } from "./dom.js";
import { formatCompact, niceScale, truncate } from "./format.js";

export function createChartSvg(chart) {
  const width = 680;
  const height = 330;
  const margin = { top: 30, right: 24, bottom: 50, left: 68 };
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const values = chart.points.map((point) => point.value);
  const scale = niceScale(values);
  const range = scale.yMax - scale.yMin || 1;
  const yFor = (value) =>
    margin.top + plotHeight - ((value - scale.yMin) / range) * plotHeight;
  const baseY = yFor(Math.min(Math.max(0, scale.yMin), scale.yMax));
  const safeId = String(chart.chart_id).replace(/[^a-zA-Z0-9_-]/g, "-");
  const gradientId = `chart-gradient-${safeId}`;

  const svg = svgEl("svg", {
    viewBox: `0 0 ${width} ${height}`,
    class: "chart-svg",
    role: "img",
    "aria-label": `${chart.alt_text}，可按左右方向键浏览数据点`,
    tabindex: "0",
    "data-chart-id": chart.chart_id,
    preserveAspectRatio: "xMidYMid meet",
  });
  svg.append(
    svgEl("title", {}, [`${chart.title}：${chart.alt_text}`]),
    svgEl("desc", {}, [chart.alt_text])
  );

  const defs = svgEl("defs");
  const gradient = svgEl("linearGradient", {
    id: gradientId,
    x1: "0",
    y1: "0",
    x2: "0",
    y2: "1",
  });
  if (chart.kind === "line") {
    gradient.append(
      svgEl("stop", {
        offset: "0%",
        "stop-color": "#4d7bfa",
        "stop-opacity": "0.24",
      }),
      svgEl("stop", {
        offset: "100%",
        "stop-color": "#4d7bfa",
        "stop-opacity": "0.01",
      })
    );
  } else {
    gradient.append(
      svgEl("stop", { offset: "0%", "stop-color": "#4f7dff" }),
      svgEl("stop", { offset: "100%", "stop-color": "#2b61e8" })
    );
  }
  defs.append(gradient);
  svg.append(defs);

  for (const tick of scale.ticks) {
    const y = yFor(tick);
    const isZero = Math.abs(tick) < 1e-9;
    svg.append(
      svgEl("line", {
        class: isZero ? "chart-zero-line" : "chart-grid-line",
        x1: margin.left,
        x2: margin.left + plotWidth,
        y1: y,
        y2: y,
        stroke: isZero ? "#cfd8e8" : "#e7ecf4",
        "stroke-width": isZero ? "1.2" : "1",
        "stroke-dasharray": isZero ? null : "4 5",
      }),
      svgEl(
        "text",
        {
          class: "chart-axis-label",
          x: margin.left - 11,
          y: y + 4,
          "text-anchor": "end",
          fill: "#8591a6",
          "font-size": "10.5",
          "font-family": "Cascadia Code, Consolas, monospace",
        },
        [formatCompact(tick)]
      )
    );
  }

  const count = chart.points.length;
  if (chart.kind === "line") {
    const coords = chart.points.map((point, index) => ({
      x:
        margin.left +
        (count === 1 ? plotWidth / 2 : (index / (count - 1)) * plotWidth),
      y: yFor(point.value),
      point,
      index,
    }));
    const labelStep = count <= 8 ? 1 : Math.ceil(count / 6);
    const xLabelIndices = [];
    for (let index = 0; index < count; index += labelStep) {
      xLabelIndices.push(index);
    }
    const lastLabelIndex = xLabelIndices[xLabelIndices.length - 1];
    if (lastLabelIndex !== count - 1) {
      if (
        xLabelIndices.length > 1 &&
        count - 1 - lastLabelIndex < labelStep
      ) {
        xLabelIndices.pop();
      }
      xLabelIndices.push(count - 1);
    }

    const areaPath = [
      `M ${coords[0].x.toFixed(2)} ${baseY.toFixed(2)}`,
      ...coords.map((coord) => `L ${coord.x.toFixed(2)} ${coord.y.toFixed(2)}`),
      `L ${coords[coords.length - 1].x.toFixed(2)} ${baseY.toFixed(2)}`,
      "Z",
    ].join(" ");
    svg.append(
      svgEl("path", {
        class: "chart-area",
        d: areaPath,
        fill: `url(#${gradientId})`,
      })
    );
    const linePath = coords
      .map(
        (coord, index) =>
          `${index === 0 ? "M" : "L"} ${coord.x.toFixed(2)} ${coord.y.toFixed(2)}`
      )
      .join(" ");
    svg.append(
      svgEl("path", {
        class: "chart-line",
        d: linePath,
        fill: "none",
        stroke: "#3768ee",
        "stroke-width": "3",
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      })
    );
    coords.forEach((coord, index) => {
      const ariaLabel = `${coord.point.label}：${coord.point.display_value}`;
      const circle = svgEl("circle", {
        class: "chart-point",
        "data-point-index": index,
        tabindex: "-1",
        role: "img",
        "aria-label": ariaLabel,
        cx: coord.x,
        cy: coord.y,
        r: "4.4",
        fill: "#3768ee",
        stroke: "#ffffff",
        "stroke-width": "2.4",
      });
      circle.append(svgEl("title", {}, [ariaLabel]));
      svg.append(circle);
      if (xLabelIndices.includes(index)) {
        const anchor =
          index === 0 ? "start" : index === count - 1 ? "end" : "middle";
        svg.append(
          svgEl(
            "text",
            {
              class: "chart-x-label",
              x: coord.x,
              y: margin.top + plotHeight + 25,
              "text-anchor": anchor,
              fill: "#718097",
              "font-size": "10.5",
            },
            [truncate(coord.point.label, 10)]
          )
        );
      }
    });
    const maxIndex = values.indexOf(Math.max(...values));
    const maxCoord = coords[maxIndex];
    svg.append(
      svgEl(
        "text",
        {
          class: "chart-peak-label",
          x: maxCoord.x,
          y: Math.max(maxCoord.y - 11, margin.top + 2),
          "text-anchor": "middle",
          fill: "#284d9f",
          "font-size": "10.5",
          "font-weight": "700",
        },
        [chart.points[maxIndex].display_value]
      )
    );
  } else {
    const slot = plotWidth / count;
    const barWidth = Math.min(54, Math.max(12, slot * 0.54));
    chart.points.forEach((point, index) => {
      const centerX = margin.left + slot * (index + 0.5);
      const barX = centerX - barWidth / 2;
      const yValue = yFor(point.value);
      const barY = Math.min(baseY, yValue);
      const barHeight = Math.max(Math.abs(baseY - yValue), 2);
      const ariaLabel = `${point.label}：${point.display_value}`;
      const rect = svgEl("rect", {
        class: "chart-bar",
        "data-point-index": index,
        tabindex: "-1",
        role: "img",
        "aria-label": ariaLabel,
        x: barX,
        y: barY,
        width: barWidth,
        height: barHeight,
        rx: "7",
        fill: `url(#${gradientId})`,
      });
      rect.append(svgEl("title", {}, [ariaLabel]));
      svg.append(rect);
      if (count <= 8) {
        const isNegative = point.value < 0;
        const isCompactBar = barHeight < 24;
        const valueY = isNegative
          ? isCompactBar
            ? barY - 7
            : barY + 15
          : barY - 8;
        svg.append(
          svgEl(
            "text",
            {
              class: "chart-value-label",
              x: centerX,
              y: valueY,
              "text-anchor": "middle",
              fill: isNegative && !isCompactBar ? "#ffffff" : "#2d4a86",
              "font-size": "10.5",
              "font-weight": "700",
            },
            [formatCompact(point.value)]
          )
        );
      }
      svg.append(
        svgEl(
          "text",
          {
            class: "chart-x-label",
            x: centerX,
            y: margin.top + plotHeight + 25,
            "text-anchor": "middle",
            fill: "#66758f",
            "font-size": "11",
          },
          [truncate(point.label, 10)]
        )
      );
    });
  }
  return svg;
}

