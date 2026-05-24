# Demand Grill 🔥

> 把业务方那句"我想加个签到换积分功能"，变成一份能直接评审的 MRD。

**当前阶段：v0.1 探索期 spike** — 用最小代价验证"AI 对话能否产出比业务方自己写更好的 MRD 初稿"。

完整架构与演进路线见 [`ARCHITECTURE.md`](./ARCHITECTURE.md)。

---

## 一分钟看懂它在做什么

```
你：              我们想在 App 里加个签到换积分功能。
AI 访谈者：       好的。这个功能是想提升 DAU，还是消化现有的积分池？
你：              想提升 DAU，目前是 12 万，希望做到 15 万。
AI 访谈者：       明白了。除了"每日签到给积分"，还有想法吗？比如连签奖励、邀请奖励？
你：              加个连签 7 天送大额积分。
AI 访谈者：       OK，连签奖励的优先级是 P0 吗？
                                                       ┌─────────────────────────┐
                                                       │ 与此同时，右栏 MRD 草稿  │
                                                       │ 实时长出来：            │
                                                       │  · 业务背景             │
                                                       │  · 业务目标 (DAU 12→15) │
                                                       │  · 关键功能             │
                                                       │     - 每日签到换积分    │
                                                       │     - 连签 7 天送大额   │
                                                       └─────────────────────────┘
```

你可以在右栏**直接修改文档**。每一处修改都会被记录为 `(AI 版本, 你的版本)` 的 Edit Diff，
这是 AI 后续优化的强化学习数据 —— 也是这个产品的核心资产。

---

## 历史 MRD 与会话归档

每跑完一轮对话，系统都会把这次的产出物自动写到 `data/sessions/<session_id>/` 下：

| 文件 | 内容 |
|---|---|
| `meta.json` | 标题、阶段、是否完成、创建/更新时间、KA 数、对话轮数 |
| `mrd.md`    | 最新 Markdown 草稿 |
| `mrd.json`  | 最新结构化 State 全量（含对话历史、user_edits） |
| `mrd.html`  | 最新自包含 HTML（带暗色模式 CSS） |

**侧栏的 "📚 历史 MRD"** 列出所有目录，按更新时间倒序：
- 点击标题 → 切换到那份 MRD（chat 历史 + 文档全部恢复）
- 点击 🗑 → 删除整个目录（不可撤销）
- 点击 ✅ 标记 → 表示该会话状态机已走到 `completed`

**导出时四种格式：**
- `.md` / `.json` / `.html` — 单文件，分别贴 Confluence / 接系统 / 邮件分享
- `.zip` — 整份会话目录的归档（meta + 三种产出物），传给同事或归档备份

---

## 快速启动（本地）

### 1. 装依赖

需要 Python 3.10+。

```bash
cd demand-grill
python -m venv .venv
source .venv/bin/activate         # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
```

打开 `.env`，至少填入 DeepSeek API key（默认 Provider）：

```env
DEEPSEEK_API_KEY=sk-...
INTERVIEWER_MODEL=deepseek-v4-pro
EXTRACTOR_MODEL=deepseek-v4-pro
```

> 申请 DeepSeek API key：<https://platform.deepseek.com/api_keys>
> API 文档：<https://api-docs.deepseek.com/zh-cn/>
>
> DeepSeek API 与 OpenAI SDK 协议兼容，我们通过 `langchain-openai` 的
> `ChatOpenAI` 配合 `base_url=https://api.deepseek.com` 直连，无需额外 SDK。
> v4 系列的思考模式（`thinking.type=enabled` + `reasoning_effort`）已按
> ADR-002 自动按角色启用：Interviewer 开思考、Extractor 关思考。

如果你想用 OpenAI / Anthropic 替代 DeepSeek，把对应的 `*_PROVIDER` 改成
`openai` 或 `anthropic`，并填入对应的 `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`。

强烈建议同时配置 LangSmith（调试多 Agent 系统救命）：

