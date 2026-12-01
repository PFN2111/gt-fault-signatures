# Gas turbine fault signature demo (NiceGUI version)

A small app that runs only on your own computer. You upload a CSV of time
series data for one gas turbine. The app reports what changed, scores it
against a fault signature matrix and shows a ranked diagnosis.

**The matrix starts empty.** When nothing matches, you build a new signature
in the app from that case. Later cases are then recognised.

This is a demo on synthetic data. It is not for operational decisions.

---

## 1. Set up on Windows (once)

1. **Install Python 3.11.** Go to <https://www.python.org/downloads/windows/>,
   download the "Windows installer (64-bit)" for Python 3.11 and run it.
   On the first screen **tick "Add python.exe to PATH"**, then click
   "Install Now".
2. **Unzip** `gt_turbine_signature_demo_nicegui.zip` to a folder you can find again,
   for example `C:\gt_diag_nicegui`. (Right-click the zip > "Extract All...")
   A short location is safest: Windows cannot load some files when the full
   location is very long, and the install then tells you so.
3. **Install the requirements.** Open the unzipped folder and double-click
   `install_requirements.bat`. A black window downloads the packages (this is
   the only step that needs the internet, and it takes a few minutes). Wait for
   "Finished", then press a key.
   - The packages go into a new folder called `.venv` inside the app folder.
     Nothing else on your computer is changed, so other Python programs you
     have keep working. Do this once per unzipped copy.
   - By hand instead: open the folder, click in the address bar, type `cmd`,
     press Enter, then type `python -m venv .venv` and then
     `.venv\Scripts\python -m pip install -r requirements.txt`.

## 2. Run the demo

4. Double-click **`run_demo.bat`**. It installs nothing. If step 3 was
   skipped it says so and stops. Otherwise it
   - writes 14 synthetic CSV files into the `demo_data` folder,
   - starts the app on `http://127.0.0.1:8080`,
   - opens your browser on that page by itself.
5. Leave the black window open while you use the app. To stop the app, close
   that window (or press Ctrl+C in it).

### What you should see

- A page titled **New case**, with a menu on the left: New case, Cases,
  Signature matrix, Import / export, Help.
- On the left: "Matrix: 0 signature(s)" and "LLM: not available (switched off
  in config.yaml)". That is normal.

### Demo script (about 5 minutes)

1. **New case** > "pick a synthetic demo file" >
   `heavy_duty_nozzle_restriction_v1.csv`.
2. The dropdowns are pre-filled (Heavy duty, Lean premix, Gas) and the tag
   mapping table is guessed. Press **4. Analyse and store the case**.
3. You get **Diagnosis: Unknown**. The findings table says the exhaust
   thermocouple ring went *up* (spread), as a *ramp*, with the pattern
   `cold_sector_adjacent`, and names the three cold probes. The plot shows them.
4. Open **Build a signature row from this case** (it is already open):
   - type a name, e.g. `Fuel nozzle restriction`;
   - in the cells table, on the line `exhaust_spread` change *Strength* to
     `strong`;
   - on the lines `trip` and `load` change *Expect* from `(blank)` to `flat`
     (these are your "expected flat" cells);
   - type an action and a separating check if you like;
   - press **Save signature**.
   The page says the stored case was re-scored and its top answer changed
   from "Unknown" to your new row.
5. **New case** > `heavy_duty_nozzle_restriction_v2.csv` > Analyse. Different
   probes, size and time - it is now **recognised**, score 1.00, coverage
   1.00, confidence medium (new rows are "provisional" and capped at medium).
6. **New case** > `heavy_duty_can_flameout_v1.csv` > Analyse. It stays
   **Unknown**: open the row under "Scoring" to see which cells matched and
   which were contradicted (trip and load moved, your row says flat). Build
   its row, then try `..._v2`.
7. In any case, open **Record the confirmed cause** and press **Close case**.
8. **Signature matrix** shows the table per class. **Import / export** writes
   it to Excel and reads it back.

The same works for the aeroderivative files (`aero_...`). The Help page has
"Start again", which empties everything.

