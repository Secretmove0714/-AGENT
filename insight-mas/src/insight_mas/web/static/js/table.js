import { buildPanelHead, el, icon } from "./dom.js";
import { downloadTableCsv } from "./export.js";
import { compareTableRows, formatInteger } from "./format.js";

function appendDataTableRow(tbody, row, columns) {
  const tr = el("tr");
  row.forEach((cell, index) => {
    const column = columns[index] || { kind: "text" };
    const numeric = column.kind === "number" || column.kind === "percent";
    const className = [
      numeric ? "is-numeric" : "",
      column.kind === "percent" ? "is-percent" : "",
    ]
      .filter(Boolean)
      .join(" ");
    tr.append(el("td", { className, text: cell }));
  });
  tbody.append(tr);
}

export function buildTablePanel(table, notify = () => {}) {
  const panel = el("section", { className: "panel table-panel result-anchor" });
  panel.id = "result-table";
  if (!table) {
    panel.append(
      buildPanelHead("明细", "数据明细", "结构化结果表。", "0 行"),
      el("div", {
        className: "empty-message",
        text: "当前结果没有可展示的数据表。",
      })
    );
    return panel;
  }
  panel.append(
    buildPanelHead(
      "明细",
      "数据明细",
      `结果表直接来自证据 ${table.evidence_id}，数值与报告保持一致。`,
      `${formatInteger(table.row_count)} 行`
    )
  );
  if (!table.rows.length) {
    panel.append(
      el("div", {
        className: "empty-message",
        text: "查询未返回符合条件的数据。",
      })
    );
    return panel;
  }

  const columns = table.columns;
  const toolbar = el("div", { className: "table-toolbar" });
  const searchInput = el("input", {
    attrs: {
      type: "search",
      placeholder: "筛选当前结果…",
      "aria-label": "筛选当前数据明细",
      autocomplete: "off",
    },
  });
  const searchWrap = el("label", { className: "table-search" }, [
    icon("search", 14),
    searchInput,
  ]);
  const toolbarMeta = el("span", {
    className: "table-toolbar-meta",
    attrs: { "aria-live": "polite" },
  });
  const exportButton = el(
    "button",
    {
      className: "toolbar-export-btn",
      attrs: {
        type: "button",
        title: "导出当前筛选与排序后的表格为 CSV",
      },
    },
    [icon("download", 13), el("span", { text: "导出当前 CSV" })]
  );
  const toolbarRight = el("div", { className: "table-toolbar-right" }, [
    toolbarMeta,
    exportButton,
  ]);
  toolbar.append(searchWrap, toolbarRight);

  const wrapper = el("div", { className: "table-scroll" });
  const tableNode = el("table", { className: "data-table" });
  const thead = el("thead");
  const headerRow = el("tr");
  const tbody = el("tbody");
  const headerCells = [];
  const sortState = { columnIndex: null, direction: "asc" };

  columns.forEach((column, columnIndex) => {
    const numeric = column.kind === "number" || column.kind === "percent";
    const sortButton = el(
      "button",
      {
        className: "table-sort-btn",
        attrs: {
          type: "button",
          title: `按「${column.label}」排序`,
        },
      },
      [
        el("span", { text: column.label }),
        el("span", { className: "table-sort-indicator", text: "↕" }),
      ]
    );
    const headerCell = el(
      "th",
      {
        className: numeric ? "is-numeric" : "",
        attrs: { scope: "col", "aria-sort": "none" },
      },
      [sortButton]
    );
    sortButton.addEventListener("click", () => {
      if (sortState.columnIndex === columnIndex) {
        sortState.direction = sortState.direction === "asc" ? "desc" : "asc";
      } else {
        sortState.columnIndex = columnIndex;
        sortState.direction = numeric ? "desc" : "asc";
      }
      renderRows();
    });
    headerCells.push(headerCell);
    headerRow.append(headerCell);
  });
  thead.append(headerRow);
  tableNode.append(
    el("caption", {
      className: "sr-only",
      text: `数据明细，共 ${table.row_count} 行，证据 ${table.evidence_id}`,
    }),
    thead,
    tbody
  );
  wrapper.append(tableNode);
  let currentVisibleRows = [];

  function renderRows() {
    const query = searchInput.value.trim().toLocaleLowerCase("zh-CN");
    let indexedRows = table.rows
      .map((row, index) => ({ row, index }))
      .filter((item) => {
        if (!query) {
          return true;
        }
        return item.row.join(" ").toLocaleLowerCase("zh-CN").includes(query);
      });
    if (sortState.columnIndex !== null) {
      const column = columns[sortState.columnIndex] || { kind: "text" };
      indexedRows = indexedRows.sort((left, right) =>
        compareTableRows(
          left,
          right,
          sortState.columnIndex,
          column,
          sortState.direction
        )
      );
    }
    currentVisibleRows = indexedRows.map((item) => item.row);
    tbody.replaceChildren();
    if (!indexedRows.length) {
      const tr = el("tr");
      tr.append(
        el("td", {
          className: "table-filter-empty",
          text: "没有匹配当前筛选条件的数据行。",
          attrs: { colspan: String(columns.length) },
        })
      );
      tbody.append(tr);
    } else {
      indexedRows.forEach((item) =>
        appendDataTableRow(tbody, item.row, columns)
      );
    }
    headerCells.forEach((headerCell, index) => {
      const active = sortState.columnIndex === index;
      headerCell.setAttribute(
        "aria-sort",
        active
          ? sortState.direction === "asc"
            ? "ascending"
            : "descending"
          : "none"
      );
      const indicator = headerCell.querySelector(".table-sort-indicator");
      if (indicator) {
        indicator.textContent = active
          ? sortState.direction === "asc"
            ? "↑"
            : "↓"
          : "↕";
      }
    });
    exportButton.disabled = indexedRows.length === 0;
    toolbarMeta.textContent = `当前显示 ${indexedRows.length} / ${table.row_count} 行 · 基于当前返回数据`;
  }

  searchInput.addEventListener("input", renderRows);
  exportButton.addEventListener("click", () => {
    downloadTableCsv(table, columns, currentVisibleRows, notify);
  });
  panel.append(toolbar, wrapper);
  renderRows();

  const notes = [];
  if (table.is_preview) {
    notes.push(
      `页面展示前 ${table.preview_count} 行，共 ${table.row_count} 行；完整数据见证据。`
    );
  }
  if (table.truncated) {
    notes.push(
      "底层查询结果已截断，系统已禁止基于不完整结果计算合计或占比。"
    );
  }
  if (notes.length) {
    panel.append(
      el("p", {
        className: `table-footnote${table.truncated ? " warning" : ""}`,
        text: notes.join(" "),
      })
    );
  }
  return panel;
}

