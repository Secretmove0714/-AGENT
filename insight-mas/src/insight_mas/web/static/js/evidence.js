import { buildPanelHead, el, icon } from "./dom.js";
import { formatClock, formatDuration } from "./format.js";

export function buildTraceList(trace) {
  if (!trace || !trace.length) {
    return el("div", { className: "empty-message", text: "暂无执行轨迹。" });
  }
  const list = el("div", { className: "trace-list" });
  for (const step of trace) {
    const timeText = formatClock(step.timestamp);
    const durationText =
      step.duration_ms !== null && step.duration_ms !== undefined
        ? formatDuration(step.duration_ms)
        : "";
    const top = el("div", { className: "trace-top" }, [
      el("span", { className: "trace-actor", text: step.actor_label }),
      el("span", { className: "trace-outcome", text: step.outcome_label }),
      el("span", {
        className: "trace-time",
        text: durationText ? `${timeText} · ${durationText}` : timeText,
      }),
    ]);
    list.append(
      el("div", { className: `trace-step outcome-${step.outcome}` }, [
        el("span", {
          className: "trace-marker",
          attrs: { "aria-hidden": "true" },
        }),
        el("div", { className: "trace-content" }, [
          top,
          el("p", { className: "trace-summary", text: step.summary }),
        ]),
      ])
    );
  }
  return list;
}

export function buildStandaloneTracePanel(trace) {
  const panel = el("section", { className: "panel" });
  panel.append(
    buildPanelHead(
      "轨迹",
      "执行轨迹",
      "记录每个智能体的实际执行结果。",
      `${trace.length} 步`
    ),
    buildTraceList(trace)
  );
  return panel;
}

function buildEvidenceTable(evidence) {
  const wrapper = el("div", { className: "evidence-table-wrap" });
  const table = el("table", { className: "evidence-table" });
  const thead = el("thead");
  const headerRow = el("tr");
  for (const column of evidence.columns) {
    headerRow.append(el("th", { text: column, attrs: { scope: "col" } }));
  }
  thead.append(headerRow);
  const tbody = el("tbody");
  for (const row of evidence.rows) {
    const tr = el("tr");
    for (const cell of row) {
      tr.append(el("td", { text: cell }));
    }
    tbody.append(tr);
  }
  table.append(thead, tbody);
  wrapper.append(table);
  return wrapper;
}

