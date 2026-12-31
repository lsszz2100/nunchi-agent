# Nunchi（눈치）— 補助金・コンテストの応募資格アシスタント

[English](README.md) · [한국어](README.ko.md) · **日本語** · [简体中文](README.zh.md)

> 聞かれなくても気づき、話すべきときだけ話し、次の一手まで用意しておく個人エージェント。

**2026 LangChain Personal Agent Hackathon 出品作** · LangChain `deepagents` ベース

[![CI](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-3776ab.svg)](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml)
[![GitHub stars](https://img.shields.io/github/stars/lsszz2100/nunchi-agent?style=social)](https://github.com/lsszz2100/nunchi-agent/stargazers)

---

## 1. 何をなくすか

個人事業主やフリーランスは、週に数十件の補助金・コンテストの公募に直面します。そのうち実際に応募できるのは数件だけなのに、**読んで、資格を確かめて、締め切りを確認する**という作業が毎回くり返されます。Nunchi はそのループをなくします。

| 使う前（1週間） | Nunchi を使ったあと |
| --- | --- |
| 公募を20件開いて要件を読む（約90分） | 受信箱に届いた時点でエージェントが先に読む |
| 締め切りを別に書き留める | 締め切りが2週間以内ならカレンダー案まで作る |
| 対象外の公募に時間を使う | 資格不足・締切・重複は**静かに記録だけ**残す |
| 応募書類をゼロから書く | チェックリストと下書きが先に用意されている（30分直せば提出できる） |
| 問い合わせメールを送るか迷う | 下書きを用意し、**承認されてからだけ**送る |

想定ユーザー（サンプルプロフィール）：AI・プログラミング講師をしながら、ひとりでコンテンツ制作もする人。平日の夜と週末に数時間だけ使え、参加費がかかる公募や常駐が必要な公募には応募しない。

## 2. 基本原則

1. **新しい事実がなければ黙っている。** 締め切り経過・重複掲載・応募済み・資格不足の公募は、モデルを呼ばずに記録だけ残します（全21件のうち12件はモデル呼び出し0回で沈黙）。
2. **話すときは根拠を添える。** すべての資格判定には公募原文からの引用が付き、その引用が本当に原文にあるかをサーバーが再照合します。照合に失敗すれば判定は「要確認」に下がります。
3. **外に出る行動は承認のあとで。** メール送信は `interrupt_on` で止まります。ユーザーが断れば送信されず、その決定は台帳に残って二度と勧めません。

## 3. Deep Agents の使い方

ハーネスは `create_deep_agent` で組み、判断を **ルール → エージェント → 事後検証** の3段に分けています。

```
受信箱イベント
   │
   ├─ ① ルールゲート（LLM 0回）          nunchi/rules.py  prefilter()
   │    締切 · 重複 · 処理履歴 · 地域 · 参加費 · 現地参加 · 原文の有無
   │    → どれかで落ちればここで終了。モデルは呼ばない。
   │
   ├─ ② Deep Agents（create_deep_agent）
   │    メインエージェント : 読み取りツールで原文確認 → サブエージェントへ委譲 → 成果物を保存
   │    資格審査担当       : 原文引用付きの資格判定 JSON（axis/quote/satisfied）
   │    書類準備担当       : チェックリスト · 応募書類下書き · メール下書き
   │    memory(AGENTS.md) · skills(2) · permissions · interrupt_on · checkpointer
   │
   ├─ ③ 事後検証（LLM 0回）              nunchi/rules.py  verify_requirements()
   │    引用が原文にあるか · 判定と要件結果が一致するかを再計算
   │
   └─ 決定 = エージェントの判断（ルール・検証と衝突すれば安全な側へ補正）
        act（準備）· watch（観察）· hold（確認）· silent（沈黙）+ 成果物 + 承認
```

| Deep Agents の機能 | この作品での使われ方 |
| --- | --- |
| `create_deep_agent` | ハーネス全体。メインエージェントが1件の受信箱イベントを最後まで処理 |
| `subagents` | `eligibility_auditor`（資格判定）、`application_preparer`（書類下書き） |
| `tools` | `read_posting` `read_posting_source` `read_profile` `check_history` `search_postings` `read_policy` `save_artifact` `save_assessment` `note_decision` `send_email` |
| `memory=["AGENTS.md"]` | ユーザーの好み・話す基準・安全ルールを実行ごとに読み込み |
| `skills=["./skills/"]` | `eligibility-audit`（資格照合手順）、`application-pack`（下書き作成手順） |
| `permissions` | `.env`・`*secret*`・`*key*` の読み取り禁止、書き込みは `/data/runs/**` のみ |
| `interrupt_on` | `send_email` — 承認前に実行不可 |
| `checkpointer` | `SqliteSaver`。承認前に止まったグラフを次の実行で再開 |
| 読み取りツール | 原文・プロフィール・台帳をそのまま読んで引用の根拠にする（要約ではない） |

## 4. すぐ見る（APIキー不要）

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m nunchi.run replay          # 保存された決定21件の要約
python -m nunchi.evaluate            # 正解セット照合：保存21件 vs 手ラベル（LLM 0回）
python web/app.py                    # http://127.0.0.1:5057 ダッシュボード
pytest -q                            # ルール・検証・ダッシュボード・評価のテスト75件
```

`data/runs/` に実際の実行記録21件が入っています。キーなしでも画面と記録をそのまま見られます。

`GET /?decision=act&q=AI` で判定（`act|watch|hold|silent`）と公募名・機関の検索（大文字小文字を区別しない）を単独または組み合わせて絞り込めます。`/d/<run_key>` の **리포트 내보내기** を押すと `GET /d/<run_key>/report.md` から Markdown レポートをダウンロードできます。
締切までの日数 `due=N`（0〜365日）で絞り込み、`sort=due|decision|title` で並べ替えた結果を、その順序で `/export.csv` からダウンロードできます。
CSV リンクの隣の **마감 캘린더(.ics)** を押すと、同じフィルター・順序で、これから迎える締切ごとに終日予定1件ずつを収めた iCalendar ファイル（`GET /export.ics`）をダウンロードできます。沈黙として処理された記録と過ぎた締切は除かれ、締切延長が検出された件は変更後の日付を使い、各予定には前日リマインダーが付きます。個別の記録は `GET /d/<run_key>/calendar.ics` からダウンロードします。
CSV リンクの隣の **JSON 내보내기** を押すと、同じフィルター・順序の結果を構造化 JSON（`GET /export.json`）でダウンロードできます。`exported_at`・`count`・`total`・適用した `filters` と、記録ごとの `run_id`、`decision` と韓国語ラベル、資格、公告名、主催・主管・ポータル・URL、`deadline`（延長が検出された場合は変更後の日付）、`days_left`、`next_action`、`approval_status`、検証済み引用数と全引用数、`llm_calls`、`reason` が入ります。

**成果物** — [10ページ説明書](docs/눈치_설명서_10p.pdf) · [3分デモ映像（2:29）](docs/눈치_시연영상_3분.mp4) · [品質ゲート点検表](docs/QA.md)

## 5. 正解セット評価（APIキー不要）

保存された実行記録21件を、手作業でラベル付けした小さな正解セットと照合します：
[`data/gold/eligibility-2026-12-11.jsonl`](data/gold/eligibility-2026-12-11.jsonl) — 実行ごとに1行の JSON で、期待される決定、期待される資格（資格判定まで進む記録のみ）、止まるべきゲート、1行の理由を記します。

```bash
python -m nunchi.evaluate            # テキストレポート
python -m nunchi.evaluate --json     # JSON レポート（スクリプト向け）
python -m nunchi.evaluate --strict   # 100% 未満があれば終了コード 1
python -m nunchi.run eval            # メイン CLI から同じ検査
```

| 検査 | 保存記録での結果 |
| --- | --- |
| 決定（`act` · `watch` · `hold` · `silent`） | 21 / 21 |
| 資格（資格判定まで進む8件） | 7 / 8 |
| ゲートで沈黙した記録の遮断ゲート | 12 / 12 |
| モデル呼び出し0回で沈黙したゲート記録 | 12 / 12 |
| 公募原文で確認された引用文 | 16 / 16 |

1件の不一致はあえてそのままにしています。`ev-007` は記録上、資格が `ineligible` に再計算され（実物プロトタイプ提出がオンラインのみの制約と衝突）、決定は質問1つのための `hold` のまま、レビュアーのラベルは `needs_check` です。評価は JSON を読むだけでモデルを呼ばないので、キーなしの CI やフォークでも動きます。

## 6. 自分で動かす（APIキー必要）

```bash
export GEMINI_API_KEY=...            # または OPENAI_API_KEY / ANTHROPIC_API_KEY
python -m nunchi.run batch --fresh   # 受信箱イベント19件を再生（約8分）
python -m nunchi.run followup ev-007 --ask "担当者に問い合わせメールを送って"
python -m nunchi.run decide ev-007-f1 --reject --reason "自分で送る"
```

- モデルは `NUNCHI_PROVIDER` / `NUNCHI_MODEL` で指定します。無料枠の上限に当たると `NUNCHI_MODEL_POOL` の中で自動的に切り替わります。
- **メール送信はローカルのアウトボックスファイルに記録されるだけです。** 実際に外部へ出ることはありません（デモで実在の企業にメールを送らないための意図的な制限）。

## 7. データ

- `data/postings.json` — **実在の公募15件**（同じ事業の別ポータル掲載1件を含む）。2026-12-11 10:40 KST に 기업마당・위비티・K-Startup・소상공인24 から収集したスナップショットで、各項目に原文 URL と抜粋があります。
- `data/events/batch-2026-12-11.json` — 受信箱イベント19件（同一公募の別ポータル掲載、応募済みの件、締め切り変更、プロフィール切り替えを含む）。`simulated: true` が付いた1件は変更検知の挙動を見せるためのシミュレーションです。
- `data/profile.json` — プロフィール2種（個人 / 事業者）。名前・地域はサンプル用の値です。
- `data/gold/eligibility-2026-12-11.jsonl` — `nunchi.evaluate` が使う手ラベルの期待値21行。

## 8. 実行記録（主要5件と残り）

| 実行 | 場面 | 決定 | 根拠 |
| --- | --- | --- | --- |
| `ev-002` | ニューテイク AI 映像コンテスト（D-25） | **act** | 要件と興味分野に合致 → チェックリスト・応募下書き・メール下書き・カレンダー |
| `ev-016` | 同じ公募の締め切り延長を検知 | **act** | 2027-01-05 → 2027-01-12、訂正通知と書類下書き |
| `ev-017-r1-bz-128331` | プロフィール切り替え後の再判定 | **act** | 個人プロフィールでは「現地参加」で沈黙 → 事業者プロフィールで応募可能 |
| `ev-004` | 希望リターンパッケージ（ホームプラス被害） | silent | 資格不足 — 引用：「ホームプラス…廃業した…小商工人」 |
| `ev-005` | 同じ公募がソサンゴンイン24にも掲載 | silent | 重複として統合（`bz-128336` に集約） |
| `ev-007` | レッドボタン ボードゲーム（経験要件） | hold | 「ボードゲームを作った経験のある」→ ユーザーへの質問1つ |
| `ev-007-f1` | 「メールを送って」→ 承認待ち | hold → **rejected** | `interrupt_on` で停止、ユーザーが拒否 → 台帳に記録 |
| `ev-018/019` | 応募完了、同じ公募を再収集 | silent | 処理履歴 |

全21件 · モデル呼び出し92回 · そのうち12件はモデル呼び出しなしで沈黙。

## 9. 既知の限界

1. **収集はバッチ再生です。** 実際のポータルクローラーの代わりに、2026-12-11 のスナップショットをイベントとして再生します（コンテスト規定もローカルイベント再生を認めています）。クローラーを付ければ同じパイプラインがそのまま動きます。
2. **K-Startup の要約2件は原文がありません。** この場合は判定せず「要確認」として残します。意図した動作ですが、原文を取得すればさらに多くの件を判定できます。
3. **無料枠モデルの上限。** モデルごとに1日のリクエスト上限が異なるため（軽量モデル500回、上位モデル20回）、既定モデルは `gemini-3.5-flash-lite` です。判定精度は上位モデルより低く、記録ごとにモデル名を残しています。
4. **生成文の誤字。** 1件でエージェントが作ったメール下書きに誤字がありました（`플레이스토어` の崩れ）。判定には影響しませんが、下書きは人が確認する必要があります。
5. **正解セットはまだ小さい。** `python -m nunchi.evaluate` は保存21件を手ラベルと照合するので、このスナップショットの回帰は捕まえますがベンチマークではありません。公募100件以上をラベル付けして精度・再現率を測ることが次の段階です。

## 10. リポジトリ構成

```
nunchi/
  agent.py      Deep Agents の組み立て（サブエージェント・権限・承認・メモリ）
  run.py        イベント実行器 + 承認/拒否 CLI + 実行記録（JSONL）
  rules.py      ルールゲート · 引用検証 · 判定-根拠の一致検査
  evaluate.py   正解セット評価（決定・資格・ゲート・引用）— LLM なし
  tools.py      エージェントツール（読み取り中心、承認対象の send_email）
  audit.py      エージェントが判定を残さなかったときのフォールバック審査
  store.py      公募・プロフィール・台帳・改訂の管理
  models.py     データスキーマ（Posting · Profile · Assessment · Decision）
web/            ダッシュボード（Flask + Jinja、画面は記録を読むだけ）
data/           実在の公募スナップショット · イベント · 実行記録 · 追跡ログ · 正解ラベル
docs/           10ページ説明書（PDF）· 応募原則
skills/         Deep Agents スキル2種
tests/          ルールエンジン · 検証 · ダッシュボード · 評価のテスト
```

## 11. ライセンス・出典

- コード：MIT
- 公募データ：各ポータル（기업마당・위비티・K-Startup・소상공인24）の公開公募を 2026-12-11 に抜粋収集。原文の権利は各機関に帰属します。判定には保存済みスナップショットのみを使います。
- フォント：Pretendard（SIL Open Font License）

## 12. Railway へのデプロイ

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/nunchi-agent?utm_medium=integration&utm_source=button&utm_campaign=nunchi-agent)

Railway テンプレートは Flask ダッシュボードと保存済み実行記録21件を一緒に配信します。キーなしで閲覧でき、新しいエージェントのバッチを回すときだけ `GEMINI_API_KEY`（または `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`）を入れればよいです。詳しい手順：[docs/RAILWAY.md](docs/RAILWAY.md)。

---

⭐ Nunchi が役に立ったら **[リポジトリにスターを付けてください](https://github.com/lsszz2100/nunchi-agent/stargazers)**。他の人が見つけやすくなります。バグやアイデアは [Issues](https://github.com/lsszz2100/nunchi-agent/issues) へ。
