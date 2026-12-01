import fs from "fs";
import path from "path";
import { createRequire } from "module";
import { fileURLToPath } from "url";

const require = createRequire(import.meta.url);
const E = require("./engine.js");
const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), "demo");

function run(name) {
  const frame = E.parseCsv(fs.readFileSync(path.join(dir, name), "utf8"));
  const columns = frame.columns.map((c) => c.name);
  const machine = E.detectClass(columns).best;
  const signals = E.SIGNALS[machine].signals;
  const mapping = E.guessMapping(columns, signals);
  const { resolved, problems } = E.resolveMapping(mapping, signals);
  const analysed = E.analyse(frame, resolved, signals);
  const summary = {};
  for (const [id, f] of Object.entries(analysed.findings)) {
    if (f.direction === "flat" && !(f.patterns || []).length) continue;
    summary[id] = {
      direction: f.direction,
      size: f.size,
      onset: f.onset,
      time: f.onset_time,
      patterns: f.patterns,
      detail: (f.detail || "").slice(0, 180)
    };
  }
  return { machine, problems: problems.length, findings: analysed.findings, summary };
}

const expected = {
  "heavy_duty_nozzle_restriction_v1.csv": {
    exhaust_spread: { direction: "up", size: 33.8775, onset: "ramp", time: "2026-01-05 09:11:00", patterns: ["cold_sector_adjacent"] }
  },
  "aero_vsv_off_schedule_v1.csv": {
    vsv_position: { direction: "down", size: -3.5025, onset: "ramp", patterns: ["feedback_departs_demand"] }
  },
  "aero_bearing_distress_v1.csv": {
    sump_scavenge_temps: { direction: "up", size: 17.798, onset: "ramp", patterns: ["one_high_vs_peers"] },
    chip_detector: { direction: "up", size: 1, onset: "step", patterns: [] }
  }
};

let failed = 0;
for (const [name, want] of Object.entries(expected)) {
  const got = run(name);
  for (const [id, spec] of Object.entries(want)) {
    const row = got.summary[id];
    const same = row && row.direction === spec.direction && row.onset === spec.onset &&
      Math.abs(row.size - spec.size) < 0.02 && JSON.stringify(row.patterns) === JSON.stringify(spec.patterns) &&
      (!spec.time || row.time === spec.time);
    if (!same) {
      failed++;
      console.log("MISMATCH", name, id);
      console.log(" want", JSON.stringify(spec));
      console.log(" got ", JSON.stringify(row));
    }
  }
}

const row = {
  id: "HD-001", machine_class: "heavy_duty", name: "Fuel nozzle restriction", status: "provisional",
  applies_combustor: "any", applies_fuel: "any", ruled_out_by: "",
  cells: {
    exhaust_spread: { expect: "pattern:cold_sector_adjacent", strength: "strong" },
    load: { expect: "flat", strength: "normal" },
    trip: { expect: "flat", strength: "normal" }
  }
};
const scores = {
  "heavy_duty_nozzle_restriction_v1.csv": "match",
  "heavy_duty_nozzle_restriction_v2.csv": "match",
  "heavy_duty_can_flameout_v1.csv": "unknown"
};
for (const [name, outcome] of Object.entries(scores)) {
  const got = run(name);
  const d = E.diagnose(got.findings, [row], "heavy_duty", "lean_premix", "gas");
  const top = d.ranking[0];
  console.log(name, d.outcome, top.score.toFixed(2), top.coverage.toFixed(2), top.confidence, top.zero_reason || "");
  if (d.outcome !== outcome) failed++;
  if (outcome === "match" && (Math.abs(top.score - 1) > 0.001 || top.confidence !== "medium")) failed++;
}

if (failed) {
  console.error("FAILED", failed);
  process.exit(1);
}
console.log("PASS");
