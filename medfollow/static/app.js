/* 随访小助手 · 前端逻辑（原生 JavaScript，无构建步骤） */
(function () {
  "use strict";

  var state = {
    samples: [],
    sampleId: null,
    mode: "rule",
    result: null,
    dashboard: null,
    filter: "all",
    activeTab: "fields",
    running: false,
    seeding: false,
    llmConfigured: false,
    llmModel: null,
    pendingReminders: new Set()
  };

  var els = {};
  var initialEmptyHtml = "";
  var toastTimer = null;

  var FIELD_LABELS = {
    patient_name: "患者姓名",
    gender: "性别",
    age: "年龄",
    phone: "联系电话",
    visit_date: "就诊日期",
    diagnosis: "诊断",
    medications: "用药",
    follow_up_days: "随访间隔"
  };

  var TOOL_META = {
    extract_fields: { label: "抽取病历字段", raw: "extract_fields" },
    upsert_patient: { label: "建档 / 更新患者", raw: "upsert_patient" },
    save_record: { label: "保存病历记录", raw: "save_record" },
    create_followup_reminder: { label: "创建随访提醒", raw: "create_followup_reminder" }
  };

  var ICONS = {
    check: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.8"/><path d="M12 8v4.5m0 3h.01" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 8v4.5m0 3h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    copy: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2.5" stroke="currentColor" stroke-width="1.8"/><path d="M16 8V6.5A2.5 2.5 0 0 0 13.5 4h-7A2.5 2.5 0 0 0 4 6.5v7A2.5 2.5 0 0 0 6.5 16H8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 8v4l2.5 2.5M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    calendar: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><rect x="4" y="5.5" width="16" height="15" rx="3" stroke="currentColor" stroke-width="1.8"/><path d="M8 3.5v4M16 3.5v4M4 10.5h16" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>',
    list: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>',
    refresh: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M20 11a8 8 0 0 0-14.6-3M4 4v4h4M4 13a8 8 0 0 0 14.6 3M20 20v-4h-4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    seed: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M12 3v12m0 0 4.5-4.5M12 15l-4.5-4.5M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    emptyBoard: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M7 4.5h10a2 2 0 0 1 2 2v13a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-13a2 2 0 0 1 2-2ZM8.5 3v3M15.5 3v3M8 11h8M8 15h5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    checkSmall: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    reopen: '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4 12a8 8 0 1 0 2.6-6M4 4v4.5h4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
  };

  function $(selector, root) {
    return (root || document).querySelector(selector);
  }

  function escapeHtml(value) {
    return String(value === null || value === undefined ? "" : value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function firstChar(name) {
    var text = String(name || "?").trim();
    return (text ? text.charAt(0) : "?").toUpperCase();
  }

  function avatarClass(seed) {
    var n = Number(seed);
    if (!isFinite(n)) n = 0;
    return "av-" + (Math.abs(n) % 4);
  }

  function maskPhone(phone) {
    var str = String(phone || "").trim();
    var digits = str.replace(/\D/g, "");
    if (!digits) return "";
    if (digits.length >= 7) {
      return digits.slice(0, 3) + "****" + digits.slice(-4);
    }
    return str;
  }

  function fmtDate(value) {
    if (!value) return "—";
    return String(value).slice(0, 10);
  }

  function safeJson(value) {
    try {
      return JSON.stringify(value === undefined ? null : value, null, 2);
    } catch (err) {
      return String(value);
    }
  }

  /* ---------- API ---------- */
  async function api(path, options) {
    options = options || {};
    var init = Object.assign({}, options);
    init.headers = Object.assign({}, options.headers || {});
    if (init.body) init.headers["Content-Type"] = "application/json";

    var response;
    try {
      response = await fetch(path, init);
    } catch (err) {
      throw new Error("无法连接本地服务，请确认 run.py 仍在运行");
    }
    var raw = await response.text();
    var data = null;
    if (raw) {
      try {
        data = JSON.parse(raw);
      } catch (err) {
        data = null;
      }
    }
    if (!response.ok) {
      var detail = data && data.detail;
      if (Array.isArray(detail)) {
        detail = detail.map(function (item) {
          return item && item.msg ? item.msg : String(item);
        }).join("；");
      }
      if (detail && typeof detail !== "string") {
        detail = JSON.stringify(detail);
      }
      throw new Error(detail || "请求失败（HTTP " + response.status + "）");
    }
    if (data === null) {
      throw new Error("服务返回了无法解析的内容");
    }
    return data;
  }

  /* ---------- Elements & toast ---------- */
  function cacheElements() {
    els.sampleSelect = $("#sampleSelect");
    els.samplePills = $("#samplePills");
    els.recordText = $("#recordText");
    els.charCount = $("#charCount");
    els.runForm = $("#runForm");
    els.runBtn = $("#runBtn");
    els.runBtnText = $("#runBtnText");
    els.formError = $("#formError");
    els.formErrorText = $("#formErrorText");
    els.modeRuleLabel = $("#modeRuleLabel");
    els.modeLlmLabel = $("#modeLlmLabel");
    els.modeLlmRadio = $("#modeLlmRadio");
    els.llmModeBadge = $("#llmModeBadge");
    els.llmModeDesc = $("#llmModeDesc");
    els.resultCard = $("#resultCard");
    els.resultBody = $("#resultBody");
    els.runMeta = $("#runMeta");
    els.dbPill = $("#dbPill");
    els.llmPill = $("#llmPill");
    els.statPatients = $("#statPatients");
    els.statPending = $("#statPending");
    els.statPendingNote = $("#statPendingNote");
    els.statOverdue = $("#statOverdue");
    els.statCompleted = $("#statCompleted");
    els.todayLabel = $("#todayLabel");
    els.filterBar = $("#filterBar");
    els.reminderList = $("#reminderList");
    els.unscheduledSection = $("#unscheduledSection");
    els.unscheduledList = $("#unscheduledList");
    els.unscheduledCount = $("#unscheduledCount");
    els.refreshBtn = $("#refreshBtn");
    els.seedBtn = $("#seedBtn");
    els.toast = $("#toast");
    els.toastText = $("#toastText");
    els.countAll = $("#countAll");
    els.countPending = $("#countPending");
    els.countOverdue = $("#countOverdue");
    els.countDone = $("#countDone");
    initialEmptyHtml = els.resultBody.innerHTML;
  }

  function toast(message, type) {
    if (!els.toast) return;
    els.toast.classList.remove("is-error", "is-info");
    if (type === "error") els.toast.classList.add("is-error");
    if (type === "info") els.toast.classList.add("is-info");
    els.toastText.textContent = message;
    els.toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      els.toast.hidden = true;
    }, 4600);
  }

  function showError(message) {
    els.formErrorText.textContent = message;
    els.formError.hidden = false;
  }

  function hideError() {
    els.formError.hidden = true;
    els.formErrorText.textContent = "";
  }

  function setPill(el, text, cls) {
    if (!el) return;
    el.innerHTML = '<span class="dot" aria-hidden="true"></span>' + escapeHtml(text);
    el.classList.remove("is-ok", "is-off");
    if (cls) el.classList.add(cls);
  }

  /* ---------- Samples & mode ---------- */
  function renderSamples() {
    els.samplePills.innerHTML = state.samples.map(function (sample, index) {
      var active = state.sampleId === sample.id ? " is-active" : "";
      return (
        '<button type="button" class="sample-chip' + active + '" data-sample="' + escapeHtml(sample.id) + '"' +
        ' title="' + escapeHtml(sample.title + " · " + sample.hint) + '" aria-pressed="' + (active ? "true" : "false") + '">' +
        '<span class="sample-idx">' + pad2(index + 1) + "</span>" +
        '<span class="sample-copy">' +
        '<span class="sample-title">' + escapeHtml(sample.title) + "</span>" +
        '<span class="sample-hint">' + escapeHtml(sample.hint) + "</span>" +
        "</span></button>"
      );
    }).join("");

    els.sampleSelect.innerHTML = '<option value="">选择示例病历…</option>' + state.samples.map(function (sample) {
      var selected = state.sampleId === sample.id ? " selected" : "";
      return '<option value="' + escapeHtml(sample.id) + '"' + selected + ">" + escapeHtml(sample.title) + "</option>";
    }).join("");
  }

  function syncSampleUI() {
    Array.prototype.forEach.call(els.samplePills.querySelectorAll(".sample-chip"), function (button) {
      var active = state.sampleId === button.dataset.sample;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
    els.sampleSelect.value = state.sampleId || "";
  }

  function selectSample(id) {
    var sample = state.samples.find(function (item) { return item.id === id; });
    if (!sample) return;
    state.sampleId = id;
    els.recordText.value = sample.text;
    updateCharCount();
    hideError();
    syncSampleUI();
  }

  function updateCharCount() {
    var length = els.recordText.value.length;
    els.charCount.textContent = String(length);
    var counter = els.charCount.parentElement;
    if (counter) counter.classList.toggle("is-over", length > 5000);
  }

  function syncModeClasses() {
    var labels = document.querySelectorAll(".mode-option");
    Array.prototype.forEach.call(labels, function (label) {
      var input = label.querySelector("input[type=radio]");
      var active = !!(input && input.checked && !input.disabled);
      label.classList.toggle("is-active", active);
    });
  }

  function applyLlmAvailability() {
    var configured = !!state.llmConfigured;
    els.modeLlmRadio.disabled = !configured;
    els.modeLlmLabel.classList.toggle("is-disabled", !configured);
    els.llmModeBadge.textContent = configured ? (state.llmModel || "已配置") : "未配置";
    els.llmModeDesc.textContent = configured
      ? "使用 " + (state.llmModel || "OpenAI 兼容模型") + " 完成抽取与 Function Calling"
      : "在 .env 中配置 API Key 后可用";

    if (configured) {
      setPill(els.llmPill, "LLM 已配置 · " + (state.llmModel || "已启用"), "is-ok");
    } else {
      setPill(els.llmPill, "LLM 未配置 · 使用本地规则", "is-off");
    }

    if (!configured && state.mode === "llm") {
      state.mode = "rule";
      var ruleRadio = document.querySelector('input[name="mode"][value="rule"]');
      if (ruleRadio) ruleRadio.checked = true;
      els.modeLlmRadio.checked = false;
    }
    syncModeClasses();
  }

  async function loadSamples() {
    try {
      var data = await api("/api/samples");
      state.samples = Array.isArray(data.samples) ? data.samples : [];
      state.llmConfigured = !!data.llm_configured;
      state.llmModel = data.llm_model || null;
      renderSamples();
      applyLlmAvailability();
    } catch (err) {
      toast("加载示例失败：" + err.message, "error");
    }
  }

  async function loadHealth() {
    try {
      var data = await api("/api/health");
      setPill(els.dbPill, "SQLite 已连接", "is-ok");
      if (data && typeof data.llm_configured === "boolean" && data.llm_configured !== state.llmConfigured) {
        state.llmConfigured = data.llm_configured;
        state.llmModel = data.llm_model || state.llmModel;
        applyLlmAvailability();
      }
    } catch (err) {
      setPill(els.dbPill, "本地服务未连接", "is-off");
    }
  }

  /* ---------- Run Agent ---------- */
  function setRunning(running) {
    state.running = running;
    els.runBtn.disabled = running;
    els.runBtn.classList.toggle("is-loading", running);
    els.runBtn.setAttribute("aria-busy", running ? "true" : "false");
    if (running) {
      var llmActive = state.llmConfigured && state.mode === "llm";
      els.runBtnText.textContent = llmActive ? "LLM 正在抽取并调用工具…" : "Agent 正在抽取并调用工具…";
      renderResultLoading();
    } else {
      els.runBtnText.textContent = "运行 Agent";
    }
  }

  function renderResultLoading() {
    els.runMeta.hidden = true;
    els.resultCard.setAttribute("aria-busy", "true");
    els.resultBody.innerHTML =
      '<div class="result-loading">' +
      '<div class="skeleton sk-banner"></div>' +
      '<div class="skeleton sk-tabs"></div>' +
      '<div class="sk-row"><div class="skeleton sk-box"></div><div class="skeleton sk-box"></div></div>' +
      '<div class="sk-row"><div class="skeleton sk-box"></div><div class="skeleton sk-box"></div></div>' +
      '<div class="skeleton sk-line wide"></div>' +
      '<div class="skeleton sk-line mid"></div>' +
      '<div class="loading-caption"><span class="spinner-dark" aria-hidden="true"></span><span>正在抽取字段、依次调用工具并写入 SQLite…</span></div>' +
      "</div>";
  }

  function renderEmptyResult() {
    els.runMeta.hidden = true;
    els.runMeta.innerHTML = "";
    els.resultCard.removeAttribute("aria-busy");
    els.resultBody.innerHTML = initialEmptyHtml;
  }

  async function runAgent(event) {
    if (event) event.preventDefault();
    if (state.running) return;
    hideError();

    var text = els.recordText.value.trim();
    if (!text) {
      showError("请先输入一段病历文本，或从上方选择一个示例。");
      return;
    }
    if (text.length < 8) {
      showError("病历文本过短（至少 8 个字符），请补充更多信息。");
      return;
    }
    if (text.length > 5000) {
      showError("病历文本过长（最多 5000 个字符），请精简后再试。");
      return;
    }

    var mode = state.llmConfigured ? state.mode : "rule";
    setRunning(true);
    try {
      var result = await api("/api/agent/run", {
        method: "POST",
        body: JSON.stringify({ text: text, mode: mode })
      });
      state.result = result;
      state.activeTab = "fields";
      renderResult();
      if (result.deduplicated) {
        toast("幂等命中：这份病历已处理过，返回历史结果，未重复写入", "info");
      } else if (result.reminder) {
        toast("已抽取字段并写入 SQLite，随访提醒已创建", "success");
      } else {
        toast("病历已写入 SQLite；缺少明确随访时间，未自动创建提醒", "info");
      }
      state.filter = "all";
      await loadDashboard({ background: true });
      if (window.innerWidth <= 1120) {
        els.resultCard.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } catch (err) {
      showError(err.message || "运行失败，请稍后重试");
      toast(err.message || "运行失败", "error");
      if (state.result) renderResult(); else renderEmptyResult();
    } finally {
      setRunning(false);
    }
  }

  /* ---------- Result rendering ---------- */
  function renderResult() {
    var r = state.result;
    if (!r) {
      renderEmptyResult();
      return;
    }
    els.resultCard.removeAttribute("aria-busy");

    var ex = r.extraction || {};
    var patient = r.patient || {};
    var trace = Array.isArray(r.trace) ? r.trace : [];
    var modeLabel = r.mode === "llm"
      ? "LLM · " + String(r.engine || "").replace(/^llm:/, "")
      : "本地规则";

    els.runMeta.hidden = false;
    els.runMeta.innerHTML =
      '<span class="meta-pill mono" title="运行编号">RUN #' + escapeHtml(r.run_id) + "</span>" +
      '<span class="meta-pill ' + (r.mode === "llm" ? "is-teal" : "") + '">' + escapeHtml(modeLabel) + "</span>" +
      (r.deduplicated ? '<span class="meta-pill is-amber">幂等命中</span>' : "");

    var bannerClass = r.reminder ? "" : " attention";
    var bannerIcon = r.reminder ? ICONS.check : ICONS.alert;
    var dedup = r.deduplicated
      ? '<div class="dedup-note">' + ICONS.info + "<span>幂等命中：原文已处理过，本次直接返回历史结果，未重复建档、排期或写入工具调用。</span></div>"
      : "";

    var tabsRow =
      '<div class="result-tabs-row">' +
      '<div class="tabs" role="tablist" aria-label="结果视图">' +
      '<button type="button" class="tab-btn' + (state.activeTab === "fields" ? " is-active" : "") + '" data-tab="fields" role="tab" aria-selected="' + (state.activeTab === "fields" ? "true" : "false") + '">结构化字段</button>' +
      '<button type="button" class="tab-btn' + (state.activeTab === "json" ? " is-active" : "") + '" data-tab="json" role="tab" aria-selected="' + (state.activeTab === "json" ? "true" : "false") + '">原始 JSON</button>' +
      "</div>" +
      '<button type="button" class="copy-btn" id="copyJsonBtn" title="复制完整结果 JSON">' + ICONS.copy + "<span>复制 JSON</span></button>" +
      "</div>";

    var fieldsPanel =
      '<div class="tab-panel' + (state.activeTab === "fields" ? " is-active" : "") + '" data-panel="fields" role="tabpanel">' +
      renderPatientSummary(patient) +
      renderExtractionFields(ex) +
      "</div>";

    var jsonPanel =
      '<div class="tab-panel' + (state.activeTab === "json" ? " is-active" : "") + '" data-panel="json" role="tabpanel">' +
      '<pre class="json-panel" tabindex="0" aria-label="完整结构化结果 JSON">' + escapeHtml(safeJson(r)) + "</pre>" +
      "</div>";

    var banner =
      '<div class="result-banner' + bannerClass + '">' +
      (r.reminder ? ICONS.check : ICONS.alert) +
      "<span>" + escapeHtml(r.final_message || "") + "</span>" +
      "</div>" + dedup;

    els.resultBody.innerHTML = banner + tabsRow + fieldsPanel + jsonPanel + renderTrace(trace);
  }

  function renderPatientSummary(patient) {
    var name = patient.name || "未命名患者";
    var gender = patient.gender || "未知";
    var age = patient.age !== null && patient.age !== undefined ? patient.age + " 岁" : "年龄未提供";
    var phone = patient.phone ? "手机 " + maskPhone(patient.phone) : "手机未登记";
    return (
      '<div class="patient-summary">' +
      '<span class="avatar ' + avatarClass(patient.id) + '" aria-hidden="true">' + escapeHtml(firstChar(name)) + "</span>" +
      '<div class="patient-main">' +
      '<div class="patient-name">' + escapeHtml(name) + "</div>" +
      '<div class="patient-meta"><span class="mini-chip">' + escapeHtml(gender) + '</span><span class="mini-chip">' + escapeHtml(age) + '</span><span class="mini-chip">' + escapeHtml(phone) + "</span></div>" +
      "</div></div>"
    );
  }

  function renderMedications(medications) {
    if (!Array.isArray(medications) || medications.length === 0) {
      return '<div class="field-value is-empty">未提及用药</div>';
    }
    return (
      '<ul class="med-list">' +
      medications.map(function (med) {
        var meta = [];
        if (med.frequency) meta.push("频次：" + med.frequency);
        if (med.duration) meta.push("疗程：" + med.duration);
        if (med.route) meta.push("给药途径：" + med.route);
        return (
          '<li class="med-item">' +
          '<div class="med-name">' + escapeHtml(med.name || "未命名药物") +
          (med.dose ? '<span class="med-tag">' + escapeHtml(med.dose) + "</span>" : "") +
          "</div>" +
          (meta.length ? '<div class="med-meta">' + escapeHtml(meta.join(" · ")) + "</div>" : "") +
          "</li>"
        );
      }).join("") +
      "</ul>"
    );
  }

  function renderPlainList(items, emptyText) {
    if (!Array.isArray(items) || items.length === 0) {
      return '<div class="field-value is-empty">' + escapeHtml(emptyText) + "</div>";
    }
    return '<ul class="plain-list">' + items.map(function (item) {
      return "<li>" + escapeHtml(item) + "</li>";
    }).join("") + "</ul>";
  }

  function renderExtractionFields(ex) {
    var html = '<div class="extract-grid">';

    html += '<div class="field wide"><div class="field-label">诊断</div>' +
      '<div class="field-value' + (ex.diagnosis ? "" : " is-empty") + '">' + escapeHtml(ex.diagnosis || "未提及诊断") + "</div></div>";

    html += '<div class="field"><div class="field-label">' + ICONS.calendar + "就诊日期</div>" +
      '<div class="field-value' + (ex.visit_date ? "" : " is-empty") + '">' + escapeHtml(ex.visit_date || "原文未写明") + "</div></div>";

    html += '<div class="field"><div class="field-label">就诊科室</div>' +
      '<div class="field-value' + (ex.department ? "" : " is-empty") + '">' + escapeHtml(ex.department || "原文未写明") + "</div></div>";

    var intervalText = "未写明（不自动排期）";
    if (ex.follow_up_days !== null && ex.follow_up_days !== undefined) {
      var dueHint = state.result && state.result.reminder && state.result.reminder.due_date
        ? " · 计划 " + state.result.reminder.due_date
        : "";
      intervalText = ex.follow_up_days + " 天" + dueHint;
    }

    html += '<div class="field"><div class="field-label">' + ICONS.clock + "随访间隔</div>" +
      '<div class="field-value' + (ex.follow_up_days !== null && ex.follow_up_days !== undefined ? "" : " is-empty") + '">' + escapeHtml(intervalText) + "</div></div>";

    html += '<div class="field"><div class="field-label">记录落库</div>' +
      '<div class="field-value">记录 #' + escapeHtml(state.result.record_id) + " · 运行 #" + escapeHtml(state.result.run_id) + "</div></div>";

    html += '<div class="field wide"><div class="field-label">用药</div>' + renderMedications(ex.medications) + "</div>";

    html += '<div class="field wide"><div class="field-label">随访事项 · 医嘱</div>' +
      renderPlainList(ex.follow_up_instructions, "未提及随访事项") + "</div>";

    var flags = Array.isArray(ex.red_flags) ? ex.red_flags : [];
    html += '<div class="field wide flag-box"><div class="field-label">需立即就医的警示症状</div>' +
      (flags.length
        ? '<ul class="flag-list">' + flags.map(function (flag) { return "<li>" + escapeHtml(flag) + "</li>"; }).join("") + "</ul>"
        : '<div class="field-value is-empty">原文未提及需立即就医的警示症状</div>') +
      "</div>";

    var missing = Array.isArray(ex.missing_fields) ? ex.missing_fields : [];
    if (missing.length) {
      html += '<div class="field wide missing-box"><div class="field-label">缺失 / 未提及字段（待人工补充）</div>' +
        '<div class="missing-chips">' + missing.map(function (key) {
          return '<span class="missing-chip">' + escapeHtml(FIELD_LABELS[key] || key) + "</span>";
        }).join("") + "</div></div>";
    } else {
      html += '<div class="field wide"><div class="field-label">字段完整性</div>' +
        '<div class="field-value is-complete">关键字段齐全，未发现缺失项</div></div>';
    }

    html += "</div>";
    return html;
  }

  function traceSummary(step) {
    var res = step.result || {};
    if (step.status === "error") {
      return res.error || res.detail || "工具调用未通过校验";
    }
    switch (step.tool_name) {
      case "extract_fields": {
        var engine = res.engine || (step.arguments && step.arguments.engine) || "—";
        return "抽取引擎：" + engine + "；结构化结果已通过 Pydantic 校验";
      }
      case "upsert_patient": {
        var p = res.patient || {};
        return "患者「" + (p.name || "—") + "」已建档或复用 · patient_id = " + (p.id !== undefined ? p.id : "—");
      }
      case "save_record":
        return "病历已持久化 · record_id = " + (res.record_id !== undefined ? res.record_id : "—") + " · patient_id = " + (res.patient_id !== undefined ? res.patient_id : "—");
      case "create_followup_reminder": {
        var reminderId = res.reminder_id !== undefined ? res.reminder_id : res.id;
        return "提醒 #" + (reminderId !== undefined ? reminderId : "—") + " 已创建 · 到期日 " + (res.due_date || "—") + " · 优先级 " + (res.priority === "high" ? "高" : "普通");
      }
      default:
        return step.status === "success" ? "执行成功" : "执行失败";
    }
  }

  function renderTrace(trace) {
    var totalMs = trace.reduce(function (sum, step) {
      return sum + (Number(step.duration_ms) || 0);
    }, 0);

    var items = trace.map(function (step) {
      var meta = TOOL_META[step.tool_name] || { label: step.tool_name, raw: step.tool_name };
      var ok = step.status === "success";
      return (
        '<li class="timeline-item' + (ok ? "" : " is-error") + '">' +
        '<span class="trace-dot" aria-hidden="true">' + (ok ? escapeHtml(step.step) : "!") + "</span>" +
        '<div class="trace-top">' +
        '<span class="trace-name">' + escapeHtml(meta.label) + "</span>" +
        '<code class="trace-code">' + escapeHtml(step.tool_name) + "</code>" +
        '<span class="trace-status ' + (ok ? "is-success" : "is-error") + '">' + (ok ? "成功" : "失败") + "</span>" +
        '<span class="trace-duration">' + (Number(step.duration_ms) || 0) + " ms</span>" +
        "</div>" +
        '<div class="trace-summary' + (ok ? "" : " is-error") + '">' + escapeHtml(traceSummary(step)) + "</div>" +
        '<details class="trace-details">' +
        "<summary>查看参数与返回</summary>" +
        '<div class="trace-pre-grid">' +
        '<div class="trace-pre-box"><span>ARGUMENTS</span><pre>' + escapeHtml(safeJson(step.arguments || {})) + "</pre></div>" +
        '<div class="trace-pre-box"><span>RESULT</span><pre>' + escapeHtml(safeJson(step.result || {})) + "</pre></div>" +
        "</div></details>" +
        "</li>"
      );
    }).join("");

    return (
      '<div class="trace-head">' +
      "<h3>" + ICONS.list + "工具调用轨迹</h3>" +
      '<span class="trace-total">' + trace.length + " 步 · " + totalMs + " ms</span>" +
      "</div>" +
      '<ol class="timeline">' + items + "</ol>"
    );
  }

  function updateResultTabs() {
    Array.prototype.forEach.call(els.resultBody.querySelectorAll(".tab-btn"), function (button) {
      var active = button.dataset.tab === state.activeTab;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    Array.prototype.forEach.call(els.resultBody.querySelectorAll(".tab-panel"), function (panel) {
      panel.classList.toggle("is-active", panel.dataset.panel === state.activeTab);
    });
  }

  async function copyResultJson() {
    if (!state.result) return;
    var text = safeJson(state.result);
    var copied = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        copied = true;
      }
    } catch (err) {
      copied = false;
    }
    if (!copied) {
      try {
        var helper = document.createElement("textarea");
        helper.value = text;
        helper.setAttribute("readonly", "");
        helper.style.position = "fixed";
        helper.style.top = "-1000px";
        helper.style.opacity = "0";
        document.body.appendChild(helper);
        helper.select();
        copied = document.execCommand("copy");
        helper.remove();
      } catch (err) {
        copied = false;
      }
    }
    if (!copied) {
      toast("复制失败，请切到「原始 JSON」面板手动复制", "error");
      return;
    }
    toast("完整结果 JSON 已复制到剪贴板", "success");
    var button = $("#copyJsonBtn");
    if (button) {
      button.innerHTML = ICONS.checkSmall + "<span>已复制</span>";
      setTimeout(function () {
        if (button.isConnected) button.innerHTML = ICONS.copy + "<span>复制 JSON</span>";
      }, 1600);
    }
  }

  /* ---------- Dashboard ---------- */
  function setStat(el, value) {
    if (!el) return;
    var next = String(value === null || value === undefined ? 0 : value);
    if (el.textContent === next) return;
    el.textContent = next;
    el.classList.remove("bump");
    void el.offsetWidth;
    el.classList.add("bump");
  }

  function renderStats(data) {
    var stats = data.stats || {};
    setStat(els.statPatients, stats.patients);
    setStat(els.statPending, stats.pending);
    setStat(els.statOverdue, stats.overdue);
    setStat(els.statCompleted, stats.completed);
    if (els.todayLabel) els.todayLabel.textContent = data.today || "—";

    var note;
    if (stats.overdue > 0) note = "其中 " + stats.overdue + " 条已逾期";
    else if (stats.unscheduled > 0) note = "另有 " + stats.unscheduled + " 条待人工排期";
    else note = "按计划待跟进";
    els.statPendingNote.textContent = note;
  }

  function sortReminders(reminders) {
    return reminders.slice().sort(function (a, b) {
      if (a.status !== b.status) return a.status === "pending" ? -1 : 1;
      if (a.status === "pending") {
        if (a.days_until_due !== b.days_until_due) return a.days_until_due - b.days_until_due;
        return a.id - b.id;
      }
      var ca = a.completed_at || "";
      var cb = b.completed_at || "";
      if (ca !== cb) return cb.localeCompare(ca);
      return b.id - a.id;
    });
  }

  function reminderHTML(r) {
    var isDone = r.status === "done";
    var isOverdue = !isDone && !!r.is_overdue;
    var priorityHigh = r.priority === "high";
    var busy = state.pendingReminders.has(r.id);
    var avatar = '<span class="avatar ' + avatarClass(r.patient_id) + '" aria-hidden="true">' + escapeHtml(firstChar(r.patient_name)) + "</span>";

    var statusBadge = isDone
      ? '<span class="status-badge is-done">已完成</span>'
      : (isOverdue ? '<span class="status-badge is-overdue">已逾期</span>' : '<span class="status-badge is-pending">待随访</span>');

    var priorityBadge = priorityHigh
      ? '<span class="priority-badge is-high">高优先级</span>'
      : '<span class="priority-badge is-normal">普通</span>';

    var relative;
    var relativeCls;
    if (isDone) {
      relative = "已于 " + fmtDate(r.completed_at) + " 完成";
      relativeCls = "is-done";
    } else if (r.days_until_due < 0) {
      relative = "已逾期 " + Math.abs(r.days_until_due) + " 天";
      relativeCls = "is-overdue";
    } else if (r.days_until_due === 0) {
      relative = "今天到期";
      relativeCls = "is-ok";
    } else {
      relative = r.days_until_due + " 天后到期";
      relativeCls = "is-ok";
    }

    var ageText = r.patient_age !== null && r.patient_age !== undefined ? r.patient_age + " 岁" : "年龄未知";
    var phoneText = r.patient_phone ? "手机 " + maskPhone(r.patient_phone) : "未登记手机";

    var action = isDone
      ? '<button type="button" class="btn-reopen rem-action" data-action="reopen" data-reminder-id="' + Number(r.id) + '"' + (busy ? " disabled" : "") + ">" + ICONS.reopen + "<span>" + (busy ? "处理中…" : "重新打开") + "</span></button>"
      : '<button type="button" class="btn-complete rem-action" data-action="complete" data-reminder-id="' + Number(r.id) + '"' + (busy ? " disabled" : "") + ">" + ICONS.checkSmall + "<span>" + (busy ? "处理中…" : "标记已完成") + "</span></button>";

    var itemCls = "reminder-item" + (priorityHigh ? " priority-high" : "") + (isOverdue ? " is-overdue" : "") + (isDone ? " is-done" : "");

    return (
      '<article class="' + itemCls + '" data-reminder="' + Number(r.id) + '">' +
      avatar +
      '<div class="rem-main">' +
      '<div class="rem-top">' +
      '<span class="rem-name">' + escapeHtml(r.patient_name || "未命名患者") + "</span>" +
      '<span class="rem-meta">' + escapeHtml(r.patient_gender || "未知") + " · " + escapeHtml(ageText) + " · " + escapeHtml(phoneText) + "</span>" +
      priorityBadge + statusBadge +
      "</div>" +
      '<div class="rem-title">' + escapeHtml(r.title || "随访提醒") + "</div>" +
      (r.note ? '<div class="rem-note">' + escapeHtml(r.note) + "</div>" : "") +
      '<div class="rem-dates">' +
      '<span class="due-badge ' + relativeCls + '">' + ICONS.clock + escapeHtml(relative) + "</span>" +
      '<span class="rem-link">记录 #' + Number(r.record_id) + " · 提醒 #" + Number(r.id) + "</span>" +
      "</div>" +
      "</div>" +
      '<div class="rem-side">' +
      '<span class="rem-date' + (isOverdue ? " is-overdue" : "") + '">' + (isDone ? "原定 " : "到期 ") + escapeHtml(fmtDate(r.due_date)) + "</span>" +
      action +
      "</div>" +
      "</article>"
    );
  }

  function boardEmptyHTML(filter) {
    var copy = {
      all: { title: "暂无随访提醒", text: "运行 Agent 或载入示例数据后，这里会出现待办与逾期提醒。" },
      pending: { title: "没有待随访的提醒", text: "当前所有提醒都已完成，或还没有可排期的随访。" },
      overdue: { title: "没有逾期提醒", text: "当前没有超过计划日期仍未完成的随访。" },
      done: { title: "还没有已完成的随访", text: "在待办提醒上点击「标记已完成」，即可在这里看到闭环记录。" }
    };
    var cfg = copy[filter] || copy.all;
    return (
      '<div class="board-empty">' +
      '<span class="board-empty-icon">' + ICONS.emptyBoard + "</span>" +
      "<h3>" + escapeHtml(cfg.title) + "</h3>" +
      "<p>" + escapeHtml(cfg.text) + "</p>" +
      (filter === "all"
        ? '<button type="button" class="btn-soft js-seed">' + ICONS.seed + "<span>载入示例数据</span></button>"
        : "") +
      "</div>"
    );
  }

  function renderUnscheduled(data) {
    var items = Array.isArray(data.unscheduled) ? data.unscheduled : [];
    els.unscheduledSection.hidden = items.length === 0;
    els.unscheduledCount.textContent = String(items.length);
    if (!items.length) {
      els.unscheduledList.innerHTML = "";
      return;
    }
    els.unscheduledList.innerHTML = items.map(function (u) {
      return (
        '<article class="unscheduled-item">' +
        '<span class="avatar ' + avatarClass(u.patient_id) + '" aria-hidden="true">' + escapeHtml(firstChar(u.patient_name)) + "</span>" +
        '<div class="unsched-body">' +
        '<div class="unsched-name">' + escapeHtml(u.patient_name || "未命名患者") +
        ' <span class="rem-meta">· ' + escapeHtml(u.patient_gender || "未知") + (u.patient_age !== null && u.patient_age !== undefined ? " · " + escapeHtml(u.patient_age) + " 岁" : "") + "</span></div>" +
        '<div class="unsched-diag">诊断：' + escapeHtml(u.diagnosis || "未提及") + "</div>" +
        '<div class="unsched-reason">' + ICONS.alert + "<span>" + escapeHtml(u.reason || "病历未给出明确随访时间，未自动创建提醒") + "</span></div>" +
        '<div class="unsched-meta">记录 #' + Number(u.record_id) + " · 患者 #" + Number(u.patient_id) + " · 录入 " + escapeHtml(fmtDate(u.created_at)) + "</div>" +
        "</div></article>"
      );
    }).join("");
  }

  function renderBoard() {
    var data = state.dashboard;
    if (!data) return;
    var reminders = Array.isArray(data.reminders) ? data.reminders : [];
    var sorted = sortReminders(reminders);

    var pendingCount = reminders.filter(function (r) { return r.status === "pending"; }).length;
    var overdueCount = reminders.filter(function (r) { return r.status === "pending" && r.is_overdue; }).length;
    var doneCount = reminders.filter(function (r) { return r.status === "done"; }).length;

    els.countAll.textContent = String(reminders.length);
    els.countPending.textContent = String(pendingCount);
    els.countOverdue.textContent = String(overdueCount);
    els.countDone.textContent = String(doneCount);

    Array.prototype.forEach.call(els.filterBar.querySelectorAll(".filter-chip"), function (chip) {
      var active = chip.dataset.filter === state.filter;
      chip.classList.toggle("is-active", active);
      chip.setAttribute("aria-selected", active ? "true" : "false");
    });

    var filtered = sorted.filter(function (r) {
      if (state.filter === "pending") return r.status === "pending";
      if (state.filter === "overdue") return r.status === "pending" && r.is_overdue;
      if (state.filter === "done") return r.status === "done";
      return true;
    });

    els.reminderList.innerHTML = filtered.length
      ? filtered.map(reminderHTML).join("")
      : boardEmptyHTML(state.filter);

    renderUnscheduled(data);
  }

  async function loadDashboard(options) {
    options = options || {};
    var background = !!options.background;
    if (!background) {
      els.refreshBtn.disabled = true;
      els.refreshBtn.classList.add("is-loading");
    }
    try {
      var data = await api("/api/dashboard");
      state.dashboard = data;
      renderStats(data);
      renderBoard();
    } catch (err) {
      toast("刷新随访看板失败：" + err.message, "error");
    } finally {
      if (!background) {
        els.refreshBtn.disabled = false;
        els.refreshBtn.classList.remove("is-loading");
      }
    }
  }

  async function handleReminderAction(button) {
    var id = Number(button.dataset.reminderId);
    var action = button.dataset.action;
    if (!id || (action !== "complete" && action !== "reopen")) return;
    if (state.pendingReminders.has(id)) return;

    state.pendingReminders.add(id);
    renderBoard();
    try {
      await api("/api/reminders/" + id + "/" + action, { method: "POST" });
      toast(action === "complete" ? "随访提醒 #" + id + " 已标记为已完成" : "随访提醒 #" + id + " 已重新打开", "success");
      await loadDashboard({ background: true });
    } catch (err) {
      toast("操作失败：" + err.message, "error");
    } finally {
      state.pendingReminders.delete(id);
      if (state.dashboard) renderBoard();
    }
  }

  function setSeedBusy(busy) {
    els.seedBtn.disabled = busy;
    els.seedBtn.classList.toggle("is-loading", busy);
    var label = els.seedBtn.querySelector("span:last-child");
    if (label) label.textContent = busy ? "载入中…" : "载入示例数据";
  }

  async function seedDemo() {
    if (state.seeding) return;
    state.seeding = true;
    setSeedBusy(true);
    try {
      var data = await api("/api/demo/seed", { method: "POST" });
      state.dashboard = data.dashboard;
      state.filter = "all";
      renderStats(data.dashboard);
      renderBoard();
      if (data.created > 0) {
        var extra = data.dashboard.stats.unscheduled > 0 ? "；其中 " + data.dashboard.stats.unscheduled + " 条待人工排期" : "";
        var skipped = data.skipped > 0 ? "（跳过 " + data.skipped + " 条已存在记录）" : "";
        toast("已载入示例数据：新增 " + data.created + " 条病历" + skipped + extra, "success");
      } else {
        toast("示例数据已存在（跳过 " + data.skipped + " 条），未重复写入", "info");
      }
    } catch (err) {
      toast("载入示例数据失败：" + err.message, "error");
    } finally {
      state.seeding = false;
      setSeedBusy(false);
    }
  }

  /* ---------- Events ---------- */
  function bindEvents() {
    els.samplePills.addEventListener("click", function (event) {
      var button = event.target.closest(".sample-chip");
      if (button && button.dataset.sample) selectSample(button.dataset.sample);
    });

    els.sampleSelect.addEventListener("change", function () {
      var id = els.sampleSelect.value;
      if (id) {
        selectSample(id);
      } else {
        state.sampleId = null;
        syncSampleUI();
      }
    });

    els.recordText.addEventListener("input", function () {
      updateCharCount();
      hideError();
      if (state.sampleId) {
        var sample = state.samples.find(function (item) { return item.id === state.sampleId; });
        if (!sample || els.recordText.value !== sample.text) {
          state.sampleId = null;
          syncSampleUI();
        }
      }
    });

    Array.prototype.forEach.call(document.querySelectorAll('input[name="mode"]'), function (radio) {
      radio.addEventListener("change", function () {
        if (radio.checked) {
          state.mode = radio.value;
          syncModeClasses();
        }
      });
    });

    els.runForm.addEventListener("submit", runAgent);

    els.resultBody.addEventListener("click", function (event) {
      var tab = event.target.closest(".tab-btn");
      if (tab && tab.dataset.tab) {
        state.activeTab = tab.dataset.tab;
        updateResultTabs();
        return;
      }
      if (event.target.closest("#copyJsonBtn")) copyResultJson();
    });

    els.refreshBtn.addEventListener("click", function () {
      loadDashboard();
    });

    document.addEventListener("click", function (event) {
      var seedTrigger = event.target.closest("#seedBtn, .js-seed");
      if (seedTrigger) {
        seedDemo();
        return;
      }
      var reminderButton = event.target.closest("[data-reminder-id]");
      if (reminderButton) handleReminderAction(reminderButton);
    });

    els.filterBar.addEventListener("click", function (event) {
      var chip = event.target.closest(".filter-chip");
      if (!chip || !chip.dataset.filter) return;
      state.filter = chip.dataset.filter;
      renderBoard();
    });
  }

  function init() {
    cacheElements();
    bindEvents();
    updateCharCount();

    els.reminderList.innerHTML =
      '<div class="board-loading">' +
      '<div class="skeleton sk-row-item"></div>' +
      '<div class="skeleton sk-row-item"></div>' +
      "</div>";

    loadSamples();
    loadHealth();
    loadDashboard({ background: true });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
