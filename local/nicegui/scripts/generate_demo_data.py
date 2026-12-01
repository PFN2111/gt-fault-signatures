"""Writes the synthetic demo CSV files into the demo_data folder."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gtdiag import synth  # noqa: E402
from gtdiag.config import load_config, resolve_path  # noqa: E402

if __name__ == "__main__":
    folder = resolve_path(load_config()["app"]["demo_data_dir"])
    paths = synth.write_all(folder)
    print(f"Wrote {len(paths)} synthetic CSV files to {folder}")
    for p in paths:
        print("  ", p.name)
