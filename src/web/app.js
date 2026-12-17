"use strict";

// Trạng thái toàn cục gọn nhẹ cho giao diện 1 trang
const state = {
  env: null,
  template: null,
  courses: [],
  activeCode: null,
  bundle: null,
  reportKind: "auto", // "auto" | "standard" | "sample"
  assessments: [],
  pollTimer: null,
};

const $ = (id) => document.getElementById(id);

function escapeHtml(val) {
  return String(val ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function toast(message, kind = "info") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  $("toast-box").appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, { cache: "no-store", ...options });
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    if (data) {
      if (typeof data.error === "string") msg = data.error;
      else if (typeof data.detail === "string") msg = data.detail;
      else if (data.detail !== undefined) msg = JSON.stringify(data.detail);
    }
    throw new Error(msg);
  }
  return data;
}

function parseCommaList(str) {
  return String(str || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
}

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

// --- 1. Khởi tạo & Gắn sự kiện ------------------------------------------------
async function init() {
  bindEvents();
  try {
    const [env, tpl, coursesResp] = await Promise.all([
      apiJson("/api/status"),
      apiJson("/api/courses/template"),
      apiJson("/api/courses"),
    ]);
    state.env = env;
    state.template = tpl;
    state.courses = coursesResp.courses || [];
    renderEnvStatus();
    renderCourseList();
    if (state.courses.length > 0) await selectCourse(state.courses[0].code);
    else renderAll();
  } catch (err) {
    toast(`Lỗi khởi tạo: ${err.message}`, "err");
  }
}

function bindEvents() {
  $("btn-new-course").addEventListener("click", () => {
    $("new-course-code").value = "";
    $("new-course-modal").classList.remove("hidden");
    $("new-course-code").focus();
  });
  $("btn-cancel-new-course").addEventListener("click", () => {
    $("new-course-modal").classList.add("hidden");
  });
  $("btn-confirm-new-course").addEventListener("click", createNewCourse);
  $("new-course-code").addEventListener("keydown", (e) => {
    if (e.key === "Enter") createNewCourse();
  });

  // Tài liệu dùng chung (_shared)
  $("btn-shared-corpus").addEventListener("click", openSharedCorpusModal);
  $("btn-cancel-shared-corpus").addEventListener("click", () => {
    $("shared-corpus-modal").classList.add("hidden");
  });
  $("shared-corpus-modal").addEventListener("click", (e) => {
    if (e.target.id === "shared-corpus-modal") $("shared-corpus-modal").classList.add("hidden");
  });
  $("btn-save-shared-corpus").addEventListener("click", saveSharedCorpus);

  // Form cấu hình
  $("btn-add-assessment").addEventListener("click", () => {
    state.assessments.push({
      name: { vi: "Thành phần mới", en: "New component" },
      weight: 0,
      timing: { vi: "Tuần ...", en: "Weeks ..." },
      methods: [{ vi: "Trắc nghiệm", en: "Quiz" }],
    });
    renderAssessmentsEditor();
    syncRawJsonFromForm();
  });
  $("btn-save-config").addEventListener("click", saveConfig);
  $("btn-apply-raw-json").addEventListener("click", applyRawJsonToForm);
  $("workspace").addEventListener("input", (e) => {
    if (e.target.id && e.target.id.startsWith("cfg-") && e.target.id !== "cfg-raw-json") {
      syncRawJsonFromForm();
    }
  });

  // Upload PDF & Tài liệu tham khảo
  const dz = $("pdf-dropzone");
  let pdfDragDepth = 0;
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  $("btn-pick-pdf").addEventListener("click", (e) => {
    e.stopPropagation();
    if (dz.dataset.busy !== "1") $("pdf-file-input").click();
  });
  dz.addEventListener("click", () => {
    if (dz.dataset.busy !== "1") $("pdf-file-input").click();
  });
  $("pdf-file-input").addEventListener("change", (e) => {
    const picked = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = "";
    if (picked.length) uploadPdfFiles(picked);
  });
  dz.addEventListener("dragenter", (e) => {
    e.preventDefault();
    pdfDragDepth += 1;
    dz.classList.add("dragover");
  });
  dz.addEventListener("dragover", (e) => {
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
    dz.classList.add("dragover");
  });
  dz.addEventListener("dragleave", (e) => {
    e.preventDefault();
    pdfDragDepth = Math.max(0, pdfDragDepth - 1);
    if (pdfDragDepth === 0) dz.classList.remove("dragover");
  });
  dz.addEventListener("drop", (e) => {
    e.preventDefault();
    pdfDragDepth = 0;
    dz.classList.remove("dragover");
    if (dz.dataset.busy === "1") return;
    const dropped = e.dataTransfer && e.dataTransfer.files ? Array.from(e.dataTransfer.files) : [];
    if (dropped.length) uploadPdfFiles(dropped);
  });
  $("btn-save-refs").addEventListener("click", saveReferences);

  // Upload đề cương mẫu .docx
  $("sample-file-input").addEventListener("change", async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    e.target.value = "";
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await apiJson("/api/samples", { method: "POST", body: form });
      toast(`Đã tải đề cương mẫu ${res.filename}`, "ok");
      if (state.bundle) {
        state.bundle.samples = res.samples || [];
        populateSampleSelects();
        $("gen-sample-select").value = res.filename;
        $("eval-sample-select").value = res.filename;
      }
    } catch (err) {
      toast(`Lỗi tải file mẫu: ${err.message}`, "err");
    }
  });

  // Chạy các pipeline
  const warnIfSampleMismatch = (sampleName) => {
    if (sampleName && state.activeCode && !sampleName.toUpperCase().includes(state.activeCode.toUpperCase())) {
      toast(`Cảnh báo: File mẫu "${sampleName}" có thể khác mã môn ${state.activeCode}.`, "warn");
    }
  };
  $("gen-sample-select").addEventListener("change", (e) => warnIfSampleMismatch(e.target.value));
  $("eval-sample-select").addEventListener("change", (e) => warnIfSampleMismatch(e.target.value));

  $("btn-run-generate").addEventListener("click", runGenerate);
  $("btn-run-exam").addEventListener("click", runExam);
  $("btn-eval-det").addEventListener("click", () => runEvaluate(false, ""));
  $("btn-eval-judge").addEventListener("click", () => runEvaluate(true, ""));
  $("btn-eval-sample").addEventListener("click", () => {
    const sample = $("eval-sample-select").value;
    if (!sample) return toast("Hãy chọn một file đề cương mẫu (.docx) trước.", "err");
    warnIfSampleMismatch(sample);
    runEvaluate(true, sample);
  });
  $("btn-close-job").addEventListener("click", () => $("job-bar").classList.add("hidden"));

  // Moodle XML
  $("btn-moodle-xml").addEventListener("click", exportMoodleXml);
}