## 3. Use your own CSV

- One file = one turbine, one time window. First row = column names.
- One time column (name containing `time` or `date`, or simply the first
  column). Any usual date format, or seconds from the start.
- All other columns are numbers. Comma-separated, or semicolon-separated with
  decimal commas - both are read.
- Flags (trip, chip detector) are columns of 0 and 1.
- Upload it on **New case** (click the + on the upload box, or drag the file onto it). Check the three dropdowns. In **Tag mapping**
  choose for every column which signal group it belongs to, or `(ignore)`.
  Your choices are remembered by column name for next time.
- Ring probes are put in order by the number in the column name
  (`..._01`, `..._02`, ...).
- Signal groups, units, deadbands and the words used to guess the mapping are
  in **`signals.yaml`**. Thresholds and weights are in **`config.yaml`**.
  Edit with Notepad, save, restart the app.
- No sample CSV was attached to the request, so the column names in the demo
  are neutral, plainly labelled names. No OEM tag names are assumed.

## 4. Optional: local LLM (off by default)

The app works fully without this. The LLM only (1) turns your alert / notes
text into three fields and (2) rewrites the case narrative from the evidence
ledger. It never computes findings, scores or rankings. Every number it
writes is checked against the ledger; if one is not there, or the LLM fails,
the fixed template is used instead and the app says so.

The app only talks to an address on this computer (`localhost` / `127.0.0.1`).
Any other address is refused.

Steps with **Ollama** on Windows:

1. Download the Windows installer from <https://ollama.com/download> and run it.
   Ollama then runs in the background (icon near the clock).
2. Open a command window (Start > type `cmd` > Enter) and type:
   `ollama pull llama3.2`
   This downloads the model once (about 2 GB). Any other model you have
   pulled works too - use its name in step 4.
3. Check it answers: type `ollama run llama3.2 "say hello"`.
4. Open `config.yaml` in Notepad. Under `llm:` set
   ```
   enabled: true
   base_url: http://127.0.0.1:11434/v1
   model: llama3.2
   ```
   Save.
5. Close the app's black window and double-click `run_demo.bat` again.
   The left side now shows **LLM: connected (llama3.2)**. If it shows
   **LLM: not available**, Ollama is not running or the model name is wrong;
   the app carries on with the fixed template.

With **llama.cpp** instead: start `llama-server -m your_model.gguf --port 8080`
and set `base_url: http://127.0.0.1:8080/v1`.

Under each narrative the app says who wrote it: "LLM (every number checked
against the ledger)" or "fixed template (...reason...)".

## 5. Run the tests (optional)

Double-click `run_tests.bat`, or type `.venv\Scripts\python -m pytest` in
the folder.
Expected: `66 passed`.

## 6. Common errors

| What you see | What to do |
|---|---|
| `'python' is not recognized ...` | Python is not on PATH. Re-run the Python installer, choose "Modify", tick "Add python.exe to PATH". Or use `py` instead of `python`. |
| run_demo.bat says "The app's packages are not installed yet" | Step 3 was skipped or did not finish. Double-click `install_requirements.bat`, wait for "Finished", then run `run_demo.bat` again. |
| `No module named nicegui` (or pandas, plotly, openpyxl ...) | Same as above. If you started `app.py` by hand, use `.venv\Scripts\python app.py`, not `python app.py`. |
| "...do not load from this folder" or "DLL load failed ... The filename or extension is too long" | The folder's location is too long for Windows. Move the whole folder to a short place such as `C:\gt_diag_nicegui`, delete the `.venv` folder inside it, and double-click `install_requirements.bat` again. |
| install_requirements.bat fails after you reinstalled or upgraded Python | Delete the `.venv` folder in the app folder, then double-click `install_requirements.bat` again. |
| Browser opens but says "This site can't be reached" | The app was still starting. Wait 10 seconds and press F5. |
| `address already in use` / port 8080 busy | An older copy, or another program, is using the port. Close the other black window, or change `port:` under `app:` in `config.yaml` (for example to 8090), then start again. |
| pip fails behind a company proxy | Ask IT for the proxy, then: `python -m pip install --proxy http://user:pass@host:port -r requirements.txt` |
| "Could not read this CSV" | Check the file has a header row, a time column and number columns (see section 3). |
| Mapping warning "a ring needs at least 4 probes" | Map all the ring's thermocouple columns to the ring group. |
| Everything is flagged as moved on your own data | The window contains a load change. See "Assumptions" - this version expects steady operation. Cut the CSV to a steady period. |
| Excel import "rejected" | Nothing was imported. Each line names the sheet and cell to fix. |
| Start completely fresh | Help page > "Start again", or delete the `data` folder while the app is stopped. |

