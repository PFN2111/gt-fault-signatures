/* Findings and scoring for the gas-turbine fault signature demo.
   Same rules as the local Python package: relative checks first, then a
   self-baseline on the file itself. No fleet baseline and no network calls. */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  root.GTEngine = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const CONFIG = {
    detection: {
      k_sigma: 4.0,
      sustain_minutes: 3.0,
      end_run_min_samples: 3,
      baseline_fraction: 0.2,
      baseline_min_samples: 30,
      baseline_stable_sigmas: 2.0,
      step_max_minutes: 2.0,
      drift_min_fraction: 0.5,
      smooth_samples: 5
    },
    scoring: {
      weights: { strong: 3, normal: 2, sometimes: 1, flat: 2 },
      unknown_threshold: 0.5,
      high_score: 0.7,
      high_coverage: 0.6
    },
    options: {
      combustor_types: [
        { id: "not_specified", label: "Not specified", detect: [] },
        { id: "diffusion", label: "Diffusion (conventional)", detect: ["diffusion"] },
        { id: "lean_premix", label: "Lean premix (dry low emissions)", detect: ["premix", "pilot_split", "pilot"] }
      ],
      fuels: [
        { id: "not_specified", label: "Not specified", detect: [] },
        { id: "gas", label: "Gas", detect: ["fuel_gas", "gas_fuel", "gas_flow"] },
        { id: "liquid", label: "Liquid", detect: ["liquid", "fuel_oil", "oil_fuel", "distillate"] },
        { id: "dual", label: "Dual fuel", detect: [] }
      ]
    }
  };

  const SIGNALS = {
    heavy_duty: {
      label: "Heavy duty",
      signals: {
        load: { label: "Load (power output)", kind: "scalar", unit: "MW", match: ["power_mw", "load_mw", "power", "load"], min_change: 2.0 },
        fuel_flow: { label: "Fuel flow", kind: "scalar", unit: "kg/s", match: ["fuel_gas_flow", "fuel_liquid_flow", "fuel_flow"], min_change: 0.15 },
        compressor_discharge_pressure: { label: "Compressor discharge pressure", kind: "scalar", unit: "bar", match: ["compressor_discharge_pressure", "discharge_pressure"], min_change: 0.2 },
        exhaust_spread: { label: "Exhaust thermocouple ring (spread and pattern)", kind: "ring", unit: "degC", match: ["exhaust_tc", "exhaust_temp", "exhaust_thermocouple"], min_change: 15.0, rel_limit: 40.0, neighbour_limit: 40.0 },
        exhaust_median: { label: "Exhaust temperature (ring median)", kind: "ring_median", of: "exhaust_spread", unit: "degC", min_change: 8.0 },
        vibration: { label: "Bearing vibration", kind: "scalar", unit: "mm/s", match: ["vibration"], min_change: 0.5 },
        trip: { label: "Trip flag", kind: "flag", role: "trip", match: ["trip_flag", "trip"] }
      }
    },
    aeroderivative: {
      label: "Aeroderivative",
      signals: {
        power: { label: "Shaft power", kind: "scalar", unit: "MW", match: ["shaft_power", "power_mw", "power"], min_change: 0.5 },
        fuel_flow: { label: "Fuel flow", kind: "scalar", unit: "kg/s", match: ["fuel_gas_flow", "fuel_liquid_flow", "fuel_flow"], min_change: 0.04 },
        gas_generator_speed: { label: "Gas generator speed", kind: "scalar", unit: "rpm", match: ["gas_generator_speed", "gg_speed"], min_change: 25.0 },
        compressor_discharge_pressure: { label: "Compressor discharge pressure", kind: "scalar", unit: "bar", match: ["compressor_discharge_pressure", "discharge_pressure"], min_change: 0.2 },
        turbine_inlet_spread: { label: "Turbine inlet thermocouple ring (spread and pattern)", kind: "ring", unit: "degC", match: ["turbine_inlet_tc", "turbine_inlet_temp"], min_change: 15.0, rel_limit: 45.0, neighbour_limit: 45.0 },
        turbine_inlet_median: { label: "Turbine inlet temperature (ring median)", kind: "ring_median", of: "turbine_inlet_spread", unit: "degC", min_change: 8.0 },
        vsv_position: { label: "Variable stator vanes (feedback against demand)", kind: "pair", unit: "%", match: ["vsv"], demand_match: ["demand", "schedule", "command", "setpoint"], feedback_match: ["feedback", "position", "actual"], min_change: 1.0, rel_limit: 2.0 },
        sump_scavenge_temps: { label: "Sump scavenge temperatures (one against the others)", kind: "peers", unit: "degC", match: ["scavenge_temp", "scavenge"], min_change: 5.0, rel_limit: 30.0 },
        chip_detector: { label: "Chip detector flag", kind: "flag", match: ["chip_detector", "chip"] },
        vibration: { label: "Vibration", kind: "scalar", unit: "mm/s", match: ["vibration"], min_change: 0.5 },
        trip: { label: "Trip flag", kind: "flag", role: "trip", match: ["trip_flag", "trip"] }
      }
    }
  };

  const DEMO_FILES = [
    "heavy_duty_healthy.csv",
    "heavy_duty_nozzle_restriction_v1.csv",
    "heavy_duty_nozzle_restriction_v2.csv",
    "heavy_duty_can_flameout_v1.csv",
    "heavy_duty_can_flameout_v2.csv",
    "heavy_duty_tc_harness_v1.csv",
    "heavy_duty_tc_harness_v2.csv",
    "aero_healthy.csv",
    "aero_fuel_nozzle_v1.csv",
    "aero_fuel_nozzle_v2.csv",
    "aero_vsv_off_schedule_v1.csv",
    "aero_vsv_off_schedule_v2.csv",
    "aero_bearing_distress_v1.csv",
    "aero_bearing_distress_v2.csv"
  ];

  function pyRound(x) {
    const n = Math.trunc(x);
    const frac = Math.abs(x - n);
    if (frac < 0.5) return n;
    if (frac > 0.5) return n + Math.sign(x);
    const even = n % 2 === 0 ? n : n + Math.sign(x);
    return even;
  }

  function median(values) {
    const a = [];
    for (let i = 0; i < values.length; i++) {
      const v = values[i];
      if (Number.isFinite(v)) a.push(v);
    }
    if (!a.length) return NaN;
    a.sort((x, y) => x - y);
    const mid = a.length >> 1;
    return a.length % 2 ? a[mid] : (a[mid - 1] + a[mid]) / 2;
  }

  function columnMedian(matrix, row) {
    return median(matrix[row]);
  }

  function robustSigma(seg) {
    const med = median(seg);
    const absdev = seg.map((v) => Math.abs(v - med));
    let sigma = 1.4826 * median(absdev);
    if (!(sigma > 0)) {
      const mean = seg.reduce((s, v) => s + v, 0) / seg.length;
      const varr = seg.reduce((s, v) => s + (v - mean) * (v - mean), 0) / seg.length;
      sigma = Math.sqrt(varr);
    }
    return sigma;
  }

  function runs(mask) {
    if (!mask.some(Boolean)) return [];
    const starts = [];
    const ends = [];
    for (let i = 1; i < mask.length; i++) {
      if (!mask[i - 1] && mask[i]) starts.push(i);
      if (mask[i - 1] && !mask[i]) ends.push(i - 1);
    }
    if (mask[0]) starts.unshift(0);
    if (mask[mask.length - 1]) ends.push(mask.length - 1);
    const out = [];
    for (let i = 0; i < starts.length; i++) out.push([starts[i], ends[i]]);
    return out;
  }

  function fmtTime(ms) {
    const d = new Date(ms);
    const p = (n) => String(n).padStart(2, "0");
    return d.getUTCFullYear() + "-" + p(d.getUTCMonth() + 1) + "-" + p(d.getUTCDate()) + " " +
      p(d.getUTCHours()) + ":" + p(d.getUTCMinutes()) + ":" + p(d.getUTCSeconds());
  }

  function rollingMedian(dev, w) {
    const n = dev.length;
    const half = Math.floor((w - 1) / 2);
    const sm = new Array(n);
    for (let i = 0; i < n; i++) {
      const a = Math.max(0, i - half);
      const b = Math.min(n, a + w);
      const start = Math.max(0, b - w);
      sm[i] = median(dev.slice(start, b));
    }
    return sm;
  }

  function analyseSeries(times, xIn, det, dt, minChange, totalN) {
    const x = xIn.map(Number);
    const n = x.length;
    totalN = totalN || n;
    const out = {
      moved: false, direction: "flat", size: 0, onset: null, onset_time: null,
      sigma: 0, baseline_start: null, baseline_end: null, baseline_stable: true, note: ""
    };
    if (n < 10) {
      out.note = "too few samples";
      return out;
    }
    let B = Math.max(det.baseline_min_samples | 0, (det.baseline_fraction * totalN) | 0);
    B = Math.max(5, Math.min(B, n >> 1));
    const step = Math.max(1, B >> 1);
    let chosen = 0;
    let stable = false;
    const last = Math.max(1, (n >> 1) - B + 1);
    for (let s = 0; s < last; s += step) {
      const seg = x.slice(s, s + B);
      const sig = robustSigma(seg);
      const half = B >> 1;
      const trend = Math.abs(median(seg.slice(half)) - median(seg.slice(0, half)));
      if (trend <= det.baseline_stable_sigmas * Math.max(sig, 1e-12)) {
        chosen = s;
        stable = true;
        break;
      }
    }
    const seg = x.slice(chosen, chosen + B);
    const base = median(seg);
    const sigma = Math.max(robustSigma(seg), 1e-9, 1e-6 * Math.abs(base));
    out.sigma = sigma;
    out.baseline_start = fmtTime(times[chosen]);
    out.baseline_end = fmtTime(times[Math.min(n - 1, chosen + B - 1)]);
    out.baseline_stable = stable;

    const dev = x.map((v) => v - base);
    const w = Math.max(1, det.smooth_samples | 0);
    const sm = rollingMedian(dev, w);
    const thr = det.k_sigma * sigma;
    const sustain = Math.max(2, pyRound(det.sustain_minutes * 60 / dt));
    const endMin = Math.max(1, det.end_run_min_samples | 0);
    const candidates = [];
    for (const sign of [1, -1]) {
      const mask = sm.map((v) => sign * v > thr);
      for (const [a, b] of runs(mask)) {
        const length = b - a + 1;
        const reachesEnd = b === n - 1;
        if (length >= sustain || (reachesEnd && length >= endMin)) {
          let level;
          if (reachesEnd) {
            const tail = dev.slice(Math.max(a, b - sustain + 1), b + 1);
            level = median(tail);
          } else {
            let extreme = sm[a];
            for (let i = a; i <= b; i++) {
              if (sign * sm[i] > sign * extreme) extreme = sm[i];
            }
            level = sign * (sign * extreme);
          }
          candidates.push({ a, b, sign, level, reaches_end: reachesEnd });
        }
      }
    }
    if (!candidates.length) return out;
    let best = candidates[0];
    for (const c of candidates) if (Math.abs(c.level) > Math.abs(best.level)) best = c;
    if (Math.abs(best.level) < minChange) {
      out.note = "change below the configured deadband";
      return out;
    }
    const sign = best.sign;
    const L = Math.abs(best.level);
    let first = null;
    for (const c of candidates) {
      if (c.sign === sign && (first === null || c.a < first.a)) first = c;
    }
    const s = sm.map((v) => sign * v);
    let i75 = best.b;
    for (let i = first.a; i <= best.b; i++) {
      if (s[i] >= 0.75 * L) { i75 = i; break; }
    }
    let i25 = 0;
    for (let i = 0; i < i75; i++) if (s[i] <= 0.25 * L) i25 = i;
    const rise = Math.max(1, (i75 - i25) * 2);
    const stepMax = Math.max(pyRound(det.step_max_minutes * 60 / dt), w + 1);
    let onset;
    let onsetIdx;
    if (rise <= stepMax) {
      onset = "step";
      onsetIdx = Math.min(n - 1, i25 + 1);
    } else {
      onsetIdx = Math.max(0, pyRound(i25 - (i75 - i25) / 2));
      const whole = rise >= det.drift_min_fraction * totalN;
      onset = whole || !stable ? "drift" : "ramp";
    }
    out.moved = true;
    out.direction = sign > 0 ? "up" : "down";
    out.size = sign * L;
    out.onset = onset;
    out.onset_time = fmtTime(times[onsetIdx]);
    if (!best.reaches_end) out.note = "transient: returned towards baseline before the end of the window";
    if (!stable) out.note = (out.note ? out.note + "; " : "") + "no stable baseline found, first part of file used";
    return out;
  }

  function baselineText(res) {
    if (!res.baseline_start) return "self-baseline not available";
    const txt = "self-baseline " + res.baseline_start.slice(11, 16) + "-" + res.baseline_end.slice(11, 16);
    return res.baseline_stable === false ? txt + " (not stable)" : txt;
  }

  function blank(sigId, sig) {
    return {
      signal: sigId, label: sig.label, kind: sig.kind, unit: sig.unit || "",
      direction: "flat", size: 0, onset: null, onset_time: null, patterns: [],
      basis: "", detail: "", members: []
    };
  }

  function signWord(v, up, down) {
    return v > 0 ? (up || "up") : (down || "down");
  }

  function scalarFinding(sigId, sig, times, x, det, dt) {
    const f = blank(sigId, sig);
    const res = analyseSeries(times, x, det, dt, sig.min_change || 0);
    f.basis = baselineText(res);
    if (res.moved) {
      f.direction = res.direction;
      f.size = res.size;
      f.onset = res.onset;
      f.onset_time = res.onset_time;
    }
    f.detail = res.note;
    return f;
  }

  function flagFinding(sigId, sig, times, x) {
    const f = blank(sigId, sig);
    f.basis = "relative: flag state inside the window (no baseline needed)";
    let first = -1;
    for (let i = 0; i < x.length; i++) if (x[i] > 0.5) { first = i; break; }
    if (first >= 0) {
      f.direction = "up";
      f.size = 1;
      if (first === 0) f.detail = "flag already set at the start of the file";
      else {
        f.onset = "step";
        f.onset_time = fmtTime(times[first]);
        f.detail = "flag set";
      }
    }
    return f;
  }

  function groupMembers(columns, X, times, det, dt, sig, totalN, ring) {
    const n = X.length;
    const p = columns.length;
    const b0 = Math.max(5, Math.min(n >> 1, Math.max(det.baseline_min_samples | 0, (det.baseline_fraction * totalN) | 0)));
    const base = [];
    for (let j = 0; j < p; j++) {
      const col = [];
      for (let i = 0; i < b0; i++) col.push(X[i][j]);
      base.push(median(col));
    }
    const d = X.map((row) => row.map((v, j) => v - base[j]));
    const r = d.map((row) => {
      const med = median(row);
      return row.map((v) => v - med);
    });
    const tail = Math.max(2, Math.min(n, pyRound(det.sustain_minutes * 60 / dt)));
    const sEnd = [];
    for (let j = 0; j < p; j++) {
      const vals = [];
      for (let i = n - tail; i < n; i++) {
        const med = median(X[i]);
        vals.push(X[i][j] - med);
      }
      sEnd.push(median(vals));
    }
    const members = [];
    for (let i = 0; i < p; i++) {
      const series = r.map((row) => row[i]);
      const res = analyseSeries(times, series, det, dt, sig.min_change || 0, totalN);
      const m = {
        column: columns[i], position: i + 1, direction: "flat", size: 0, onset: null,
        onset_time: null, vs_group_median: sEnd[i], basis: "", _res: res
      };
      if (ring) {
        const nb = [];
        for (let t = n - tail; t < n; t++) {
          const left = X[t][(i - 1 + p) % p];
          const right = X[t][(i + 1) % p];
          nb.push(X[t][i] - (left + right) / 2);
        }
        m.vs_neighbours = median(nb);
      }
      const bases = [];
      if (res.moved) {
        m.direction = res.direction;
        m.size = res.size;
        m.onset = res.onset;
        m.onset_time = res.onset_time;
        bases.push("self-baseline");
      }
      if (sig.rel_limit != null && Math.abs(sEnd[i]) > sig.rel_limit) {
        bases.push("relative");
        if (!res.moved) {
          m.direction = signWord(sEnd[i]);
          m.size = sEnd[i];
        }
      }
      m.basis = bases.join(" + ");
      members.push(m);
    }
    return members;
  }

  function clusters(positions, p) {
    if (!positions.length) return 0;
    const pos = new Set(positions);
    if (pos.size === p) return 1;
    let n = 0;
    for (const q of pos) {
      const prev = ((q - 2) % p + p) % p + 1;
      if (!pos.has(prev)) n++;
    }
    return n;
  }

  function ringFinding(sigId, sig, times, X, columns, det, dt, totalN, windowNote) {
    const f = blank(sigId, sig);
    const members = groupMembers(columns, X, times, det, dt, sig, totalN, true);
    const spread = X.map((row) => Math.max(...row) - Math.min(...row));
    const sres = analyseSeries(times, spread, det, dt, sig.min_change || 0, totalN);
    const flagged = members.filter((m) => m.direction !== "flat");
    const cold = flagged.filter((m) => m.direction === "down").map((m) => m.position);
    const hot = flagged.filter((m) => m.direction === "up").map((m) => m.position);
    const p = columns.length;
    for (const [name, pos] of [["cold", cold], ["hot", hot]]) {
      if (pos.length === 1) f.patterns.push(name + "_single_probe");
      else if (pos.length > 1) f.patterns.push(clusters(pos, p) === 1 ? name + "_sector_adjacent" : name + "_scattered_probes");
    }
    if (sres.moved) {
      f.direction = sres.direction;
      f.size = sres.size;
      f.onset = sres.onset;
      f.onset_time = sres.onset_time;
    } else if (flagged.length) {
      f.direction = "up";
      f.size = Math.max(...flagged.map((m) => Math.abs(m.size)));
    }
    const timed = flagged.filter((m) => m.onset);
    if (timed.length) {
      let lead = timed[0];
      for (const m of timed) if (Math.abs(m.size) > Math.abs(lead.size)) lead = m;
      f.onset = lead.onset;
      f.onset_time = lead.onset_time;
    }
    f.basis = "relative: each probe against the ring median and its neighbours; " + baselineText(sres) + windowNote;
    if (flagged.length) {
      const parts = flagged.map((m) => m.column + " " + signWord(m.size, "hot", "cold") + " " + (m.size >= 0 ? "+" : "") + m.size.toFixed(1));
      f.detail = "spread change " + (f.size >= 0 ? "+" : "") + f.size.toFixed(1) + "; probes: " + parts.join(", ");
    } else f.detail = sres.note;
    for (const m of members) delete m._res;
    f.members = members;
    return f;
  }

  function peersFinding(sigId, sig, times, X, columns, det, dt, totalN, windowNote) {
    const f = blank(sigId, sig);
    const members = groupMembers(columns, X, times, det, dt, sig, totalN, false);
    const flagged = members.filter((m) => m.direction !== "flat");
    const baseTxt = members.length ? baselineText(members[0]._res) : "";
    if (flagged.length === 1) f.patterns.push(flagged[0].direction === "up" ? "one_high_vs_peers" : "one_low_vs_peers");
    else if (flagged.length > 1) f.patterns.push("several_differ_from_peers");
    if (flagged.length) {
      let lead = flagged[0];
      for (const m of flagged) if (Math.abs(m.size) > Math.abs(lead.size)) lead = m;
      f.direction = lead.direction;
      f.size = lead.size;
      f.onset = lead.onset;
      f.onset_time = lead.onset_time;
      f.detail = flagged.map((m) => m.column + " " + (m.size >= 0 ? "+" : "") + m.size.toFixed(1) + " against the others").join(", ");
    }
    f.basis = "relative: each member against the others; " + baseTxt + windowNote;
    for (const m of members) delete m._res;
    f.members = members;
    return f;
  }

  function pairFinding(sigId, sig, times, demand, feedback, det, dt, totalN, windowNote) {
    const f = blank(sigId, sig);
    const err = feedback.map((v, i) => v - demand[i]);
    const res = analyseSeries(times, err, det, dt, sig.min_change || 0, totalN);
    const tail = Math.max(2, Math.min(err.length, pyRound(det.sustain_minutes * 60 / dt)));
    const endErr = median(err.slice(err.length - tail));
    const bases = [];
    if (res.moved) {
      f.direction = res.direction;
      f.size = res.size;
      f.onset = res.onset;
      f.onset_time = res.onset_time;
      bases.push(baselineText(res));
    }
    if (sig.rel_limit != null && Math.abs(endErr) > sig.rel_limit) {
      bases.unshift("relative: feedback against demand");
      if (!res.moved) {
        f.direction = signWord(endErr);
        f.size = endErr;
      }
    }
    if (f.direction !== "flat") {
      f.patterns.push("feedback_departs_demand");
      f.detail = ("feedback minus demand = " + (f.size >= 0 ? "+" : "") + f.size.toFixed(2) + " " + (sig.unit || "")).trim();
    } else {
      f.basis = ["relative: feedback against demand", baselineText(res)].join("; ") + windowNote;
      f.detail = res.note;
      return f;
    }
    f.basis = bases.join("; ") + windowNote;
    return f;
  }

  function parseTimes(raw) {
    const ms = Date.parse(raw.includes("T") ? raw : raw.replace(" ", "T") + "Z");
    return Number.isFinite(ms) ? ms : NaN;
  }

  function norm(name) {
    return String(name).toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");
  }

  function parseCsv(text) {
    const warnings = [];
    const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).filter((l) => l.trim().length);
    if (lines.length < 2) throw new Error("The CSV needs a time column and at least one signal column.");
    const semi = (lines[0].match(/;/g) || []).length > (lines[0].match(/,/g) || []).length;
    const split = (line) => {
      const out = [];
      let cur = "";
      let q = false;
      for (const ch of line) {
        if (ch === '"') q = !q;
        else if (!q && (ch === (semi ? ";" : ","))) { out.push(cur); cur = ""; }
        else cur += ch;
      }
      out.push(cur);
      return out.map((s) => s.trim());
    };
    const header = split(lines[0]);
    const rows = lines.slice(1).map(split).filter((r) => r.length >= 2);
    let timeIdx = header.findIndex((c) => /timestamp|time|date/.test(norm(c)));
    if (timeIdx < 0) timeIdx = 0;
    const times = [];
    const cols = header.map((h, i) => (i === timeIdx ? null : { name: h, values: [] })).filter(Boolean);
    let numericTime = 0;
    let badTime = 0;
    const stamps = rows.map((r) => parseTimes(r[timeIdx] || ""));
    const good = stamps.filter((t) => Number.isFinite(t)).length;
    let mode = "clock";
    if (good / rows.length < 0.9) {
      const nums = rows.map((r) => Number(String(r[timeIdx]).replace(",", ".")));
      if (nums.filter((n) => Number.isFinite(n)).length / rows.length >= 0.9) {
        mode = "seconds";
        warnings.push("Column '" + header[timeIdx] + "' was read as seconds from the start of the file.");
      } else {
        mode = "index";
        warnings.push("No readable time column found; 1-second spacing was assumed.");
      }
    }
    const origin = Date.parse("2000-01-01T00:00:00Z");
    rows.forEach((r, i) => {
      let t;
      if (mode === "clock") t = stamps[i];
      else if (mode === "seconds") t = origin + Number(String(r[timeIdx]).replace(",", ".")) * 1000;
      else t = origin + i * 1000;
      if (!Number.isFinite(t)) { badTime++; return; }
      times.push(t);
      let k = 0;
      header.forEach((h, j) => {
        if (j === timeIdx) return;
        let raw = r[j] == null ? "" : String(r[j]).trim();
        if (semi) raw = raw.replace(/\./g, "").replace(",", ".");
        const n = raw === "" ? NaN : Number(raw);
        cols[k].values.push(Number.isFinite(n) ? n : null);
        k++;
      });
      numericTime++;
    });
    void numericTime;
    if (badTime) warnings.push(badTime + " row(s) had no usable time and were dropped.");
    const kept = [];
    const empty = [];
    for (const col of cols) {
      const filled = col.values.filter((v) => v != null).length;
      if (!filled) { empty.push(col.name); continue; }
      let last = null;
      const values = col.values.map((v) => {
        if (v == null) return last;
        last = v;
        return v;
      });
      for (let i = values.length - 1; i >= 0; i--) {
        if (values[i] == null) values[i] = last;
        else break;
      }
      kept.push({ name: col.name, values });
    }
    if (empty.length) warnings.push("Columns with no numbers were dropped: " + empty.join(", "));
    if (times.length < 20) throw new Error("The CSV has fewer than 20 usable rows; that is too short to analyse.");
    const order = times.map((t, i) => i).sort((a, b) => times[a] - times[b]);
    return {
      times: order.map((i) => times[i]),
      columns: kept.map((c) => ({ name: c.name, values: order.map((i) => c.values[i]) })),
      warnings
    };
  }

  function targetOptions(classSignals) {
    const opts = [""];
    for (const [sigId, sig] of Object.entries(classSignals)) {
      if (sig.kind === "ring_median") continue;
      if (sig.kind === "pair") opts.push(sigId + ":demand", sigId + ":feedback");
      else opts.push(sigId);
    }
    return opts;
  }

  function guessMapping(columns, classSignals, remembered) {
    remembered = remembered || {};
    const valid = new Set(targetOptions(classSignals));
    const out = {};
    for (const col of columns) {
      if (Object.prototype.hasOwnProperty.call(remembered, col) && valid.has(remembered[col])) {
        out[col] = remembered[col];
        continue;
      }
      const n = norm(col);
      let best = "";
      let bestLen = 0;
      for (const [sigId, sig] of Object.entries(classSignals)) {
        for (const word of sig.match || []) {
          const w = norm(word);
          if (w && n.includes(w) && w.length > bestLen) {
            if (sig.kind === "pair") {
              let role = null;
              if ((sig.demand_match || []).some((x) => n.includes(norm(x)))) role = "demand";
              else if ((sig.feedback_match || []).some((x) => n.includes(norm(x)))) role = "feedback";
              if (!role) continue;
              best = sigId + ":" + role;
              bestLen = w.length;
            } else {
              best = sigId;
              bestLen = w.length;
            }
          }
        }
      }
      out[col] = best;
    }
    return out;
  }

  function trailingNumber(col) {
    const nums = String(col).match(/\d+/g);
    return nums ? parseInt(nums[nums.length - 1], 10) : 0;
  }

  function resolveMapping(mapping, classSignals) {
    const resolved = {};
    const problems = [];
    const byTarget = {};
    for (const [col, target] of Object.entries(mapping)) {
      if (!target) continue;
      (byTarget[target] || (byTarget[target] = [])).push(col);
    }
    for (const [sigId, sig] of Object.entries(classSignals)) {
      if (sig.kind === "ring_median") continue;
      if (sig.kind === "pair") {
        const d = byTarget[sigId + ":demand"] || [];
        const f = byTarget[sigId + ":feedback"] || [];
        if (d.length || f.length) {
          if (d.length === 1 && f.length === 1) resolved[sigId] = { demand: d[0], feedback: f[0] };
          else problems.push(sig.label + ": needs exactly one demand and one feedback column; left out.");
        }
        continue;
      }
      const cols = byTarget[sigId] || [];
      if (!cols.length) continue;
      if (sig.kind === "scalar" || sig.kind === "flag") {
        if (cols.length > 1) problems.push(sig.label + ": more than one column mapped; using '" + cols[0] + "'.");
        resolved[sigId] = { columns: [cols[0]] };
      } else if (sig.kind === "ring") {
        if (cols.length < 4) problems.push(sig.label + ": a ring needs at least 4 probes; left out.");
        else resolved[sigId] = { columns: cols.slice().sort((a, b) => trailingNumber(a) - trailingNumber(b) || a.localeCompare(b)) };
      } else if (sig.kind === "peers") {
        if (cols.length < 2) problems.push(sig.label + ": needs at least 2 columns; left out.");
        else {
          if (cols.length === 2) problems.push(sig.label + ": with only 2 members the app cannot tell which one moved.");
          resolved[sigId] = { columns: cols.slice().sort() };
        }
      }
    }
    for (const [sigId, sig] of Object.entries(classSignals)) {
      if (sig.kind === "ring_median" && resolved[sig.of]) resolved[sigId] = { columns: resolved[sig.of].columns };
    }
    return { resolved, problems };
  }

  function detectClass(columns) {
    let best = "heavy_duty";
    let bestScore = -1;
    const scores = {};
    for (const [clsId, cls] of Object.entries(SIGNALS)) {
      const mp = guessMapping(columns, cls.signals);
      const hit = new Set(Object.values(mp).filter(Boolean).map((t) => t.split(":")[0]));
      const mappable = Object.values(cls.signals).filter((d) => d.kind !== "ring_median").length;
      const explained = Object.values(mp).filter(Boolean).length;
      scores[clsId] = hit.size / Math.max(1, mappable) + explained / Math.max(1, columns.length);
      if (scores[clsId] > bestScore) { bestScore = scores[clsId]; best = clsId; }
    }
    return { best, scores };
  }

  function detectOption(columns, options) {
    const names = columns.map(norm);
    let best = options[0].id;
    let bestHits = 0;
    for (const opt of options) {
      const hits = names.reduce((n, name) => n + ((opt.detect || []).some((w) => name.includes(norm(w))) ? 1 : 0), 0);
      if (hits > bestHits) { best = opt.id; bestHits = hits; }
    }
    return best;
  }

  function colMap(frame) {
    const map = {};
    for (const col of frame.columns) map[col.name] = col.values;
    return map;
  }

  function analyse(frame, resolved, classSignals) {
    const det = CONFIG.detection;
    const times = frame.times;
    const n = times.length;
    const data = colMap(frame);
    const dts = [];
    for (let i = 1; i < n; i++) dts.push((times[i] - times[i - 1]) / 1000);
    dts.sort((a, b) => a - b);
    let dt = dts.length ? dts[(dts.length - 1) >> 1] : 1;
    if (dts.length % 2 === 0) dt = (dts[dts.length / 2 - 1] + dts[dts.length / 2]) / 2;
    if (!Number.isFinite(dt) || dt <= 0) dt = 1;

    let tripIdx = null;
    for (const [sigId, sig] of Object.entries(classSignals)) {
      if (sig.kind === "flag" && sig.role === "trip" && resolved[sigId]) {
        const x = data[resolved[sigId].columns[0]];
        for (let i = 0; i < x.length; i++) if (x[i] > 0.5) {
          if (tripIdx === null || i < tripIdx) tripIdx = i;
          break;
        }
      }
    }
    let nEnd = n;
    let windowNote = "";
    let tripTime = null;
    if (tripIdx !== null) {
      tripTime = fmtTime(times[tripIdx]);
      if (tripIdx >= Math.max(20, det.baseline_min_samples | 0)) {
        nEnd = tripIdx;
        windowNote = "; analysed up to the trip at " + tripTime.slice(11, 19);
      } else windowNote = "; trip is too close to the start of the file to analyse the part before it";
    }
    const cutTimes = times.slice(0, nEnd);
    const findings = {};
    for (const [sigId, sig] of Object.entries(classSignals)) {
      if (!resolved[sigId]) continue;
      const r = resolved[sigId];
      let f;
      if (sig.kind === "scalar") f = scalarFinding(sigId, sig, times, data[r.columns[0]], det, dt);
      else if (sig.kind === "flag") f = flagFinding(sigId, sig, times, data[r.columns[0]]);
      else if (sig.kind === "ring_median") {
        const cols = r.columns;
        const series = times.map((_, i) => median(cols.map((c) => data[c][i])));
        f = scalarFinding(sigId, sig, times, series, det, dt);
      } else if (sig.kind === "ring") {
        const X = cutTimes.map((_, i) => r.columns.map((c) => data[c][i]));
        f = ringFinding(sigId, sig, cutTimes, X, r.columns, det, dt, n, windowNote);
      } else if (sig.kind === "peers") {
        const X = cutTimes.map((_, i) => r.columns.map((c) => data[c][i]));
        f = peersFinding(sigId, sig, cutTimes, X, r.columns, det, dt, n, windowNote);
      } else if (sig.kind === "pair") {
        f = pairFinding(sigId, sig, cutTimes, data[r.demand].slice(0, nEnd), data[r.feedback].slice(0, nEnd), det, dt, n, windowNote);
      } else continue;
      f.size = Math.round(f.size * 10000) / 10000;
      findings[sigId] = f;
    }
    return {
      findings,
      meta: {
        start: fmtTime(times[0]),
        end: fmtTime(times[n - 1]),
        samples: n,
        interval_s: dt,
        trip_time: tripTime,
        missing: Object.keys(classSignals).filter((s) => !findings[s]),
        method: "Relative checks first (ring median and neighbours, feedback against demand, peers, step/ramp detection); then self-baseline = earliest stable part of this file (k = " + det.k_sigma + " sigma for " + det.sustain_minutes + " min). No fleet or class baseline is used."
      }
    };
  }

  function cellWeight(cell, weights) {
    if (cell.expect === "flat") return weights.flat;
    return weights[cell.strength || "normal"];
  }

  function cellStatus(cell, finding) {
    if (!finding) return "missing";
    const expect = cell.expect;
    const strength = cell.strength || "normal";
    const direction = finding.direction;
    let status = "not seen";
    if (expect === "flat") status = direction === "flat" ? "matched" : "contradicted";
    else if (expect === "up" || expect === "down") {
      if (direction === expect) status = "matched";
      else if (direction === "flat") status = "not seen";
      else status = "contradicted";
    } else if (String(expect).startsWith("pattern:")) {
      const name = expect.slice(8);
      const patterns = finding.patterns || [];
      if (patterns.includes(name)) status = "matched";
      else if (patterns.length) status = "contradicted";
    }
    if (status === "contradicted" && strength === "sometimes") status = "not seen";
    return status;
  }

  function describeFinding(finding) {
    if (!finding) return "no data";
    if (finding.direction === "flat") return "flat";
    let txt = finding.direction;
    if (finding.patterns && finding.patterns.length) txt += " [" + finding.patterns.join(", ") + "]";
    if (finding.onset) txt += " (" + finding.onset + ")";
    return txt;
  }

  function applies(row, combustor, fuel) {
    const pairs = [["applies_combustor", combustor], ["applies_fuel", fuel]];
    for (const [field, value] of pairs) {
      const allowed = String(row[field] || "any").split(",").map((s) => s.trim()).filter(Boolean);
      if (allowed.includes("any") || !allowed.length || value === "not_specified" || !value) continue;
      if (!allowed.includes(value)) return false;
    }
    return true;
  }

  function parseRuledOut(text) {
    const terms = [];
    for (const part of String(text || "").replace(/\n/g, ";").split(";")) {
      const p = part.trim();
      if (!p) continue;
      const i = p.indexOf(":");
      if (i < 0) continue;
      terms.push([p.slice(0, i).trim(), p.slice(i + 1).trim()]);
    }
    return terms;
  }

  function ruledOutHit(cond, finding) {
    if (!finding) return false;
    if (cond === "up" || cond === "down" || cond === "flat") return finding.direction === cond;
    if (cond.startsWith("pattern:")) return (finding.patterns || []).includes(cond.slice(8));
    if (cond.startsWith("onset:")) return finding.direction !== "flat" && finding.onset === cond.slice(6);
    return false;
  }

  function scoreRow(row, findings, scoring) {
    const weights = scoring.weights;
    const cellsOut = [];
    let matched = 0, contradicted = 0, observable = 0, total = 0;
    const strongContradicted = [];
    let positive = false;
    for (const [signal, cell] of Object.entries(row.cells || {})) {
      const w = cellWeight(cell, weights);
      const finding = findings[signal];
      const status = cellStatus(cell, finding);
      total += w;
      if (status !== "missing") {
        observable += w;
        if (status === "matched") {
          matched += w;
          if (cell.expect !== "flat") positive = true;
        } else if (status === "contradicted") {
          contradicted += w;
          if ((cell.strength || "normal") === "strong") strongContradicted.push(signal);
        }
      }
      cellsOut.push({
        signal, expect: cell.expect, strength: cell.strength || "normal", weight: w,
        status, found: describeFinding(finding)
      });
    }
    let score = observable > 0 ? Math.max(0, (matched - contradicted) / observable) : 0;
    const coverage = total > 0 ? observable / total : 0;
    const hits = [];
    for (const [sig, cond] of parseRuledOut(row.ruled_out_by)) {
      if (ruledOutHit(cond, findings[sig])) hits.push(sig + ":" + cond);
    }
    let zero = "";
    if (hits.length) zero = "ruled out by " + hits.join(", ");
    else if (strongContradicted.length) zero = "strong cell contradicted: " + strongContradicted.join(", ");
    else if (!positive) zero = "none of the expected symptoms is present";
    if (zero) score = 0;
    let confidence = "none";
    if (score >= scoring.unknown_threshold) {
      if (score >= scoring.high_score && coverage >= scoring.high_coverage) {
        confidence = row.status === "provisional" ? "medium" : "high";
      } else confidence = "medium";
    }
    return {
      id: row.id, name: row.name, status: row.status || "provisional",
      score, coverage, confidence, zero_reason: zero, ruled_out_hits: hits, cells: cellsOut
    };
  }

  function diagnose(findings, rows, machineClass, combustor, fuel) {
    const scoring = CONFIG.scoring;
    const ranking = [];
    const notApplicable = [];
    for (const row of rows) {
      if (row.machine_class !== machineClass) continue;
      if (!applies(row, combustor, fuel)) { notApplicable.push(row.id); continue; }
      ranking.push(scoreRow(row, findings, scoring));
    }
    ranking.sort((a, b) => b.score - a.score || b.coverage - a.coverage || String(a.id).localeCompare(String(b.id)));
    const anything = Object.values(findings).some((f) => f.direction !== "flat");
    let outcome, top;
    if (!anything) { outcome = "no_fault"; top = null; }
    else if (ranking.length && ranking[0].score >= scoring.unknown_threshold) { outcome = "match"; top = ranking[0].id; }
    else { outcome = "unknown"; top = null; }
    return { outcome, top_id: top, threshold: scoring.unknown_threshold, ranking, not_applicable: notApplicable };
  }

  function outcomeLabel(result) {
    if (result.outcome === "no_fault") return "No fault found";
    if (result.outcome === "unknown") return "Unknown";
    const top = result.ranking[0];
    return top.id + " " + top.name;
  }

  function nextId(machineClass, ids) {
    const prefix = machineClass === "heavy_duty" ? "HD" : machineClass === "aeroderivative" ? "AD" : "X";
    let n = 0;
    const re = new RegExp("^" + prefix + "-(\\d+)$");
    for (const id of ids) {
      const m = re.exec(id);
      if (m) n = Math.max(n, parseInt(m[1], 10));
    }
    return prefix + "-" + String(n + 1).padStart(3, "0");
  }

  function draftCells(findings) {
    const cells = {};
    let onset = "any";
    let onsetTime = null;
    for (const [signal, f] of Object.entries(findings)) {
      if (f.direction === "flat") {
        cells[signal] = { expect: "", strength: "normal" };
        continue;
      }
      cells[signal] = {
        expect: f.patterns && f.patterns.length ? "pattern:" + f.patterns[0] : f.direction,
        strength: "normal"
      };
      if (f.onset && f.onset_time && (onsetTime === null || f.onset_time < onsetTime)) {
        onsetTime = f.onset_time;
        onset = f.onset;
      }
    }
    return { cells, onset };
  }

  return {
    CONFIG, SIGNALS, DEMO_FILES,
    parseCsv, guessMapping, resolveMapping, detectClass, detectOption, targetOptions,
    analyse, diagnose, outcomeLabel, nextId, draftCells, cellStatus
  };
});