// --- 2. Sidebar & Chọn học phần ----------------------------------------------
function renderEnvStatus() {
  const e = state.env;
  if (!e) return;
  $("env-status").innerHTML = `
    <div class="env-row">
      <span><span class="env-dot ${e.has_llm_key ? "ok" : "off"}"></span>LLM Sinh</span>
      <span class="env-model" title="${escapeHtml(e.llm_model)}">${escapeHtml(e.llm_model || "Chưa cấu hình")}</span>
    </div>
    <div class="env-row">
      <span><span class="env-dot ${e.has_judge_key ? "ok" : "off"}"></span>LLM Judge</span>
      <span class="env-model" title="${escapeHtml(e.judge_model)}">${escapeHtml(e.judge_model || "Chưa cấu hình")}</span>
    </div>
    <div class="env-row">
      <span><span class="env-dot ${e.has_embed ? "ok" : "off"}"></span>Embedding</span>
      <span class="env-model" title="${escapeHtml(e.embed_model)}">${escapeHtml(e.has_embed ? e.embed_model : "BM25-only")}</span>
    </div>
  `;
}

function renderCourseList() {
  const list = $("course-list");
  if (!state.courses.length) {
    list.innerHTML = `<div class="muted-small">Chưa có học phần nào.</div>`;
    return;
  }
  list.innerHTML = state.courses
    .map((c) => {
      const active = c.code === state.activeCode ? "active" : "";
      const scoreBadge =
        c.rubric_score !== null && c.rubric_score !== undefined
          ? `<span class="mini-pill ${c.rubric_passed ? "ok" : "warn"}">${c.rubric_score}/100</span>`
          : "";
      return `
        <button class="course-item ${active}" data-code="${escapeHtml(c.code)}">
          <div class="course-item-top">
            <span class="course-code">${escapeHtml(c.code)}</span>
            <span class="mini-pill">${c.pdf_count} PDF</span>
          </div>
          <div class="course-title-vi">${escapeHtml(c.title_vi || "Chưa có cấu hình")}</div>
          <div class="course-badges">
            ${c.has_docx ? `<span class="mini-pill ok">Đề cương</span>` : ""}
            ${c.quiz_count ? `<span class="mini-pill">Quiz:${c.quiz_count}</span>` : ""}
            ${c.written_count ? `<span class="mini-pill">Tự luận:${c.written_count}</span>` : ""}
            ${scoreBadge}
          </div>
        </button>
      `;
    })
    .join("");

  list.querySelectorAll(".course-item").forEach((btn) => {
    btn.addEventListener("click", () => selectCourse(btn.dataset.code));
  });
}

async function refreshCoursesList() {
  const resp = await apiJson("/api/courses");
  state.courses = resp.courses || [];
  renderCourseList();
}

async function selectCourse(code) {
  try {
    state.bundle = await apiJson(`/api/courses/${encodeURIComponent(code)}`);
    state.activeCode = state.bundle.code;
    state.reportKind = "auto";
    $("pdf-upload-reports").innerHTML = "";
    renderCourseList();
    renderAll();
  } catch (err) {
    toast(`Không tải được môn ${code}: ${err.message}`, "err");
  }
}