## 7. How it works, in short

**Findings (no matrix needed).** For each signal group: direction (up, down,
flat), size, onset (step, ramp, drift), time, and named patterns. Baselines,
in this order, stated beside every finding:

- a. *Relative checks needing no baseline:* each ring probe against the ring
  median and its neighbours; feedback against demand; one sump or bearing
  against the others; step and ramp detection inside the window.
- b. *Self-baseline:* the earliest stable part of the same CSV. A signal has
  moved when it deviates more than `k_sigma` residual standard deviations for
  `sustain_minutes` (both in `config.yaml`).

No fleet or class baseline curves are used.

**Scoring.** weights strong 3, normal 2, sometimes 1, flat 2.
score = (matched - contradicted) / observable weight, floor 0.
coverage = observable weight / total row weight. Missing signals are left out
of both sums. A "ruled out by" hit or a contradicted strong cell gives score 0.
High confidence needs score >= 0.7 and coverage >= 0.6; provisional rows are
capped at medium. Both numbers are always shown. Below 0.5: "Unknown".

**Named patterns** describe the shape of what was seen (they are not fault
signatures): `cold_single_probe`, `cold_sector_adjacent`,
`cold_scattered_probes`, the same three with `hot_`, `feedback_departs_demand`,
`one_high_vs_peers`, `one_low_vs_peers`, `several_differ_from_peers`.

**"Ruled out by"** is written as `signal:condition; signal:condition`, where
condition is `up`, `down`, `flat`, `pattern:<name>` or `onset:step` /
`onset:ramp` / `onset:drift`. Example: `trip:up; exhaust_spread:onset:step`.

**Excel layout.** One sheet per class (`heavy_duty`, `aeroderivative`). Row 1 =
headers: the row fields, then one column per signal group. Signal cells read
`up, strong` / `flat, normal` / `pattern:cold_sector_adjacent, strong`; blank
= ignored. The "Legend" sheet lists every allowed symbol and is ignored on
import.

**Domain rule.** The app ships with no signatures. Rows come only from what
you save from a case, type into the editor, or import.

## 8. Assumptions I made

1. **Steady operation.** The window is assumed to be at roughly steady load.
   There is no load normalisation; a load change will show as movement in
   most signals.
2. **Trip handling.** If a signal group marked `role: trip` goes to 1, rings,
   demand/feedback pairs and peer groups are analysed only up to the trip.
   Single signals (load, fuel flow ...) are analysed over the whole file, so
   the consequences of the trip appear as findings.
3. **Ring cell meaning.** For a ring, "up / down" means the spread
   (max minus min) went up / down. The pattern says where the probes are.
4. **Pattern cells.** A pattern cell is *matched* when that pattern is seen,
   and *contradicted* when a different named pattern is seen in its place.
5. **Flat cells** always weigh 2. Their strength still matters for two rules:
   a *strong* flat cell that moves gives score 0, a *sometimes* flat cell is
   never contradicted.
6. **Added rule:** if none of a row's expected symptoms (its non-flat cells)
   is present, the score is 0. Without this, a row whose "flat" cells all
   agree would match healthy data.
7. **Short deviations at the end.** A deviation that is still there at the
   end of the analysed window (end of file, or the trip) needs only 3 samples
   instead of the full sustain time, so a step shortly before a trip is seen.
