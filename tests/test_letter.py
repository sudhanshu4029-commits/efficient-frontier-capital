import pytest

from efc import DISCLAIMER
from efc.db import connect
from efc.interfaces import letter
from efc.research import reports
from tests.test_app_smoke import dbs  # noqa: F401  (a fixture)


@pytest.fixture
def con(dbs, tmp_path):  # noqa: F811
    p = tmp_path / "l.duckdb"
    p.write_bytes((dbs / "live.duckdb").read_bytes())
    c = connect(p)
    yield c
    c.close()


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(letter, "prose_section", lambda block, facts: seen.append(facts) or "A quiet first month.")
    return tmp_path / "drafts", tmp_path / "reports", seen


def test_numbers_come_from_the_record(con):
    f = letter.letter_facts(con, "202012")
    assert set(f["books"]) == {"A", "B", "C", "H"} and f["month"] == "December 2020"
    assert f["books"]["B"]["month"] == f["books"]["B"]["since_start"]  # the first month
    assert f["decisions"]["B"]["traded"] == 1 and f["views"]["entered"] == {"human": 1}
    assert f["decisions"]["B"]["trades"] > 10


def test_a_draft_never_appears_in_reports_until_approved(con, dirs):
    drafts, out, seen = dirs
    p = letter.draft_letter(con, "202012", drafts)
    text = p.read_text(encoding="utf-8")
    assert p.parent == drafts and "A quiet first month." in text and text.count(DISCLAIMER) == 2
    assert seen[0]["books"]["B"]["month"] in text
    assert not out.exists()
    done = letter.approve_letter(con, "202012", "Sudhanshu", drafts, out)
    assert done == out / "letters" / "letter_202012.md" and not p.exists()
    head, _ = reports._split(done)
    assert head["status"] == "approved" and head["approved_by"] == "Sudhanshu" and head["approved_at"]
    logged = con.execute("select outputs from audit_log where step = 'letter_approved'").fetchall()
    assert len(logged) == 1 and "Sudhanshu" in logged[0][0]


def test_an_unfinished_draft_cannot_be_approved(con, dirs, monkeypatch):
    drafts, out, _ = dirs
    monkeypatch.setattr(letter, "prose_section", lambda *a: reports.TODO)
    letter.draft_letter(con, "202012", drafts)
    assert reports._split(drafts / "letter_202012.md")[0]["private"] is True
    with pytest.raises(ValueError, match="unfinished"):
        letter.approve_letter(con, "202012", "Sudhanshu", drafts, out)
    assert not out.exists()


def test_an_approved_letter_is_never_redrafted_or_approved_twice(con, dirs):
    drafts, out, _ = dirs
    letter.draft_letter(con, "202012", drafts)
    with pytest.raises(ValueError, match="may hold your edits"):
        letter.draft_letter(con, "202012", drafts)
    letter.approve_letter(con, "202012", "Sudhanshu", drafts, out)
    letter.draft_letter(con, "202012", drafts)
    with pytest.raises(ValueError, match="already approved"):
        letter.approve_letter(con, "202012", "Sudhanshu", drafts, out)


def test_a_month_before_the_first_trade_is_refused(con):
    with pytest.raises(ValueError, match="no book had traded"):
        letter.letter_facts(con, "202011")


def test_drafts_are_never_committed():
    from efc.config import ROOT

    assert "/drafts/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
