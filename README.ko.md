# 눈치 (Nunchi) — 지원사업·공모전 자격 판정 비서

[English](README.md) · **한국어** · [日本語](README.ja.md) · [简体中文](README.zh.md)

> 매번 묻지 않아도 알아채고, 말해야 할 때만 말하고, 다음 단계까지 준비해 두는 개인 에이전트.

**2026 LangChain Personal Agent Hackathon 출품작** · LangChain `deepagents` 기반

[![CI](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-3776ab.svg)](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml)
[![GitHub stars](https://img.shields.io/github/stars/lsszz2100/nunchi-agent?style=social)](https://github.com/lsszz2100/nunchi-agent/stargazers)

---

## 1. 무엇을 줄이는가

개인 사업자·프리랜서는 한 주에 수십 건의 지원사업·공모전 공고를 만납니다. 그중 실제로
지원할 수 있는 것은 몇 건뿐인데, **읽고 자격을 따져 보고 마감을 확인하는 일**이 매번
되풀이됩니다. 눈치는 이 반복을 없앱니다.

| 사용 전 (한 주) | 눈치를 쓴 뒤 |
| --- | --- |
| 공고 20건을 열어 자격요건을 읽는다 (약 90분) | 사서함에 쌓이면 에이전트가 먼저 읽는다 |
| 마감일을 따로 적어 둔다 | 마감이 2주 안이면 달력 초안까지 만든다 |
| 해당 없는 공고에 시간을 쓴다 | 자격 미달·마감·중복은 **말하지 않고 기록만** 남긴다 |
| 신청서를 처음부터 쓴다 | 체크리스트와 초안이 먼저 와 있다 (30분 손보면 제출) |
| 문의 메일을 보내야 할지 고민한다 | 초안을 만들어 두고 **승인받은 뒤에만** 보낸다 |

대상 사용자(예제 프로필): AI·코딩 강사 겸 1인 콘텐츠 제작자. 평일 저녁과 주말 몇 시간만
쓸 수 있고, 참가비가 드는 곳과 상주가 필요한 곳은 지원하지 않는다.

## 2. 핵심 원칙

1. **새 사실이 없으면 조용히 있는다.** 마감 경과·중복 게시·이미 신청한 건·자격 미달은
   모델을 부르지도 않고 기록만 남긴다(전체 21건 중 12건이 모델 호출 0회로 침묵).
2. **말할 때는 근거를 붙인다.** 모든 자격 판정에는 공고 원문 인용이 붙고, 인용문이 실제
   원문에 있는지 서버가 다시 대조한다. 대조에 실패하면 판정은 '확인 필요'로 내려간다.
3. **외부로 나가는 행동은 승인 뒤에.** 메일 발송은 `interrupt_on`으로 멈춘다. 사용자가
   거절하면 발송되지 않고, 그 결정이 장부에 남아 다시 권하지 않는다.

## 3. Deep Agents를 어떻게 썼나

`create_deep_agent`로 하네스를 만들고, 판단은 **규칙 → 에이전트 → 사후 검증** 3단으로 나눴습니다.

```
사서함 이벤트
   │
   ├─ ① 규칙 관문 (LLM 0회)            nunchi/rules.py  prefilter()
   │    마감 · 중복 · 처리이력 · 지역 · 참가비 · 현장참여 · 원문확보
   │    → 하나라도 탈락이면 여기서 끝. 모델을 부르지 않는다.
   │
   ├─ ② Deep Agents (create_deep_agent)
   │    본 에이전트   : 읽기 도구로 원문 확인 → 서브에이전트에 위임 → 결과물 저장
   │    자격심사관     : 원문 인용이 붙은 자격 판정 JSON (axis/quote/satisfied)
   │     서류준비원     : 체크리스트 · 신청서 초안 · 메일 초안
   │    memory(AGENTS.md) · skills(2종) · permissions · interrupt_on · checkpointer
   │
   ├─ ③ 사후 검증 (LLM 0회)             nunchi/rules.py  verify_requirements()
   │    인용이 원문에 있는지 · 판정과 요건 결과가 일치하는지 다시 계산
   │
   └─ 결정 = 에이전트 판단 (규칙·검증과 충돌하면 안전한 쪽으로 보정)
        act(준비) · watch(관찰) · hold(확인) · silent(침묵) + 결과물 + 승인
```

| Deep Agents 기능 | 이 작품에서의 쓰임 |
| --- | --- |
| `create_deep_agent` | 전체 하네스. 본 에이전트가 사서함 이벤트 하나를 끝까지 처리 |
| `subagents` | `eligibility_auditor`(자격 판정), `application_preparer`(서류 초안) |
| `tools` | `read_posting` `read_posting_source` `read_profile` `check_history` `search_postings` `read_policy` `save_artifact` `save_assessment` `note_decision` `send_email` |
| `memory=["AGENTS.md"]` | 사용자 성향·말하는 기준·안전 규칙을 매 실행마다 로드 |
| `skills=["./skills/"]` | `eligibility-audit`(자격 대조 절차), `application-pack`(초안 작성 절차) |
| `permissions` | `.env`·`*secret*`·`*key*` 읽기 금지, `/data/runs/**`만 쓰기 허용 |
| `interrupt_on` | `send_email` — 승인 전 실행 금지 |
| `checkpointer` | `SqliteSaver`. 승인 전에 멈춘 그래프를 다음 실행에서 이어서 재개 |
| 읽기 도구 | 원문·프로필·장부를 그대로 읽어 인용의 근거로 삼음(요약본 아님) |

## 4. 빠르게 보기 (API 키 없이)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m nunchi.run replay          # 저장된 결정 21건 요약
python -m nunchi.evaluate            # 정답셋 대조: 저장된 21건 vs 손 라벨 (LLM 0회)
python web/app.py                    # http://127.0.0.1:5057 대시보드
pytest -q                            # 규칙·검증·대시보드·평가 테스트 75개
```

`data/runs/`에 실제 실행 기록 21건이 들어 있습니다. 키 없이도 화면과 기록을 그대로 볼 수 있습니다.

`GET /?decision=act&q=AI`에서 판단(`act|watch|hold|silent`)과 공고명·기관 검색(대소문자 구분 없음)을 각각 또는 함께 적용할 수 있습니다. `/d/<run_key>`에서 **리포트 내보내기**를 누르면 `GET /d/<run_key>/report.md`로 마크다운 리포트를 내려받습니다.
마감 임박 필터 `due=N`(0~365일)과 정렬 `sort=due|decision|title`을 적용하고 `/export.csv`에서 같은 순서로 결과를 내려받을 수 있습니다.
CSV 링크 옆 **마감 캘린더(.ics)** 를 누르면 같은 필터·순서로 다가오는 마감마다 하루 종일 일정 하나씩을 담은 iCalendar 파일(`GET /export.ics`)을 내려받습니다. 침묵으로 처리된 기록과 이미 지난 마감은 빠지고, 마감 연장이 감지된 건은 바뀐 날짜를 쓰며, 각 일정에는 하루 전 알림이 붙습니다. 개별 기록은 `GET /d/<run_key>/calendar.ics`에서 내려받습니다.
CSV 링크 옆 **JSON 내보내기** 를 누르면 같은 필터·순서의 결과를 구조화된 JSON(`GET /export.json`)으로 내려받습니다. `exported_at`, `count`, `total`, 적용된 `filters`와 함께 기록마다 `run_id`, `decision`과 한국어 라벨, 자격, 공고명, 주최·주관·포털·URL, `deadline`(마감 연장이 감지되면 바뀐 날짜), `days_left`, `next_action`, `approval_status`, 검증된 인용 수와 전체 인용 수, `llm_calls`, `reason`이 들어갑니다.

**산출물** — [10쪽 설명서](docs/눈치_설명서_10p.pdf) · [3분 시연 영상(2:29)](docs/눈치_시연영상_3분.mp4) · [품질 게이트 점검표](docs/QA.md)

## 5. 정답셋 평가 (API 키 없이)

저장된 실행 기록 21건을 손으로 라벨링한 작은 정답셋과 대조합니다:
[`data/gold/eligibility-2026-12-11.jsonl`](data/gold/eligibility-2026-12-11.jsonl) — 실행마다 한 줄 JSON으로 기대 결정, 기대 자격(자격 판정에 이르는 건만), 막아야 하는 관문, 한 줄 사유를 적었습니다.

```bash
python -m nunchi.evaluate            # 텍스트 리포트
python -m nunchi.evaluate --json     # JSON 리포트(스크립트용)
python -m nunchi.evaluate --strict   # 100% 미만이면 종료 코드 1
python -m nunchi.run eval            # 본 CLI로 같은 검사
```

| 점검 | 저장된 기록 결과 |
| --- | --- |
| 결정(`act` · `watch` · `hold` · `silent`) | 21 / 21 |
| 자격(자격 판정에 이르는 8건) | 7 / 8 |
| 관문에서 침묵한 건의 차단 관문 | 12 / 12 |
| 모델 호출 0회로 침묵한 관문 건 | 12 / 12 |
| 공고 원문에서 확인된 인용문 | 16 / 16 |

한 건의 불일치는 일부러 그대로 둡니다. `ev-007`은 기록에서 자격이 `ineligible`로 다시 계산됐지만(실물 프로토타입 제출이 온라인 전용 제약과 충돌) 결정은 질문 1개를 위한 `hold`이고, 검토자 라벨은 `needs_check`입니다. 평가는 JSON만 읽고 모델을 부르지 않으므로 키 없이 CI와 포크에서도 돕니다.

## 6. 직접 돌리기 (API 키 필요)

```bash
export GEMINI_API_KEY=...            # 또는 OPENAI_API_KEY / ANTHROPIC_API_KEY
python -m nunchi.run batch --fresh   # 사서함 19건 재생 (약 8분)
python -m nunchi.run followup ev-007 --ask "담당자에게 문의 메일을 보내 줘"
python -m nunchi.run decide ev-007-f1 --reject --reason "내가 직접 보낼게"
```

- 모델은 `NUNCHI_PROVIDER` / `NUNCHI_MODEL`로 지정합니다. 무료 등급 한도에 부딪히면
  `NUNCHI_MODEL_POOL` 안에서 자동으로 갈아탑니다.
- **메일 발송은 로컬 아웃박스 파일로만 기록됩니다.** 실제로 외부에 메일이 나가지 않습니다
  (데모에서 실제 회사에 메일을 보내지 않기 위한 의도적 제한).

## 7. 데이터

- `data/postings.json` — **실제 공고 15건**(같은 사업의 다른 포털 게시 1건 포함). 2026-12-11 10:40( KST)에 기업마당·위비티·
  K-Startup·소상공인24에서 수집한 스냅샷이며, 각 항목에 원문 URL과 발췌 원문이 있습니다.
- `data/events/batch-2026-12-11.json` — 사서함 이벤트 19건(동일 공고의 다른 포털 게시,
  이미 신청한 건, 마감 변경, 프로필 전환 포함). `simulated: true` 표시가 붙은 1건은
  변경 감지 동작을 보여 주기 위한 시뮬레이션입니다.
- `data/profile.json` — 프로필 2종(개인 / 사업자). 이름·지역은 예제용으로 바꾼 값입니다.
- `data/gold/eligibility-2026-12-11.jsonl` — `nunchi.evaluate`가 쓰는 손 라벨 기대값 21줄.

## 8. 실행 기록 (핵심 5건 + 나머지)

| 실행 | 장면 | 결정 | 근거 |
| --- | --- | --- | --- |
| `ev-002` | 뉴테이크 AI 영상 공모전(D-25) | **act** | 자격 충족 + 관심 분야 → 체크리스트·신청서 초안·메일 초안·달력 |
| `ev-016` | 같은 공고 마감 연장 감지 | **act** | 2027-01-05 → 2027-01-12, 정정 알림 + 서류 초안 |
| `ev-017-r1-bz-128331` | 프로필 전환 후 재판정 | **act** | 개인 프로필에서는 '현장 참여'로 침묵 → 사업자 프로필에서 지원 가능 |
| `ev-004` | 희망리턴패키지(홈플러스 피해) | silent | 자격 미달 — 인용: "홈플러스…폐업한…소상공인" |
| `ev-005` | 같은 공고가 소상공인24에도 게시 | silent | 중복 병합 (`bz-128336`로 귀결) |
| `ev-007` | 레드버튼 보드게임(경험 요건) | hold | "보드게임을 만들어 본 경험이 있는" → 사용자에게 질문 1개 |
| `ev-007-f1` | "메일 보내 줘" → 승인 대기 | hold → **rejected** | `interrupt_on`으로 멈춤, 사용자가 거절 → 장부에 기록 |
| `ev-018/019` | 신청 완료 + 같은 공고 재수집 | silent | 처리 이력 |

전체 21건 · 모델 호출 92회 · 그중 12건은 모델 호출 없이 침묵.

## 9. 알려진 한계

1. **수집은 배치 재생입니다.** 실제 포털 크롤러 대신 2026-12-11 스냅샷을 이벤트로 재생합니다
   (대회 규정이 '로컬 이벤트 재생'도 인정). 크롤러를 붙이면 같은 파이프라인이 그대로 돕니다.
2. **K-Startup 요약 2건은 원문이 없습니다.** 이 경우 판정하지 않고 '확인 필요'로 남깁니다.
   이게 의도된 동작이지만, 원문을 가져오면 더 많은 건을 판정할 수 있습니다.
3. **무료 등급 모델 한도.** 모델마다 하루 요청 수 상한이 있어(경량 모델 500회, 상위 모델 20회)
   기본 모델은 `gemini-3.5-flash-lite`입니다. 판정 정확도는 상위 모델보다 낮고, 기록마다 모델명을 남겼습니다.
4. **생성 문장의 오타.** 한 사례에서 에이전트가 만든 메일 초안에 오타가 있었습니다
   (`플레이스토어` → 깨진 표기). 판정에는 영향이 없지만 초안은 사람이 확인해야 합니다.
5. **정답셋이 아직 작습니다.** `python -m nunchi.evaluate`가 저장된 21건을 손 라벨과 대조하므로 이 스냅샷의 회귀는 잡지만 벤치마크는 아닙니다. 공고 100건 이상을 라벨링해 정밀도/재현율을 재는 것이 다음 단계입니다.

## 10. 저장소 구조

```
nunchi/
  agent.py      Deep Agents 조립(서브에이전트·권한·승인·메모리)
  run.py        이벤트 실행기 + 승인/거절 CLI + 실행 기록(JSONL)
  rules.py      규칙 관문 · 인용 검증 · 판정-근거 일치 검사
  evaluate.py   정답셋 평가(결정·자격·관문·인용) — LLM 없음
  tools.py      에이전트 도구(읽기 전용 위주, 승인 대상 send_email)
  audit.py      에이전트가 판정을 남기지 않았을 때의 폴백 심사
  store.py      공고·프로필·장부·개정 관리
  models.py     데이터 스키마(Posting·Profile·Assessment·Decision)
web/            대시보드(Flask + Jinja, 화면은 기록만 읽음)
data/           실제 공고 스냅샷 · 이벤트 · 실행 기록 · 추적 로그 · 정답 라벨
docs/           10쪽 설명서(PDF) · 지원 원칙
skills/         Deep Agents 스킬 2종
tests/          규칙 엔진 · 검증 · 대시보드 · 평가 테스트
```

## 11. 라이선스·출처

- 코드: MIT
- 공고 데이터: 각 포털(기업마당·위비티·K-Startup·소상공인24)의 공개 공고를 2026-12-11에
  발췌 수집. 원문 권리는 각 기관에 있습니다. 판정에는 저장된 스냅샷만 사용합니다.
- 폰트: Pretendard (SIL Open Font License)

## 12. Railway 배포

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/nunchi-agent?utm_medium=integration&utm_source=button&utm_campaign=nunchi-agent)

Railway 템플릿은 Flask 대시보드와 저장된 실행 기록 21건을 함께 배포합니다. 키 없이 바로 볼 수 있고, 새 에이전트 배치를 돌릴 때만 `GEMINI_API_KEY`(또는 `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`)를 넣으면 됩니다. 자세한 절차: [docs/RAILWAY.md](docs/RAILWAY.md)

---

⭐ 눈치가 도움이 되었다면 **[저장소에 별을 눌러 주세요](https://github.com/lsszz2100/nunchi-agent/stargazers)** — 다른 사람이 찾는 데 도움이 됩니다. 버그와 아이디어는 [Issues](https://github.com/lsszz2100/nunchi-agent/issues)로 남겨 주세요.