8. **"Applies to".** If the case's combustor or fuel is "Not specified", rows
   are scored anyway. Rows of the other machine class are never scored.
9. **Row "onset"** is recorded and shown but not scored. Use "ruled out by"
   with `onset:` if onset should exclude a row.
10. **Import:** a row counts as "from case" only if its `source_case_id` is a
    case stored in this app; otherwise it is marked "reference".
11. **Strength suggestions** appear once a row has 3 confirmed (closed) cases:
    symptom seen in >= 90 % -> strong, >= 50 % -> normal, else sometimes.
    Nothing is changed automatically.
12. **Near-identical rows:** flagged when >= 80 % of their cells are the same.
13. **Synthetic data** is invented (10-second samples, 4 hours, noise, no load
    changes). Deadbands and limits in `signals.yaml` were chosen to suit it.
14. Combustor type and fuel lists in `config.yaml` are generic placeholders.

## 9. Questions for the engineer

1. Are assumptions 4, 5 and 6 above what you intend? They are the three places
   where I had to add to the scoring rules as written.
2. With the formula as specified, a signal with no data is left out of both
   sums. So removing a signal that *contradicted* a row can raise that row's
   score (coverage always falls). Removing a signal that *agreed* never raises
   it. Is that acceptable, or should low coverage also cap the score?
3. Should the findings after a trip (load, fuel flow, exhaust median falling)
   be reported as findings, labelled "after trip", or hidden?
4. Real data will contain load changes. Do you want a steady-state filter, or
   normalisation against load, in the next version?
5. Thermocouple harness fault, "fixed position": the app sees "several probes
   step at once in separate places". It does not check whether a cold spot
   moves round the ring with load (swirl), because the data has no load
   change. Is that check needed?
6. What are sensible deadbands and relative limits per signal group for your
   machines (`min_change`, `rel_limit` in `signals.yaml`)? The present values
   are placeholders.
7. Ring geometry: probes are assumed evenly spaced and ordered by the number
   in the column name. Is that right for your tags?
8. What sample interval does your export have? In the synthetic flame-out
   cases the trip follows 60-80 seconds after the step. With 1-minute data
   the cold sector before a trip may be only one sample and would be missed.
9. Should the row's onset (step / ramp / drift) take part in the score?
10. Who may promote a row from "provisional" to "shared", and after how many
    confirmed cases? At present it is a manual dropdown.
11. Which combustor types and fuels should the dropdowns offer?

## 10. Files

```
run_demo.bat               generate demo data, start the app, open the browser
install_requirements.bat   one-time package install into .venv
.venv\                     the app's own Python packages (made by install_requirements.bat)
run_tests.bat              runs pytest
requirements.txt
config.yaml                thresholds, weights, dropdown options, LLM switch
signals.yaml               signal groups per machine class (matrix columns)
app.py                     NiceGUI interface
gtdiag/mapping.py          CSV reading, tag mapping, auto-detection
gtdiag/findings.py         what changed (relative checks + self-baseline)
gtdiag/scoring.py          the scorer
gtdiag/matrix.py           draft rows, validation, suggestions, near-identical check
gtdiag/matrix_io.py        Excel export / import with validation
gtdiag/store.py            SQLite storage (data/gtdiag.sqlite)
gtdiag/service.py          display tables, evidence ledger, re-scoring
gtdiag/llm.py              optional local LLM, number verifier, fixed template
gtdiag/synth.py            synthetic data generator
scripts/generate_demo_data.py
tests/                     pytest acceptance tests
```

Local only: the app binds to 127.0.0.1 and uses no cloud services. NiceGUI
serves all its page files from your own computer and sends no usage
statistics. Tested with Python 3.11 and NiceGUI 4.0 and 4.1, pandas 2.2 and
3.1, plotly 7.1 and 7.2, openpyxl 3.1. `requirements.txt` stops pip from
installing newer, untested major versions.

This is the NiceGUI version. The analysis, scoring, storage, Excel and LLM
code in `gtdiag/` is identical to the Streamlit version; only `app.py` differs.
Do not point both versions at the same `data` folder at the same time.
