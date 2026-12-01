# Gas turbine fault signatures

A monitoring demo. One CSV is one gas turbine and one time window. The app reports what changed, scores it against a fault signature matrix, and shows a ranked diagnosis.

**The matrix starts empty.** When nothing matches, you build a signature from that case. Later cases with the same shape are recognised.

**[Open the demo](https://pfn2111.github.io/gt-fault-signatures/)**

The page runs in the browser. Cases and signatures stay in local storage on that computer. The file is not uploaded.

This is a demo on synthetic data. It is not for operational decisions.

## What is in the repository

- `index.html`, `engine.js`, and `app.js` are the browser demo.
- `demo/` holds the 14 synthetic CSV files.
- `local/streamlit` and `local/nicegui` are the desktop editions. They add an optional local model that only rewrites text. Findings and scores are still computed in code, and any address other than localhost is refused.

## Demo path

1. Open the page and choose `heavy_duty_nozzle_restriction_v1.csv`.
2. Press **Analyse and store the case**. The diagnosis is Unknown. The exhaust ring is a ramp with pattern `cold_sector_adjacent`.
3. Name a signature `Fuel nozzle restriction`. Set the exhaust ring strength to strong. Set load and the trip flag to expect flat. Save.
4. Analyse `heavy_duty_nozzle_restriction_v2.csv`. It is recognised. A new row is provisional, so confidence stays at medium.
5. Analyse `heavy_duty_can_flameout_v1.csv`. It stays Unknown because trip and load moved.

## Your own CSV

The first row is the column names. One column is time. The rest are numbers. Comma-separated files and semicolon files with decimal commas both load. Ring probes are ordered by the number in the name. Column names in the demo are plain labels, not an OEM tag list.

## Desktop editions

Each desktop folder has its own README. On Windows, install Python 3.11, unzip or clone to a short path, run `install_requirements.bat` once, then `run_demo.bat`.

## License

The demo logic and the page are released under the MIT license in `LICENSE`. The synthetic traces are invented. They are not unit data.
