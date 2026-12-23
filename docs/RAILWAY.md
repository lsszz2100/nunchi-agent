# Railway에 Nunchi Agent 배포하기

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/nunchi-agent?utm_medium=integration&utm_source=button&utm_campaign=nunchi-agent)

Nunchi Agent(눈치)는 Flask 대시보드(`web/app.py`)와 저장된 실행 기록 21건(`data/runs/`)을 함께 담은 템플릿으로 Railway에 한 번에 배포할 수 있습니다. API 키 없이도 대시보드와 기록을 바로 볼 수 있습니다.

## 1. 원클릭 배포

1. 위 **Deploy on Railway** 버튼을 누르거나 <https://railway.com/deploy/nunchi-agent> 를 엽니다.
2. 템플릿에 들어 있는 `nunchi-agent` 서비스를 확인합니다.
   - 소스: <https://github.com/lsszz2100/nunchi-agent>
   - HTTP 포트: `5057` (`PORT` 변수와 HTTP 프록시 대상 포트가 같습니다)
   - 시작 명령: `flask --app web.app run --host 0.0.0.0 --port $PORT`
   - 헬스체크 경로: `/`
3. (선택) 모델 API 키를 입력합니다. 비워 두면 저장된 기록만 보는 읽기 전용 대시보드로 동작합니다.
4. **Deploy** 를 누르고 서비스가 `Online` 이 되면 공개 도메인(예: `https://<service>.up.railway.app`)을 엽니다.

## 2. 환경 변수

| 변수 | 필수 | 설명 |
| --- | --- | --- |
| `PORT` | 미리 설정됨 (`5057`) | Flask 대시보드가 듣는 포트. HTTP 프록시 포트와 같아야 합니다. |
| `GEMINI_API_KEY` | 선택 | Google Gemini API 키(<https://aistudio.google.com/apikey>). 새 에이전트 배치 실행(`python -m nunchi.run batch`)에 필요합니다. |
| `OPENAI_API_KEY` | 선택 | 위 키 대신 쓸 수 있는 OpenAI API 키(<https://platform.openai.com/api-keys>). |
| `ANTHROPIC_API_KEY` | 선택 | 위 키 대신 쓸 수 있는 Anthropic API 키(<https://console.anthropic.com/settings/keys>). |
| `NUNCHI_PROVIDER` | 선택 | `gemini`(기본) / `openai` / `anthropic` |
| `NUNCHI_MODEL` | 선택 | 사용할 모델 이름(예: `gemini-3.5-flash-lite`) |

모델 키는 선택 항목입니다. 대시보드(`/`, `/d/<run_key>`, `/trace/<run_key>`, `/posting/<id>`, `/d/<run_key>/report.md`)는 키 없이 저장된 기록으로 동작합니다.

## 3. 직접 확인하기

배포가 끝나면 아래 경로를 확인하세요.

```bash
BASE=https://<service>.up.railway.app
curl -s -o /dev/null -w '%{http_code}\n' $BASE/            # 200
curl -s -o /dev/null -w '%{http_code}\n' $BASE/d/ev-002     # 200
curl -s $BASE/d/ev-002/report.md | head                     # Markdown 리포트
```

## 4. 로컬에서 먼저 실행해 보기

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python web/app.py          # http://127.0.0.1:5057
```

## 5. 템플릿 요약

- 템플릿 URL: <https://railway.com/deploy/nunchi-agent>
- 템플릿 편집: <https://railway.com/workspace/templates/a1e8bfb0-1f9d-426b-ba1c-32fa07f48f1d>
- 아이콘: `docs/img/nunchi-icon.svg` (1:1, 투명 배경)
- 라이선스: MIT — 저장소의 [LICENSE](../LICENSE) 참고
