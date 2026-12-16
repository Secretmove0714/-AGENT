const $ = (id) => document.getElementById(id);
let endpoints = [];

function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = text;
  return node;
}

function pretty(value) {
  return JSON.stringify(value ?? {}, null, 2);
}

function renderEndpoints() {
  const query = $("endpoint-filter").value.trim().toLowerCase();
  const list = $("endpoint-list");
  list.replaceChildren();
  const visible = endpoints.filter((item) =>
    `${item.method} ${item.path} ${item.summary}`.toLowerCase().includes(query)
  );
  $("endpoint-count").textContent = `${visible.length} / ${endpoints.length} 个接口`;
  if (!visible.length) {
    list.append(el("p", "muted", "没有匹配的接口。"));
    return;
  }
  visible.forEach((item) => {
    const details = el("details", "endpoint");
    const summary = el("summary");
    summary.append(
      el("span", `method ${item.method.toLowerCase()}`, item.method),
      el("span", "endpoint-path", item.path),
      el("span", "endpoint-summary", item.summary || "无摘要")
    );
    const detail = el("div", "endpoint-detail");
    if (item.operationId) {
      detail.append(el("h3", "", "operationId"), el("pre", "", item.operationId));
    }
    if (item.parameters.length) {
      detail.append(
        el("h3", "", "参数"),
        el("pre", "", pretty(item.parameters))
      );
    }
    if (item.requestBody) {
      detail.append(
        el("h3", "", "请求体"),
        el("pre", "", pretty(item.requestBody))
      );
    }
    detail.append(
      el("h3", "", "响应"),
      el("pre", "", pretty(item.responses))
    );
    details.append(summary, detail);
    list.append(details);
  });
}

async function loadDocs() {
  try {
    const response = await fetch("/openapi.json", {
      headers: {"Accept": "application/json"}
    });
    if (response.status === 401) {
      window.location.replace("/login");
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const schema = await response.json();
    $("api-title").textContent = `${schema.info?.title || "API 文档"} ${schema.info?.version || ""}`;
    $("api-description").textContent = schema.info?.description || "";
    endpoints = [];
    for (const [path, methods] of Object.entries(schema.paths || {})) {
      for (const [method, operation] of Object.entries(methods || {})) {
        if (!["get", "post", "put", "patch", "delete"].includes(method)) continue;
        endpoints.push({
          method: method.toUpperCase(),
          path,
          summary: operation.summary || "",
          operationId: operation.operationId || "",
          parameters: operation.parameters || [],
          requestBody: operation.requestBody || null,
          responses: operation.responses || {}
        });
      }
    }
    endpoints.sort((a, b) => a.path.localeCompare(b.path) || a.method.localeCompare(b.method));
    renderEndpoints();
  } catch (error) {
    $("error").textContent = error.message || "API 文档加载失败";
    $("error").hidden = false;
  }
}

$("endpoint-filter").addEventListener("input", renderEndpoints);
window.addEventListener("load", loadDocs);
