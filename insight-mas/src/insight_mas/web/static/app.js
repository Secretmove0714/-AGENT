import { createChartSvg } from "./js/charts.js";
import { $, buildPanelHead, el, icon } from "./js/dom.js";
import {
  buildEvidenceTracePanel,
  buildStandaloneTracePanel,
} from "./js/evidence.js";
import {
  copyText,
  downloadChartSvg,
  downloadText,
} from "./js/export.js";
import {
  formatCompact,
  formatDuration,
  formatInteger,
  truncate,
} from "./js/format.js";
import {
  initialRequestState,
  reduceRequestState,
} from "./js/request.js";
import { buildTablePanel } from "./js/table.js";
import {
  applyTheme,
  nextThemePreference,
  readThemePreference,
  saveThemePreference,
} from "./js/theme.js";

(() => {
  "use strict";

  const MAX_QUESTION_LENGTH = 400;

  const STATUS_META = {
    completed: { label: "已完成", className: "completed", icon: "check" },
    needs_clarification: {
      label: "需要澄清",
      className: "needs_clarification",
      icon: "help",
    },
    failed: { label: "未完成", className: "failed", icon: "alert" },
    cancelled: { label: "已取消", className: "failed", icon: "alert" },
  };

  const state = {
    meta: null,
    role: "analyst",
    sessionId: makeSessionId(),
    history: [],
    activeTaskId: null,
    loading: false,
    evidenceDetails: new Map(),
    resultTabs: null,
    lastSidebarFocus: null,
    networkOnline: navigator.onLine !== false,
    serverOnline: null,
    requestState: initialRequestState(),
    requestSequence: 0,
    activeRequest: null,
    themePreference: readThemePreference(),
    outlineObserver: null,
    outlineDetailsKey: "table",
    currentResultTab: "evidence",
    onResultTabChange: null,
    chartTooltip: null,
    lastViewBeforeRequest: null,
  };

  let dom = {};


  function makeSessionId() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return `web-${window.crypto.randomUUID().replace(/-/g, "").slice(0, 10)}`;
    }
    return `web-${Math.random().toString(36).slice(2, 12)}`;
  }





  function cacheDom() {
    dom = {
      sidebar: $("#sidebar"),
      sidebarScrim: $("#sidebarScrim"),
      menuBtn: $("#menuBtn"),
      newAnalysisBtn: $("#newAnalysisBtn"),
      roleSwitch: $("#roleSwitch"),
      roleDescription: $("#roleDescription"),
      promptList: $("#promptList"),
      promptCount: $("#promptCount"),
      historyList: $("#historyList"),
      clearHistoryBtn: $("#clearHistoryBtn"),
      healthIndicator: $("#healthIndicator"),
      healthText: $("#healthText"),
      themeToggle: $("#themeToggle"),
      themeToggleIcon: $("#themeToggleIcon"),
      themeLabel: $("#themeLabel"),
      askForm: $("#askForm"),
      questionInput: $("#questionInput"),
      charCount: $("#charCount"),
      submitBtn: $("#submitBtn"),
      sendLabel: $(".send-label", $("#submitBtn")),
      composerChips: $("#composerChips"),
      loadingPanel: $("#loadingPanel"),
      loadingQuestion: $("#loadingQuestion"),
      stopWaitBtn: $("#stopWaitBtn"),
      inlineError: $("#inlineError"),
      resultRoot: $("#resultRoot"),
      emptyState: $("#emptyState"),
      heroSection: $("#heroSection"),
      sessionLabel: $("#sessionLabel"),
      toastRegion: $("#toastRegion"),
    };
  }

  function bindEvents() {
    dom.askForm.addEventListener("submit", (event) => {
      event.preventDefault();
      submitQuestion(dom.questionInput.value);
    });

    dom.questionInput.addEventListener("input", handleComposerInput);
    dom.questionInput.addEventListener("keydown", (event) => {
      if (
        event.key === "Enter" &&
        !event.shiftKey &&
        !event.isComposing &&
        event.keyCode !== 229
      ) {
        event.preventDefault();
        dom.askForm.requestSubmit();
      }
    });

    dom.roleSwitch.addEventListener("keydown", handleRoleSwitchKeydown);
    dom.themeToggle.addEventListener("click", () => {
      cycleTheme();
    });
    dom.stopWaitBtn.addEventListener("click", stopWaiting);
    dom.newAnalysisBtn.addEventListener("click", () => {
      resetWorkspace("已开启新的分析会话");
    });

    dom.clearHistoryBtn.addEventListener("click", () => {
      resetWorkspace("会话记录已清空");
    });

    dom.menuBtn.addEventListener("click", openSidebar);
    dom.sidebarScrim.addEventListener("click", () => closeSidebar(true));

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && dom.sidebar.classList.contains("is-open")) {
        event.preventDefault();
        closeSidebar(true);
        return;
      }
      if (event.key === "Escape" && state.chartTooltip && !state.chartTooltip.hidden) {
        hideChartTooltip();
      }
      if (
        event.key === "Tab" &&
        dom.sidebar.classList.contains("is-open")
      ) {
        trapSidebarFocus(event);
        return;
      }
      if (
        event.key === "/" &&
        !event.ctrlKey &&
        !event.metaKey &&
        !event.altKey &&
        !isEditableElement(document.activeElement)
      ) {
        event.preventDefault();
        focusComposer(false);
        return;
      }
      if (
        (event.key === "n" || event.key === "N") &&
        !event.ctrlKey &&
        !event.metaKey &&
        !event.altKey &&
        !isEditableElement(document.activeElement)
      ) {
        event.preventDefault();
        resetWorkspace("已开启新的分析会话");
      }
    });

    window.addEventListener("resize", () => {
      if (!isMobileLayout() && dom.sidebar.classList.contains("is-open")) {
        closeSidebar(false);
      }
      if (state.chartTooltip && !state.chartTooltip.hidden) {
        hideChartTooltip();
      }
    });

    document.addEventListener("pointerdown", (event) => {
      const target = event.target;
      if (
        state.chartTooltip &&
        !state.chartTooltip.hidden &&
        target instanceof Element &&
        !target.closest(".chart-card")
      ) {
        hideChartTooltip();
      }
    });
    window.addEventListener("online", handleNetworkOnline);
    window.addEventListener("offline", handleNetworkOffline);
  }

  function isEditableElement(node) {
    if (!node) {
      return false;
    }
    return (
      node.tagName === "INPUT" ||
      node.tagName === "TEXTAREA" ||
      node.tagName === "SELECT" ||
      node.isContentEditable
    );
  }

  function openSidebar() {
    if (!isMobileLayout()) {
      return;
    }
    state.lastSidebarFocus =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : dom.menuBtn;
    dom.sidebar.classList.add("is-open");
    dom.sidebarScrim.classList.add("is-visible");
    document.body.classList.add("sidebar-open");
    dom.menuBtn.setAttribute("aria-expanded", "true");
    const initialFocus =
      dom.sidebar.querySelector(".role-btn.is-active") ||
      dom.sidebar.querySelector(".new-analysis-btn");
    window.requestAnimationFrame(() => {
      if (initialFocus instanceof HTMLElement) {
        initialFocus.focus({ preventScroll: true });
      }
    });
  }

  function closeSidebar(restoreFocus = true) {
    const wasOpen = dom.sidebar.classList.contains("is-open");
    dom.sidebar.classList.remove("is-open");
    dom.sidebarScrim.classList.remove("is-visible");
    document.body.classList.remove("sidebar-open");
    dom.menuBtn.setAttribute("aria-expanded", "false");
    if (restoreFocus && wasOpen) {
      const target =
        state.lastSidebarFocus instanceof HTMLElement
          ? state.lastSidebarFocus
          : dom.menuBtn;
      window.requestAnimationFrame(() => {
        if (target && document.contains(target)) {
          target.focus({ preventScroll: true });
        } else {
          dom.menuBtn.focus({ preventScroll: true });
        }
      });
    }
    state.lastSidebarFocus = null;
  }

  function isMobileLayout() {
    return window.innerWidth <= 1020;
  }

  function trapSidebarFocus(event) {
    const focusable = Array.from(
      dom.sidebar.querySelectorAll(
        'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
      )
    ).filter((node) => {
      if (!(node instanceof HTMLElement) || node.hidden) {
        return false;
      }
      return !node.closest("[hidden]") && node.getClientRects().length > 0;
    });
    if (!focusable.length) {
      return;
    }
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    const active = document.activeElement;
    if (event.shiftKey) {
      if (active === first || !dom.sidebar.contains(active)) {
        event.preventDefault();
        last.focus();
      }
    } else if (active === last) {
      event.preventDefault();
      first.focus();
    }
  }

  function updateSessionLabel() {
    const shortId = state.sessionId.startsWith("web-")
      ? state.sessionId.slice(4, 14)
      : state.sessionId.slice(0, 10);
    dom.sessionLabel.textContent = shortId || "new";
    dom.sessionLabel.title = state.sessionId;
  }

  function handleComposerInput() {
    updateCharCount();
    autoResizeTextarea();
  }

  function updateCharCount() {
    const count = dom.questionInput.value.length;
    dom.charCount.textContent = `${count} / ${MAX_QUESTION_LENGTH}`;
    dom.charCount.classList.toggle("is-near-limit", count > MAX_QUESTION_LENGTH * 0.9);
  }

  function autoResizeTextarea() {
    const node = dom.questionInput;
    node.style.height = "auto";
    const nextHeight = Math.min(Math.max(node.scrollHeight, 56), 180);
    node.style.height = `${nextHeight}px`;
    node.style.overflowY = node.scrollHeight > 180 ? "auto" : "hidden";
  }

  function focusComposer(selectExisting = false) {
    closeSidebar(false);
    const section = dom.askForm.closest(".composer-section");
    if (section) {
      const top = section.getBoundingClientRect().top + window.scrollY - 88;
      window.scrollTo({
        top: Math.max(top, 0),
        behavior: prefersReducedMotion() ? "auto" : "smooth",
      });
    }
    window.requestAnimationFrame(() => {
      dom.questionInput.focus({ preventScroll: true });
      if (selectExisting && dom.questionInput.value) {
        dom.questionInput.select();
      }
      autoResizeTextarea();
    });
  }

  const THEME_LABELS = {
    system: "跟随系统",
    light: "浅色",
    dark: "深色",
  };

  const THEME_ICONS = {
    system: "monitor",
    light: "sun",
    dark: "moon",
  };

  function updateThemeToggle() {
    const preference = state.themePreference;
    const label = THEME_LABELS[preference] || THEME_LABELS.system;
    dom.themeLabel.textContent = label;
    dom.themeToggleIcon.replaceChildren(
      icon(THEME_ICONS[preference] || THEME_ICONS.system, 15)
    );
    dom.themeToggle.setAttribute("aria-label", `切换主题，当前：${label}`);
    dom.themeToggle.title = `切换主题：跟随系统 / 浅色 / 深色（当前：${label}）`;
  }

  function applyThemePreference(preference, { persist = false } = {}) {
    state.themePreference = persist
      ? saveThemePreference(preference)
      : preference;
    applyTheme(state.themePreference);
    updateThemeToggle();
  }

  function initTheme() {
    state.themePreference = readThemePreference();
    applyThemePreference(state.themePreference);
    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (media && typeof media.addEventListener === "function") {
      media.addEventListener("change", () => {
        if (state.themePreference === "system") {
          applyTheme("system");
          updateThemeToggle();
        }
      });
    }
  }

  function cycleTheme() {
    const next = nextThemePreference(state.themePreference);
    applyThemePreference(next, { persist: true });
    toast(`主题已切换为「${THEME_LABELS[next]}」`, "info");
    if (state.chartTooltip && !state.chartTooltip.hidden) {
      hideChartTooltip();
    }
  }

  function updateHealthIndicator(customText) {
    dom.healthIndicator.classList.remove("is-online", "is-offline");
    if (!state.networkOnline) {
      dom.healthIndicator.classList.add("is-offline");
      dom.healthText.textContent = customText || "网络已断开 · 等待恢复";
    } else if (state.serverOnline === true) {
      dom.healthIndicator.classList.add("is-online");
      dom.healthText.textContent = customText || "服务就绪 · 只读沙箱";
    } else if (state.serverOnline === false) {
      dom.healthIndicator.classList.add("is-offline");
      dom.healthText.textContent = customText || "分析服务未连接";
    } else {
      dom.healthText.textContent = customText || "正在连接分析服务…";
    }
  }

  function setHealth(mode, customText) {
    if (mode === "online") {
      state.serverOnline = true;
    } else if (mode === "offline") {
      state.serverOnline = false;
    } else {
      state.serverOnline = null;
    }
    updateHealthIndicator(customText);
  }

  async function handleNetworkOnline() {
    state.networkOnline = true;
    updateHealthIndicator();
    if (!state.loading) {
      dom.submitBtn.disabled = false;
    }
    toast("网络已恢复，可继续提问", "info");
    try {
      const response = await fetch("/api/health", {
        headers: { Accept: "application/json" },
      });
      if (!response.ok) {
        setHealth("offline");
        return;
      }
      const health = await response.json();
      setHealth(health.status === "ok" ? "online" : "offline");
    } catch {
      setHealth("offline");
    }
  }

  function handleNetworkOffline() {
    state.networkOnline = false;
    updateHealthIndicator("网络已断开 · 等待恢复");
    if (!state.loading) {
      dom.submitBtn.disabled = true;
    }
    hideChartTooltip();
    toast("网络已断开，恢复后可继续提问", "warn");
  }

  async function loadMetaAndHealth() {
    hideInlineError();
    setHealth("connecting");
    try {
      const [metaResponse, healthResponse] = await Promise.all([
        fetch("/api/meta", { headers: { Accept: "application/json" } }),
        fetch("/api/health", { headers: { Accept: "application/json" } }),
      ]);
      if (!metaResponse.ok) {
        throw new Error(`工作台配置加载失败（HTTP ${metaResponse.status}）`);
      }
      state.meta = await metaResponse.json();
      if (healthResponse.ok) {
        const health = await healthResponse.json();
        setHealth(health.status === "ok" ? "online" : "offline");
      } else {
        setHealth("offline");
      }
      if (!state.meta.roles.some((role) => role.id === state.role)) {
        state.role = state.meta.roles[0]?.id || "analyst";
      }
      applyMeta();
    } catch (error) {
      setHealth("offline");
      showInlineError("无法加载工作台配置", humanError(error), loadMetaAndHealth, "重新连接");
    }
  }

  function applyMeta() {
    renderRoles();
    renderPrompts();
    updateMetaBindings();
    renderHistory();
  }

  function updateMetaBindings() {
    if (!state.meta) {
      return;
    }
    const dataset = state.meta.dataset;
    const bindings = {
      rows: formatInteger(dataset.rows),
      metrics: formatInteger(dataset.metrics),
      dimensions: formatInteger(dataset.dimensions),
      tables: formatInteger(dataset.tables),
      agents: formatInteger(state.meta.agents.length),
      datasetName: dataset.name,
      engine: dataset.engine,
    };
    document.querySelectorAll("[data-bind]").forEach((node) => {
      const value = bindings[node.dataset.bind];
      if (value !== undefined) {
        node.textContent = value;
      }
    });
  }

  function renderRoles() {
    dom.roleSwitch.replaceChildren();
    const roles = state.meta?.roles || [];
    for (const role of roles) {
      const active = role.id === state.role;
      const button = el(
        "button",
        {
          className: `role-btn${active ? " is-active" : ""}`,
          attrs: {
            type: "button",
            role: "radio",
            "aria-checked": active ? "true" : "false",
            "aria-label": `${role.label}：${role.description}`,
            tabindex: active ? "0" : "-1",
            title: role.description,
          },
          dataset: { role: role.id },
        },
        [
          el("span", { className: "role-badge", text: role.badge }),
          el("span", { text: role.label }),
        ]
      );
      button.addEventListener("click", () => selectRole(role.id));
      dom.roleSwitch.append(button);
    }
    const currentRole = roles.find((role) => role.id === state.role);
    dom.roleDescription.textContent = currentRole
      ? currentRole.description
      : state.meta?.mode_notice || "正在加载角色权限说明…";
  }

  function selectRole(roleId, options = {}) {
    if (roleId === state.role && !options.force) {
      return;
    }
    state.role = roleId;
    renderRoles();
    renderPrompts();
    const role = state.meta?.roles.find((item) => item.id === roleId);
    if (role && !options.silent) {
      toast(`已切换为「${role.label}」视角`, "info");
    }
  }

  function handleRoleSwitchKeydown(event) {
    const supportedKeys = [
      "ArrowLeft",
      "ArrowRight",
      "ArrowUp",
      "ArrowDown",
      "Home",
      "End",
    ];
    if (!supportedKeys.includes(event.key)) {
      return;
    }
    const roles = state.meta?.roles || [];
    if (!roles.length) {
      return;
    }
    event.preventDefault();
    const currentIndex = Math.max(
      0,
      roles.findIndex((role) => role.id === state.role)
    );
    let nextIndex = currentIndex;
    if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = roles.length - 1;
    } else if (event.key === "ArrowRight" || event.key === "ArrowDown") {
      nextIndex = (currentIndex + 1) % roles.length;
    } else {
      nextIndex = (currentIndex - 1 + roles.length) % roles.length;
    }
    const nextRole = roles[nextIndex];
    selectRole(nextRole.id, { silent: true, force: true });
    const nextButton = dom.roleSwitch.querySelector(
      `[data-role="${nextRole.id}"]`
    );
    if (nextButton instanceof HTMLElement) {
      nextButton.focus();
    }
  }

  function promptsForCurrentRole() {
    const prompts = state.meta?.prompts || [];
    return prompts.filter((prompt) => prompt.roles.includes(state.role));
  }

  function renderPrompts() {
    const prompts = promptsForCurrentRole();
    dom.promptCount.textContent = `${prompts.length} 条`;
    dom.promptList.replaceChildren();
    for (const prompt of prompts) {
      const button = el(
        "button",
        {
          className: "prompt-item",
          attrs: {
            type: "button",
            title: prompt.question,
          },
        },
        [
          el("span", { className: "prompt-category", text: prompt.category }),
          el("span", { text: prompt.label }),
          icon("arrowRight", 14),
        ]
      );
      button.addEventListener("click", () => usePrompt(prompt.question));
      dom.promptList.append(button);
    }

    dom.composerChips.replaceChildren();
    const chips = prompts.filter((prompt) => prompt.id !== "clarification").slice(0, 4);
    for (const prompt of chips) {
      const chip = el(
        "button",
        {
          className: "composer-chip",
          attrs: {
            type: "button",
            title: prompt.question,
          },
        },
        [icon("spark", 13), el("span", { text: prompt.label })]
      );
      chip.addEventListener("click", () => usePrompt(prompt.question));
      dom.composerChips.append(chip);
    }
  }

  function usePrompt(question) {
    dom.questionInput.value = question;
    updateCharCount();
    autoResizeTextarea();
    closeSidebar(false);
    submitQuestion(question);
  }

  function renderHistory() {
    dom.historyList.replaceChildren();
    dom.clearHistoryBtn.hidden = state.history.length === 0;
    if (!state.history.length) {
      dom.historyList.append(el("div", { className: "history-empty", text: "还没有分析记录" }));
      return;
    }
    for (const entry of state.history) {
      const statusMeta = STATUS_META[entry.status] || STATUS_META.failed;
      const active = entry.id === state.activeTaskId;
      const openButton = el(
        "button",
        {
          className: `history-item${active ? " is-active" : ""}`,
          attrs: { type: "button", title: entry.question },
        },
        [
          el("span", { className: `history-dot ${entry.status}` }),
          el("span", { className: "history-copy" }, [
            el("span", { className: "history-question", text: entry.question }),
            el("span", {
              className: "history-meta",
              text: `${entry.roleLabel} · ${statusMeta.label}`,
            }),
          ]),
        ]
      );
      openButton.addEventListener("click", () => {
        state.activeTaskId = entry.id;
        renderHistory();
        hideInlineError();
        renderResult(entry.response);
        closeSidebar(false);
        focusResultSummary();
        scrollToResult(true);
      });
      const reuseButton = el(
        "button",
        {
          className: "history-action-btn",
          attrs: {
            type: "button",
            title: "重新使用此问题",
            "aria-label": `重新使用问题：${entry.question}`,
          },
        },
        [icon("message", 13)]
      );
      reuseButton.addEventListener("click", () => {
        dom.questionInput.value = entry.question;
        updateCharCount();
        autoResizeTextarea();
        focusComposer(true);
        toast("问题已填入输入框，可修改后重新分析", "info");
      });
      const removeButton = el(
        "button",
        {
          className: "history-action-btn",
          attrs: {
            type: "button",
            title: "移除这条历史记录",
            "aria-label": `移除历史记录：${entry.question}`,
          },
        },
        [icon("close", 13)]
      );
      removeButton.addEventListener("click", () => {
        const index = state.history.findIndex((item) => item.id === entry.id);
        if (index >= 0) {
          state.history.splice(index, 1);
        }
        if (state.activeTaskId === entry.id) {
          state.activeTaskId = null;
        }
        renderHistory();
        toast("已移除该条历史记录", "info");
      });
      dom.historyList.append(
        el("div", { className: "history-row" }, [
          openButton,
          el("div", { className: "history-actions" }, [
            reuseButton,
            removeButton,
          ]),
        ])
      );
    }
  }

  function setLoading(loading, question = "") {
    dom.loadingPanel.hidden = !loading;
    dom.submitBtn.disabled = loading || !state.networkOnline;
    dom.submitBtn.classList.toggle("is-loading", loading);
    dom.submitBtn.setAttribute("aria-busy", loading ? "true" : "false");
    dom.sendLabel.textContent = loading ? "分析中" : "开始分析";
    dom.stopWaitBtn.disabled = !loading;
    if (loading) {
      dom.loadingQuestion.textContent = `“${truncate(question, 52)}” · 正在生成可追溯结论`;
    }
  }

  function captureWorkspaceView() {
    return {
      heroHidden: dom.heroSection.hidden,
      emptyHidden: dom.emptyState.hidden,
      resultHidden: dom.resultRoot.hidden,
    };
  }

  function restoreWorkspaceView(view) {
    if (!view) {
      return;
    }
    dom.heroSection.hidden = view.heroHidden;
    dom.emptyState.hidden = view.emptyHidden;
    dom.resultRoot.hidden = view.resultHidden;
  }

  function stopWaiting() {
    if (!state.loading || !state.activeRequest) {
      return;
    }
    dom.stopWaitBtn.disabled = true;
    state.activeRequest.controller.abort();
  }

  async function submitQuestion(rawQuestion) {
    const question = String(rawQuestion || "").trim();
    if (!question) {
      toast("请先输入一个分析问题", "warn");
      dom.questionInput.focus();
      return;
    }
    if (question.length > MAX_QUESTION_LENGTH) {
      toast(`问题长度不能超过 ${MAX_QUESTION_LENGTH} 个字符`, "warn");
      return;
    }
    if (state.loading) {
      return;
    }
    if (!navigator.onLine) {
      state.networkOnline = false;
      updateHealthIndicator("网络已断开 · 等待恢复");
      toast("当前网络已断开，恢复后再提交问题", "warn");
      return;
    }

    const requestId = state.requestSequence + 1;
    state.requestSequence = requestId;
    const controller = new AbortController();
    state.activeRequest = { id: requestId, controller, question };
    state.requestState = reduceRequestState(state.requestState, {
      type: "start",
      requestId,
      question,
    });
    state.lastViewBeforeRequest = captureWorkspaceView();
    state.loading = true;
    hideInlineError();
    setLoading(true, question);
    dom.heroSection.hidden = true;
    dom.emptyState.hidden = true;
    dom.resultRoot.hidden = true;
    cleanupOutline();
    closeSidebar(false);

    let succeeded = false;
    try {
      const response = await fetch("/api/analyze", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({
          question,
          role: state.role,
          user_id: "web-demo-user",
          session_id: state.sessionId,
        }),
        signal: controller.signal,
      });
      if (!response.ok) {
        throw await buildHttpError(response);
      }
      const responseData = await response.json();
      const nextState = reduceRequestState(state.requestState, {
        type: "success",
        requestId,
        response: responseData,
      });
      if (nextState === state.requestState) {
        return;
      }
      state.requestState = nextState;
      succeeded = true;
      handleAnalysisSuccess(responseData);
    } catch (error) {
      const aborted = error && error.name === "AbortError";
      const nextState = reduceRequestState(state.requestState, {
        type: aborted ? "abort" : "error",
        requestId,
        error: aborted ? null : { message: humanError(error) },
      });
      if (nextState === state.requestState) {
        return;
      }
      state.requestState = nextState;
      restoreWorkspaceView(state.lastViewBeforeRequest);
      if (aborted) {
        toast(
          "已停止等待。后端任务可能仍在执行，本页面不会展示其结果。",
          "info"
        );
      } else {
        showInlineError(
          "分析请求未完成",
          humanError(error),
          () => submitQuestion(question),
          "重新分析"
        );
      }
      return;
    } finally {
      if (state.activeRequest && state.activeRequest.id === requestId) {
        state.activeRequest = null;
        state.loading = false;
        setLoading(false);
        state.lastViewBeforeRequest = null;
      }
    }

    if (succeeded) {
      scrollToResult(true);
    }
  }

  function handleAnalysisSuccess(data) {
    state.sessionId = data.session_id || state.sessionId;
    updateSessionLabel();
    state.activeTaskId = data.task_id;
    const entry = {
      id: data.task_id,
      question: data.question,
      role: data.role,
      roleLabel: data.role_label,
      status: data.status,
      response: data,
      timestamp: Date.now(),
    };
    const existingIndex = state.history.findIndex((item) => item.id === data.task_id);
    if (existingIndex >= 0) {
      state.history.splice(existingIndex, 1);
    }
    state.history.unshift(entry);
    state.history = state.history.slice(0, 12);
    renderHistory();
    renderResult(data);
    focusResultSummary();
  }

  function resetWorkspace(message) {
    if (state.loading && state.activeRequest) {
      const active = state.activeRequest;
      active.controller.abort();
      state.activeRequest = null;
      state.loading = false;
      setLoading(false);
    }
    state.activeTaskId = null;
    state.history = [];
    state.sessionId = makeSessionId();
    state.evidenceDetails = new Map();
    state.resultTabs = null;
    state.requestState = initialRequestState();
    state.onResultTabChange = null;
    state.currentResultTab = "evidence";
    cleanupOutline();
    hideChartTooltip();
    updateSessionLabel();
    dom.questionInput.value = "";
    updateCharCount();
    autoResizeTextarea();
    hideInlineError();
    dom.loadingPanel.hidden = true;
    dom.resultRoot.hidden = true;
    dom.resultRoot.replaceChildren();
    dom.heroSection.hidden = false;
    dom.emptyState.hidden = false;
    renderHistory();
    closeSidebar(false);
    dom.questionInput.focus();
    if (message) {
      toast(message, "info");
    }
  }

  function scrollToResult(smooth) {
    if (dom.resultRoot.hidden) {
      return;
    }
    window.requestAnimationFrame(() => {
      const top = dom.resultRoot.getBoundingClientRect().top + window.scrollY - 90;
      window.scrollTo({
        top: Math.max(top, 0),
        behavior: smooth && !prefersReducedMotion() ? "smooth" : "auto",
      });
    });
  }

  function focusResultSummary() {
    window.requestAnimationFrame(() => {
      const header = dom.resultRoot.querySelector(".result-header");
      if (header instanceof HTMLElement) {
        header.focus({ preventScroll: true });
      }
    });
  }

  function prefersReducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  async function buildHttpError(response) {
    let message = `请求失败（HTTP ${response.status}）`;
    let code = `HTTP_${response.status}`;
    try {
      const body = await response.json();
      if (Array.isArray(body.detail)) {
        const parts = body.detail
          .map((item) => String(item.msg || item).replace(/^Value error,\s*/i, ""))
          .filter(Boolean);
        if (parts.length) {
          message = parts.join("；");
        }
        code = "VALIDATION_ERROR";
      } else if (typeof body.detail === "string") {
        message = body.detail;
      } else if (body.error && body.error.message) {
        message = body.error.message;
        code = body.error.code || code;
      }
    } catch {
      // Keep the HTTP fallback message when the response body is not JSON.
    }
    const error = new Error(message);
    error.code = code;
    return error;
  }

  function humanError(error) {
    if (!error) {
      return "发生未知错误，请稍后重试。";
    }
    if (error instanceof TypeError) {
      return "无法连接到后端服务，请确认 FastAPI 服务仍在运行。";
    }
    return String(error.message || error).replace(/^Error:\s*/i, "");
  }

  function showInlineError(title, message, retryCallback, retryLabel = "重试") {
    dom.inlineError.replaceChildren();
    const iconWrap = el("div", { className: "inline-error-icon" }, [icon("alert", 18)]);
    const copy = el("div", { className: "inline-error-copy" }, [
      el("strong", { text: title }),
      el("p", { text: message }),
    ]);
    dom.inlineError.append(iconWrap, copy);
    if (typeof retryCallback === "function") {
      const retry = el("button", {
        className: "retry-btn",
        text: retryLabel,
        attrs: { type: "button" },
      });
      retry.addEventListener("click", () => retryCallback());
      dom.inlineError.append(retry);
    }
    dom.inlineError.hidden = false;
  }

  function hideInlineError() {
    dom.inlineError.hidden = true;
    dom.inlineError.replaceChildren();
  }

  function activateOutlineItem(nav, key) {
    nav.querySelectorAll(".result-outline-link").forEach((link) => {
      const active = link.dataset.outlineKey === key;
      link.classList.toggle("is-active", active);
      if (active) {
        link.setAttribute("aria-current", "location");
      } else {
        link.removeAttribute("aria-current");
      }
    });
  }

  function setOutlineActiveByKey(key) {
    const nav = dom.resultRoot.querySelector(".result-outline");
    if (nav) {
      activateOutlineItem(nav, key);
    }
  }

  function cleanupOutline() {
    if (state.outlineObserver) {
      state.outlineObserver.disconnect();
      state.outlineObserver = null;
    }
    state.onResultTabChange = null;
  }

  function scrollToResultSection(targetId) {
    const target = document.getElementById(targetId);
    if (!target) {
      return;
    }
    const offset = window.innerWidth <= 640 ? 116 : 138;
    const top = target.getBoundingClientRect().top + window.scrollY - offset;
    window.scrollTo({
      top: Math.max(top, 0),
      behavior: prefersReducedMotion() ? "auto" : "smooth",
    });
  }

  function buildResultOutline({ hasCharts }) {
    const items = [
      { key: "findings", label: "结论", target: "result-findings" },
      ...(hasCharts
        ? [{ key: "charts", label: "图表", target: "result-charts" }]
        : []),
      { key: "table", label: "明细", target: "result-table" },
      { key: "method", label: "口径", target: "result-method" },
      { key: "evidence", label: "证据", target: "result-evidence", tab: "evidence" },
      { key: "trace", label: "轨迹", target: "result-evidence", tab: "trace" },
    ];
    const nav = el("nav", {
      className: "result-outline",
      attrs: { "aria-label": "结果页内导航" },
    });
    const track = el("div", { className: "result-outline-track" });
    items.forEach((item, index) => {
      const link = el("a", {
        className: `result-outline-link${index === 0 ? " is-active" : ""}`,
        text: item.label,
        attrs: {
          href: `#${item.target}`,
          "data-outline-key": item.key,
          "data-target": item.target,
          "aria-current": index === 0 ? "location" : null,
        },
      });
      if (item.tab) {
        link.dataset.tab = item.tab;
      }
      link.addEventListener("click", (event) => {
        event.preventDefault();
        if (item.tab && state.resultTabs) {
          state.resultTabs.switchTab(item.tab);
        }
        if (item.key === "table" || item.key === "method") {
          state.outlineDetailsKey = item.key;
        }
        activateOutlineItem(nav, item.key);
        scrollToResultSection(item.target);
      });
      track.append(link);
    });
    nav.append(track);
    return { nav, items };
  }

  function setupOutlineObserver(nav, items) {
    cleanupOutline();
    const uniqueIds = [
      ...new Set(items.map((item) => item.target).filter((id) => document.getElementById(id))),
    ];
    if (!("IntersectionObserver" in window) || !uniqueIds.length) {
      return;
    }
    state.outlineDetailsKey = "table";
    state.onResultTabChange = (tab) => {
      activateOutlineItem(nav, tab === "trace" ? "trace" : "evidence");
    };
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort(
            (left, right) =>
              left.boundingClientRect.top - right.boundingClientRect.top
          );
        if (!visible.length) {
          return;
        }
        const id = visible[0].target.id;
        let key = id.replace("result-", "");
        if (id === "result-table" || id === "result-method") {
          key = state.outlineDetailsKey;
        } else if (id === "result-evidence") {
          key = state.currentResultTab === "trace" ? "trace" : "evidence";
        }
        activateOutlineItem(nav, key);
      },
      { rootMargin: "-150px 0px -58% 0px", threshold: 0 }
    );
    uniqueIds.forEach((id) => observer.observe(document.getElementById(id)));
    state.outlineObserver = observer;
  }

  function renderResult(data) {
    cleanupOutline();
    hideChartTooltip();
    state.evidenceDetails = new Map();
    state.resultTabs = null;
    state.currentResultTab = "evidence";
    state.outlineDetailsKey = "table";
    dom.heroSection.hidden = true;
    dom.emptyState.hidden = true;
    hideInlineError();
    dom.resultRoot.hidden = false;
    dom.resultRoot.replaceChildren();

    const statusMeta = STATUS_META[data.status] || STATUS_META.failed;
    const header = el("section", {
      className: "result-header",
      attrs: { tabindex: "-1" },
    });
    const topline = el("div", { className: "result-topline" });
    topline.append(
      el("span", { className: `status-badge ${statusMeta.className}` }, [
        icon(statusMeta.icon, 14),
        el("span", { text: statusMeta.label }),
      ]),
      el("span", {
        className: "task-reference",
        text: `${data.task_id} · ${data.role_label}`,
      })
    );

    const actions = el("div", { className: "result-actions" });
    actions.append(
      buildActionButton("继续提问", "message", () => focusComposer(true))
    );
    if (data.report_markdown) {
      actions.append(
        buildActionButton("复制报告", "copy", () =>
          copyText(data.report_markdown, "Markdown 报告已复制", toast)
        ),
        buildActionButton("下载 .md", "download", () =>
          downloadText(
            `insight-report-${data.task_id}.md`,
            data.report_markdown,
            toast
          )
        )
      );
    }
    if (data.status === "completed") {
      actions.append(
        buildActionButton("打印 / PDF", "printer", () => window.print())
      );
    }
    topline.append(actions);
    header.append(topline);
    header.append(el("h2", { className: "question-title", text: data.question }));

    const resultMeta = el("div", { className: "result-meta" });
    appendResultChip(resultMeta, "耗时", formatDuration(data.elapsed_ms));
    appendResultChip(resultMeta, "执行步数", String(data.budget.steps_used));
    appendResultChip(resultMeta, "只读查询", String(data.budget.sql_queries));
    appendResultChip(resultMeta, "证据", String(data.evidence.length));
    if (data.budget.repair_attempts > 0) {
      appendResultChip(resultMeta, "自动修复", `${data.budget.repair_attempts} 次`, true);
    }
    header.append(resultMeta);
    dom.resultRoot.append(header);

    if (data.status === "needs_clarification") {
      dom.resultRoot.append(buildClarificationCard(data));
      if (data.trace && data.trace.length) {
        dom.resultRoot.append(buildStandaloneTracePanel(data.trace));
      }
      return;
    }

    if (data.status !== "completed") {
      dom.resultRoot.append(buildFailureCard(data));
      if (data.trace && data.trace.length) {
        dom.resultRoot.append(buildStandaloneTracePanel(data.trace));
      }
      return;
    }

    const findingsPanel = buildFindingsPanel(data);
    dom.resultRoot.append(findingsPanel);
    let chartsPanel = null;
    if (data.charts && data.charts.length) {
      chartsPanel = buildChartsPanel(data);
      dom.resultRoot.append(chartsPanel);
    }
    const tablePanel = buildTablePanel(data.table, toast);
    const methodPanel = buildMethodPanel(data);
    dom.resultRoot.append(
      el("div", { className: "details-grid" }, [tablePanel, methodPanel])
    );
    dom.resultRoot.append(buildEvidenceTracePanel(data, state));
    const { nav, items } = buildResultOutline({
      hasCharts: Boolean(chartsPanel),
    });
    header.after(nav);
    setupOutlineObserver(nav, items);
  }

  function buildActionButton(label, iconName, onClick) {
    const button = el(
      "button",
      {
        className: "ghost-btn",
        attrs: { type: "button" },
      },
      [icon(iconName, 14), el("span", { text: label })]
    );
    button.addEventListener("click", onClick);
    return button;
  }

  function appendResultChip(container, label, value, accent = false) {
    container.append(
      el("span", { className: `result-chip${accent ? " accent" : ""}` }, [
        `${label} `,
        el("b", { text: value }),
      ])
    );
  }

  function buildClarificationCard(data) {
    const card = el("section", { className: "clarification-card" });
    card.append(el("div", { className: "clarification-icon" }, [icon("help", 23)]));
    const copy = el("div", { className: "clarification-copy" });
    copy.append(
      el("h3", { text: "还需要一点信息" }),
      el("p", {
        text: data.clarification?.question || "请补充指标、时间范围或分组维度。",
      })
    );

    const prompts = promptsForCurrentRole()
      .filter((prompt) => prompt.id !== "clarification" && prompt.question !== data.question)
      .slice(0, 4);
    const fallbackPrompts = [
      { label: "按地区统计销售额，并给出占比", question: "按地区统计销售额，并给出占比" },
      { label: "2025 年月度趋势", question: "2025 年各月销售额趋势" },
      { label: "各品类销量排名", question: "各品类销量排名" },
    ];
    const suggestions = prompts.length ? prompts : fallbackPrompts;
    const suggestionWrap = el("div", { className: "clarification-suggestions" });
    for (const prompt of suggestions) {
      const button = el(
        "button",
        { className: "suggestion-btn", attrs: { type: "button", title: prompt.question } },
        [icon("spark", 12), el("span", { text: prompt.label })]
      );
      button.addEventListener("click", () => usePrompt(prompt.question));
      suggestionWrap.append(button);
    }
    copy.append(suggestionWrap);
    card.append(copy);
    return card;
  }

  function buildFailureCard(data) {
    const card = el("section", { className: "failure-card" });
    card.append(el("div", { className: "failure-icon" }, [icon("alert", 23)]));
    const copy = el("div", { className: "failure-copy" });
    const error = data.error || {
      code: "UNKNOWN_ERROR",
      message: "分析未能完成，请稍后重试。",
      retryable: false,
    };
    copy.append(
      el("div", { className: "error-code-row" }, [
        el("span", { className: "error-code", text: error.code }),
        el("span", { text: "任务已安全终止，未输出未复核结果" }),
      ]),
      el("h3", { text: "分析未能完成" }),
      el("p", { text: error.message })
    );

    const tips = failureTipsFor(error.code);
    if (tips.length) {
      const tipBox = el("div", { className: "failure-tips" });
      tipBox.append(el("strong", { text: "下一步建议" }));
      const list = el("ul");
      for (const tip of tips) {
        list.append(el("li", { text: tip }));
      }
      tipBox.append(list);
      copy.append(tipBox);
    }
    card.append(copy);
    return card;
  }

  function failureTipsFor(code) {
    if (code === "ACCESS_DENIED") {
      return [
        "当前角色没有该指标或字段的访问权限。",
        "可切换页面左侧角色重新尝试；毛利仅财务角色可分析。",
        "生产环境中的角色应由 SSO 身份注入，而不是页面自行选择。",
      ];
    }
    if (code === "QUERY_TIMEOUT" || code === "QUERY_EXECUTION_FAILED") {
      return ["缩小时间范围或补充筛选条件。", "稍后重新提交；系统只对可恢复查询自动重试一次。"];
    }
    if (code === "REVIEW_FAILED") {
      return [
        "复核器阻止了未通过证据或数值校验的结果。",
        "请调整问题表述，或联系管理员检查指标口径与数据质量。",
      ];
    }
    if (code === "INVALID_PLAN") {
      return ["当前问题超出了演示规划器的支持范围。", "尝试左侧的快捷提问，或明确指标和分组维度。"];
    }
    return ["检查问题是否明确包含指标、范围与分组维度。", "如果问题持续出现，请稍后重试或查看 API 文档。"];
  }


  function buildFindingsPanel(data) {
    const panel = el("section", {
      className: "panel findings-panel result-anchor",
    });
    panel.id = "result-findings";
    panel.append(
      buildPanelHead(
        "结论",
        "核心结论",
        "每条结论都绑定了可回溯的证据编号。",
        `${data.findings.length} 条`
      )
    );
    if (!data.findings.length) {
      panel.append(el("div", { className: "empty-message", text: "当前结果没有结构化结论。" }));
      return panel;
    }
    const list = el("div", { className: "findings-list" });
    data.findings.forEach((finding, index) => {
      const refs = el("div", { className: "finding-refs" }, [
        el("span", { className: "finding-refs-label", text: "支撑证据" }),
      ]);
      for (const evidenceId of finding.evidence_ids) {
        const button = el(
          "button",
          {
            className: "evidence-ref-btn",
            attrs: {
              type: "button",
              title: `查看证据 ${evidenceId}`,
            },
          },
          [icon("link", 10), el("span", { text: evidenceId })]
        );
        button.addEventListener("click", () => focusEvidence(evidenceId));
        refs.append(button);
      }
      list.append(
        el("article", { className: "finding-card" }, [
          el("div", {
            className: "finding-number",
            text: String(index + 1).padStart(2, "0"),
          }),
          el("div", { className: "finding-content" }, [
            el("p", { text: finding.statement }),
            refs,
          ]),
        ])
      );
    });
    panel.append(list);
    return panel;
  }

  function ensureChartTooltip() {
    if (state.chartTooltip) {
      return state.chartTooltip;
    }
    const tooltip = el("div", {
      className: "chart-tooltip",
      attrs: {
        id: "chartTooltip",
        role: "tooltip",
        "aria-hidden": "true",
      },
    });
    tooltip.hidden = true;
    document.body.append(tooltip);
    state.chartTooltip = tooltip;
    return tooltip;
  }

  function hideChartTooltip() {
    if (state.chartTooltip) {
      state.chartTooltip.hidden = true;
      state.chartTooltip.setAttribute("aria-hidden", "true");
    }
    document
      .querySelectorAll(".chart-point.is-active, .chart-bar.is-active")
      .forEach((node) => node.classList.remove("is-active"));
  }

  function showChartTooltip(chart, index, anchor) {
    const point = chart.points[index];
    if (!point || !(anchor instanceof Element)) {
      return;
    }
    const tooltip = ensureChartTooltip();
    tooltip.replaceChildren(
      el("span", { className: "chart-tooltip-label", text: point.label }),
      el("strong", {
        className: "chart-tooltip-value",
        text: point.display_value,
      }),
      el("span", {
        className: "chart-tooltip-meta",
        text: chart.subtitle,
      })
    );
    tooltip.hidden = false;
    tooltip.setAttribute("aria-hidden", "false");
    const rect = anchor.getBoundingClientRect();
    const tipRect = tooltip.getBoundingClientRect();
    const halfWidth = Math.max(tipRect.width / 2, 70);
    const left = Math.min(
      Math.max(rect.left + rect.width / 2, halfWidth + 10),
      window.innerWidth - halfWidth - 10
    );
    let top = rect.top - tipRect.height - 10;
    let placement = "top";
    if (top < 76) {
      top = rect.bottom + 10;
      placement = "bottom";
    }
    tooltip.dataset.placement = placement;
    tooltip.style.left = `${Math.round(left)}px`;
    tooltip.style.top = `${Math.round(top)}px`;
  }

  function attachChartInteractions(svg, chart) {
    const points = Array.from(svg.querySelectorAll("[data-point-index]"));
    if (!points.length) {
      return;
    }
    let keyboardMode = false;
    let activeIndex = -1;

    function setActive(index, { focus = false } = {}) {
      activeIndex = Math.max(0, Math.min(points.length - 1, index));
      points.forEach((node, pointIndex) => {
        node.classList.toggle("is-active", pointIndex === activeIndex);
      });
      if (focus) {
        points[activeIndex].focus({ preventScroll: true });
      }
      showChartTooltip(chart, activeIndex, points[activeIndex]);
    }

    function clearActive() {
      activeIndex = -1;
      points.forEach((node) => node.classList.remove("is-active"));
      hideChartTooltip();
    }

    points.forEach((node, index) => {
      node.addEventListener("pointerenter", (event) => {
        if (event.pointerType === "mouse") {
          keyboardMode = false;
          setActive(index);
        }
      });
      node.addEventListener("pointerleave", (event) => {
        if (event.pointerType === "mouse" && !keyboardMode) {
          clearActive();
        }
      });
      node.addEventListener("pointerdown", () => {
        keyboardMode = false;
        setActive(index);
      });
      node.addEventListener("focus", () => {
        if (keyboardMode) {
          setActive(index);
        }
      });
    });

    svg.addEventListener("keydown", (event) => {
      const supported = [
        "ArrowLeft",
        "ArrowRight",
        "ArrowUp",
        "ArrowDown",
        "Home",
        "End",
      ];
      if (!supported.includes(event.key)) {
        return;
      }
      event.preventDefault();
      keyboardMode = true;
      let nextIndex = activeIndex;
      if (event.key === "Home") {
        nextIndex = 0;
      } else if (event.key === "End") {
        nextIndex = points.length - 1;
      } else if (event.key === "ArrowRight" || event.key === "ArrowDown") {
        nextIndex = activeIndex < 0 ? 0 : (activeIndex + 1) % points.length;
      } else {
        nextIndex =
          activeIndex <= 0 ? points.length - 1 : activeIndex - 1;
      }
      setActive(nextIndex, { focus: true });
    });

    svg.addEventListener("focusout", (event) => {
      if (!svg.contains(event.relatedTarget)) {
        keyboardMode = false;
        clearActive();
      }
    });
  }

  function buildChartsPanel(data) {
    const panel = el("section", {
      className: "panel charts-panel result-anchor",
    });
    panel.id = "result-charts";
    panel.append(
      buildPanelHead(
        "图表",
        "可视化",
        "由浏览器原生 SVG 渲染，图表数据直接绑定查询证据。",
        `${data.charts.length} 个图表`
      )
    );
    const grid = el("div", { className: "charts-grid" });
    for (const chart of data.charts) {
      const card = el("article", { className: "chart-card" });
      const kindLabel = chart.kind === "line" ? "折线图" : "柱状图";
      const kindIcon = chart.kind === "line" ? "lineChart" : "barChart";
      const peakPoint = chart.points.reduce(
        (current, point) => (point.value > current.value ? point : current),
        chart.points[0]
      );
      const head = el("div", { className: "chart-head" }, [
        el("div", { className: `chart-kind-badge ${chart.kind}` }, [icon(kindIcon, 17)]),
        el("div", { className: "chart-head-copy" }, [
          el("h3", { text: chart.title }),
          el("p", { text: `${kindLabel} · ${chart.subtitle}` }),
        ]),
        el("span", { className: "chart-peak", title: `最高值：${peakPoint.display_value}` }, [
          "峰值 ",
          el("b", { text: formatCompact(peakPoint.value) }),
        ]),
      ]);
      const chartSvg = createChartSvg(chart);
      attachChartInteractions(chartSvg, chart);
      const svgWrap = el("div", { className: "chart-svg-wrap" }, [chartSvg]);
      const viewButton = el("button", {
        className: "text-link-btn",
        text: "查看数据证据",
        attrs: { type: "button" },
      });
      viewButton.addEventListener("click", () => focusEvidence(chart.evidence_id));
      const downloadSvgButton = el("button", {
        className: "text-link-btn",
        text: "下载 SVG",
        attrs: { type: "button", title: "下载当前图表为 SVG 矢量图" },
      });
      downloadSvgButton.addEventListener("click", () =>
        downloadChartSvg(chartSvg, chart, toast)
      );
      const footer = el("div", { className: "chart-footer" }, [
        el("span", {}, ["数据证据 ", el("code", { text: chart.evidence_id })]),
        el("div", { className: "chart-footer-actions" }, [
          viewButton,
          downloadSvgButton,
        ]),
      ]);
      card.append(head, svgWrap, footer);
      grid.append(card);
    }
    panel.append(grid);
    return panel;
  }







  function buildMethodPanel(data) {
    const panel = el("section", {
      className: "panel method-panel result-anchor",
    });
    panel.id = "result-method";
    panel.append(
      buildPanelHead(
        "口径",
        "口径与查询",
        "指标定义、筛选条件与只读 SQL 全部显式展示。",
        data.query ? `${data.query.duration_ms.toFixed(1)} ms` : null
      )
    );

    if (data.metrics && data.metrics.length) {
      const block = el("div", { className: "method-block" }, [
        el("div", { className: "method-label", text: "指标定义" }),
      ]);
      const list = el("div", { className: "metric-list" });
      for (const metric of data.metrics) {
        list.append(
          el("div", { className: "metric-item" }, [
            el("div", { className: "metric-item-head" }, [
              el("strong", { text: metric.name }),
              el("span", { className: "metric-agg", text: metric.aggregation_label }),
            ]),
            el("code", { className: "metric-code", text: metric.expression }),
            metric.description
              ? el("p", { className: "metric-desc", text: metric.description })
              : null,
          ])
        );
      }
      block.append(list);
      panel.append(block);
    }

    if (data.filters && data.filters.length) {
      const filters = el("div", { className: "filters-wrap" });
      for (const filter of data.filters) {
        filters.append(
          el("span", { className: "filter-chip" }, [
            el("b", { text: filter.label }),
            `${filter.operator_label} ${filter.values_text}`,
          ])
        );
      }
      panel.append(
        el("div", { className: "method-block" }, [
          el("div", { className: "method-label", text: "筛选范围" }),
          filters,
        ])
      );
    }

    if (data.query) {
      const sqlBox = el("div", { className: "sql-box" });
      const copyButton = el(
        "button",
        {
          className: "sql-copy-btn",
          attrs: { type: "button", title: "复制参数化 SQL" },
        },
        [icon("copy", 11), "复制"]
      );
      copyButton.addEventListener("click", () =>
        copyText(data.query.sql, "SQL 已复制", toast)
      );
      sqlBox.append(
        el("div", { className: "sql-toolbar" }, [
          el("span", { text: "READ ONLY SQL" }),
          copyButton,
        ]),
        el("pre", { className: "sql-pre", text: data.query.sql })
      );

      const paramsText =
        data.query.params_text && data.query.params_text !== "[]"
          ? data.query.params_text
          : "无参数";
      const queryMeta = el("div", { className: "query-meta" }, [
        el("span", { className: "query-stat" }, [
          "返回 ",
          el("b", { text: `${data.query.row_count} 行` }),
        ]),
        el("span", { className: "query-stat" }, [
          "耗时 ",
          el("b", { text: `${data.query.duration_ms.toFixed(2)} ms` }),
        ]),
        el(
          "span",
          {
            className: "query-stat",
            attrs: { title: paramsText },
          },
          [
            "参数 ",
            el("b", { text: paramsText.length > 34 ? `${paramsText.slice(0, 34)}…` : paramsText }),
          ]
        ),
      ]);
      panel.append(
        el("div", { className: "method-block" }, [
          el("div", { className: "method-label", text: "只读查询" }),
          sqlBox,
          queryMeta,
        ])
      );
    }

    if (data.warnings && data.warnings.length) {
      const list = el("ul");
      for (const warning of data.warnings) {
        list.append(el("li", { text: warning }));
      }
      panel.append(
        el("div", { className: "method-block" }, [
          el("div", { className: "method-label", text: "告警与限制" }),
          el("div", { className: "warning-box" }, [list]),
        ])
      );
    }
    return panel;
  }





  function focusEvidence(evidenceId) {
    if (!state.resultTabs) {
      toast("当前结果暂无证据面板", "warn");
      return;
    }
    state.resultTabs.switchTab("evidence");
    if (typeof state.resultTabs.filterEvidence === "function") {
      state.resultTabs.filterEvidence("all");
    }
    const details = state.evidenceDetails.get(evidenceId);
    if (!details) {
      toast(`未在当前结果中找到证据 ${evidenceId}`, "warn");
      return;
    }
    details.open = true;
    details.scrollIntoView({
      behavior: prefersReducedMotion() ? "auto" : "smooth",
      block: "center",
    });
    details.classList.remove("pulse");
    void details.offsetWidth;
    details.classList.add("pulse");
    window.setTimeout(() => details.classList.remove("pulse"), 1600);
  }








  function toast(message, type = "info") {
    if (!dom.toastRegion) {
      return;
    }
    const iconName = type === "error" ? "alert" : type === "warn" ? "help" : "check";
    const node = el("div", { className: `toast ${type}`, attrs: { role: "status" } }, [
      icon(iconName, 15),
      el("span", { text: message }),
    ]);
    dom.toastRegion.append(node);
    window.setTimeout(() => {
      node.classList.add("is-leaving");
      window.setTimeout(() => node.remove(), 210);
    }, 2800);
  }







  function init() {
    cacheDom();
    initTheme();
    bindEvents();
    state.networkOnline = navigator.onLine !== false;
    updateHealthIndicator();
    ensureChartTooltip();
    updateSessionLabel();
    updateCharCount();
    autoResizeTextarea();
    renderHistory();
    if (!state.networkOnline) {
      dom.submitBtn.disabled = true;
    }
    loadMetaAndHealth();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