async function createNewCourse() {
  const code = $("new-course-code").value.trim().toUpperCase();
  if (!/^[A-Z0-9_-]{2,20}$/.test(code)) {
    return toast("Mã học phần chỉ gồm A-Z, 0-9, '-' hoặc '_', dài 2–20 ký tự.", "err");
  }
  $("new-course-modal").classList.add("hidden");
  const baseCfg = JSON.parse(JSON.stringify(state.template || {}));
  baseCfg.info = baseCfg.info || {};
  baseCfg.info.code = code;
  try {
    await apiJson(`/api/courses/${encodeURIComponent(code)}/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(baseCfg),
    });
    await refreshCoursesList();
    await selectCourse(code);
    toast(`Đã tạo học phần ${code}.`, "ok");
  } catch (err) {
    toast(`Không tạo được ${code}: ${err.message}`, "err");
  }
}

async function openSharedCorpusModal() {
  try {
    const data = await apiJson("/api/corpus/shared");
    $("shared-plo-label").textContent = `Chuẩn PLO chương trình đào tạo (plo/${data.plo_file})`;
    $("shared-reg-label").textContent = `Quy chế đào tạo chung (reg/${data.reg_file})`;
    $("shared-plo-text").value = data.plo_text || "";
    $("shared-reg-text").value = data.reg_text || "";
    $("shared-corpus-modal").classList.remove("hidden");
  } catch (err) {
    toast(`Không tải được _shared: ${err.message}`, "err");
  }
}

async function saveSharedCorpus() {
  const btn = $("btn-save-shared-corpus");
  btn.disabled = true;
  btn.textContent = "Đang lưu...";
  try {
    await apiJson("/api/corpus/shared", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        plo_text: $("shared-plo-text").value,
        reg_text: $("shared-reg-text").value,
      }),
    });
    $("shared-corpus-modal").classList.add("hidden");
    toast("Đã lưu tài liệu dùng chung (_shared).", "ok");
  } catch (err) {
    toast(`Lỗi lưu _shared: ${err.message}`, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "Lưu tài liệu chung";
  }
}

function renderAll() {
  const b = state.bundle;
  if (!b) {
    $("empty-state").classList.remove("hidden");
    $("workspace").classList.add("hidden");
    $("course-heading").textContent = "Chọn hoặc tạo một học phần";
    $("course-subheading").textContent = "";
    return;
  }
  $("empty-state").classList.add("hidden");
  $("workspace").classList.remove("hidden");

  const title = (b.config && b.config.info && b.config.info.title) || (b.syllabus && b.syllabus.info && b.syllabus.info.title) || {};
  $("course-heading").textContent = `${b.code}${title.vi ? " — " + title.vi : ""}`;
  $("course-subheading").textContent = title.en || "Chưa có inputs/<MÃ>.json — hãy điền thông tin và Lưu cấu hình.";

  populateSampleSelects();
  populateConfigForm();
  renderCorpusSection();
  renderOutputs();
  renderRubricView();
  renderMoodleBox();
}

function populateSampleSelects() {
  const samples = (state.bundle && state.bundle.samples) || [];
  const opts = samples.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("");
  const prevGen = $("gen-sample-select").value;
  const prevEval = $("eval-sample-select").value;
  $("gen-sample-select").innerHTML = `<option value="">-- Không đối chiếu mẫu --</option>${opts}`;
  $("eval-sample-select").innerHTML = `<option value="">-- Đề cương mẫu --</option>${opts}`;
  if (samples.includes(prevGen)) $("gen-sample-select").value = prevGen;
  if (samples.includes(prevEval)) $("eval-sample-select").value = prevEval;
}

// --- 3. Khối 1: Cấu hình cứng & Corpus ---------------------------------------
function populateConfigForm() {
  const b = state.bundle;
  const tpl = JSON.parse(JSON.stringify(state.template || {}));
  const cfg = b.config ? JSON.parse(JSON.stringify(b.config)) : tpl;
  const info = cfg.info || {};
  const wl = info.workload || {};

  $("cfg-code").value = b.code;
  $("cfg-semester").value = info.semester ?? "";
  $("cfg-title-vi").value = (info.title && info.title.vi) || "";
  $("cfg-title-en").value = (info.title && info.title.en) || "";
  $("cfg-credits").value = info.credits ?? 3;
  $("cfg-ects").value = info.ects ?? "";
  $("cfg-wl-lt").value = wl.lecture_periods ?? 30;
  $("cfg-wl-bt").value = wl.exercise_periods ?? 15;
  $("cfg-wl-tn").value = wl.lab_periods ?? 0;
  $("cfg-wl-self").value = wl.self_study_periods ?? 60;
  $("cfg-prereq").value = (info.prerequisites || []).join(", ");
  $("cfg-lecturers").value = (info.lecturers || []).join(", ");
  $("cfg-plos").value = (cfg.plos || []).join(", ");
  $("cfg-chapters").value = cfg.num_chapters ?? 4;
  $("cfg-hint").value = cfg.hint || "";

  state.assessments = JSON.parse(JSON.stringify(cfg.assessments || tpl.assessments || []));
  renderAssessmentsEditor();
  syncRawJsonFromForm();
}

function renderAssessmentsEditor() {
  const wrap = $("assessments-editor");
  wrap.innerHTML = state.assessments
    .map((a, idx) => {
      const mVi = (a.methods || []).map((m) => m.vi).join(", ");
      const mEn = (a.methods || []).map((m) => m.en).join(", ");
      const methodsStr = mVi && mEn ? `${mVi} | ${mEn}` : mVi || mEn;
      return `
        <div class="assessment-row" data-idx="${idx}">
          <label class="field"><span>Tên (VI)</span><input type="text" data-field="name_vi" value="${escapeHtml((a.name && a.name.vi) || "")}" /></label>
          <label class="field"><span>Tên (EN)</span><input type="text" data-field="name_en" value="${escapeHtml((a.name && a.name.en) || "")}" /></label>
          <label class="field"><span>Tỉ trọng %</span><input type="number" step="1" min="1" max="100" data-field="weight" value="${escapeHtml(a.weight ?? 0)}" /></label>
          <button type="button" class="btn btn-danger-outline btn-sm" data-del-assess="${idx}">Xóa</button>
          <div class="assessment-row-bottom">
            <label class="field"><span>Thời điểm (VI)</span><input type="text" data-field="timing_vi" value="${escapeHtml((a.timing && a.timing.vi) || "")}" /></label>
            <label class="field"><span>Thời điểm (EN)</span><input type="text" data-field="timing_en" value="${escapeHtml((a.timing && a.timing.en) || "")}" /></label>
            <label class="field"><span>Phương pháp (VI | EN)</span><input type="text" data-field="methods" value="${escapeHtml(methodsStr)}" /></label>
          </div>
        </div>
      `;
    })
    .join("");

  wrap.querySelectorAll("input").forEach((inp) => {
    inp.addEventListener("input", (e) => {
      const i = Number(e.target.closest(".assessment-row").dataset.idx);
      const item = state.assessments[i];
      const f = e.target.dataset.field;
      const val = e.target.value;
      if (f === "name_vi") item.name = { ...(item.name || {}), vi: val };
      else if (f === "name_en") item.name = { ...(item.name || {}), en: val };
      else if (f === "weight") item.weight = Number(val || 0);
      else if (f === "timing_vi") item.timing = { ...(item.timing || {}), vi: val };
      else if (f === "timing_en") item.timing = { ...(item.timing || {}), en: val };
      else if (f === "methods") {
        const [viPart = "", enPart = ""] = val.split("|");
        const vis = parseCommaList(viPart);
        const ens = parseCommaList(enPart);
        item.methods = [];
        for (let k = 0; k < Math.max(vis.length, ens.length); k++) {
          item.methods.push({ vi: vis[k] || ens[k] || "", en: ens[k] || vis[k] || "" });
        }
      }
      updateWeightBadge();
      syncRawJsonFromForm();
    });
  });

  wrap.querySelectorAll("[data-del-assess]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.assessments.splice(Number(btn.dataset.delAssess), 1);
      renderAssessmentsEditor();
      syncRawJsonFromForm();
    });
  });
  updateWeightBadge();
}

function updateWeightBadge() {
  const total = state.assessments.reduce((acc, a) => acc + Number(a.weight || 0), 0);
  const badge = $("weight-total-badge");
  badge.textContent = `Tổng: ${Number(total.toFixed(2))}%`;
  badge.className = `badge ${Math.abs(total - 100) <= 0.1 ? "badge-ok" : "badge-danger"}`;
}

function buildConfigFromForm() {
  const base = JSON.parse(JSON.stringify((state.bundle && state.bundle.config) || state.template || {}));
  const baseInfo = base.info || {};
  const sem = $("cfg-semester").value.trim();
  const ects = $("cfg-ects").value.trim();

  return {
    ...base,
    info: {
      ...baseInfo,
      title: { vi: $("cfg-title-vi").value.trim(), en: $("cfg-title-en").value.trim() },
      code: state.activeCode,
      credits: Number($("cfg-credits").value || 0),
      ects: ects === "" ? null : Number(ects),
      workload: {
        lecture_periods: Number($("cfg-wl-lt").value || 0),
        exercise_periods: Number($("cfg-wl-bt").value || 0),
        lab_periods: Number($("cfg-wl-tn").value || 0),
        self_study_periods: Number($("cfg-wl-self").value || 0),
      },
      prerequisites: parseCommaList($("cfg-prereq").value),
      semester: sem === "" ? null : parseInt(sem, 10),
      lecturers: parseCommaList($("cfg-lecturers").value),
    },
    plos: parseCommaList($("cfg-plos").value),
    num_chapters: parseInt($("cfg-chapters").value || "1", 10),
    hint: $("cfg-hint").value.trim(),
    assessments: state.assessments,
  };
}

function syncRawJsonFromForm() {
  if (!state.activeCode) return;
  $("cfg-raw-json").value = JSON.stringify(buildConfigFromForm(), null, 2);
}

function applyRawJsonToForm() {
  try {
    state.bundle.config = JSON.parse($("cfg-raw-json").value);
    populateConfigForm();
    toast("Đã đồng bộ JSON vào biểu mẫu.", "ok");
  } catch (err) {
    toast(`JSON không hợp lệ: ${err.message}`, "err");
  }
}

async function saveConfig() {
  if (!state.activeCode) return;
  try {
    const res = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}/config`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildConfigFromForm()),
    });
    state.bundle.config = res.config;
    await refreshCoursesList();
    renderAll();
    toast(`Đã lưu inputs/${state.activeCode}.json`, "ok");
  } catch (err) {
    toast(`Lỗi lưu cấu hình: ${err.message}`, "err");
  }
}

