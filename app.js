(function () {
  "use strict";
  const E = window.GTEngine;
  const KEY = "gt-fault-signatures-v1";

  const state = load();
  let frame = null;
  let fileName = "";
  let lastAnalysis = null;

  const $ = (id) => document.getElementById(id);

  function load() {
    try {
      const raw = JSON.parse(localStorage.getItem(KEY) || "null");
      if (raw && Array.isArray(raw.cases) && Array.isArray(raw.rows)) return raw;
    } catch (err) { /* empty store */ }
    return { cases: [], rows: [], memory: {}, nextCase: 1 };
  }

  function save() {
    localStorage.setItem(KEY, JSON.stringify(state));
  }

  function optionLabel(list, id) {
    const hit = list.find((o) => o.id === id);
    return hit ? hit.label : id;
  }

  function fillSelect(select, items, value) {
    select.innerHTML = "";
    for (const item of items) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = item.label;
      select.appendChild(opt);
    }
    select.value = value;
  }

  function showScreen(name) {
    for (const id of ["case", "cases", "matrix", "about"]) {
      $("screen-" + id).classList.toggle("hidden", id !== name);
    }
    document.querySelectorAll("nav.tabs button").forEach((btn) => {
      btn.setAttribute("aria-selected", btn.dataset.screen === name ? "true" : "false");
    });
    if (name === "cases") renderCases();
    if (name === "matrix") renderMatrix();
  }

  function currentClass() {
    return $("machine-class").value;
  }

  function renderMapping() {
    if (!frame) {
      $("mapping").innerHTML = "<p class='note'>Load a file to map its columns.</p>";
      return;
    }
    const signals = E.SIGNALS[currentClass()].signals;
    const options = E.targetOptions(signals);
    const labels = { "": "(ignore)" };
    for (const [id, sig] of Object.entries(signals)) {
      if (sig.kind === "pair") {
        labels[id + ":demand"] = sig.label + " — demand";
        labels[id + ":feedback"] = sig.label + " — feedback";
      } else if (sig.kind !== "ring_median") labels[id] = sig.label;
    }
    const mapping = E.guessMapping(frame.columns.map((c) => c.name), signals, state.memory);
    const table = document.createElement("table");
    table.innerHTML = "<thead><tr><th>Column</th><th>Signal group</th></tr></thead>";
    const body = document.createElement("tbody");
    for (const col of frame.columns) {
      const tr = document.createElement("tr");
      const td1 = document.createElement("td");
      td1.textContent = col.name;
      const td2 = document.createElement("td");
      const sel = document.createElement("select");
      sel.dataset.column = col.name;
      for (const optId of options) {
        const opt = document.createElement("option");
        opt.value = optId;
        opt.textContent = labels[optId] || optId;
        sel.appendChild(opt);
      }
      sel.value = mapping[col.name] || "";
      sel.addEventListener("change", () => {
        state.memory[col.name] = sel.value;
        save();
      });
      td2.appendChild(sel);
      tr.appendChild(td1);
      tr.appendChild(td2);
      body.appendChild(tr);
    }
    table.appendChild(body);
    $("mapping").innerHTML = "";
    $("mapping").appendChild(table);
  }

  function readMapping() {
    const mapping = {};
    document.querySelectorAll("#mapping select").forEach((sel) => {
      mapping[sel.dataset.column] = sel.value;
    });
    return mapping;
  }

  function fmtSize(finding) {
    if (!finding || finding.direction === "flat") return "";
    const sign = finding.size >= 0 ? "+" : "";
    return sign + finding.size.toFixed(2) + (finding.unit ? " " + finding.unit : "");
  }

  function diagnosisText(result) {
    if (result.outcome === "no_fault") return "Diagnosis: No fault found. Nothing in the mapped signals moved.";
    if (result.outcome === "unknown") {
      return "Diagnosis: Unknown. Something changed, but no signature scores at or above " +
        result.threshold.toFixed(2) + ". When the cause is known, save it as a new signature.";
    }
    const top = result.ranking[0];
    return "Diagnosis: " + top.id + " " + top.name + " — score " + top.score.toFixed(2) +
      ", coverage " + top.coverage.toFixed(2) + ", confidence " + top.confidence + ".";
  }

  function downsample(frame, names, maxPoints) {
    const n = frame.times.length;
    const step = Math.max(1, Math.ceil(n / maxPoints));
    const idx = [];
    for (let i = 0; i < n; i += step) idx.push(i);
    if (idx[idx.length - 1] !== n - 1) idx.push(n - 1);
    const byName = {};
    for (const col of frame.columns) byName[col.name] = col.values;
    return {
      labels: idx.map((i) => new Date(frame.times[i]).toISOString().slice(11, 16)),
      series: names.filter((name) => byName[name]).map((name) => ({
        name,
        values: idx.map((i) => byName[name][i])
      }))
    };
  }

  function drawPlot(canvas, plot, onsetLabel) {
    const dpr = window.devicePixelRatio || 1;
    const width = canvas.clientWidth || 800;
    const height = 280;
    canvas.width = Math.floor(width * dpr);
    canvas.height = Math.floor(height * dpr);
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#17191c";
    ctx.fillRect(0, 0, width, height);
    const series = plot.series || [];
    if (!series.length) {
      ctx.fillStyle = "#d9d0c3";
      ctx.font = "14px Segoe UI";
      ctx.fillText("No ring or peer series to plot.", 16, 28);
      return;
    }
    let lo = Infinity;
    let hi = -Infinity;
    for (const s of series) for (const v of s.values) {
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    if (!(hi > lo)) { hi = lo + 1; }
    const pad = 36;
    const colors = ["#e7c27a", "#f08a5d", "#7eb6d9", "#d0d0d0", "#c6a36e", "#9ccc9c"];
    ctx.strokeStyle = "rgba(232,226,214,0.18)";
    ctx.strokeRect(pad, 12, width - pad - 12, height - 36);
    series.forEach((s, si) => {
      ctx.beginPath();
      ctx.strokeStyle = colors[si % colors.length];
      ctx.lineWidth = 1.4;
      s.values.forEach((v, i) => {
        const x = pad + (width - pad - 12) * (i / Math.max(1, s.values.length - 1));
        const y = 12 + (height - 36) * (1 - (v - lo) / (hi - lo));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.stroke();
    });
    ctx.fillStyle = "#d9d0c3";
    ctx.font = "12px Segoe UI";
    ctx.fillText(plot.labels[0] || "", pad, height - 8);
    const end = plot.labels[plot.labels.length - 1] || "";
    ctx.fillText(end, width - 70, height - 8);
    if (onsetLabel) ctx.fillText("onset " + onsetLabel, pad, 28);
    ctx.fillText(series.map((s) => s.name).slice(0, 4).join(", "), pad + 160, 28);
  }

  function plotFor(findings) {
    const names = [];
    let onset = "";
    for (const f of Object.values(findings)) {
      if (f.members && f.members.length && f.direction !== "flat") {
        for (const m of f.members) if (m.direction !== "flat") names.push(m.column);
        if (!onset && f.onset_time) onset = f.onset_time.slice(11, 16);
      }
    }
    return { names: names.slice(0, 8), onset };
  }

  function renderFindings(findings) {
    const rows = Object.values(findings).map((f) => {
      const cls = f.direction === "flat" ? "" : " class='moved'";
      return "<tr" + cls + "><td>" + escapeHtml(f.label) + "</td><td>" + f.direction + "</td><td>" +
        escapeHtml(fmtSize(f)) + "</td><td>" + escapeHtml(f.onset || "") + "</td><td>" +
        escapeHtml(f.onset_time || "") + "</td><td>" + escapeHtml((f.patterns || []).join(", ")) +
        "</td><td>" + escapeHtml(f.basis) + "</td><td>" + escapeHtml(f.detail || "") + "</td></tr>";
    }).join("");
    return "<table><thead><tr><th>Signal group</th><th>Direction</th><th>Size</th><th>Onset</th><th>Time</th><th>Named patterns</th><th>Baseline used</th><th>Detail</th></tr></thead><tbody>" +
      rows + "</tbody></table>";
  }

  function renderRanking(result) {
    if (!result.ranking.length) return "<p class='note'>The matrix has no rows for this machine class.</p>";
    const body = result.ranking.map((r) => "<tr><td>" + escapeHtml(r.id) + "</td><td>" + escapeHtml(r.name) +
      "</td><td>" + r.score.toFixed(2) + "</td><td>" + r.coverage.toFixed(2) + "</td><td>" + r.confidence +
      "</td><td>" + escapeHtml(r.zero_reason || "") + "</td></tr>").join("");
    let cells = "";
    const top = result.ranking[0];
    if (top) {
      cells = "<h3>Scoring for " + escapeHtml(top.id) + "</h3><table><thead><tr><th>Signal</th><th>Expect</th><th>Strength</th><th>Found</th><th>Result</th></tr></thead><tbody>" +
        top.cells.map((c) => "<tr><td>" + escapeHtml(c.signal) + "</td><td>" + escapeHtml(c.expect) +
          "</td><td>" + c.strength + "</td><td>" + escapeHtml(c.found) + "</td><td>" + c.status + "</td></tr>").join("") +
        "</tbody></table>";
    }
    return "<table><thead><tr><th>ID</th><th>Signature</th><th>Score</th><th>Coverage</th><th>Confidence</th><th>Note</th></tr></thead><tbody>" +
      body + "</tbody></table>" + cells;
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[ch]));
  }

  function builderHtml(findings) {
    const draft = E.draftCells(findings);
    const signals = E.SIGNALS[currentClass()].signals;
    const rows = Object.entries(signals).map(([id, sig]) => {
      const cell = draft.cells[id] || { expect: "", strength: "normal" };
      const finding = findings[id];
      const expects = ["", "up", "down", "flat"];
      for (const p of (finding && finding.patterns) || []) expects.push("pattern:" + p);
      if (cell.expect && !expects.includes(cell.expect)) expects.push(cell.expect);
      const expectOpts = expects.map((e) => "<option value='" + escapeHtml(e) + "'" + (e === cell.expect ? " selected" : "") + ">" +
        escapeHtml(e || "(blank)") + "</option>").join("");
      const strengths = ["strong", "normal", "sometimes"].map((s) => "<option" + (s === cell.strength ? " selected" : "") + ">" + s + "</option>").join("");
      return "<tr data-signal='" + id + "'><td>" + escapeHtml(sig.label) + "</td><td><select class='expect'>" + expectOpts +
        "</select></td><td><select class='strength'>" + strengths + "</select></td><td>" +
        escapeHtml(finding ? finding.direction + (finding.patterns && finding.patterns.length ? " [" + finding.patterns.join(", ") + "]" : "") : "no data") +
        "</td></tr>";
    }).join("");
    return "<div class='card' id='builder'><h2>Build a signature row from this case</h2>" +
      "<p class='note'>Blank rows are left out. A new row is provisional, so a later match is capped at medium confidence.</p>" +
      "<div class='row'><label class='field'>Name of the failure mechanism<input id='sig-name' type='text' value=''></label>" +
      "<label class='field'>Action<input id='sig-action' type='text'></label>" +
      "<label class='field'>Separating check<input id='sig-check' type='text'></label></div>" +
      "<table><thead><tr><th>Signal group</th><th>Expect</th><th>Strength</th><th>Found</th></tr></thead><tbody>" +
      rows + "</tbody></table><p><button class='primary' id='save-sig' type='button'>Save signature</button></p>" +
      "<p id='save-note' class='note'></p></div>";
  }

  function analyseCurrent() {
    if (!frame) {
      $("file-note").textContent = "Choose a demo file or a CSV first.";
      return;
    }
    const machine = currentClass();
    const signals = E.SIGNALS[machine].signals;
    const mapping = readMapping();
    for (const [col, target] of Object.entries(mapping)) state.memory[col] = target;
    const { resolved, problems } = E.resolveMapping(mapping, signals);
    const analysed = E.analyse(frame, resolved, signals);
    analysed.problems = problems;
    const combustor = $("combustor").value;
    const fuel = $("fuel").value;
    const result = E.diagnose(analysed.findings, state.rows, machine, combustor, fuel);
    const label = E.outcomeLabel(result);
    const id = state.nextCase++;
    const picked = plotFor(analysed.findings);
    const plot = downsample(frame, picked.names, 360);
    plot.onset = picked.onset;
    const record = {
      id,
      name: fileName || "case",
      machine_class: machine,
      combustor,
      fuel,
      meta: analysed.meta,
      findings: analysed.findings,
      top_label: label,
      outcome: result.outcome
    };
    state.cases.unshift(record);
    save();
    lastAnalysis = { record, result, problems, plot };
    renderResult();
  }

  function renderResult() {
    const box = $("result");
    if (!lastAnalysis) { box.classList.add("hidden"); return; }
    const { record, result, problems, plot } = lastAnalysis;
    const bannerClass = result.outcome === "match" ? "banner match" : result.outcome === "no_fault" ? "banner quiet" : "banner";
    box.classList.remove("hidden");
    box.innerHTML = "<div class='card'><p class='" + bannerClass + "'>" + escapeHtml(diagnosisText(result)) + "</p>" +
      "<p class='note'>" + escapeHtml(E.SIGNALS[record.machine_class].label) + " · combustor: " +
      escapeHtml(optionLabel(E.CONFIG.options.combustor_types, record.combustor)) + " · fuel: " +
      escapeHtml(optionLabel(E.CONFIG.options.fuels, record.fuel)) + " · data " + escapeHtml(record.meta.start) +
      " to " + escapeHtml(record.meta.end) + " · case " + record.id + "</p>" +
      (problems.length ? "<p class='problems'>" + problems.map(escapeHtml).join("<br>") + "</p>" : "") +
      "<h2>Findings</h2><p class='note'>" + escapeHtml(record.meta.method) + "</p>" +
      renderFindings(record.findings) +
      "<h3>Probes that moved</h3><canvas class='plot' id='plot'></canvas>" +
      "<h2>Scoring</h2>" + renderRanking(result) + "</div>" +
      builderHtml(record.findings);
    const canvas = $("plot");
    drawPlot(canvas, plot, plot.onset);
    $("save-sig").addEventListener("click", saveSignature);
  }

  function saveSignature() {
    const machine = lastAnalysis.record.machine_class;
    const cells = {};
    document.querySelectorAll("#builder tbody tr").forEach((tr) => {
      const expect = tr.querySelector(".expect").value;
      const strength = tr.querySelector(".strength").value;
      if (!expect) return;
      cells[tr.dataset.signal] = { expect, strength };
    });
    const name = $("sig-name").value.trim();
    if (!name) {
      $("save-note").textContent = "Type a name for the failure mechanism.";
      return;
    }
    if (!Object.keys(cells).length) {
      $("save-note").textContent = "Set at least one Expect cell.";
      return;
    }
    const row = {
      id: E.nextId(machine, state.rows.map((r) => r.id)),
      machine_class: machine,
      name,
      applies_combustor: "any",
      applies_fuel: "any",
      onset: E.draftCells(lastAnalysis.record.findings).onset,
      ruled_out_by: "",
      rivals: "",
      separating_check: $("sig-check").value.trim(),
      action: $("sig-action").value.trim(),
      source: "from case",
      source_case_id: lastAnalysis.record.id,
      status: "provisional",
      confirmed_cases: 0,
      cells
    };
    state.rows.push(row);
    const changes = rescoreAll();
    save();
    const again = E.diagnose(lastAnalysis.record.findings, state.rows, machine, lastAnalysis.record.combustor, lastAnalysis.record.fuel);
    lastAnalysis.result = again;
    lastAnalysis.record.top_label = E.outcomeLabel(again);
    lastAnalysis.record.outcome = again.outcome;
    const mine = state.cases.find((c) => c.id === lastAnalysis.record.id);
    if (mine) {
      mine.top_label = lastAnalysis.record.top_label;
      mine.outcome = again.outcome;
    }
    save();
    renderResult();
    const note = changes.length
      ? "Saved " + row.id + ". Re-scored cases: " + changes.map((c) => c.name + " " + c.before + " → " + c.after).join("; ")
      : "Saved " + row.id + ".";
    const el = $("save-note");
    if (el) el.textContent = note;
  }

  function rescoreAll() {
    const changes = [];
    for (const cse of state.cases) {
      const result = E.diagnose(cse.findings, state.rows, cse.machine_class, cse.combustor, cse.fuel);
      const after = E.outcomeLabel(result);
      const before = cse.top_label;
      cse.top_label = after;
      cse.outcome = result.outcome;
      if (before !== after) changes.push({ name: cse.name, before, after });
    }
    return changes;
  }

  function renderCases() {
    const host = $("screen-cases");
    if (!state.cases.length) {
      host.innerHTML = "<div class='card'><h2>Cases</h2><p class='note'>No cases yet.</p></div>";
      return;
    }
    const rows = state.cases.map((c) => "<tr><td>" + c.id + "</td><td>" + escapeHtml(c.name) + "</td><td>" +
      escapeHtml(E.SIGNALS[c.machine_class].label) + "</td><td>" + escapeHtml(c.top_label) + "</td><td>" +
      escapeHtml(c.meta.start) + "</td></tr>").join("");
    host.innerHTML = "<div class='card'><h2>Cases</h2><p class='note'>Matrix: " + state.rows.length +
      " signature(s). Cases: " + state.cases.length + ".</p><table><thead><tr><th>ID</th><th>File</th><th>Class</th><th>Top answer</th><th>Start</th></tr></thead><tbody>" +
      rows + "</tbody></table></div>";
  }

  function renderMatrix() {
    const host = $("screen-matrix");
    if (!state.rows.length) {
      host.innerHTML = "<div class='card'><h2>Signature matrix</h2><p class='note'>This table is empty. Analyse a case, then use Save signature.</p></div>";
      return;
    }
    const blocks = state.rows.map((row) => {
      const cells = Object.entries(row.cells).map(([sig, cell]) => "<tr><td>" + escapeHtml(sig) + "</td><td>" +
        escapeHtml(cell.expect) + "</td><td>" + escapeHtml(cell.strength) + "</td></tr>").join("");
      return "<h3>" + escapeHtml(row.id + " " + row.name) + "</h3><p class='note'>" +
        escapeHtml(E.SIGNALS[row.machine_class].label) + " · " + escapeHtml(row.status) +
        (row.action ? " · " + escapeHtml(row.action) : "") + "</p><table><thead><tr><th>Signal</th><th>Expect</th><th>Strength</th></tr></thead><tbody>" +
        cells + "</tbody></table>";
    }).join("");
    host.innerHTML = "<div class='card'><h2>Signature matrix</h2>" + blocks + "</div>";
  }

  async function loadDemo(name) {
    const res = await fetch("demo/" + name);
    if (!res.ok) throw new Error("Could not load " + name);
    const text = await res.text();
    useText(text, name);
  }

  function useText(text, name) {
    frame = E.parseCsv(text);
    fileName = name;
    const columns = frame.columns.map((c) => c.name);
    const detected = E.detectClass(columns);
    $("machine-class").value = detected.best;
    $("combustor").value = E.detectOption(columns, E.CONFIG.options.combustor_types);
    $("fuel").value = E.detectOption(columns, E.CONFIG.options.fuels);
    $("file-note").textContent = name + " · " + frame.times.length + " rows · " + frame.columns.length + " signal columns" +
      (frame.warnings.length ? " · " + frame.warnings.join(" ") : "");
    renderMapping();
  }

  function init() {
    const classes = Object.entries(E.SIGNALS).map(([id, cls]) => ({ id, label: cls.label }));
    fillSelect($("machine-class"), classes, "heavy_duty");
    fillSelect($("combustor"), E.CONFIG.options.combustor_types, "not_specified");
    fillSelect($("fuel"), E.CONFIG.options.fuels, "not_specified");
    const demo = $("demo-file");
    const blank = document.createElement("option");
    blank.value = "";
    blank.textContent = "Choose a synthetic file";
    demo.appendChild(blank);
    for (const name of E.DEMO_FILES) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = name;
      demo.appendChild(opt);
    }
    demo.addEventListener("change", () => {
      if (!demo.value) return;
      $("file-input").value = "";
      loadDemo(demo.value).catch((err) => { $("file-note").textContent = err.message; });
    });
    $("file-input").addEventListener("change", () => {
      const file = $("file-input").files && $("file-input").files[0];
      if (!file) return;
      demo.value = "";
      const reader = new FileReader();
      reader.onload = () => {
        try { useText(String(reader.result), file.name); }
        catch (err) { $("file-note").textContent = err.message; frame = null; }
      };
      reader.readAsText(file);
    });
    $("machine-class").addEventListener("change", renderMapping);
    $("analyse").addEventListener("click", analyseCurrent);
    document.querySelectorAll("nav.tabs button").forEach((btn) => {
      btn.addEventListener("click", () => showScreen(btn.dataset.screen));
    });
    $("reset-all").addEventListener("click", () => {
      localStorage.removeItem(KEY);
      state.cases = [];
      state.rows = [];
      state.memory = {};
      state.nextCase = 1;
      lastAnalysis = null;
      $("result").classList.add("hidden");
      $("result").innerHTML = "";
      save();
      showScreen("case");
    });
    renderMapping();
  }

  init();
})();