```env
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=lsv2_...
LANGCHAIN_PROJECT=demand-grill-v0.1
```

### 3. 跑起来

```bash
streamlit run app.py
```

浏览器自动打开 `http://localhost:8501`。

---

## 项目结构

```
demand-grill/
├── ARCHITECTURE.md          # 架构方案 + 演进路线 + ADR
├── README.md                # 你正在看的这个
├── requirements.txt
├── .env.example
├── pyproject.toml
│
├── app.py                   # Streamlit 双栏 UI 入口
│
├── src/
│   ├── state.py             # MRDState：系统的灵魂（Pydantic Schema）
│   ├── llm.py               # LLM 工厂：模型路由集中点（ADR-002）
│   ├── prompts.py           # YAML Prompt 加载器（Jinja2 渲染）
│   ├── graph.py             # LangGraph 组装 + SQLite Checkpointer
│   │
│   ├── nodes/
│   │   ├── interviewer.py   # 唯一面向用户的 LLM Agent
│   │   ├── extractor.py     # 结构化抽取 Node（with_structured_output）
│   │   ├── drafter.py       # MRD 渲染 Node（Jinja2，不调 LLM）
│   │   └── rule_check.py    # Guardrails 第一层：确定性规则
│   │
│   └── persistence/
│       └── edit_diff.py     # SQLite 存 (AI版本, 用户版本) 对
│
├── prompts/
│   ├── interviewer.yaml     # Interviewer 的 system prompt
│   └── extractor.yaml       # Extractor 的 system prompt
│
├── templates/
│   └── mrd.md.j2            # 右栏 MRD Markdown 模板
│
└── data/                    # 运行时生成（已 .gitignore）
    ├── checkpoints.sqlite   # LangGraph 会话状态快照（按 thread_id 索引）
    ├── edit_diffs.sqlite    # 数据飞轮种子
    └── sessions/            # 每份 MRD 一个目录（产出物归档）
        └── <session_id>/
            ├── meta.json    # 标题/阶段/创建/更新时间/是否完成
            ├── mrd.md       # 最新 Markdown 产出物
            ├── mrd.json     # 最新结构化 State 全量
            └── mrd.html     # 最新自包含 HTML 产出物
```

> 为什么用"目录而不是大表"装 MRD：
> - 你能 `cd data/sessions/<id>/` 直接用普通工具读/diff
> - 一个会话一个文件夹 → 可以零额外代码地打成 zip 整份下载
> - 未来同步到 S3 / git / OneDrive 都没有迁移成本

---

## v0.1 架构一图流

```
                ┌──────────────────────────────────────┐
                │       Streamlit Dual-Pane UI         │
                │  (左 Chat 流式)  ·  (右 MRD 可编辑)   │
                └──────────────────┬───────────────────┘
                                   │
                                   ▼
        ┌─────────────────────────────────────────────────┐
        │                LangGraph (StateGraph)            │
        │                                                  │
        │  user msg → Extractor → RuleCheck → Drafter →    │
        │             Interviewer → END (wait for user)    │
        └────────┬─────────┬──────────┬──────────┬─────────┘
                 │         │          │          │
                 ▼         ▼          ▼          ▼
              gpt-4o-  pure-py    Jinja2      gpt-4o
              mini     (no LLM)   (no LLM)
              JSON

        ┌──────────────────┐         ┌────────────────────┐
        │ checkpoints.sqlite│        │ edit_diffs.sqlite   │
        │ (会话可恢复)      │        │ (数据飞轮种子)      │
        └──────────────────┘         └────────────────────┘
```

---

## 核心设计选择速查（详见 ARCHITECTURE.md ADR）

