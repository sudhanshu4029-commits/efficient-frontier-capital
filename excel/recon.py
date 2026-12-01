"""Reconciliation: Python values vs the Excel twin's recalculated values, logged to CSV."""

import csv
from dataclasses import astuple, dataclass
from datetime import date
from pathlib import Path

LOG = Path(__file__).resolve().parents[1] / "docs" / "recon_log.csv"
HEADER = ["date", "step", "metric", "item", "python", "excel", "abs_diff", "tol", "status"]


@dataclass
class ReconRow:
    date: str
    step: str
    metric: str
    item: str
    python: float
    excel: float | None
    abs_diff: float | None
    tol: float
    status: str


def recon(metric: str, python_vals: dict, excel_vals: dict, tol: float, step: str = "",
          log_path: Path = LOG) -> list[ReconRow]:
    rows = []
    for item, pv in python_vals.items():
        ev = excel_vals.get(item)
        try:
            ev = None if ev is None else float(ev)
        except (TypeError, ValueError):  # an Excel error such as #NAME? is a FAIL, not a crash
            ev = None
        diff = None if ev is None else abs(float(pv) - float(ev))
        ok = diff is not None and diff <= tol
        rows.append(ReconRow(date.today().isoformat(), step, metric, str(item), float(pv),
                             None if ev is None else float(ev), diff, tol,
                             "PASS" if ok else "FAIL"))
    new = not log_path.exists()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        if new:
            w.writerow(HEADER)
        w.writerows(astuple(r) for r in rows)
    return rows


def recalc(path: Path) -> None:
    """Recalculate with LibreOffice headless if present, else Excel via COM (Windows host)."""
    import shutil
    import subprocess

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        outdir = path.parent / "_recalc"
        subprocess.run([soffice, "--headless", "--convert-to", "xlsx", "--outdir", str(outdir),
                        str(path)], check=True, capture_output=True)
        (outdir / path.name).replace(path)
        outdir.rmdir()
        return
    ps1 = Path(__file__).parent / "recalc.ps1"
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                    "-Path", str(path)], check=True, capture_output=True)


def read_sheet(path: Path, sheet: str) -> dict[str, dict[str, float]]:
    """{column header: {row key (first column): value}} from recalculated values."""
    import openpyxl

    ws = openpyxl.load_workbook(path, data_only=True)[sheet]
    rows = list(ws.iter_rows(values_only=True))
    hdr = rows[0]
    return {h: {r[0]: r[j] for r in rows[1:]} for j, h in enumerate(hdr) if j}


def pick_symbols(con, as_of: date, n: int = 15, window: int = 60) -> list[str]:
    """n stocks with complete, unflagged windows, spread round-robin across sectors."""
    from efc.quant.scl import excess_panel

    wide, _ = excess_panel(con, as_of, window)
    complete = sorted(wide.columns[wide.notna().all()])
    sec = dict(con.execute("select symbol, sector from universe").fetchall())
    by: dict[str, list[str]] = {}
    for s in complete:
        by.setdefault(sec.get(s, "?"), []).append(s)
    out: list[str] = [s for s in ("TCS", "INFY", "WIPRO") if s in complete]
    for s in out:
        by[sec.get(s, "?")].remove(s)
    while len(out) < n and any(by.values()):
        for k in sorted(by):
            if by[k] and len(out) < n:
                out.append(by[k].pop(0))
    return out


def recon_scl(con, as_of: date, out: Path | None = None) -> list[ReconRow]:
    from efc.quant.scl import run_scl
    from excel.build_twin import OUT, build_twin

    syms = pick_symbols(con, as_of)
    path = build_twin(con, syms, as_of, out or OUT)
    recalc(path)
    xl = read_sheet(path, "SCL_summary")
    py = run_scl(con, as_of).loc[syms]
    return (recon("beta", py["beta"].to_dict(), xl["beta"], 0.001, "T10 SCL")
            + recon("alpha", py["alpha"].to_dict(), xl["alpha"], 0.001, "T10 SCL"))


if __name__ == "__main__":
    import sys

    from efc.db import connect

    as_of = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date(2026, 11, 30)
    rows = recon_scl(connect(), as_of)
    bad = [r for r in rows if r.status != "PASS"]
    print(f"{len(rows) - len(bad)}/{len(rows)} PASS; max diff "
          f"{max(float("inf") if r.abs_diff is None else r.abs_diff for r in rows):.2e}")
    sys.exit(1 if bad else 0)


def solve_tangency(path: Path, k: int, n_sectors: int) -> None:
    """Run Excel Solver on the TANGENCY sheet via COM (Windows host)."""
    import subprocess

    from openpyxl.utils import get_column_letter

    from efc.config import get_settings

    lim = get_settings().limits
    ps1 = Path(__file__).parent / "solver.ps1"
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                    "-Path", str(path), "-LastCol", get_column_letter(k + 1), "-SectorFirst", "9",
                    "-SectorLast", str(8 + n_sectors), "-MaxStock", str(lim.max_stock),
                    "-MaxSector", str(lim.max_sector)], check=True, capture_output=True)


def recon_full(con, as_of: date, perf=None, out: Path | None = None) -> list[ReconRow]:
    """Parts 1–3: build, Solver, recalc, then compare every RECON key with Python."""
    from efc.quant.scl import excess_panel
    from excel.build_twin import OUT, build_twin, twin_inputs
    from excel.twin_parts import python_reference, tol_for

    syms = pick_symbols(con, as_of)
    path = build_twin(con, syms, as_of, out or OUT, parts=True, perf=perf)
    sectors, w_mkt, lam = twin_inputs(con, syms, as_of)
    solve_tangency(path, len(syms), len(set(sectors.reindex(syms).fillna("UNKNOWN"))))
    recalc(path)
    import openpyxl

    ws = openpyxl.load_workbook(path, data_only=True)["RECON"]
    xl = {r[0]: r[1] for r in ws.iter_rows(min_row=2, values_only=True)}
    wide, _ = excess_panel(con, as_of, 60)
    py = python_reference(wide[syms].dropna(), sectors, w_mkt, lam, perf)
    rows: list[ReconRow] = []
    for key, val in py.items():
        rows += recon(key.split("_")[0], {key: val}, {key: xl.get(key)}, tol_for(key),
                      "T17 twin 2-3")
    return rows
