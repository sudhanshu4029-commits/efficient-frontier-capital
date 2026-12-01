from datetime import date

from efc.audit import log, read
from efc.config import get_settings
from efc.db import connect


def test_settings_values():
    s = get_settings()
    assert s.tau == 0.05
    assert s.limits.max_stock == 0.10
    assert s.limits.max_sector == 0.25
    assert s.nav_inr == 10_000_000


def test_env_override(monkeypatch):
    monkeypatch.setenv("EFC_TAU", "0.025")
    assert get_settings().tau == 0.025


def test_schema_idempotent(tmp_path):
    con = connect(tmp_path / "t.duckdb")
    con.close()
    con = connect(tmp_path / "t.duckdb")
    tables = {r[0] for r in con.execute("show tables").fetchall()}
    for t in ["audit_log", "prices_daily", "views", "llm_cache", "live_snapshots", "symbol_map"]:
        assert t in tables


def test_audit_roundtrip(tmp_path):
    con = connect(tmp_path / "t.duckdb")
    log(con, "refresh", date(2026, 12, 31), {"a": 1, "b": [1, 2]}, {"rows": 5}, "ok")
    rows = read(con, step="refresh")
    assert len(rows) == 1
    assert rows[0]["inputs"] == {"a": 1, "b": [1, 2]}
    assert rows[0]["status"] == "ok"


def test_summary_counts(tmp_path):
    from efc.db import summary

    con = connect(tmp_path / "t.duckdb")
    out = summary(con)
    assert out["audit_log"]["rows"] == 0


def test_yaml_read_as_utf8(tmp_path, monkeypatch):
    import efc.config as cfg

    (tmp_path / "settings.yaml").write_bytes("tau: 0.04  # ₹ – note\n".encode())
    monkeypatch.setattr(cfg, "CONFIG_DIR", tmp_path)
    assert cfg.get_settings().tau == 0.04
