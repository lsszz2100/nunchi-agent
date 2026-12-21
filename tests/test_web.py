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
