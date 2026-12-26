import csv
import io
import re

import pytest

from web import app as web


@pytest.fixture
def client(monkeypatch):
    runs = [
        dict(run_id=key, posting_id=key, posting_title=title, decision=kind,
             profile_id="test", eligibility="eligible", approval={"status": "pending"},
             gates=[dict(label="A|B\n<script>", status="pass", detail="x\\|y")],
             requirements=[dict(question="조건?", quote="원문 <img>")],
             citations=[dict(quote="근거", verified=True)], headline="서류 준비")
        for key, title, kind in [
            ("one", "AI Contest", "act"), ("two", "AI Lab", "watch"),
            ("three", "Workshop", "watch"),
        ]
    ]
    monkeypatch.setattr(web, "load_runs", lambda: runs)
    monkeypatch.setattr(web, "load_postings", lambda: {
        "one": dict(host="Studio", apply_end="2026-12-31")
    })
    return web.app.test_client()


def test_decision_filter(client):
    page = client.get("/?decision=watch").text
    assert "AI Lab" in page and "Workshop" in page and "AI Contest" not in page
    assert 'value="watch" selected' in page


def test_search_host(client):
    page = client.get("/?q=sTuDio").text
    assert "AI Contest" in page and "AI Lab" not in page
    assert 'value="sTuDio"' in page


def test_combined(client):
    page = client.get("/?decision=watch&q=ai").text
    assert "AI Lab" in page and "Workshop" not in page and "AI Contest" not in page


def test_empty(client):
    page = client.get("/?q=missing")
    assert page.status_code == 200 and "검색 결과가 없습니다" in page.text
    assert "AI Contest" not in page.text


def test_report(client):
    assert '/d/one/report.md' in client.get("/d/one").text
    response = client.get("/d/one/report.md")
    assert response.status_code == 200
    assert response.content_type == "text/markdown; charset=utf-8"
    assert response.headers["Content-Disposition"] == 'attachment; filename="nunchi-one.md"'
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    for field in ("AI Contest", "Studio", "2026-12-31", "개입", "지원 가능",
                  "통과", "조건?", "원문", "근거", "서류 준비", "pending"):
        assert field in response.text
    assert client.get("/d/missing/report.md").status_code == 404


def test_markdown_escaping(client):
    text = client.get("/d/one/report.md").text
    assert r"| A\|B &lt;script&gt; | 통과 | x\\\|y |" in text
    assert "<" not in text and "&lt;img&gt;" in text


def test_unknown_key_never_runs_cli(client, monkeypatch):
    monkeypatch.setattr(web.subprocess, "run", lambda *a, **kw: pytest.fail("CLI invoked"))
    response = client.post("/api/decide", json={"run_key": "../unknown", "action": "approve"})
    assert response.status_code == 404


@pytest.fixture
def dated(client):
    runs = web.load_runs()
    runs[:] = [
        dict(runs[0], run_id=f"r{i}", posting_title=title, days_left=days, decision=kind)
        for i, (title, days, kind) in enumerate([
            ("다 AI", 7, "watch"), ("가 AI", None, "silent"), ("나 AI", 0, "act"),
            ("라 AI", 8, "hold"), ("마 AI", -1, "watch"), ("바 AI", "3", "watch"),
            ("사 AI", True, "watch"), ("아", 7, "watch"),
        ])
    ]
    return client


def ids(client, query):
    return re.findall(r'href="/d/(r\d+)\?', client.get("/?" + query).text)


def test_due_boundary(dated):
    assert ids(dated, "due=7") == ["r0", "r2", "r7"]
    assert ids(dated, "due=0") == ["r2"]
    assert ids(dated, "due=365") == ["r0", "r2", "r3", "r7"]


@pytest.mark.parametrize("due", ["abc", "-1", "9999", "366", "9" * 5000])
def test_invalid_filters(dated, due):
    query = f"?due={due}&decision=invalid&sort=invalid"
    assert dated.get("/" + query).data == dated.get("/").data
    assert dated.get("/export.csv" + query).data == dated.get("/export.csv").data


def test_due_sort(dated):
    assert ids(dated, "sort=due") == ["r2", "r0", "r7", "r3", "r1", "r4", "r5", "r6"]


def test_decision_sort(dated):
    assert ids(dated, "sort=decision") == ["r2", "r0", "r4", "r5", "r6", "r7", "r3", "r1"]


def test_title_sort(dated):
    assert ids(dated, "sort=title") == ["r1", "r2", "r0", "r3", "r4", "r5", "r6", "r7"]


def test_filtered_detail(dated):
    query = "f=watch&q=ai&due=7&sort=title"
    assert ids(dated, query) == ["r0"]
    page = dated.get("/d/r0?" + query).text
    assert "표시 1건 / 전체 8건" in page
    assert 'value="7" selected' in page and 'value="title" selected' in page
    for path in ("/export.csv", "/d/r0"):
        assert path + "?decision=watch&amp;q=ai&amp;due=7&amp;sort=title" in page


def test_search_escape(client):
    page = client.get("/", query_string={"q": '<b>&"'}).text
    assert '&lt;b&gt;&amp;&#34;' in page
    assert 'export.csv?q=%3Cb%3E%26%22' in page


def test_csv_response(client):
    response = client.get("/export.csv")
    assert response.content_type == "text/csv; charset=utf-8"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert re.fullmatch(r'attachment; filename="nunchi-runs-\d{8}-\d{4}\.csv"',
                        response.headers["Content-Disposition"])
    assert response.text.startswith("\ufeffrun_id,판단,자격,공고명,주최,주관,마감,남은일수,다음행동,승인상태,이유\r\n")
    assert response.text.count("\r\n") == 4


def test_csv_filter_sort(dated):
    response = dated.get("/export.csv?due=7&q=ai&sort=due")
    rows = list(csv.reader(io.StringIO(response.text)))
    assert [(r[0], r[7]) for r in rows[1:]] == [("r2", "0"), ("r0", "7")]
    assert dated.get("/export.csv?due=7&q=ai&decision=watch").text.splitlines()[1:] == [
        response.text.splitlines()[2]
    ]


@pytest.mark.parametrize("prefix", list("=+-@\t\r\n"))
def test_csv_cell(client, prefix):
    web.load_runs()[0].update(posting_title=prefix + "x" * 301, reason='가\r\n나, "다"\n라')
    row = list(csv.reader(io.StringIO(client.get("/export.csv").text)))[1]
    assert row[3].startswith("'" + (" " if prefix in "\r\n" else prefix))
    assert len(row[3]) == 300 and row[3].endswith("…")
    assert row[-1] == '가 나, "다" 라'


def test_trace_and_decide(client, monkeypatch):
    calls = []
    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return web.subprocess.CompletedProcess(cmd, 0, "ok", "")

    monkeypatch.setattr(web.subprocess, "run", fake_run)
    assert client.get("/trace/one").status_code == 200
    response = client.post("/api/decide", json={"run_key": "one", "action": "reject"})
    assert response.json["ok"] and calls[0][-3:-1] == ["--reject", "--reason"]
