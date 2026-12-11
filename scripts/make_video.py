"""3분 시연 영상 생성 — 화면 캡처 + 한국어 내레이션 + 슬로우 줌.

사용: python scripts/make_video.py
전제: web/app.py 가 5057 포트에서 실행 중, ffmpeg·edge-tts 설치.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "video"
FRAMES = OUT / "frames"
BASE = "http://127.0.0.1:5057"
W, H = 1920, 1080

SEGMENTS = [
    {
        "name": "01-title",
        "page": "title",
        "text": "지원사업 공고는 일주일에 수십 건이 올라옵니다. 그중 실제로 지원할 수 있는 건 두세 건인데, "
        "읽고 자격을 따져 보는 데만 한 시간이 넘게 걸립니다. 눈치는 이 일을 대신하는 개인 비서입니다.",
    },
    {
        "name": "01b-inbox",
        "page": "/",
        "scroll": 0,
        "text": "오늘 사서함에 스물한 건이 들어왔습니다. 눈치는 이 중 지금 준비할 세 건, 물어볼 세 건만 골라 말하고, 나머지 열다섯 건은 조용히 넘깁니다.",
    },
    {
        "name": "02-act",
        "page": "/d/ev-002",
        "scroll": 0,
        "text": "공고가 들어오면 에이전트가 먼저 원문을 읽습니다. 자격요건을 요건별로 나누고, "
        "요건마다 공고 원문에서 인용을 붙입니다. 판정이 끝나면 체크리스트와 신청서 초안, 달력 일정까지 만들어 둡니다.",
    },
    {
        "name": "03-silent",
        "page": "/d/ev-004",
        "scroll": 0,
        "text": "말하지 않아야 할 때도 압니다. 마감이 지난 공고, 홈플러스 입점 이력이 필요한 사업처럼 "
        "자격이 맞지 않는 공고는 조용히 넘깁니다. 같은 공고가 다른 포털에 다시 올라와도 한 번만 알립니다.",
    },
    {
        "name": "03b-artifacts",
        "page": "/d/ev-002",
        "scroll": 700,
        "text": "결과물은 링크가 아니라 서류입니다. 원문 인용이 붙은 체크리스트, 작품 기획 초안, 문의 메일 초안, 달력 일정까지 한 번에 만들어집니다.",
    },
    {
        "name": "03c-duplicate",
        "page": "/d/ev-005",
        "scroll": 0,
        "text": "같은 공고가 다른 포털에도 올라오면, 제목과 주최를 대조해 같은 사업으로 묶고 한 번만 알립니다.",
    },
    {
        "name": "04-change",
        "page": "/d/ev-016",
        "scroll": 0,
        "text": "공고가 바뀌면 다시 봅니다. 마감이 일주일 연장된 것을 감지하고, 바뀐 날짜로 일정과 초안을 갱신합니다.",
    },
    {
        "name": "04b-personal",
        "page": "/d/ev-017-r1-bz-128331",
        "scroll": 0,
        "text": "프로필이 바뀌면 같은 공고도 다시 판단합니다. 개인 프로필에서는 현장 참여 때문에 넘겼던 전시회 지원이, 사업자 명의로 바뀌자 준비 대상이 됩니다.",
    },
    {
        "name": "05-approval",
        "page": "/d/ev-007-f1",
        "scroll": 520,
        "text": "외부로 나가는 일은 혼자 하지 않습니다. 담당자에게 보낼 메일은 초안까지만 만들고, "
        "발송 직전에 멈춰 섭니다. 사용자가 거절하면 보내지 않고, 그 결정을 기억해 다시 권하지 않습니다.",
    },
    {
        "name": "06-reject",
        "page": "/d/ev-007-f1",
        "scroll": 900,
        "text": "거절은 기록으로 남습니다. 보낸 것처럼 말하지 않고, 장부에 남겨 다음 판단에 반영합니다.",
    },
    {
        "name": "07-trace",
        "page": "/trace/ev-002",
        "scroll": 0,
        "text": "모든 판단에는 근거와 실행 기록이 따라붙습니다. 어떤 원문을 읽었고, 어떤 도구를 불렀고, "
        "왜 그렇게 정했는지 화면에서 그대로 확인할 수 있습니다.",
    },
    {
        "name": "08-end",
        "page": "end",
        "text": "눈치는 묻지 않아도 알아채고, 다음 단계까지 준비해 두는 비서입니다.",
    },
]


def tts(text: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["edge-tts", "--voice", "ko-KR-InJoonNeural", "--rate", "+4%", "--text", text, "--write-media", str(path)],
        check=True,
        capture_output=True,
    )


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(json.loads(out.stdout)["format"]["duration"])


TITLE_HTML = """
<html><body style="margin:0;background:#0f1115;width:1920px;height:1080px;display:flex;align-items:center;justify-content:center;
font-family:Pretendard,sans-serif">
 <div style="text-align:left;color:#fff">
   <div style="font-size:22px;letter-spacing:.28em;color:#8b93a7">2026 LANGCHAIN PERSONAL AGENT HACKATHON</div>
   <div style="font-size:132px;font-weight:700;letter-spacing:-0.04em;margin-top:26px">눈치</div>
   <div style="font-size:34px;color:#b9c0d0;margin-top:14px">지원사업·공모전 자격 판정 비서</div>
   <div style="margin-top:44px;font-size:20px;color:#6f7a90">새 정보가 없으면 말하지 않습니다 · 근거는 원문에 · 외부 행동은 승인 뒤에</div>
 </div>