function renderCorpusSection() {
  const corpus = state.bundle.corpus || { books: [], refs_text: "", ref_count: 0, refs_file: "references.txt" };
  const listEl = $("pdf-list");
  listEl.innerHTML = corpus.books.length
    ? corpus.books
        .map(
          (f) => `
          <div class="file-row">
            <div>
              <div class="file-name">${escapeHtml(f.filename)}</div>
              <div class="muted-small">${formatBytes(f.size_bytes)}</div>
            </div>
            <button type="button" class="btn btn-danger-outline btn-sm" data-del-pdf="${escapeHtml(f.filename)}">Xóa</button>
          </div>
        `
        )
        .join("")
    : `<div class="muted-small">Chưa có PDF trong <code>corpus/${escapeHtml(state.activeCode)}/books/</code>.</div>`;

  listEl.querySelectorAll("[data-del-pdf]").forEach((btn) => {
    btn.addEventListener("click", () => deletePdf(btn.dataset.delPdf, btn));
  });
  $("refs-textarea").value = corpus.refs_text || "";
  $("refs-meta").textContent = `File lưu: corpus/${state.activeCode}/ref/${corpus.refs_file} (${corpus.ref_count} tài liệu)`;
}

async function uploadPdfFiles(files) {
  if (!state.activeCode || !files.length) return;
  const dz = $("pdf-dropzone");
  const reportsBox = $("pdf-upload-reports");
  dz.dataset.busy = "1";
  dz.classList.add("uploading");

  try {
    for (const file of files) {
      if (!file.name.toLowerCase().endsWith(".pdf")) {
        toast(`Bỏ qua "${file.name}": chỉ hỗ trợ file .pdf.`, "warn");
        continue;
      }
      const pendingNote = document.createElement("div");
      pendingNote.className = "report-note";
      pendingNote.innerHTML = `<span class="spinner spinner-inline"></span> Đang tải &amp; kiểm tra <strong>${escapeHtml(file.name)}</strong> (${formatBytes(file.size)})...`;
      reportsBox.prepend(pendingNote);

      try {
        const form = new FormData();
        form.append("file", file);
        const res = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}/corpus/pdf`, {
          method: "POST",
          body: form,
        });
        const r = res.report;
        const isWarn = r.is_scan || (r.errors && r.errors.length);
        pendingNote.className = `report-note ${isWarn ? "warn" : "ok"}`;
        pendingNote.innerHTML = `<strong>${escapeHtml(r.filename)}</strong> — ${r.num_pages} trang${r.is_scan ? " (CẢNH BÁO SCAN)" : ""}${r.has_bookmarks ? ` • ${res.chapters.length} bookmark chương` : ""}.`;
        if (Array.isArray(res.books) && state.bundle && state.bundle.corpus) {
          state.bundle.corpus.books = res.books;
          renderCorpusSection();
        }
        toast(`Đã nạp ${r.filename}`, isWarn ? "info" : "ok");
      } catch (err) {
        pendingNote.className = "report-note err";
        pendingNote.textContent = `Lỗi nạp ${file.name}: ${err.message}`;
        toast(`Lỗi nạp ${file.name}: ${err.message}`, "err");
      }
    }
    try {
      await refreshCoursesList();
      state.bundle = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}`);
      renderCorpusSection();
    } catch {
      // Đã cập nhật danh sách từ phản hồi upload ở trên
    }
  } finally {
    delete dz.dataset.busy;
    dz.classList.remove("uploading");
  }
}

