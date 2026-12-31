# Nunchi（눈치）— 补助金与竞赛申请资格助理

[English](README.md) · [한국어](README.ko.md) · [日本語](README.ja.md) · **简体中文**

> 一个不用开口就能察觉、只在该说话时说话、并把下一步准备好的个人智能体。

**2026 LangChain Personal Agent Hackathon 参赛作品** · 基于 LangChain `deepagents`

[![CI](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-3776ab.svg)](https://github.com/lsszz2100/nunchi-agent/actions/workflows/ci.yml)
[![GitHub stars](https://img.shields.io/github/stars/lsszz2100/nunchi-agent?style=social)](https://github.com/lsszz2100/nunchi-agent/stargazers)

---

## 1. 它省掉了什么

个体经营者或自由职业者每周都会遇到几十条补助金与竞赛公告。其中真正能申请的只有几条，但**读公告、核对资格、确认截止日期**这件事每次都要重复。Nunchi 消掉了这个循环。

| 使用前（一周） | 使用 Nunchi 后 |
| --- | --- |
| 打开 20 条公告逐条阅读资格要求（约 90 分钟） | 公告一进邮箱，智能体先读 |
| 把截止日期另外记下来 | 截止日期在两周内就直接起草日历条目 |
| 把时间花在不符合条件的公告上 | 不符合、已截止、重复的**只记录不打扰** |
| 从零开始写申请材料 | 清单和草稿已经备好（修改 30 分钟即可提交） |
| 纠结要不要发咨询邮件 | 先备好草稿，**只有批准后才发** |

目标用户（示例档案）：同时做 AI/编程讲师和单人内容创作的人。只有工作日晚上和周末几个小时，不申请收费的活动，也不申请需要常驻的活动。

## 2. 核心原则

1. **没有新事实就保持安静。** 已过截止、重复发布、已申请、不符合资格的公告，连模型都不调用，只做记录（21 条中有 12 条零次模型调用就沉默）。
2. **开口时一定带证据。** 每个资格判断都附公告原文的引用，服务器会再次核对引用是否真的出现在原文里。核对失败时，判断降为"需要确认"。
3. **对外动作必须先批准。** 发送邮件在 `interrupt_on` 处停下。用户拒绝就不发送，并且这个决定记入台账，之后不会再推荐。

## 3. Deep Agents 是怎么用的

用 `create_deep_agent` 搭起整套 harness，把判断分成三段：**规则 → 智能体 → 事后校验**。

```
邮箱事件
   │
   ├─ ① 规则闸门（0 次 LLM 调用）        nunchi/rules.py  prefilter()
   │    截止 · 重复 · 处理记录 · 地区 · 报名费 · 现场参加 · 是否有原文
   │    → 任一项不通过就在这里结束，不调用模型。
   │
   ├─ ② Deep Agents（create_deep_agent）
   │    主智能体     : 用只读工具核对原文 → 委派给子智能体 → 保存产物
   │    资格审核员   : 带原文引用的资格判断 JSON（axis/quote/satisfied）
   │    材料准备员   : 清单 · 申请书草稿 · 邮件草稿
   │    memory(AGENTS.md) · skills(2) · permissions · interrupt_on · checkpointer
   │
   ├─ ③ 事后校验（0 次 LLM 调用）        nunchi/rules.py  verify_requirements()
   │    再次确认引用在原文中、判断与逐项要求结果一致
   │
   └─ 决定 = 智能体判断（与规则/校验冲突时向安全一侧修正）
        act（准备）· watch（观察）· hold（确认）· silent（沉默）+ 产物 + 审批
```

| Deep Agents 功能 | 在本作品中的用法 |
| --- | --- |
| `create_deep_agent` | 整套 harness。主智能体把一条邮箱事件处理到底 |
| `subagents` | `eligibility_auditor`（资格判断）、`application_preparer`（材料草稿） |
| `tools` | `read_posting` `read_posting_source` `read_profile` `check_history` `search_postings` `read_policy` `save_artifact` `save_assessment` `note_decision` `send_email` |
| `memory=["AGENTS.md"]` | 每次运行都加载用户的偏好、开口标准和安全规则 |
| `skills=["./skills/"]` | `eligibility-audit`（资格比对流程）、`application-pack`（草稿撰写流程） |
| `permissions` | 禁止读取 `.env`、`*secret*`、`*key*`；只允许写入 `/data/runs/**` |
| `interrupt_on` | `send_email` — 批准前不能执行 |
| `checkpointer` | `SqliteSaver`。在批准前停下的图会在下一次运行中继续 |
| 只读工具 | 直接读取原文、档案和台账作为引用依据（不是摘要） |

## 4. 快速查看（不需要 API key）

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m nunchi.run replay          # 已保存 21 条决定的摘要
python -m nunchi.evaluate            # 答案集对照：21 条存储记录 vs 人工标签（0 次 LLM 调用）
python web/app.py                    # http://127.0.0.1:5057 仪表盘
pytest -q                            # 规则、校验、仪表盘与评估测试 75 个
```

`data/runs/` 里是 21 条真实运行记录。没有 key 也能直接查看页面和记录。

在 `GET /?decision=act&q=AI` 可以按决定（`act|watch|hold|silent`）和/或公告名称、机构搜索（不区分大小写）筛选，也可以组合使用。在 `/d/<run_key>` 点击 **리포트 내보내기**，即可从 `GET /d/<run_key>/report.md` 下载 Markdown 报告。
用 `due=N`（0 至 365 天）筛选即将截止的公告，用 `sort=due|decision|title` 排序，再从 `/export.csv` 按当前顺序导出筛选结果。
点击 CSV 链接旁的 **마감 캘린더(.ics)**，即可按相同筛选与顺序下载 iCalendar 文件（`GET /export.ics`）：每个即将到来的截止日期生成一个全天日程。静默处理的记录和已过期的截止日期会被跳过，检测到截止延期的记录使用更改后的日期，每个日程带提前一天的提醒。单条记录可从 `GET /d/<run_key>/calendar.ics` 下载。
点击 CSV 链接旁的 **JSON 내보내기**，可按相同的筛选与顺序下载结构化 JSON（`GET /export.json`）：包含 `exported_at`、`count`、`total`、当前 `filters`，以及每条记录的 `run_id`、`decision` 及其韩文标签、资格、公告名、主办/主管/门户/URL、`deadline`（检测到延期时使用更改后的日期）、`days_left`、`next_action`、`approval_status`、已验证引用数与引用总数、`llm_calls` 和 `reason`。

**产物** — [10 页说明书](docs/눈치_설명서_10p.pdf) · [3 分钟演示视频（2:29）](docs/눈치_시연영상_3분.mp4) · [质量闸门检查表](docs/QA.md)

## 5. 答案集评估（不需要 API key）

把保存的 21 条运行记录与一份人工标注的小型答案集对照：
[`data/gold/eligibility-2026-12-11.jsonl`](data/gold/eligibility-2026-12-11.jsonl) — 每条运行一行 JSON，写明期望的决定、期望的资格（仅限进入资格判断的记录）、应拦截的闸门，以及一行理由。

```bash
python -m nunchi.evaluate            # 文本报告
python -m nunchi.evaluate --json     # JSON 报告（供脚本使用）
python -m nunchi.evaluate --strict   # 有任何一项低于 100% 时以退出码 1 结束
python -m nunchi.run eval            # 通过主 CLI 执行同一检查
```

| 检查项 | 存储记录上的结果 |
| --- | --- |
| 决定（`act` · `watch` · `hold` · `silent`） | 21 / 21 |
| 资格（进入资格判断的 8 条） | 7 / 8 |
| 在闸门处沉默记录的拦截闸门 | 12 / 12 |
| 零次模型调用就沉默的闸门记录 | 12 / 12 |
| 在公告原文中核对到的引用 | 16 / 16 |

唯一的一处分歧是故意保留的：`ev-007` 的记录把资格重新计算为 `ineligible`（实物原型提交与"只在线"偏好冲突），但决定仍是为了问一个问题的 `hold`，评审标签为 `needs_check`。评估只读 JSON、不调用模型，所以没有 key 也能在 CI 和 fork 里运行。

## 6. 自己运行（需要 API key）

```bash
export GEMINI_API_KEY=...            # 或 OPENAI_API_KEY / ANTHROPIC_API_KEY
python -m nunchi.run batch --fresh   # 回放 19 条邮箱事件（约 8 分钟）
python -m nunchi.run followup ev-007 --ask "给负责人发一封咨询邮件"
python -m nunchi.run decide ev-007-f1 --reject --reason "我自己发"
```

- 模型通过 `NUNCHI_PROVIDER` / `NUNCHI_MODEL` 指定。碰到免费额度上限时会在 `NUNCHI_MODEL_POOL` 中自动切换。
- **邮件只写入本地 outbox 文件。** 不会真的发到外部（这是为了让演示不会给真实公司发信的刻意限制）。

## 7. 数据

- `data/postings.json` — **15 条真实公告**（含同一条项目的另一门户发布 1 条）。2026-12-11 10:40 KST 从 기업마당、위비티、K-Startup、소상공인24 采集的快照，每条都带原文 URL 和摘录。
- `data/events/batch-2026-12-11.json` — 19 条邮箱事件（含同一条公告的另一门户发布、已申请记录、截止时间变更、档案切换）。标有 `simulated: true` 的 1 条是用于展示变更检测的模拟事件。
- `data/profile.json` — 两种档案（个人 / 企业）。姓名和地区是示例值。
- `data/gold/eligibility-2026-12-11.jsonl` — `nunchi.evaluate` 使用的人工标注期望值 21 行。

## 8. 运行记录（5 个关键案例与其余）

| 运行 | 场景 | 决定 | 依据 |
| --- | --- | --- | --- |
| `ev-002` | New Take AI 影像竞赛（D-25） | **act** | 符合要求与兴趣领域 → 清单、申请草稿、邮件草稿、日历 |
| `ev-016` | 检测到同一公告的截止时间延长 | **act** | 2027-01-05 → 2027-01-12，更正通知与材料草稿 |
| `ev-017-r1-bz-128331` | 切换档案后重新判断 | **act** | 个人档案下因"需现场参加"而沉默 → 企业档案下可申请 |
| `ev-004` | 希望回归套餐（Homeplus 受损） | silent | 不符合资格 — 引用："홈플러스…폐업한…소상공인" |
| `ev-005` | 同一公告也发布在 소상공인24 | silent | 作为重复合并（归到 `bz-128336`） |
| `ev-007` | Red Button 桌游（经验要求） | hold | "有制作过桌游的经验" → 向用户提 1 个问题 |
| `ev-007-f1` | "把邮件发出去" → 等待批准 | hold → **rejected** | 在 `interrupt_on` 停下，用户拒绝 → 记入台账 |
| `ev-018/019` | 申请完成、再次采集同一公告 | silent | 处理记录 |

共 21 条 · 92 次模型调用 · 其中 12 条零模型调用就沉默。

## 9. 已知局限

1. **采集是批量回放。** 不用真实门户爬虫，而是把 2026-12-11 的快照作为事件回放（竞赛规则也接受本地事件回放）。接上爬虫后同一条流水线照常运行。
2. **K-Startup 的两条摘要没有原文。** 这种情况不下判断，留作"需要确认"。这是有意为之的行为，但拿到原文就能判断更多条目。
3. **免费档模型上限。** 各模型每日请求上限不同（轻量模型 500 次、顶级模型 20 次），所以默认模型是 `gemini-3.5-flash-lite`。其准确率低于顶级模型，每条记录都写明所用模型。
4. **生成文本的错字。** 有 1 例智能体写的邮件草稿出现错字（`플레이스토어` 被写坏）。不影响判断，但草稿仍需人工过目。
5. **答案集还很小。** `python -m nunchi.evaluate` 用人工标签对照 21 条存储记录，能抓住这份快照上的回归，但不是基准测试。标注 100 条以上公告并计算精确率与召回率仍是下一步。

## 10. 仓库结构

```
nunchi/
  agent.py      Deep Agents 组装（子智能体、权限、审批、记忆）
  run.py        事件执行器 + 批准/拒绝 CLI + 运行记录（JSONL）
  rules.py      规则闸门 · 引用校验 · 判断与依据一致性检查
  evaluate.py   答案集评估（决定、资格、闸门、引用）— 不调用 LLM
  tools.py      智能体工具（以只读为主，send_email 需审批）
  audit.py      智能体未留下判断时的兜底审核
  store.py      公告、档案、台账、修订管理
  models.py     数据模型（Posting · Profile · Assessment · Decision）
web/            仪表盘（Flask + Jinja，页面只读记录）
data/           真实公告快照 · 事件 · 运行记录 · 追踪日志 · 答案标签
docs/           10 页说明书（PDF）· 申请原则
skills/         2 个 Deep Agents 技能
tests/          规则引擎、校验、仪表盘与评估测试
```

## 11. 许可与来源

- 代码：MIT
- 公告数据：2026-12-11 摘自各门户（기업마당、위비티、K-Startup、소상공인24）的公开公告。原文权利归各机构所有。判断只使用已保存的快照。
- 字体：Pretendard（SIL Open Font License）

## 12. 部署到 Railway

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/deploy/nunchi-agent?utm_medium=integration&utm_source=button&utm_campaign=nunchi-agent)

Railway 模板会把 Flask 仪表盘和 21 条存储运行记录一起部署。不用 key 就能浏览，只有要运行新的智能体批次时才需要填入 `GEMINI_API_KEY`（或 `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`）。详细步骤：[docs/RAILWAY.md](docs/RAILWAY.md)。

---

⭐ 如果 Nunchi 对你有用，请 **[给仓库点个 Star](https://github.com/lsszz2100/nunchi-agent/stargazers)**，帮助更多人发现它。问题和建议欢迎提到 [Issues](https://github.com/lsszz2100/nunchi-agent/issues)。