</body></html>
"""

END_HTML = """
<html><body style="margin:0;background:#f6f7f9;width:1920px;height:1080px;display:flex;align-items:center;justify-content:center;
font-family:Pretendard,sans-serif">
 <div style="text-align:center">
   <div style="font-size:26px;letter-spacing:.24em;color:#8a93a3">NUNCHI</div>
   <div style="font-size:64px;font-weight:700;letter-spacing:-0.03em;margin-top:18px;color:#101828">묻지 않아도 알아채고,<br>다음 단계까지 준비합니다</div>
   <div style="margin-top:34px;font-size:22px;color:#6b7280">실행 기록 21건 · 원문 대조 통과 16 / 16 · 모델 호출 없이 침묵 12건</div>
   <div style="margin-top:14px;font-size:20px;color:#9aa2ad">github.com/lsszz2100/nunchi-agent</div>
 </div>
</body></html>
"""


def shoot() -> None:
    FRAMES.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1600, "height": 900}, device_scale_factor=1.2)
        for seg in SEGMENTS:
            if seg["page"] == "title":
                page.set_content(TITLE_HTML, wait_until="load")
            elif seg["page"] == "end":
                page.set_content(END_HTML, wait_until="load")
            else:
                page.goto(BASE + seg["page"], wait_until="networkidle")
                if seg.get("scroll"):
                    page.evaluate(f"window.scrollTo(0, {seg['scroll']})")
                    page.wait_for_timeout(400)
            page.screenshot(path=str(FRAMES / f"{seg['name']}.png"))
            print("frame", seg["name"])
        browser.close()


def build() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    parts = []
    for seg in SEGMENTS:
        audio = OUT / "audio" / f"{seg['name']}.mp3"
        tts(seg["text"], audio)
        dur = duration(audio) + 0.9
        img = FRAMES / f"{seg['name']}.png"
        clip = OUT / f"{seg['name']}.mp4"
        vf = (
            f"scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
            f"zoompan=z='min(zoom+0.0006,1.06)':d={int(dur*25)}:s=1920x1080:fps=25,"
            f"fade=t=in:st=0:d=0.5,fade=t=out:st={max(0.1, dur-0.6):.2f}:d=0.6,format=yuv420p"
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-i", str(img), "-i", str(audio),
                "-vf", vf, "-c:v", "libx264", "-tune", "stillimage", "-crf", "20",
                "-c:a", "aac", "-b:a", "160k", "-shortest", "-t", f"{dur:.2f}", str(clip),
            ],
            check=True,
            capture_output=True,
        )
        parts.append(clip)
        print("clip", clip.name, round(dur, 1), "s")

    listing = OUT / "parts.txt"
    listing.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    final = ROOT / "docs" / "눈치_시연영상_3분.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(final)],
        check=True,
        capture_output=True,
    )
    print("final", final, round(duration(final), 1), "s")


if __name__ == "__main__":
    import sys

    args = set(sys.argv[1:])
    if "--build-only" not in args:
        shoot()
    if "--frames-only" not in args:
        build()