async function deletePdf(filename, btnEl) {
  if (!state.activeCode) return;
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "Đang xóa...";
  }
  try {
    const res = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}/corpus/pdf/${encodeURIComponent(filename)}`, {
      method: "DELETE",
    });
    toast(`Đã xóa ${filename}`, "ok");
    if (state.bundle && state.bundle.corpus) {
      state.bundle.corpus.books = Array.isArray(res.books)
        ? res.books
        : state.bundle.corpus.books.filter((f) => f.filename !== filename);
      renderCorpusSection();
    }
    try {
      await refreshCoursesList();
      state.bundle = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}`);
      renderCorpusSection();
    } catch {
      // Đã cập nhật UI ngay sau khi xóa thành công
    }
  } catch (err) {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = "Xóa";
    }
    toast(`Lỗi xóa file: ${err.message}`, "err");
  }
}

async function saveReferences() {
  try {
    const res = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}/corpus/refs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: $("refs-textarea").value }),
    });
    toast(`Đã lưu ${res.ref_count} tài liệu tham khảo.`, "ok");
    await refreshCoursesList();
    state.bundle = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}`);
    renderCorpusSection();
  } catch (err) {
    toast(`Lỗi lưu tài liệu: ${err.message}`, "err");
  }
}

// --- 4. Tác vụ nền (Generate / Evaluate / Exam) -------------------------------
async function runGenerate() {
  if (!state.bundle.config) return toast("Hãy lưu cấu hình ở mục 1A trước.", "err");
  try {
    const res = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        no_dense: $("gen-no-dense").checked,
        run_evaluate: $("gen-run-eval").checked,
        use_judge: $("gen-use-judge").checked,
        sample_name: $("gen-sample-select").value || null,
      }),
    });
    startPollingJob(res.job, `Sinh đề cương ${state.activeCode}`);
    state.reportKind = "auto";
  } catch (err) {
    toast(`Lỗi bắt đầu sinh đề cương: ${err.message}`, "err");
  }
}

async function runEvaluate(useJudge, sampleName) {
  try {
    const res = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}/evaluate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ use_judge: useJudge, sample_name: sampleName || null }),
    });
    startPollingJob(res.job, `Đánh giá Rubric ${state.activeCode}`);
    state.reportKind = "auto";
  } catch (err) {
    toast(`Lỗi bắt đầu đánh giá: ${err.message}`, "err");
  }
}

async function runExam() {
  try {
    const res = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}/exam`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        n_quiz: parseInt($("exam-n-quiz").value || "50", 10),
        n_written: parseInt($("exam-n-written").value || "10", 10),
        batch_size: parseInt($("exam-batch-size").value || "15", 10),
        style: $("exam-style").value,
        no_dense: $("exam-no-dense").checked,
      }),
    });
    startPollingJob(res.job, `Sinh Quiz & Tự luận ${state.activeCode}`);
  } catch (err) {
    toast(`Lỗi bắt đầu sinh đề thi: ${err.message}`, "err");
  }
}

