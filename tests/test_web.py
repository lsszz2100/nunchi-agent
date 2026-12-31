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


def test_json_export_response(client):
    response = client.get("/export.json")
    assert response.status_code == 200
    assert response.content_type == "application/json; charset=utf-8"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert re.fullmatch(r'attachment; filename="nunchi-runs-\d{8}-\d{4}\.json"',
                        response.headers["Content-Disposition"])
    payload = response.json
    assert payload["count"] == 3 and payload["total"] == 3
    assert payload["filters"] == {}
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}", payload["exported_at"])
    assert [row["run_id"] for row in payload["runs"]] == ["one", "two", "three"]
    row = payload["runs"][0]
    assert row["decision"] == "act" and row["decision_label"] == "개입"
    assert row["eligibility"] == "eligible" and row["eligibility_label"] == "지원 가능"
    assert row["posting_title"] == "AI Contest" and row["host"] == "Studio"
    assert row["deadline"] == "2026-12-31" and row["next_action"] == "서류 준비"
    assert row["approval_status"] == "pending"
    assert row["quotes_verified"] == 1 and row["quotes_total"] == 1


def test_json_filter_sort(dated):
    payload = dated.get("/export.json?due=7&q=ai&sort=due").json
    assert payload["count"] == 2 and payload["total"] == 8
    assert payload["filters"] == {"q": "ai", "due": 7, "sort": "due"}
    assert [row["run_id"] for row in payload["runs"]] == ["r2", "r0"]
    assert [row["days_left"] for row in payload["runs"]] == [0, 7]


@pytest.mark.parametrize("due", ["abc", "-1", "9999", "366"])
def test_invalid_filters_json(dated, due):
    query = f"?due={due}&decision=invalid&sort=invalid"
    assert dated.get("/export.json" + query).json["runs"] == dated.get("/export.json").json["runs"]


def test_json_export_links_keep_filters(dated):
    page = dated.get("/?decision=watch&q=ai&due=7&sort=title").text
    assert "/export.json?decision=watch&amp;q=ai&amp;due=7&amp;sort=title" in page


def test_real_records_export_json():
    client = web.app.test_client()
    payload = client.get("/export.json").json
    assert payload["count"] == payload["total"] == 21
    by_id = {row["run_id"]: row for row in payload["runs"]}
    assert by_id["ev-016"]["deadline"] == "2027-01-12"  # extension replaces the snapshot date
    assert by_id["ev-004"]["decision_label"] == "침묵"



def unfold(text):
    return text.replace("\r\n ", "")


def test_ics_export(client):
    response = client.get("/export.ics")
    assert response.status_code == 200
    assert response.content_type == "text/calendar; charset=utf-8"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert re.fullmatch(r'attachment; filename="nunchi-deadlines-\d{8}-\d{4}\.ics"',
                        response.headers["Content-Disposition"])
    text = response.text
    assert text.startswith("BEGIN:VCALENDAR\r\n") and text.endswith("END:VCALENDAR\r\n")
    assert text.count("BEGIN:VEVENT") == 1 and text.count("END:VEVENT") == 1
    flat = unfold(text)
    for part in ("UID:one@nunchi-agent", "DTSTART;VALUE=DATE:20261231",
                 "DTEND;VALUE=DATE:20270101", "SUMMARY:[눈치] AI Contest 마감",
                 "BEGIN:VALARM", "TRIGGER:-P1D"):
        assert part in flat
    assert re.search(r"DTSTAMP:\d{8}T\d{6}Z", flat)
    assert all(len(line.encode("utf-8")) <= 75 for line in text.split("\r\n"))


def test_ics_skips_silent_and_past(client):
    runs = web.load_runs()
    runs[0]["decision"] = "silent"
    assert "BEGIN:VEVENT" not in client.get("/export.ics").text
    runs[0]["decision"] = "act"
    runs[0]["days_left"] = -1
    assert "BEGIN:VEVENT" not in client.get("/export.ics").text
    runs[0]["days_left"] = 0
    assert "BEGIN:VEVENT" in client.get("/export.ics").text


def test_ics_uses_deadline_change(client):
    web.load_runs()[0]["change"] = {"field": "apply_end", "from": "2026-12-31", "to": "2027-01-09"}
    flat = unfold(client.get("/d/one/calendar.ics").text)
    assert "DTSTART;VALUE=DATE:20270109" in flat and "DTEND;VALUE=DATE:20270110" in flat
    assert "마감: 2027-01-09" in flat


def test_ics_invalid_date_skipped(client, monkeypatch):
    monkeypatch.setattr(web, "load_postings", lambda: {"one": dict(host="Studio", apply_end="2026-02-30")})
    response = client.get("/export.ics")
    assert response.status_code == 200 and "BEGIN:VEVENT" not in response.text
    assert client.get("/d/one/calendar.ics").status_code == 404


def test_ics_follows_filters_and_links(client):
    assert "BEGIN:VEVENT" in client.get("/export.ics?q=ai").text
    assert "BEGIN:VEVENT" not in client.get("/export.ics?q=nomatch").text
    assert "/export.ics" in client.get("/").text
    assert "/d/one/calendar.ics" in client.get("/d/one").text
    assert "/d/two/calendar.ics" not in client.get("/d/two").text


def test_ics_links_keep_filters(dated):
    page = dated.get("/?decision=watch&q=ai&due=7&sort=title").text
    assert "/export.ics?decision=watch&amp;q=ai&amp;due=7&amp;sort=title" in page


def test_ics_escapes_and_never_injects_lines(client):
    run = web.load_runs()[0]
    run["posting_title"] = "AI, Contest; Round\r\nATTENDEE:mailto:x@y.z"
    run["reason"] = "line1\nline2"
    text = client.get("/d/one/calendar.ics").text
    assert not any(line.startswith("ATTENDEE") for line in text.split("\r\n"))
    flat = unfold(text)
    assert "SUMMARY:[눈치] AI\\, Contest\\; Round\\nATTENDEE:mailto:x@y.z 마감" in flat
    assert "이유: line1\\nline2" in flat


def test_ics_folds_long_lines_at_75_octets(client):
    web.load_runs()[0]["posting_title"] = "가" * 80
    text = client.get("/d/one/calendar.ics").text
    assert all(len(line.encode("utf-8")) <= 75 for line in text.split("\r\n"))
    assert "SUMMARY:[눈치] " + "가" * 80 + " 마감" in unfold(text)


def test_build_calendar_empty_and_stamp():
    cal = web.build_calendar([], stamp="20260101T000000Z")
    assert cal.startswith("BEGIN:VCALENDAR\r\n") and cal.endswith("END:VCALENDAR\r\n")
    assert "VEVENT" not in cal and "DTSTAMP" not in cal


def test_real_records_export_ics():
    client = web.app.test_client()
    response = client.get("/export.ics")
    assert response.status_code == 200
    flat = unfold(response.text)
    assert "UID:ev-016@nunchi-agent" in flat
    assert "DTSTART;VALUE=DATE:20270112" in flat
    assert "UID:ev-004@nunchi-agent" not in flat  # silent gate -> no calendar entry
    assert client.get("/d/ev-016/calendar.ics").status_code == 200


def test_trace_and_decide(client, monkeypatch):
    calls = []
    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return web.subprocess.CompletedProcess(cmd, 0, "ok", "")

    monkeypatch.setattr(web.subprocess, "run", fake_run)
    assert client.get("/trace/one").status_code == 200
    response = client.post("/api/decide", json={"run_key": "one", "action": "reject"})
    assert response.json["ok"] and calls[0][-3:-1] == ["--reject", "--reason"]
