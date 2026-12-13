#!/usr/bin/env python3
"""Publish the new FAA NASR cycle when the current one runs out.

Run daily. It does nothing until cycle.json's next_cycle date, so a missed or
failed run is retried the next day. KUMA_PUSH_URL is pinged after every good run.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from airports import OUT, ingest

ROOT = Path(__file__).resolve().parent.parent
NAME = "28DaySubscription_Effective_{}.zip"
URL = "https://nfdc.faa.gov/webContent/28DaySub/" + NAME


def due_cycle(next_cycle: str, today: date) -> date | None:
    """The newest cycle that is in effect and not yet ingested."""
    cycle = date.fromisoformat(next_cycle)
    if today < cycle:
        return None
    while cycle + timedelta(days=28) <= today:
        cycle += timedelta(days=28)
    return cycle


def download(cycle: date, folder: Path) -> Path:
    path = folder / NAME.format(cycle)
    with urllib.request.urlopen(URL.format(cycle), timeout=600) as r, path.open("wb") as f:
        shutil.copyfileobj(r, f)
    return path


def refresh(out: Path, today: date, fetch=download) -> bool:
    old = json.loads((out / "cycle.json").read_text())
    cycle = due_cycle(old["next_cycle"], today)
    if cycle is None:
        return False
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        new_dir = Path(tmp) / "airports"
        new = ingest(fetch(cycle, Path(tmp)), new_dir)
        # A truncated or reshaped FAA file must not replace good data.
        if new["effective"] != cycle.isoformat():
            raise SystemExit(f"FAA file is effective {new['effective']}, expected {cycle}")
        for key in ("airports", "runways", "frequencies"):
            if new["counts"][key] < 0.95 * old["counts"][key]:
                raise SystemExit(f"{key} fell from {old['counts'][key]} to {new['counts'][key]}")
        out.rename(Path(tmp) / "old")
        new_dir.rename(out)
    return True


def main() -> None:
    before = (OUT / "cycle.json").read_text()
    if refresh(OUT, date.today()):
        # An unpublished cycle would otherwise count as done and never be retried.
        try:
            subprocess.run([str(ROOT / "deploy.sh"), "pages"], check=True)
        except BaseException:
            (OUT / "cycle.json").write_text(before)
            raise
        print("published new FAA cycle")
    else:
        print("FAA data is current")
    if os.environ.get("KUMA_PUSH_URL"):
        # Cloudflare in front of Kuma refuses the default Python user agent.
        urllib.request.urlopen(urllib.request.Request(
            os.environ["KUMA_PUSH_URL"], headers={"User-Agent": "openchecklists-refresh"}), timeout=30)


if __name__ == "__main__":
    main()
