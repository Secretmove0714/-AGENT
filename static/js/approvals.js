(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const state = {
    user: null,
    items: [],
    summary: {},
    page: 1,
    pages: 1,
    total: 0,
    scope: "pending_for_me",
    query: "",
    warehouse: "",
    selectedId: null,
    loading: false,
    lastFocused: null,
    known: new Map(),
    inboxLoaded: false,
    summaryTimer: null,
    inboxTimer: null,
    searchTimer: null,
  };

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
  }

  class ApiError extends Error {
    constructor(status, message) {
      super(message);
      this.status = status;
    }
  }

  async function api(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (response.status === 401) {
        window.location.replace("/login");
      }
      const detail = Array.isArray(data.detail)
        ? data.detail.map((item) => item.msg).join("；")
        : data.detail;
      throw new ApiError(response.status, detail || data.reply || `请求失败（${response.status}）`);
    }
    return data;
  }

  function toast(message) {
    const region = $("toast-region");
    if (!region) return;
    const item = node("div", "approval-toast", message);
    region.appendChild(item);
    window.setTimeout(() => item.remove(), 4200);
  }

  function timeText(value) {
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return "—";
    return parsed.toLocaleString("zh-CN", { hour12: false });
  }

  function waitingText(seconds) {
    if (seconds === null || seconds === undefined) return "—";
    if (seconds < 60) return seconds < 5 ? "刚刚" : `${seconds} 秒`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟`;
    return `${Math.floor(seconds / 3600)} 小时 ${Math.floor((seconds % 3600) / 60)} 分`;
  }

  function statusTone(item) {
    if (item.status === "approved") return "green";
    if (item.status === "rejected" || item.status === "failed") return "red";
    if (item.status === "pending" && item.can_approve) return "blue";
    if (item.status === "pending") return "orange";
    return "gray";
  }

  function setBadge(count) {
    const badge = $("approval-badge");
    badge.textContent = String(count || 0);
    badge.classList.toggle("zero", !count);
    $("approval-center-button").setAttribute(
      "aria-label",
      `打开审批中心，待我审批 ${count || 0} 条`
    );
  }

  function renderSummary(summary) {
    state.summary = summary || {};
    $("approval-stat-mine").textContent = state.summary.pending_for_me ?? 0;
    $("approval-stat-unassigned").textContent = state.summary.unassigned ?? 0;
    $("approval-stat-all").textContent = state.summary.pending_all ?? 0;
    $("approval-stat-processed").textContent = state.summary.processed ?? 0;
    setBadge(state.summary.pending_for_me ?? 0);
  }

  async function refreshSummary() {
    if (!state.user?.can_approve) return;
    try {
      const previous = state.summary.pending_for_me;
      const summary = await api("/approvals/summary");
      renderSummary(summary);
      if (
        $("approval-overlay").hidden &&
        typeof previous === "number" &&
        summary.pending_for_me > previous
      ) {
        toast(`收到 ${summary.pending_for_me - previous} 条新的审批请求`);
      }
    } catch {
      // 保留上次徽标，下一次自动刷新继续尝试。
    }
  }

  function renderQueue() {
    const list = $("approval-list");
    list.replaceChildren();
    if (!state.items.length) {
      list.appendChild(node(
        "div",
        "approval-list-empty",
        "当前筛选下没有审批请求。\n新的员工申请会自动出现在这里。"
      ));
    }
    state.items.forEach((item) => {
      const card = node("button", `approval-item${state.selectedId === item.ticket_id ? " selected" : ""}`);
      card.type = "button";
      card.dataset.ticket = item.ticket_id;
      card.setAttribute("role", "listitem");

      const top = node("div", "approval-item-top");
      top.append(
        node("span", "approval-item-title", `工单 ${item.ticket_id}`),
        node("span", "approval-item-time", timeText(item.created_at))
      );
      const badge = node(
        "span",
        `approval-item-badge ${item.can_approve ? "actionable" : "pending"}`,
        item.access_label
      );
      const summary = node(
        "div",
        "approval-item-summary",
        `${item.intent_label} · ${item.product_name}${item.qty !== null && item.qty !== undefined ? ` × ${item.qty}` : ""}`
      );
      const meta = node("div", "approval-item-meta");
      meta.append(
        node("span", "", `申请人：${item.payload?.operator || "未知"}`),
        node("span", "", item.warehouses.join(" / ") || "全部仓库")
      );
      card.append(top, summary, meta, badge);
      card.onclick = () => selectTicket(item.ticket_id);
      list.appendChild(card);
    });
    $("approval-page-info").textContent = `第 ${state.page} / ${state.pages} 页 · ${state.total} 条`;
    $("approval-prev").disabled = state.page <= 1;
    $("approval-next").disabled = state.page >= state.pages;
  }

  function fact(label, value) {
    const box = node("div", "approval-fact");
    box.append(node("span", "", label), node("strong", "", value ?? "—"));
    return box;
  }

  function detailEmpty() {
    const wrap = node("div", "approval-detail-empty");
    wrap.append(
      node("div", "approval-detail-icon", "审"),
      node("h3", "", "选择一条审批请求"),
      node("p", "", "员工提交的入库、出库、调拨和盘点请求会显示在这里。")
    );
    return wrap;
  }

  function actionButton(label, className, handler) {
    const button = node("button", className, label);
    button.type = "button";
    button.onclick = handler;
    return button;
  }

  function renderDetail() {
    const root = $("approval-detail");
    const item = state.items.find((row) => row.ticket_id === state.selectedId);
    root.replaceChildren();
    if (!item) {
      root.appendChild(detailEmpty());
      $("approval-window").classList.remove("showing-detail");
      return;
    }
    const back = actionButton("← 返回审批队列", "soft-button approval-back", () => {
      $("approval-window").classList.remove("showing-detail");
    });
    const head = node("div", "approval-detail-head");
    const heading = node("div");
    heading.append(
      node("h3", "", `工单 ${item.ticket_id}`),
      node("p", "", `${item.intent_label} · 版本 v${item.version}`)
    );
    head.append(heading, node(`span`, `approval-chip ${statusTone(item)}`, item.status_label));

    const facts = node("div", "approval-facts");
    facts.append(
      fact("申请人", item.payload?.operator || "未知"),
      fact("操作类型", item.intent_label),
      fact("商品", `${item.product_name}${item.sku ? `（${item.sku}）` : ""}`),
      fact("数量", `${item.qty ?? "—"} ${item.unit || "件"}`),
      fact("涉及仓库", item.warehouses.join("、") || "—"),
      fact("提交时间", timeText(item.created_at)),
      fact("已等待", waitingText(item.waiting_seconds)),
      fact(
        "指定审批人",
        item.assignment_mode === "designated"
          ? item.assigned_approver_name || "指定主管"
          : "未指定（自动分配）"
      )
    );
    root.append(back, head, facts);

    const reasons = item.risk?.reasons || [];
    if (reasons.length) {
      const list = node("ul", "approval-reasons");
      reasons.forEach((reason) => list.appendChild(node("li", "", reason)));
      root.appendChild(list);
    }

    const feedback = node("div", "approval-decision-note");
    feedback.setAttribute("role", "alert");
    if (item.status !== "pending") {
      feedback.textContent =
        `处理人：${item.approver || "—"} · 审批意见：${item.decision_comment || "无"} · ` +
        `完成时间：${timeText(item.closed_at || item.updated_at)}`;
      root.appendChild(feedback);
      if (["processing", "review"].includes(item.status) && !item.is_requester &&
          (item.assignment_mode !== "designated" || item.designated_to_me)) {
        const comment = node("textarea", "approval-comment");
        comment.placeholder = "填写核对依据。处理中满 5 分钟可查验原单";
        comment.maxLength = 500;
        const actions = node("div", "approval-actions");
        actions.append(actionButton("核对单据和流水", "approve", () => submitApproval("reconcile", item)));
        root.append(comment, actions);
      }
      return;
    }

    if (!item.can_approve) {
      feedback.textContent = item.is_requester
        ? "你是本工单申请人，需由其他合格主管处理。"
        : `当前账号不能处理：${item.access_label}`;
      root.appendChild(feedback);
    } else {
      const comment = node("textarea", "approval-comment");
      comment.id = "approval-comment";
      comment.maxLength = 500;
      comment.placeholder = "填写审批意见；驳回时必须填写原因";
      comment.setAttribute("aria-label", "审批意见或驳回原因");
      root.appendChild(comment);
    }

    const actions = node("div", "approval-actions");
    if (item.can_approve) {
      const approve = actionButton("通过并执行", "approve", () => submitApproval("approve", item));
      const reject = actionButton("驳回", "reject", () => submitApproval("reject", item));
      actions.append(approve, reject);
    }
    if (item.can_reassign) {
      actions.appendChild(actionButton("改派", "reassign", () => openReassign(item)));
    }
    root.appendChild(actions);
    root.appendChild(feedback);
  }

  function selectTicket(ticketId) {
    state.selectedId = ticketId;
    renderQueue();
    renderDetail();
    if (window.matchMedia("(max-width: 800px)").matches) {
      $("approval-window").classList.add("showing-detail");
      $("approval-detail").focus();
    }
  }

  function syncKnown(items, notify) {
    const current = new Map();
    items.forEach((item) => {
      if (item.status === "pending" && item.can_approve) {
        current.set(item.ticket_id, item.version);
      }
    });
    if (state.inboxLoaded && notify) {
      let fresh = 0;
      current.forEach((version, id) => {
        if (state.known.get(id) !== version) fresh += 1;
      });
      if (fresh) toast(`收到 ${fresh} 条新的审批请求`);
    }
    state.known = current;
    state.inboxLoaded = true;
  }

  async function loadInbox(page = state.page, notify = true) {
    if (!state.user?.can_approve || state.loading) return;
    state.loading = true;
    $("approval-refresh").disabled = true;
    const params = new URLSearchParams({
      scope: state.scope,
      page: String(page),
      page_size: "20",
    });
    if (state.query) params.set("q", state.query);
    if (state.warehouse) params.set("warehouse", state.warehouse);
    try {
      const data = await api(`/approvals/inbox?${params}`);
      state.items = data.items || [];
      state.page = data.page;
      state.pages = data.pages;
      state.total = data.total;
      renderSummary(data.summary);
      syncKnown(state.items, notify);
      if (!state.items.some((item) => item.ticket_id === state.selectedId)) {
        state.selectedId =
          !window.matchMedia("(max-width: 800px)").matches && state.items.length
            ? state.items[0].ticket_id
            : null;
      }
      renderQueue();
      renderDetail();
      $("approval-updated").textContent =
        `更新于 ${new Date().toLocaleTimeString("zh-CN", { hour12: false })} · 当前 ${state.total} 条`;
    } catch (error) {
      if (error.status !== 401) {
        $("approval-updated").textContent = `刷新失败：${error.message}`;
      }
    } finally {
      state.loading = false;
      $("approval-refresh").disabled = false;
    }
  }

  async function submitApproval(action, item) {
    const root = $("approval-detail");
    const commentInput = root.querySelector(".approval-comment");
    const comment = commentInput ? commentInput.value.trim() : "";
    if (action === "reject" && !comment) {
      const feedback = root.querySelector(".approval-decision-note");
      feedback.textContent = "驳回工单前请填写审批意见。";
      if (commentInput) commentInput.focus();
      return;
    }
    const buttons = [...root.querySelectorAll(".approval-actions button")];
    const old = buttons.map((button) => button.disabled);
    buttons.forEach((button) => { button.disabled = true; });
    try {
      const body = {
        ticket_id: item.ticket_id,
        expected_version: item.version,
      };
      if (comment) body.comment = comment;
      const data = await api(`/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      toast(data.reply || "审批已处理");
      window.dispatchEvent(new CustomEvent("approvals:changed"));
      state.selectedId = null;
      await loadInbox(state.page, false);
    } catch (error) {
      if (error.status === 409) {
        toast("工单已被其他主管处理或改派，已刷新最新状态");
        await loadInbox(state.page, false);
      } else {
        toast(`处理失败：${error.message}`);
        buttons.forEach((button, index) => { button.disabled = old[index]; });
      }
    }
  }

  async function openReassign(item) {
    const root = $("approval-detail");
    if (root.querySelector(".approval-reassign")) return;
    const feedback = root.querySelector(".approval-decision-note");
    try {
      const params = new URLSearchParams({ warehouses: item.warehouses.join(",") });
      const data = await api(`/approvers/eligible?${params}`);
      const candidates = (data.rows || []).filter(
        (candidate) =>
          candidate.user_id !== item.payload?.operator_id &&
          candidate.user_id !== item.assigned_approver_id
      );
      if (!candidates.length) {
        feedback.textContent = "当前没有其他合格主管可以改派。";
        return;
      }
      const panel = node("div", "approval-reassign");
      const select = document.createElement("select");
      select.setAttribute("aria-label", "选择新的审批人");
      candidates.forEach((candidate) => {
        select.append(new Option(
          `${candidate.nickname} · ${candidate.warehouses.join(" / ")}`,
          candidate.user_id
        ));
      });
      const reason = node("input");
      reason.maxLength = 500;
      reason.placeholder = "请输入改派原因";
      reason.setAttribute("aria-label", "改派原因");
      const confirm = node("button", "", "确认改派");
      confirm.type = "button";
      const cancel = node("button", "cancel", "取消");
      cancel.type = "button";
      cancel.onclick = () => panel.remove();
      confirm.onclick = async () => {
        if (!reason.value.trim()) {
          reason.focus();
          feedback.textContent = "请填写改派原因。";
          return;
        }
        confirm.disabled = true;
        try {
          const result = await api(`/tickets/${encodeURIComponent(item.ticket_id)}/assign`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              approver_id: select.value,
              expected_version: item.version,
              reason: reason.value.trim(),
            }),
          });
          toast(result.reply || "工单已改派");
          window.dispatchEvent(new CustomEvent("approvals:changed"));
          await loadInbox(state.page, false);
        } catch (error) {
          feedback.textContent = `改派失败：${error.message}`;
          confirm.disabled = false;
        }
      };
      panel.append(select, reason, confirm, cancel);
      root.insertBefore(panel, root.querySelector(".approval-actions"));
    } catch (error) {
      feedback.textContent = `无法加载审批人：${error.message}`;
    }
  }

  function focusables() {
    return [...$("approval-window").querySelectorAll(
      'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex="0"]'
    )].filter((item) => item.offsetParent !== null);
  }

  async function open() {
    if (!state.user?.can_approve) return;
    state.lastFocused = document.activeElement;
    $("approval-overlay").hidden = false;
    document.body.classList.add("approval-modal-open");
    $("approval-window").classList.remove("showing-detail");
    await loadInbox(1, true);
    $("approval-window").focus();
  }

  function close() {
    $("approval-overlay").hidden = true;
    document.body.classList.remove("approval-modal-open");
    $("approval-window").classList.remove("showing-detail");
    if (state.lastFocused && typeof state.lastFocused.focus === "function") {
      state.lastFocused.focus();
    }
  }

  function setUser(user) {
    state.user = user;
    const button = $("approval-center-button");
    if (!user?.can_approve) {
      button.hidden = true;
      close();
      return;
    }
    button.hidden = false;
    refreshSummary();
    if (!state.summaryTimer) {
      state.summaryTimer = window.setInterval(() => {
        if (!document.hidden) refreshSummary();
      }, 15000);
      state.inboxTimer = window.setInterval(() => {
        if (!document.hidden && !$("approval-overlay").hidden) loadInbox(state.page);
      }, 8000);
    }
    if (new URLSearchParams(window.location.search).get("open") === "approvals") {
      open();
      window.history.replaceState({}, "", "/");
    }
  }

  function init() {
    const button = $("approval-center-button");
    if (!button) return;
    button.addEventListener("click", open);
    $("approval-close").onclick = close;
    $("approval-overlay").addEventListener("click", (event) => {
      if (event.target === $("approval-overlay")) close();
    });
    $("approval-refresh").onclick = () => loadInbox(state.page);
    $("approval-prev").onclick = () => loadInbox(Math.max(1, state.page - 1));
    $("approval-next").onclick = () => loadInbox(Math.min(state.pages, state.page + 1));
    $("approval-scope").onchange = (event) => {
      state.scope = event.target.value;
      state.selectedId = null;
      loadInbox(1);
    };
    $("approval-warehouse").onchange = (event) => {
      state.warehouse = event.target.value;
      state.selectedId = null;
      loadInbox(1);
    };
    $("approval-search").addEventListener("input", (event) => {
      window.clearTimeout(state.searchTimer);
      state.searchTimer = window.setTimeout(() => {
        state.query = event.target.value.trim();
        state.selectedId = null;
        loadInbox(1);
      }, 280);
    });
    document.addEventListener("keydown", (event) => {
      if ($("approval-overlay").hidden) return;
      if (event.key === "Escape") {
        event.preventDefault();
        close();
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusables();
      if (!items.length) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    });
    window.addEventListener("auth:ready", (event) => setUser(event.detail));
    if (typeof currentUser !== "undefined" && currentUser) {
      setUser(currentUser);
    }
  }

  window.ApprovalCenter = { setUser, open, close, refreshSummary };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