function startPollingJob(job, label) {
  if (state.pollTimer) clearInterval(state.pollTimer);
  updateJobBar(job, label);
  state.pollTimer = setInterval(async () => {
    try {
      const current = await apiJson(`/api/jobs/${encodeURIComponent(job.id)}`);
      updateJobBar(current, label);
      if (current.status !== "running") {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        if (current.status === "done") {
          toast(`${label} đã hoàn tất!`, "ok");
          await refreshCoursesList();
          if (state.activeCode === current.course_code) {
            state.bundle = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}`);
            renderAll();
          }
        } else {
          toast(`${label} thất bại: ${current.error || "Lỗi"}`, "err");
        }
      }
    } catch (err) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
      toast(`Lỗi theo dõi job: ${err.message}`, "err");
    }
  }, 1500);
}

function updateJobBar(job, label) {
  $("job-bar").classList.remove("hidden");
  $("job-title").textContent = label;
  const elapsed = Math.max(0, Math.round((job.finished_at || Date.now() / 1000) - job.started_at));
  $("job-elapsed").textContent = `${elapsed}s`;

  const badge = $("job-badge");
  const spinner = $("job-spinner");
  const closeBtn = $("btn-close-job");
  if (job.status === "running") {
    badge.textContent = "Đang chạy";
    badge.className = "badge badge-info";
    spinner.classList.remove("hidden");
    closeBtn.classList.add("hidden");
  } else if (job.status === "done") {
    badge.textContent = "Hoàn tất";
    badge.className = "badge badge-ok";
    spinner.classList.add("hidden");
    closeBtn.classList.remove("hidden");
  } else {
    badge.textContent = "Thất bại";
    badge.className = "badge badge-danger";
    spinner.classList.add("hidden");
    closeBtn.classList.remove("hidden");
  }
  const logBox = $("job-logs");
  logBox.textContent = (job.logs && job.logs.length ? job.logs : ["Đang khởi tạo..."]).join("\n");
  logBox.scrollTop = logBox.scrollHeight;
}

// --- 5. Khối 2: 3 Thẻ File Đầu Ra --------------------------------------------
function renderOutputs() {
  const b = state.bundle;
  const code = b.code;
  const files = new Map((b.downloads || []).map((d) => [d.filename, d]));
  const dlLink = (name, label, primary = false) => {
    const info = files.get(name);
    if (!info) return "";
    const ver = info.mtime ? `?v=${info.mtime}` : "";
    const href = `/api/courses/${encodeURIComponent(code)}/download/${encodeURIComponent(name)}${ver}`;
    return `<a class="btn ${primary ? "btn-primary" : "btn-outline"} btn-sm" href="${href}">${escapeHtml(label)} (${formatBytes(info.size_bytes)})</a>`;
  };

  const s = b.syllabus;
  const sylNotes = s && s.notes && s.notes.length
    ? `<details class="mt-6"><summary class="muted-small" style="cursor:pointer;color:var(--warn)">${s.notes.length} lưu ý cần duyệt</summary><ul class="muted-small">${s.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul></details>`
    : "";
  const sylSummary = s
    ? `${s.chapters.length} chương • ${s.clos.length} CLO • ${s.required_readings.length + s.recommended_readings.length} tài liệu`
    : "Chưa sinh đề cương.";

  const exam = b.exam;
  const quizSummary = exam && exam.quiz.length ? `${exam.quiz.length} câu trắc nghiệm (A/B/C/D + giải thích)` : "Chưa sinh đề trắc nghiệm.";
  const writtenPts = exam && exam.written.length ? exam.written.reduce((a, q) => a + Number(q.points || 0), 0) : 0;
  const writtenSummary = exam && exam.written.length ? `${exam.written.length} câu tự luận (tổng ${Number(writtenPts.toFixed(1))}đ + barem)` : "Chưa sinh đề tự luận.";

  $("output-cards").innerHTML = `
    <div class="output-card">
      <div>
        <div class="output-card-top">
          <strong>1. Đề cương (Syllabus)</strong>
          <span class="badge ${files.has(`${code}.docx`) ? "badge-ok" : ""}">${files.has(`${code}.docx`) ? "Sẵn sàng" : "Chưa có"}</span>
        </div>
        <div class="muted-small mt-6">${escapeHtml(sylSummary)}</div>
        ${sylNotes}
      </div>
      <div class="output-actions">
        ${dlLink(`${code}.docx`, `Tải ${code}.docx`, true)}
        ${dlLink(`${code}.json`, "JSON")}
      </div>
    </div>

    <div class="output-card">
      <div>
        <div class="output-card-top">
          <strong>2. Quiz giữa kỳ (Trắc nghiệm)</strong>
          <span class="badge ${files.has(`${code}_quiz.docx`) ? "badge-ok" : ""}">${files.has(`${code}_quiz.docx`) ? "Sẵn sàng" : "Chưa có"}</span>
        </div>
        <div class="muted-small mt-6">${escapeHtml(quizSummary)}</div>
      </div>
      <div class="output-actions">
        ${dlLink(`${code}_quiz.docx`, `Tải ${code}_quiz.docx`, true)}
        ${dlLink(`${code}_exam.json`, "Exam JSON")}
      </div>
    </div>

    <div class="output-card">
      <div>
        <div class="output-card-top">
          <strong>3. Tự luận cuối kỳ (Written)</strong>
          <span class="badge ${files.has(`${code}_written.docx`) ? "badge-ok" : ""}">${files.has(`${code}_written.docx`) ? "Sẵn sàng" : "Chưa có"}</span>
        </div>
        <div class="muted-small mt-6">${escapeHtml(writtenSummary)}</div>
      </div>
      <div class="output-actions">
        ${dlLink(`${code}_written.docx`, `Tải ${code}_written.docx`, true)}
      </div>
    </div>
  `;
}

// --- 6. Khối 3: Đánh giá Rubric & Judge --------------------------------------
function renderRubricView() {
  const el = $("rubric-view");
  const b = state.bundle;
  if (!b.report && !b.sample_report) {
    el.innerHTML = `<div class="empty-card">Chưa có báo cáo đánh giá. Hãy bấm <strong>Chấm Rubric nhanh</strong> ở trên.</div>`;
    return;
  }

  let kind = state.reportKind;
  if (kind === "auto") {
    kind = b.latest_report_kind || (b.sample_report && !b.report ? "sample" : "standard");
  }
  if (kind === "sample" && !b.sample_report) kind = "standard";
  else if (kind === "standard" && !b.report) kind = "sample";

  const rep = kind === "sample" ? b.sample_report : b.report;
  const detMax = (rep.criteria || []).filter((c) => c.kind === "det").reduce((acc, c) => acc + Number(c.weight || 0), 0);
  const detEarned = Number(
    (rep.criteria || []).filter((c) => c.kind === "det").reduce((acc, c) => acc + Number(c.score || 0) * Number(c.weight || 0), 0).toFixed(1)
  );
  const structScore = rep.structure_score !== undefined ? rep.structure_score : (detMax ? Number((100 * detEarned / detMax).toFixed(1)) : rep.total);
  const qualScore = rep.quality_score;

  const partialBadge = rep.partial
    ? `<span class="badge badge-warn">Chưa chấm LLM-Judge (${detEarned}/${detMax}đ cấu trúc)</span>`
    : `<span class="badge badge-info">40% Cấu trúc + 60% Chất lượng</span>`;
  const switcher =
    b.report && b.sample_report
      ? `<div class="seg-group">
          <button type="button" class="seg-btn ${kind === "standard" ? "active" : ""}" data-rep-kind="standard">Báo cáo chuẩn</button>
          <button type="button" class="seg-btn ${kind === "sample" ? "active" : ""}" data-rep-kind="sample">Đối chiếu mẫu</button>
        </div>`
      : "";

  const rows = (rep.criteria || [])
    .map((c) => {
      const earned = Number((c.score * c.weight).toFixed(1));
      const pct = Math.max(0, Math.min(100, Math.round(c.score * 100)));
      const findings = (c.findings || [])
        .map((f) => `<div class="muted-small">• [${escapeHtml(f.severity)}] ${f.where ? `[${escapeHtml(f.where)}] ` : ""}${escapeHtml(f.message)}</div>`)
        .join("");
      let judgeHtml = "";
      if (c.kind === "llm" && c.judge) {
        const scale = c.judge.scale || 4;
        const deducts = (c.judge.deductions || [])
          .map((d) => `<div class="deduct-item">− ${escapeHtml(d)}</div>`)
          .join("");
        judgeHtml = `<div class="muted-small"><strong>Judge ${escapeHtml(c.judge.score)}/${scale}:</strong> ${escapeHtml(c.judge.issue || "Đạt")}</div>${deducts}`;
      } else if (c.kind === "checklist" && c.checklist) {
        const chk = c.checklist;
        judgeHtml = `<div class="muted-small">Phủ <strong>${escapeHtml(chk.coverage_pct)}%</strong> (${chk.covered_count} đủ, ${chk.partial_count} một phần, ${chk.missing_count} thiếu / ${chk.total_topics} mục mẫu)</div>`;
      }
      const kindLabel = c.kind === "det" ? "Code" : c.kind === "checklist" ? "Checklist" : "LLM";
      return `
        <tr>
          <td><strong>${escapeHtml(c.id)}</strong></td>
          <td>${escapeHtml(c.name)} ${c.gate ? `<span class="badge badge-warn">Cổng chặn</span>` : ""}${findings}${judgeHtml}</td>
          <td><span class="badge">${kindLabel}</span></td>
          <td><div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div><strong>${earned}/${c.weight}</strong></td>
        </tr>
      `;
    })
    .join("");

  const sampleWarnHtml = rep.sample_warning
    ? `<div class="report-note warn" style="margin-bottom:10px"><strong>Cảnh báo đối chiếu mẫu:</strong> ${escapeHtml(rep.sample_warning)}</div>`
    : "";

  let checklistBoxHtml = "";
  if (rep.sample_checklist && rep.sample_checklist.items) {
    const chk = rep.sample_checklist;
    const statusBadge = (st) => {
      if (st === "covered") return `<span class="badge badge-ok">Đủ</span>`;
      if (st === "partial") return `<span class="badge badge-warn">Một phần</span>`;
      return `<span class="badge badge-danger">Thiếu</span>`;
    };
    const itemsHtml = chk.items
      .map(
        (it) => `
        <div class="checklist-item">
          <div>
            <strong>${escapeHtml(it.id)}</strong> <span class="muted-small">[Ch.${escapeHtml(it.chapter)}]</span> ${escapeHtml(it.topic)}
            ${it.note ? `<div class="muted-small">${escapeHtml(it.note)}</div>` : ""}
          </div>
          ${statusBadge(it.status)}
        </div>
      `
      )
      .join("");
    const extraHtml =
      chk.extra_off_topic && chk.extra_off_topic.length
        ? `<div class="report-note warn mt-6"><strong>Nội dung có dấu hiệu lạc đề:</strong> ${escapeHtml(chk.extra_off_topic.join("; "))}</div>`
        : "";
    checklistBoxHtml = `
      <details class="checklist-box" open>
        <summary style="cursor:pointer;font-weight:600">
          Checklist đối chiếu từng chủ đề mẫu — Phủ ${escapeHtml(chk.coverage_pct)}% (Đủ: ${chk.covered_count} | Một phần: ${chk.partial_count} | Thiếu: ${chk.missing_count})
        </summary>
        ${extraHtml}
        <div class="mt-6">${itemsHtml}</div>
      </details>
    `;
  }

  el.innerHTML = `
    ${sampleWarnHtml}
    <div class="toolbar-between">
      <div>
        <span class="badge ${rep.passed ? "badge-ok" : "badge-danger"}">
          ${rep.passed ? "ĐẠT CỔNG CHẶN" : "KHÔNG ĐẠT: " + escapeHtml((rep.gate_failed || []).join(", "))}
        </span>
        ${partialBadge}
      </div>
      ${switcher}
    </div>
    <div class="score-cards">
      <div class="score-mini-card">
        <span class="muted-small">Tổng điểm</span>
        <strong style="color:var(--primary)">${escapeHtml(rep.total)}/100</strong>
      </div>
      <div class="score-mini-card">
        <span class="muted-small">Cấu trúc (40% — Cổng chặn)</span>
        <strong>${escapeHtml(structScore)}/100</strong>
      </div>
      <div class="score-mini-card">
        <span class="muted-small">Chất lượng nội dung (60%)</span>
        <strong>${qualScore !== null && qualScore !== undefined ? `${escapeHtml(qualScore)}/100` : "Chưa chấm"}</strong>
      </div>
    </div>
    <div style="overflow-x:auto">
      <table class="data-table">
        <thead><tr><th style="width:56px">Mã</th><th>Tiêu chí &amp; Chi tiết</th><th style="width:90px">Loại</th><th style="width:165px">Điểm</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
    ${checklistBoxHtml}
  `;

  el.querySelectorAll("[data-rep-kind]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.reportKind = btn.dataset.repKind;
      renderRubricView();
    });
  });
}

// --- 7. Khối 4: Xuất sang Moodle LMS (Moodle XML) ---------------------------
async function exportMoodleXml() {
  if (!state.activeCode) return;
  try {
    const res = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}/moodle/xml`, { method: "POST" });
    toast(`Đã xuất ${res.filename} (${res.quiz_count} Quiz, ${res.written_count} Tự luận).`, "ok");
    state.bundle = await apiJson(`/api/courses/${encodeURIComponent(state.activeCode)}`);
    renderMoodleBox();
  } catch (err) {
    toast(`Lỗi xuất Moodle XML: ${err.message}`, "err");
  }
}

function renderMoodleBox() {
  const b = state.bundle;
  const code = b.code;
  const hasSyl = Boolean(b.syllabus);
  const hasQuiz = Boolean(b.exam && b.exam.quiz && b.exam.quiz.length);
  const hasWritten = Boolean(b.exam && b.exam.written && b.exam.written.length);

  const files = new Map((b.downloads || []).map((d) => [d.filename, d]));
  const xmlFile = files.get(`${code}_moodle_questions.xml`);
  const docxFile = files.get(`${code}.docx`);

  const dlTag = (info, label) => {
    if (!info) return "";
    const href = `/api/courses/${encodeURIComponent(code)}/download/${encodeURIComponent(info.filename)}?v=${info.mtime || 0}`;
    return `<a class="btn btn-outline btn-sm" href="${href}">${escapeHtml(label)} (${formatBytes(info.size_bytes)})</a>`;
  };

  $("moodle-status-view").innerHTML = `
    <div class="moodle-ready-row">
      <span class="badge ${hasSyl ? "badge-ok" : ""}">Đề cương: ${hasSyl ? "Đã có" : "Chưa có"}</span>
      <span class="badge ${hasQuiz ? "badge-ok" : ""}">Quiz: ${hasQuiz ? `${b.exam.quiz.length} câu` : "Chưa có"}</span>
      <span class="badge ${hasWritten ? "badge-ok" : ""}">Tự luận: ${hasWritten ? `${b.exam.written.length} câu` : "Chưa có"}</span>
      <span class="badge badge-ok">Không cần Token / Admin</span>
    </div>
    ${xmlFile || docxFile ? `<div class="output-actions mt-12">${dlTag(xmlFile, `Tải ${code}_moodle_questions.xml`)}${dlTag(docxFile, `Tải ${code}.docx`)}</div>` : ""}
    <div class="report-note mt-12">
      <strong>2 bước đưa lên Moodle:</strong>
      <ol class="muted-small mt-6" style="padding-left:18px;line-height:1.6">
        <li>Mở khóa học trên Moodle và <strong>kéo thả</strong> file <code>${escapeHtml(code)}.docx</code> vào khóa học để đăng đề cương.</li>
        <li>Vào <strong>Ngân hàng câu hỏi (Question bank) → Nhập (Import) → chọn <code>Moodle XML format</code></strong>, rồi kéo thả file <code>${escapeHtml(code)}_moodle_questions.xml</code>.</li>
      </ol>
    </div>
  `;
}

document.addEventListener("DOMContentLoaded", init);