export function buildEvidenceTracePanel(data, state) {
  const panel = el("section", {
    className: "panel evidence-panel result-anchor",
  });
  panel.id = "result-evidence";
  panel.append(
    buildPanelHead(
      "证据",
      "证据与执行轨迹",
      "从指标口径、原始查询到派生计算的完整链路。",
      `${data.evidence.length} 条证据`
    )
  );

  const evidenceTab = el(
    "button",
    {
      className: "tab-btn is-active",
      attrs: {
        type: "button",
        role: "tab",
        "aria-selected": "true",
        "aria-controls": "evidenceTabPanel",
        tabindex: "0",
      },
    },
    [
      "证据台账",
      el("span", {
        className: "tab-count",
        text: String(data.evidence.length),
      }),
    ]
  );
  const traceTab = el(
    "button",
    {
      className: "tab-btn",
      attrs: {
        type: "button",
        role: "tab",
        "aria-selected": "false",
        "aria-controls": "traceTabPanel",
        tabindex: "-1",
      },
    },
    [
      "执行轨迹",
      el("span", {
        className: "tab-count",
        text: String(data.trace.length),
      }),
    ]
  );
  const tabBar = el(
    "div",
    {
      className: "tab-bar",
      attrs: { role: "tablist", "aria-label": "证据与执行轨迹" },
    },
    [evidenceTab, traceTab]
  );

  const evidencePanel = el("div", {
    attrs: { id: "evidenceTabPanel", role: "tabpanel" },
  });
  const evidenceList = el("div", { className: "evidence-list" });
  const evidenceItems = [];
  if (!data.evidence.length) {
    evidenceList.append(
      el("div", { className: "empty-message", text: "没有证据记录。" })
    );
  }
  for (const evidence of data.evidence) {
    const details = el("details", { className: "evidence-item" });
    details.open = evidence.kind === "query_result";
    const chevron = icon("chevronDown", 15);
    chevron.classList.add("chevron");
    const summary = el("summary", { className: "evidence-summary" }, [
      el("span", {
        className: `evidence-kind ${evidence.kind}`,
        text: evidence.kind_label,
      }),
      el("span", { className: "evidence-summary-main" }, [
        el("strong", { text: evidence.title }),
        el("span", {
          text: `${evidence.evidence_id} · ${evidence.generated_by_label}`,
        }),
      ]),
      el("span", { className: "evidence-summary-side" }, [
        el("span", { text: `${evidence.row_count} 行` }),
        el("code", { text: evidence.digest_short || "—" }),
        chevron,
      ]),
    ]);
    const body = el("div", { className: "evidence-body" });
    body.append(
      el("div", { className: "evidence-source" }, [
        el("span", { attrs: { title: evidence.source } }, [
          "来源 ",
          el("code", { text: evidence.source }),
        ]),
        el("span", {}, ["生成者 ", evidence.generated_by_label]),
        el("span", {}, ["证据 ID ", el("code", { text: evidence.evidence_id })]),
      ])
    );
    if (evidence.rows.length) {
      body.append(buildEvidenceTable(evidence));
    } else {
      body.append(
        el("div", {
          className: "empty-message",
          text: "该证据没有表格预览。",
        })
      );
    }
    if (evidence.note) {
      body.append(el("p", { className: "evidence-note", text: evidence.note }));
    }
    details.append(summary, body);
    state.evidenceDetails.set(evidence.evidence_id, details);
    evidenceItems.push({ kind: evidence.kind, details });
    evidenceList.append(details);
  }

  const filterButtons = new Map();
  if (evidenceItems.length) {
    const kindOrder = ["metric_definition", "query_result", "computation"];
    const kindCounts = new Map();
    const kindLabels = new Map();
    for (const evidence of data.evidence) {
      kindCounts.set(evidence.kind, (kindCounts.get(evidence.kind) || 0) + 1);
      if (!kindLabels.has(evidence.kind)) {
        kindLabels.set(evidence.kind, evidence.kind_label);
      }
    }
    const filterGroup = el("div", {
      className: "evidence-filter-group",
      attrs: { role: "group", "aria-label": "按证据类型筛选" },
    });
    const toolbar = el("div", { className: "evidence-toolbar" });
    const actions = el("div", { className: "evidence-actions" });

    function makeFilterButton(kind, label, count) {
      const button = el(
        "button",
        {
          className: `filter-pill-btn${kind === "all" ? " is-active" : ""}`,
          attrs: {
            type: "button",
            "aria-pressed": kind === "all" ? "true" : "false",
          },
        },
        [
          el("span", { text: label }),
          el("span", { className: "filter-pill-count", text: String(count) }),
        ]
      );
      button.addEventListener("click", () => applyKindFilter(kind));
      filterButtons.set(kind, button);
      return button;
    }

    filterGroup.append(makeFilterButton("all", "全部", evidenceItems.length));
    for (const kind of kindOrder) {
      if (kindCounts.has(kind)) {
        filterGroup.append(
          makeFilterButton(
            kind,
            kindLabels.get(kind) || kind,
            kindCounts.get(kind)
          )
        );
      }
    }

    const expandButton = el("button", {
      className: "evidence-action-btn",
      text: "展开全部",
      attrs: { type: "button" },
    });
    expandButton.addEventListener("click", () => {
      evidenceItems.forEach((item) => {
        item.details.open = true;
      });
    });
    const collapseButton = el("button", {
      className: "evidence-action-btn",
      text: "全部收起",
      attrs: { type: "button" },
    });
    collapseButton.addEventListener("click", () => {
      evidenceItems.forEach((item) => {
        item.details.open = false;
      });
    });
    actions.append(expandButton, collapseButton);
    toolbar.append(filterGroup, actions);
    evidencePanel.append(toolbar, evidenceList);
  } else {
    evidencePanel.append(evidenceList);
  }

  const tracePanel = el("div", {
    attrs: { id: "traceTabPanel", role: "tabpanel" },
  });
  tracePanel.hidden = true;
  tracePanel.append(buildTraceList(data.trace));
  panel.append(tabBar, evidencePanel, tracePanel);

  function switchTab(name) {
    const showEvidence = name === "evidence";
    state.currentResultTab = showEvidence ? "evidence" : "trace";
    evidenceTab.classList.toggle("is-active", showEvidence);
    evidenceTab.setAttribute("aria-selected", showEvidence ? "true" : "false");
    evidenceTab.setAttribute("tabindex", showEvidence ? "0" : "-1");
    traceTab.classList.toggle("is-active", !showEvidence);
    traceTab.setAttribute("aria-selected", showEvidence ? "false" : "true");
    traceTab.setAttribute("tabindex", showEvidence ? "-1" : "0");
    evidencePanel.hidden = !showEvidence;
    tracePanel.hidden = showEvidence;
    if (typeof state.onResultTabChange === "function") {
      state.onResultTabChange(showEvidence ? "evidence" : "trace");
    }
  }

  function applyKindFilter(kind) {
    evidenceItems.forEach((item) => {
      item.details.hidden = kind !== "all" && item.kind !== kind;
    });
    filterButtons.forEach((button, buttonKind) => {
      const active = buttonKind === kind;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  evidenceTab.addEventListener("click", () => switchTab("evidence"));
  traceTab.addEventListener("click", () => switchTab("trace"));
  tabBar.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) {
      return;
    }
    event.preventDefault();
    const target =
      event.key === "ArrowLeft" || event.key === "Home" ? "evidence" : "trace";
    switchTab(target);
    (target === "evidence" ? evidenceTab : traceTab).focus();
  });
  state.resultTabs = { switchTab, filterEvidence: applyKindFilter };
  return panel;
}

