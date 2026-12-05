"use strict";

const $ = (id) => document.getElementById(id);
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const edits = new Map();
const openAdvSections = new Set();

let data = null;
let currentPage = "basic";
let loading = false;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function notice(message, error = false) {
  const box = $("notice");
  box.hidden = !message;
  box.textContent = message || "";
  box.classList.toggle("error", Boolean(error));
}

function unpack(value) {
  if (value?.status === "error") throw new Error(value.message || "请求失败");
  return value?.status === "ok" && "data" in value ? value.data : value;
}

async function fetchSettings() {
  data = unpack(await bridge.apiGet("settings"));
  edits.clear();
  render();
}

function effectiveValue(path) {
  if (edits.has(path)) {
    const entry = edits.get(path);
    if (!entry.error) return entry.value;
  }
  const f = data?.fields?.find((x) => x.path === path);
  return f ? f.value : undefined;
}

function formatForWidget(field, value) {
  if (field.widget === "wake_words") {
    return Array.isArray(value)
      ? value.map((item) => ({
          word: String(item?.word ?? ""),
          meaning: String(item?.meaning ?? ""),
          bot_id: String(item?.bot_id ?? ""),
        }))
      : [];
  }
  if (field.widget === "lines") {
    return Array.isArray(value) ? value.map((x) => String(x)).join("\n") : "";
  }
  if (field.widget === "int_list") {
    return Array.isArray(value) ? value.join(", ") : "";
  }
  if (field.widget === "json") {
    return JSON.stringify(value ?? (field.type === "list" ? [] : {}), null, 2);
  }
  if (field.widget === "select") {
    return JSON.stringify(value ?? "");
  }
  return value ?? "";
}

function validateWakeWords(rows) {
  if (!Array.isArray(rows)) throw new Error("唤醒词列表格式无效。");
  if (rows.length > 100) throw new Error("最多保存 100 条唤醒词。");
  const out = [];
  for (let i = 0; i < rows.length; i++) {
    const w = String(rows[i]?.word ?? "").trim();
    const m = String(rows[i]?.meaning ?? "").trim();
    const b = String(rows[i]?.bot_id ?? "").trim();
    if (!w) throw new Error(`第 ${i + 1} 条唤醒词不能为空（不需要请点删除）。`);
    if (w.length > 64 || /\s/.test(w)) throw new Error(`「${w}」须为 1～64 个字符且不能包含空格。`);
    if (w.startsWith("/")) throw new Error(`「${w}」不能以 / 开头。`);
    if (m.length > 1000) throw new Error(`「${w}」的含义说明不能超过 1000 字。`);
    if (b && !/^\d+$/.test(b)) throw new Error(`「${w}」的限定 QQ 号须为纯数字（或留空）。`);
    out.push({ word: w, meaning: m, bot_id: b });
  }
  return out;
}

