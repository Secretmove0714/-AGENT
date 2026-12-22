/* The server owns quantities, versions and receipts. The browser submits choices only. */
document.addEventListener("DOMContentLoaded", () => {
  const dialog = $("plan-dialog"), form = $("plan-form"), dest = $("plan-result");
  const lot = $("plan-lot"), file = $("plan-file"), number = $("plan-number");
  const endpoint = "/planning/tasks";
  const labels = {draft:"待选择",excluded:"未选",ready:"待确认",queued:"待执行",
    posted:"已核对入账",processing:"处理中",pending:"待审批",failed:"未执行",
    invalid:"已失效",review:"待核对",cancelled:"已取消",rejected:"已驳回",
    completed:"已完成",partial:"部分完成",waiting:"待处理",stopped:"已暂停",blocked:"无可行方案"};
  const node = (tag, text, name="") => {
    const el = document.createElement(tag);
    el.textContent = text; el.className = name;
    return el;
  };
  let lots = [], sites = [], busy = false;
  const memoryKey = () => "latest-plan:" + (currentUser.user_id || currentUser.role);
  const post = (path, data) => api(path, {method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify(data)});
  const error = text => { $("plan-alert").textContent = text; };
  async function act(action) {
    if (busy) return;
    busy = true; error("");
    try { render(await action()); }
    catch(e) { error(e.message + "。提交中断时请先查进度。"); }
    finally { busy = false; }
  }
  function field(parent, title, type="number", value="") {
    const label = node("label", title);
    const input = document.createElement("input");
    input.type = type; input.value = value; input.min = "0";
    input.setAttribute("aria-label", title);
    if (type === "number") input.required = true;
    label.append(input); parent.append(label);
    return input;
  }
  function button(parent, text, action, primary=false) {
    const el = node("button", text, primary ? "primary" : "soft-button");
    el.type = "button"; el.onclick = action; parent.append(el);
  }
  function siteFields() {
    const r = lots[lot.value];
    const wrap = $("plan-sites");
    wrap.replaceChildren(); file.value = ""; file.disabled=false; $("plan-server").checked=false;
    if (!r) return;
    sites = [r.warehouse, ...currentUser.warehouses.filter(w => w!==r.warehouse)].map((w,i) => {
      const box = node("div","","plan-site");
      box.append(node("strong", w + (i ? "　接收仓" : "　调出仓") + "（" + r.unit + "）"));
      const enabled = i ? field(box, "纳入方案", "checkbox") : null;
      if (enabled) enabled.checked = true;
      const fields = node("div","","plan-fields");
      const sales = field(fields,"30 天净销量"), transit = field(fields,"今日在途");
      const limits = i ? [field(fields,"运输天数"),field(fields,"接收缺口"),field(fields,"可消耗量")] : [];
      function update() {
        const skip = enabled && !enabled.checked;
        for (const input of limits) input.disabled = skip;
        transit.disabled = sales.disabled = Boolean(skip || file.files.length || $("plan-server").checked);
      }
      if (enabled) enabled.onchange = update;
      box.append(fields); wrap.append(box);
      return {w,enabled,sales,transit,limits,update};
    });
  }
  function start() {
    if (busy) return;
    form.hidden = false; dest.hidden = true; error("");
    lots = dashboardData.rows.filter(r => r.days_to_expire > 0)
      .sort((a,b)=>a.days_to_expire-b.days_to_expire);
    lot.replaceChildren(...lots.map((r,i)=>new Option(
      r.warehouse + " / " + r.name + " / " + r.batch + " / 剩 " + r.days_to_expire + " 天 / " + r.qty + r.unit,i)));
    form.reset(); siteFields();
    if (!lots.length) error("没有具备有效到期日的可用批次。");
  }
  function manual(sample=false) {
    const r = lots[lot.value];
    return sites.filter(s=>!s.enabled || s.enabled.checked).flatMap(s =>
      ["sale","transit"].map(kind=>({system:sample?"来源系统":"人工填报",line:s.w+"-"+kind,
        kind,warehouse:s.w,sku:r.sku,unit:r.unit,day:dashboardData.as_of,
        collected:new Date().toISOString(),qty:sample?null:Number((kind==="sale"?s.sales:s.transit).value)})));
  }
  $("plan-template").onclick = () => {
    const a = document.createElement("a");
    a.download = "调拨来源数据.json";
    a.href = URL.createObjectURL(new Blob([JSON.stringify(manual(true),null,2)],{type:"application/json"}));
    a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  };
  file.onchange = () => sites.forEach(s=>s.update());
  $("plan-server").onchange = () => {
    file.value = ""; file.disabled = $("plan-server").checked;
    sites.forEach(s=>s.update());
  };
  lot.onchange = siteFields;
  document.addEventListener("plan:preview", e=>{
    $("open-plan").click();
    const idx=lots.findIndex(r=>r.sku===e.detail);
    if(idx>=0){lot.value=String(idx);siteFields();}
  });
  $("open-plan").onclick = () => {
    number.value = localStorage.getItem(memoryKey()) || "";
    start(); dialog.showModal();
  };
  $("plan-close").onclick = () => dialog.close();
  $("plan-new").onclick = start;
  $("plan-load").onclick = () => {
    if (!/^[0-9a-f]{32}$/.test(number.value.trim())) return error("请填写完整任务号");
    act(()=>api(endpoint+"/"+number.value.trim()));
  };
  form.onsubmit = event => {
    event.preventDefault();
    act(async () => {
      const r = lots[lot.value];
      const targets = sites.filter(s=>s.enabled?.checked).map(s=>{
        const [days,gap,capacity] = s.limits.map(x=>Number(x.value));
        return {warehouse:s.w,days,gap,capacity};
      });
      if (!targets.length) throw new Error("请至少选择一个接收仓");
      if (file.files[0]?.size>2000000) throw new Error("来源文件超过 2 MB");
      const server = $("plan-server").checked;
      const feed = server ? [] : file.files.length ? JSON.parse(await file.files[0].text()) : manual();
      return post(endpoint,{sku:r.sku,unit:r.unit,source:r.warehouse,batch:r.batch,
        safety:Number($("plan-reserve").value),horizon:Number($("plan-window").value),
        reason:$("plan-note").value,targets,feed,source_mode:server?"connector":"provided"});
    });
  };
  function render(t) {
    number.value=t.id; localStorage.setItem(memoryKey(),t.id);
    form.hidden=true; dest.hidden=false; dest.replaceChildren();
    const q=t.inputs, u=q.unit, path=endpoint+"/"+t.id;
    const action=(suffix,body)=>act(()=>post(path+suffix,{version:t.version,...body}));
    dest.append(node("h3", q.source + " / " + q.sku + " / " + q.batch + "　" + labels[t.status] + "　V" + t.version));
    const steps=node("div","","plan-steps");
    t.steps.forEach((step,i)=>steps.append(node("span", (i+1)+"  "+step)));
    dest.append(steps);
    dest.append(node("p", "数据日期 " + t.day + "，保留 " + t.local + u +
      "，最多调出 " + t.available + u + "。来源说明：" + q.reason));
    if (t.status==="blocked") {
      dest.append(node("p",t.errors.at(-1)+"。请核实效期、销售与在途数据。")); return;
    }
    dest.append(node("p","按所选方案预计本批到期剩余 "+t.before+" → "+t.after+u+"，实际损耗需另行核实。"));
    const detail=node("details");
    detail.append(node("summary","查看计算依据与来源"));
    detail.append(node("p","填报人 "+(t.operator||"—")+"　测算于 "+new Date(t.created).toLocaleString()));
    for (const [wh,v] of Object.entries(t.stats)){
      detail.append(node("p", wh+"　库存 "+t.snapshots[wh].total+"，日均净销量 "+
        (v.sales/30).toFixed(2)+"，在途 "+v.transit+u));
    }
    for (const f of t.forecast||[]){
      detail.append(node("p", f.batch+"　剩 "+f.days+" 天，库存 "+f.qty+"，不调拨预计剩余 "+f.expected_left+u));
    }
    dest.append(detail);
    const fields = new Map();
    const active = t.rows.some(r=>["pending","review","processing","failed","invalid","rejected"].includes(r.status));
    for (const r of t.rows) {
      const box=node("div","","plan-site");
      box.append(node("strong",r.warehouse+"　"+labels[r.status]+"　"+r.qty+u));
      box.append(node("p","接收上限 "+r.limit+"，建议 "+r.suggested+
        (r.status==="posted"?"，已核对单据与流水":(r.suggested===0?"，无可调量":r.risk==="need_approval"?"，需主管审批":"，执行前复查"))));
      if (["draft","ready"].includes(t.status) && r.suggested) {
        const qty=field(box,"选择数量（填 0 排除此仓）","number",r.qty);
        qty.max=String(r.suggested); fields.set(r.warehouse,qty);
        qty.oninput=()=>{const b=$("plan-confirm"); if(b)b.disabled=true;};
      }
      if(r.ticket_id) box.append(node("p","工单 "+r.ticket_id));
      if(r.order && r.receipt_url && r.status==="posted"){
        const line=node("p","经办人 "+r.operator+"　");
        const link=node("a","查看单据 "+r.order);
        link.href=r.receipt_url; link.target="_blank"; link.rel="noopener";
        line.append(link); box.append(line);
      }
      if(r.message && !["posted","rejected"].includes(r.status)) box.append(node("p",r.message));
      dest.append(box);
    }
    const b=t.report;
    dest.append(node("p","计划 "+b.planned+"　已确认 "+b.confirmed+"　已入账 "+b.posted+
      "　待确认 "+b.awaiting_confirmation+"　待核对或审批 "+b.unresolved+"　已取消 "+b.cancelled+"　失败或失效 "+b.failed+"（"+u+"）","plan-total"));
    const actions=node("div","","plan-controls");dest.append(actions);
    if(fields.size)button(actions,t.status==="draft"?"生成调拨草稿":"保存选择并复核",()=>{
      if([...fields.values()].some(x=>!x.reportValidity()))return;
      action("/select",{selected:Object.fromEntries(Array.from(fields,([w,v])=>[w,Number(v.value)]))});
    },t.status==="draft");
    const next=t.rows.find(r=>["ready","queued"].includes(r.status));
    if(next && !active) {
      button(actions,"确认提交 "+next.warehouse+" "+next.qty+u,()=>{
        if(confirm("将按当前版本提交至 "+next.warehouse+" 的 "+next.qty+u+"，通过风控后可能立即入账。")) {
          act(async()=>{const v=await post(path+"/confirm",{version:t.version}); await refreshDashboard();return v;});
        }
      },true);
      actions.lastChild.id="plan-confirm";
    }
    if(t.rows.some(r=>["draft","queued","ready"].includes(r.status))) {
      button(actions,"取消未提交行",()=>action("/select",{cancel:true,selected:{}}));
    }
    button(actions,"刷新报告",()=>act(()=>api(path)));
    button(actions,"导出报告",async()=>{
      try {
        const report=await api(path);
        const a=document.createElement("a");
        a.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:"application/json"}));
        a.download="调拨报告-"+t.id+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
      } catch(e){error(e.message);}
    });
  }
});