| 决策 | 选择 | 一句话理由 |
|---|---|---|
| 编排框架 | LangGraph | 原生支持状态机、循环、Human-in-the-loop |
| 默认 LLM | DeepSeek v4 Pro | 国内可访问、OpenAI 协议兼容、思考模式可控 |
| Agent 数量 | v0.1 只 1 个真正的 Agent | 抽取/渲染做成 Node，省 60% Token |
| 结构化输出 | `method="function_calling"` | DeepSeek/OpenAI/Anthropic 三家共集最稳 |
| RAG | 不引入 | 项目 Day 0 没有高质量语料，过早接入会污染 LLM |
| Critic | v0.5 再加 | 探索期先验证主链路，避免过度严苛拷问用户 |
| Prompt 管理 | git + yaml | 6 个 Prompt 不需要 Registry |
| 前端 | Streamlit | 探索期速度优先，PMF 后再升 Next.js |
| 流式输出 | LangGraph `stream_mode="messages"` | 拿到 LLM token 流，按节点过滤 |

---

## v0.1 PMF 退出条件

让 3 个真实业务方各跑 1 轮完整对话，达到以下指标才进入 v0.5：

| 指标 | 通过线 |
|---|---|
| 完成率 | 3/3 都跑到生成 MRD |
| 用户净改写率 | < 50% |
| 关键字段命中率 (O / KA) | > 80% |
| 主观评分 | ≥ 4/5 "比我自己写省时间" |
| 平均追问轮数 | < 8 轮 |

任何一项不达标 → 停下来，调整 State Schema 或 Prompt，**不要硬推 v0.5**。

---

## 常见问题

### Q: 为什么 Streamlit 而不是 Next.js？
A: 探索期我们要回答"AI 是否能产出有价值的 MRD"，不是"前端能不能做漂亮"。
Streamlit 一个 `app.py` 跑通双栏 + 流式 + 编辑器，比起搭 Next.js 节省 80% 时间。
PMF 验证通过后，v1.0 会迁移到 Next.js + Vercel AI SDK。

### Q: 为什么用 SQLite 而不是 Postgres？
A: 同上 — 探索期就一个用户，SQLite 零运维。LangGraph 的 SqliteSaver 写得很扎实，
能撑到几千条对话不卡。v1.0 切 Postgres 改一行连接串。

### Q: 我加了一个新字段到 MRDState，老会话还能用吗？
A: 加字段（带默认值）不算 breaking，老会话自动获得默认值。改字段类型 / 删字段
要走 `src/state.py` 里的 `migrate()` 函数，参考 ADR-005。

### Q: Edit Diff 数据怎么用？
A: v0.1 只采集，**不自动训练**。每周或每两周，人工抽样 review `data/edit_diffs.sqlite`
里的 diff，标记为：
- `ai_wrong` → 进 Bad Case 回归集（v0.5 用）
- `style_only` → 进风格偏好库
- `ai_better` → Demo 素材（团队推广用）

### Q: 报错 "DEEPSEEK_API_KEY not set"？
A: 检查 `.env` 是否在项目根目录、值是否填了、有没有以 `sk-` 开头。
`app.py` 侧栏会按当前激活的 Provider 给出具体的红色提示。

### Q: 想换回 OpenAI 怎么办？
A: 在 `.env` 里把 `INTERVIEWER_PROVIDER` 和 `EXTRACTOR_PROVIDER` 改成 `openai`，
填入 `OPENAI_API_KEY`，并把模型名改成 `gpt-4o` / `gpt-4o-mini`。代码不用改。

### Q: 第一次跑很慢？
A: 第一次会下载 OpenAI / Anthropic 的 SDK 缓存。后续轮次端到端 < 5 秒。
如果持续慢，去 LangSmith 看 trace，多半是某个 Prompt 太长。

---

## 下一步路线

- **v0.5 (PMF 通过后)**：加 Critic Agent + Episodic Memory + 数据飞轮人工 Review 流
- **v1.0 (产品化)**：抽 Event Bus + Prompt Registry + 自动评估 Pipeline + Next.js
- **v2.0 (平台化)**：多租户 + RAG + 协同编辑 + 微调专有模型

详见 [`ARCHITECTURE.md`](./ARCHITECTURE.md) §2.1。

---

## License

MIT