function decodeWidget(field, raw) {
  if (field.widget === "wake_words") return validateWakeWords(raw);
  if (field.widget === "toggle") return Boolean(raw);
  if (field.widget === "provider") return String(raw ?? "");
  if (field.widget === "select") return JSON.parse(raw);
  if (field.widget === "lines") {
    return String(raw || "")
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
  }
  if (field.widget === "int_list") {
    const tokens = String(raw || "")
      .split(/[\s,，;；]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    const out = [];
    for (const tok of tokens) {
      if (!/^\d+$/.test(tok)) throw new Error(`「${tok}」不是有效的非负整数 ID。`);
      out.push(Number(tok));
    }
    return out;
  }
  if (field.widget === "json") {
    const parsed = JSON.parse(raw);
    if (field.type === "list" && !Array.isArray(parsed)) {
      throw new Error("请输入有效的 JSON 数组。");
    }
    if (field.type === "object" && (!parsed || typeof parsed !== "object" || Array.isArray(parsed))) {
      throw new Error("请输入有效的 JSON 对象。");
    }
    return parsed;
  }
  if (field.widget === "number") {
    const parsed = Number(raw);
    if (raw === "" || !Number.isFinite(parsed) || (field.type === "int" && !Number.isInteger(parsed))) {
      throw new Error(field.type === "int" ? "请输入有效整数。" : "请输入有效数字。");
    }
    return parsed;
  }
  return String(raw ?? "");
}

function sameFieldValue(a, b) {
  if (typeof a === "boolean" || typeof b === "boolean") return a === b;
  if (typeof a === "number" && typeof b === "number" && Number.isFinite(a) && Number.isFinite(b)) {
    return Math.abs(a - b) < 1e-6;
  }
  return JSON.stringify(a) === JSON.stringify(b);
}

function matchedFrequencyPreset(useEffective = true) {
  const presets = Array.isArray(data?.frequency_presets) ? data.frequency_presets : [];
  if (!presets.length) return null;
  const byPath = new Map((data?.fields || []).map((f) => [f.path, f]));
  for (const preset of presets) {
    const entries = Object.entries(preset.values || {});
    if (!entries.length) continue;
    const hit = entries.every(([path, expected]) => {
      const actual = useEffective ? effectiveValue(path) : byPath.get(path)?.value;
      return sameFieldValue(actual, expected);
    });
    if (hit) return preset;
  }
  return null;
}

function updatePresetBarState() {
  const card = document.getElementById("sec-frequency-presets");
  if (!card) return;
  const savedMatch = matchedFrequencyPreset(false);
  const effMatch = matchedFrequencyPreset(true);
  const pill = card.querySelector(".preset-pill");
  if (pill) {
    const savedName = savedMatch ? savedMatch.label : "自定义";
    const effName = effMatch ? effMatch.label : "自定义";
    const changed = edits.size > 0 && effName !== savedName;
    pill.textContent = changed ? `当前：${savedName} → 待应用：${effName}` : `当前：${effName}`;
    pill.classList.toggle("pending", changed);
  }
  for (const btn of card.querySelectorAll(".preset-btn")) {
    const isActive = Boolean(effMatch && btn.dataset.presetId === effMatch.id);
    btn.classList.toggle("active", isActive);
    btn.setAttribute("aria-pressed", String(isActive));
    btn.disabled = loading;
  }
}

function applyFrequencyPreset(preset) {
  if (!data || !preset?.values) return;
  const byPath = new Map(data.fields.map((f) => [f.path, f]));
  let advCount = 0;
  let totalChanged = 0;
  for (const [path, val] of Object.entries(preset.values)) {
    const field = byPath.get(path);
    if (!field) continue;
    if (sameFieldValue(val, field.value)) {
      edits.delete(path);
    } else {
      edits.set(path, { value: val, raw: formatForWidget(field, val) });
      totalChanged += 1;
      if (field.page === "advanced") advCount += 1;
    }
  }
  render();
  if (totalChanged === 0) {
    notice(`当前配置已与「${preset.label}」档位一致，无需修改。`);
  } else {
    const advHint = advCount > 0 ? `（含高级设置 ${advCount} 项）` : "";
    notice(`已填入「${preset.label}」频度预设，待保存 ${totalChanged} 项${advHint}；可先检查或微调下方参数，再点右上角「保存并应用」生效。`);
  }
}

function buildPresetCard() {
  const presets = Array.isArray(data?.frequency_presets) ? data.frequency_presets : [];
  if (!presets.length) return null;

  const card = el("section", undefined, "card preset-card");
  card.id = "sec-frequency-presets";

  const head = el("div", undefined, "card-head");
  const headRow = el("div", undefined, "preset-head-row");
  headRow.append(el("h2", "互动频度快捷档位"), el("span", "", "preset-pill"));
  head.append(
    headRow,
    el(
      "p",
      "一键填入插话概率、连续回复、注意力、冷场主动与密度/戳一戳参数（不改动群白名单、唤醒词、模型与双机防接龙护栏）；点击后可预览或微调下方字段，再点「保存并应用」生效。"
    )
  );

  const grid = el("div", undefined, "preset-grid");
  for (const preset of presets) {
    const btn = el("button", undefined, "preset-btn");
    btn.type = "button";
    btn.dataset.presetId = preset.id;
    btn.append(
      el("span", preset.label, "preset-title"),
      el("span", preset.stats || "", "preset-stats"),
      el("span", preset.summary || "", "preset-desc")
    );
    btn.addEventListener("click", () => applyFrequencyPreset(preset));
    grid.append(btn);
  }

  card.append(head, grid);
  return card;
}

function updateBadgesAndButtons() {
  const dirtyByPage = { basic: 0, advanced: 0 };
  for (const path of edits.keys()) {
    const field = data.fields.find((f) => f.path === path);
    if (field && field.page in dirtyByPage) dirtyByPage[field.page] += 1;
  }
  for (const tab of $("page-tabs").querySelectorAll(".tab")) {
    const pid = tab.dataset.page;
    const badge = tab.querySelector(".tab-badge");
    const count = dirtyByPage[pid] || 0;
    badge.hidden = count === 0;
    badge.textContent = String(count);
  }
  const hasError = Array.from(edits.values()).some((v) => Boolean(v.error));
  $("save").disabled = loading || edits.size === 0 || hasError;
  $("save").textContent = edits.size > 0 ? `保存并应用 (${edits.size})` : "保存并应用";
  $("reload").disabled = loading;
}

function updateDependencies() {
  if (!data) return;
  const byPath = new Map(data.fields.map((f) => [f.path, f]));
  for (const row of $("content").querySelectorAll(".field")) {
    const path = row.dataset.path;
    const field = byPath.get(path);
    const missing = (field?.requires || []).filter((reqKey) => effectiveValue(reqKey) === false);
    const inactive = missing.length > 0;
    row.classList.toggle("inactive", inactive);
    row.classList.toggle("modified", edits.has(path));

    const depNode = row.querySelector(".dependency");
    depNode.hidden = !inactive;
    depNode.textContent = inactive
      ? "需先开启：" + missing.map((k) => byPath.get(k)?.label || k).join("、")
      : "";

    const errNode = row.querySelector(".field-err");
    const errText = edits.get(path)?.error || "";
    errNode.hidden = !errText;
    errNode.textContent = errText;

    for (const ctrl of row.querySelectorAll("input,select,textarea,button")) {
      ctrl.disabled = loading || inactive;
    }
  }
  updateBadgesAndButtons();
  updatePresetBarState();
}

function buildWakeWordsEditor(field, initialRows, commit) {
  const wrap = el("div", undefined, "ww-editor");
  const rows = initialRows.map((r) => ({ ...r }));

  const redraw = () => {
    wrap.replaceChildren();
    if (!rows.length) {
      wrap.append(el("div", "当前还没有配置唤醒词，点击下方按钮即可添加。", "ww-empty"));
    } else {
      const hdr = el("div", undefined, "ww-header");
      hdr.append(
        el("span", "唤醒词（必填）"),
        el("span", "含义说明（选填，命中时告诉 AI）"),
        el("span", "限定机器人QQ（选填）"),
        el("span", "")
      );
      wrap.append(hdr);

      rows.forEach((item, idx) => {
        const line = el("div", undefined, "ww-row");

        const wInp = el("input");
        wInp.type = "text";
        wInp.placeholder = "如：小洛、大肥鱼";
        wInp.value = item.word;
        wInp.addEventListener("input", () => {
          item.word = wInp.value;
          commit(rows.map((r) => ({ ...r })));
        });

        const mInp = el("input");
        mInp.type = "text";
        mInp.placeholder = "选填：说明这个称呼的含义";
        mInp.value = item.meaning;
        mInp.addEventListener("input", () => {
          item.meaning = mInp.value;
          commit(rows.map((r) => ({ ...r })));
        });

        const bInp = el("input");
        bInp.type = "text";
        bInp.placeholder = "留空=通用";
        bInp.value = item.bot_id;
        bInp.addEventListener("input", () => {
          item.bot_id = bInp.value;
          commit(rows.map((r) => ({ ...r })));
        });

        const delBtn = el("button", "删除", "btn-danger-ghost");
        delBtn.type = "button";
        delBtn.addEventListener("click", () => {
          rows.splice(idx, 1);
          commit(rows.map((r) => ({ ...r })));
          redraw();
          updateDependencies();
        });

        line.append(wInp, mInp, bInp, delBtn);
        wrap.append(line);
      });
    }

    const footer = el("div", undefined, "ww-footer");
    const addBtn = el("button", "+ 添加唤醒词", "btn-mini");
    addBtn.type = "button";
    addBtn.addEventListener("click", () => {
      if (rows.length >= 100) return;
      rows.push({ word: "", meaning: "", bot_id: "" });
      commit(rows.map((r) => ({ ...r })));
      redraw();
      updateDependencies();
      const inputs = wrap.querySelectorAll(".ww-row input");
      if (inputs.length >= 3) inputs[inputs.length - 3].focus();
    });
    footer.append(addBtn, el("span", `共 ${rows.length} / 100 条`, "ww-count"));
    wrap.append(footer);
  };

  redraw();
  return wrap;
}

function buildControl(field, inputId) {
  const saved = edits.get(field.path);
  const currentRaw = saved ? saved.raw : formatForWidget(field, field.value);

  const onInput = (rawValue, inputEl) => {
    try {
      const decoded = decodeWidget(field, rawValue);
      if (inputEl) inputEl.removeAttribute("aria-invalid");
      if (sameFieldValue(decoded, field.value)) {
        edits.delete(field.path);
      } else {
        edits.set(field.path, { value: decoded, raw: rawValue });
      }
    } catch (err) {
      if (inputEl) inputEl.setAttribute("aria-invalid", "true");
      edits.set(field.path, { error: err.message, raw: rawValue });
    }
    updateDependencies();
  };

  if (field.widget === "wake_words") {
    return buildWakeWordsEditor(field, Array.isArray(currentRaw) ? currentRaw : [], (nextRows) =>
      onInput(nextRows, null)
    );
  }

  if (field.widget === "toggle") {
    const wrap = el("label", undefined, "switch");
    const cb = el("input");
    cb.type = "checkbox";
    cb.id = inputId;
    cb.checked = Boolean(saved ? saved.raw : field.value);
    cb.addEventListener("change", () => onInput(cb.checked, cb));
    wrap.append(cb, el("span", undefined, "slider"));
    return wrap;
  }

  if (field.widget === "provider") {
    const sel = el("select", undefined, "value");
    sel.id = inputId;
    const providers = Array.isArray(data.providers) ? [...data.providers] : [];
    const cur = String(currentRaw || "");
    if (cur && !providers.includes(cur)) providers.unshift(cur);
    const optEmpty = el("option", "跟随当前会话默认模型（留空）");
    optEmpty.value = "";
    sel.append(optEmpty);
    for (const pid of providers) {
      const opt = el("option", pid);
      opt.value = pid;
      sel.append(opt);
    }
    sel.value = cur;
    sel.addEventListener("change", () => onInput(sel.value, sel));
    return sel;
  }

  if (field.widget === "select") {
    const sel = el("select", undefined, "value");
    sel.id = inputId;
    const opts = Array.isArray(field.options) ? [...field.options] : [];
    if (!opts.some((o) => JSON.stringify(o) === JSON.stringify(field.value))) {
      opts.unshift(field.value);
    }
    const labelMap = field.option_labels || {};
    for (const option of opts) {
      const key = option == null ? "" : String(option);
      const display = labelMap[key] || (key === "" ? "默认" : key);
      const item = el("option", display);
      item.value = JSON.stringify(option ?? "");
      sel.append(item);
    }
    sel.value = currentRaw;
    sel.addEventListener("change", () => onInput(sel.value, sel));
    return sel;
  }

  if (["lines", "int_list", "json", "textarea"].includes(field.widget)) {
    const ta = el("textarea", undefined, "value" + (field.widget === "json" ? " mono" : ""));
    ta.id = inputId;
    ta.value = currentRaw;
    ta.spellcheck = field.widget === "textarea";
    if (field.widget === "lines") {
      ta.placeholder = "每行填一项，留空表示不限制";
      ta.rows = 3;
    } else if (field.widget === "int_list") {
      ta.placeholder = "用逗号或空格分隔数字 ID，如：1, 14, 265";
      ta.rows = 2;
    }
    if (saved?.error) ta.setAttribute("aria-invalid", "true");
    ta.addEventListener("input", () => onInput(ta.value, ta));
    return ta;
  }

  const inp = el("input", undefined, "value");
  inp.id = inputId;
  if (field.widget === "number") {
    inp.type = "number";
    inp.step = field.type === "int" ? "1" : "any";
  } else {
    inp.type = "text";
  }
  inp.value = currentRaw;
  if (saved?.error) inp.setAttribute("aria-invalid", "true");
  inp.addEventListener("input", () => onInput(inp.value, inp));
  return inp;
}

function buildFieldRow(field, index, showOrigin = false) {
  const row = el("div", undefined, "field");
  row.dataset.path = field.path;
  const wideWidgets = new Set(["wake_words", "lines", "int_list", "json", "textarea"]);
  if (wideWidgets.has(field.widget)) row.classList.add("wide");

  const info = el("div", undefined, "field-info");
  if (showOrigin) {
    const pageLabel = field.page === "basic" ? "基础设置" : "高级设置";
    info.append(el("span", `${pageLabel} · ${field.section}`, "field-origin"));
    info.append(document.createElement("br"));
  }

  const inputId = `fld-${index}-${field.path.replace(/[^a-zA-Z0-9_-]/g, "_")}`;
  const label = el("label", field.label, "field-label");
  if (field.widget !== "wake_words") label.htmlFor = inputId;
  info.append(label);

  if (field.hint) {
    if (field.page === "basic" || showOrigin || field.hint.length <= 90) {
      info.append(el("p", field.hint, "field-hint"));
    } else {
      const det = el("details", undefined, "field-hint-fold");
      det.append(el("summary", "查看说明"), el("p", field.hint, "field-hint"));
      info.append(det);
    }
  }
  if (field.page === "advanced" || showOrigin) {
    info.append(el("div", field.path, "field-key"));
  }

  const dep = el("p", "", "dependency");
  dep.hidden = true;
  const err = el("p", "", "field-err");
  err.hidden = true;
  info.append(dep, err);

  const ctrlBox = el("div", undefined, "control-box");
  ctrlBox.append(buildControl(field, inputId));

  row.append(info, ctrlBox);
  return row;
}

function renderTabs() {
  const tabs = $("page-tabs");
  tabs.replaceChildren(
    ...data.pages.map((p) => {
      const btn = el("button", undefined, "tab");
      btn.type = "button";
      btn.role = "tab";
      btn.dataset.page = p.id;
      btn.setAttribute("aria-selected", String(p.id === currentPage));
      btn.append(el("span", p.label), el("span", "", "tab-badge"));
      btn.querySelector(".tab-badge").hidden = true;
      btn.addEventListener("click", () => {
        if (currentPage === p.id && !$("search").value.trim()) return;
        currentPage = p.id;
        $("search").value = "";
        render();
      });
      return btn;
    })
  );
}

function render() {
  if (!data) return;
  renderTabs();

  const query = $("search").value.trim().toLowerCase();
  $("clear-search").hidden = !query;

  const pageMeta = data.pages.find((p) => p.id === currentPage) || data.pages[0];
  $("page-subtitle").textContent = query ? `全局搜索：${$("search").value.trim()}` : pageMeta.summary;
  $("adv-banner").hidden = Boolean(query) || currentPage !== "advanced";

  const content = $("content");
  const tocPanel = $("toc-panel");
  const tocList = $("toc-list");
  const workspace = document.querySelector(".workspace");

  if (query) {
    tocPanel.hidden = true;
    workspace.classList.add("no-toc");
    const matched = data.fields.filter((f) =>
      [f.label, f.hint, f.path, f.section].join(" ").toLowerCase().includes(query)
    );
    if (!matched.length) {
      content.replaceChildren(el("div", "没有找到匹配的设置项，换个关键词试试。", "empty-state"));
      updateDependencies();
      return;
    }
    const card = el("section", undefined, "card");
    const head = el("div", undefined, "card-head");
    head.append(el("h2", `找到 ${matched.length} 项匹配设置`));
    const body = el("div", undefined, "card-body");
    matched.forEach((f, idx) => body.append(buildFieldRow(f, idx, true)));
    card.append(head, body);
    content.replaceChildren(card);
    updateDependencies();
    return;
  }

  tocPanel.hidden = false;
  workspace.classList.remove("no-toc");

  const sectionOrder = data.sections_by_page[currentPage] || [];
  const grouped = new Map(sectionOrder.map((sec) => [sec, []]));
  for (const field of data.fields) {
    if (field.page !== currentPage) continue;
    if (!grouped.has(field.section)) grouped.set(field.section, []);
    grouped.get(field.section).push(field);
  }

  const tocNodes = [];
  const cardNodes = [];
  let fieldIndex = 0;

  if (currentPage === "basic") {
    const presetCard = buildPresetCard();
    if (presetCard) {
      const tocPreset = el("button", undefined, "toc-link");
      tocPreset.type = "button";
      tocPreset.append(el("span", "互动频度快捷档位"), el("span", `${data.frequency_presets.length} 档`, "toc-count"));
      tocPreset.addEventListener("click", () => {
        const target = document.getElementById("sec-frequency-presets");
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      });
      tocNodes.push(tocPreset);
      cardNodes.push(presetCard);
    }
  }

  for (const [secName, items] of grouped.entries()) {
    if (!items.length) continue;
    const anchorId = "sec-" + encodeURIComponent(secName);

    const tocBtn = el("button", undefined, "toc-link");
    tocBtn.type = "button";
    tocBtn.append(el("span", secName), el("span", `${items.length}`, "toc-count"));
    tocBtn.addEventListener("click", () => {
      const target = document.getElementById(anchorId);
      if (!target) return;
      if (target.tagName === "DETAILS") {
        target.open = true;
        openAdvSections.add(secName);
      }
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    tocNodes.push(tocBtn);

    const helpText = data.section_help?.[secName] || "";

    if (currentPage === "basic") {
      const card = el("section", undefined, "card");
      card.id = anchorId;
      const head = el("div", undefined, "card-head");
      head.append(el("h2", secName));
      if (helpText) head.append(el("p", helpText));
      const body = el("div", undefined, "card-body");
      for (const f of items) {
        body.append(buildFieldRow(f, fieldIndex++, false));
      }
      card.append(head, body);
      cardNodes.push(card);
    } else {
      const det = el("details", undefined, "adv-group" + (secName.includes("兼容") ? " legacy" : ""));
      det.id = anchorId;
      det.open = openAdvSections.has(secName);
      det.addEventListener("toggle", () => {
        if (det.open) openAdvSections.add(secName);
        else openAdvSections.delete(secName);
      });
      const sum = el("summary");
      const titleWrap = el("div", undefined, "adv-title-wrap");
      titleWrap.append(el("h2", secName));
      if (helpText) titleWrap.append(el("p", helpText));
      const meta = el("div", undefined, "adv-meta");
      meta.append(el("span", `${items.length} 项`), el("span", "▸", "adv-chevron"));
      sum.append(titleWrap, meta);

      const body = el("div", undefined, "card-body");
      for (const f of items) {
        body.append(buildFieldRow(f, fieldIndex++, false));
      }
      det.append(sum, body);
      cardNodes.push(det);
    }
  }

  tocList.replaceChildren(...tocNodes);
  content.replaceChildren(...cardNodes);
  updateDependencies();
}

$("search").addEventListener("input", render);
$("clear-search").addEventListener("click", () => {
  $("search").value = "";
  render();
  $("search").focus();
});

$("expand-all").addEventListener("click", () => {
  for (const det of $("content").querySelectorAll("details.adv-group")) {
    det.open = true;
  }
  for (const sec of data?.sections_by_page?.advanced || []) openAdvSections.add(sec);
});

$("collapse-all").addEventListener("click", () => {
  for (const det of $("content").querySelectorAll("details.adv-group")) {
    det.open = false;
  }
  openAdvSections.clear();
});

$("reload").addEventListener("click", async () => {
  if (edits.size && !window.confirm("放弃当前未保存的修改并刷新？")) return;
  try {
    loading = true;
    updateDependencies();
    await fetchSettings();
    notice("");
  } catch (err) {
    notice(err.message, true);
  } finally {
    loading = false;
    updateDependencies();
  }
});

$("save").addEventListener("click", async () => {
  for (const [path, entry] of edits.entries()) {
    if (entry.error) {
      const field = data.fields.find((f) => f.path === path);
      notice(`${field?.label || path}：${entry.error}`, true);
      return;
    }
  }
  try {
    loading = true;
    updateDependencies();
    notice("正在保存配置并热重载插件…");
    unpack(
      await bridge.apiPost("settings/save", {
        revision: data.revision,
        patch: Object.fromEntries(Array.from(edits, ([k, v]) => [k, v.value])),
      })
    );
    await fetchSettings();
    notice("设置已保存并生效。");
  } catch (err) {
    notice(err.message, true);
  } finally {
    loading = false;
    updateDependencies();
  }
});

(async () => {
  try {
    if (!bridge) throw new Error("请从 AstrBot 插件管理打开「互动中枢 → 设置」。");
    const applyTheme = (ctx) => {
      document.documentElement.dataset.dark = String(Boolean(ctx?.isDark));
    };
    applyTheme(await bridge.ready());
    bridge.onContext?.(applyTheme);
    await fetchSettings();
  } catch (err) {
    notice(err.message, true);
  }
})();
