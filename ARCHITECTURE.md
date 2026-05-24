# Demand Grill — Architecture v2

> **文档定位**：本文档不是"最终架构图"，而是 **"演进路线图 + 决策记录"**。
> 项目当前处于**探索阶段（Exploring）**，本文档的首要任务是帮助决策"值不值得做、做到什么程度停下来重估"，其次才是描述系统设计。
>
> 所有"未来要做"的部分都标注了**触发条件**（trigger），避免一次性过度设计。

---

## 0. TL;DR

我们要做的是 **"业务对话 → 结构化MRD"** 的Agent工具，左栏Chat、右栏Doc，核心赌注是：
**用户在右栏文档上的手动Edit Diff，可以反向沉淀为RLHF标注数据，构成持续进化的数据飞轮**。

架构以 **LangGraph 状态图** 为骨架，**State Schema 为灵魂**，按四档演进：

| 档位 | 目标 | 何时触发下一档 |
|---|---|---|
| **v0.1 (Spike)** | 验证"AI对话能否产出比人类更好的MRD初稿" | 3个真实业务方各跑通1轮，用户净改写率 < 50% |
| **v0.5 (PMF)** | 加Critic + Episodic Memory，闭合数据飞轮第一环 | 周活5+业务方、Diff数据集累计100+条 |
| **v1.0 (Product)** | Event Bus、Prompt Registry、完整LLMOps | 单团队稳定使用、需对接合规/成本预估等扩展 |
| **v2.0 (Platform)** | 多租户、RAG、协同编辑、微调模型 | 跨团队推广、企业级合规要求 |

**当前必须聚焦：v0.1。其他档位的设计写在文档里是为了"心里有底"，不是为了立刻做。**

---

## 1. 核心哲学

### 1.1 五个不变的原则（贯穿所有版本）

1. **State Schema First** — 系统的灵魂不是Agent数量，而是状态的字段定义、约束、转换条件。先想清楚"一份MRD的最小完整状态长什么样"，再写代码。
2. **图结构编排，不靠单一神仙Prompt** — 每个阶段（破冰/背景/O/KA）是图节点，转换是边，可观测、可调试、可回滚。
3. **职责分离，但严格区分 Agent vs Node**（见 ADR-002）：
   - **Agent** = 独立System Prompt + 独立目标 + 可能拥有工具集
   - **Node** = LangGraph上的function call，共享global state，做确定性变换
   - 默认用 Node，只有需要"对话/判断"时才升级为 Agent
4. **外挂Guardrails，不信任LLM自我反思** — 验证器必须独立、分层（确定性规则 + LLM-as-Judge）。
5. **Edit Diff as RLHF** — 用户在右栏的修改是最宝贵的标注数据，**这条不是LLMOps的副产品，而是产品的第一性原理**。UI/数据库/事件设计都要服务于这条。

### 1.2 探索阶段特别需要警惕的反模式

| 反模式 | 症状 | 解药 |
|---|---|---|
| **多Agent泛滥** | 4个Agent在Slack式互相@，Token爆炸、Context丢失 | 默认Node，必要时升级Agent（ADR-002） |
| **RAG早接入** | 没有积累MRD就上Vector DB，检索质量差反而误导LLM | RAG推迟到v1.2（ADR-003） |
| **Critic过严** | 业务方被反复拷问，体验崩塌 | Pragmatic Threshold机制（ADR-004） |
| **State无版本** | 一改字段，历史会话全部不可读 | Schema版本+迁移策略（ADR-005） |
| **渲染抖动** | 右栏每次state变更全量重渲染，用户感觉AI在擦写 | Debounce + Diff Patch |
| **过早抽象Event Bus** | v0.1就上Kafka，发现一周只有3类事件 | v0.1直接用LangGraph节点调用，v1.0再抽 |

---

## 2. 演进路线图

### 2.1 四档全景

| 维度 | v0.1 (Spike) | v0.5 (PMF) | v1.0 (Product) | v2.0 (Platform) |
|---|---|---|---|---|
| **编排** | LangGraph 单图、3 Node | + Critic Node + 条件边 | 抽出 Event Bus | 多图嵌套、子图复用 |
| **State** | 内存 dict + Pydantic | Redis + Checkpointer | + Schema迁移 | + 多租户隔离 |
| **Agent数** | 1 (Interviewer) + 2 Node | 2 (+Critic) | 2-3 | 按业务领域可插拔 |
| **验证** | 仅必填字段规则 | + LLM-as-Judge (Critic) | + 历史Bad Case回归 | + 用户自定义规则 |
| **记忆** | Working only | + Episodic (用户偏好) | + Prompt Registry | + Semantic (RAG) |
| **LLMOps** | LangSmith Trace 直连 | + Prompt版本git管理 | + 自动评估Pipeline | + 微调数据流水线 |
| **UI** | Streamlit双栏 | Next.js + Vercel AI SDK | + 协作/版本/评论 | + 多租户/权限 |
| **数据飞轮** | 仅记录Diff | Diff入库+人工Review | 自动归类+回归集 | RLHF/SFT训练 |

### 2.2 v0.1 必须做 / 必须不做

**必须做（10天工作量参考）**：
- [ ] State Schema v1（Pydantic定义，含背景/O/KA/状态枚举）
- [ ] LangGraph图：3个Node（Interview / Extract / Draft）+ 1条主循环边 + 1条结束边
- [ ] Streamlit双栏UI：左Chat（流式）、右Doc（按State渲染Markdown）
- [ ] 必填字段规则验证（确定性代码，不是LLM）
- [ ] LangSmith接入（一行代码的事，但调试救命）
- [ ] Edit Diff记录：用户在右栏修改时，把"AI版本"和"人类版本"成对存进SQLite

**必须不做**：
- ❌ Critic Agent（v0.5再加）
- ❌ Event Bus / 消息总线（v1.0再抽）
- ❌ Vector DB / RAG（v1.2再上）
- ❌ Episodic Memory（v0.5再加）
- ❌ Prompt Registry（git+yaml足够，v1.0再升级）
- ❌ Next.js（Streamlit足够验证假设）
- ❌ 多租户/鉴权/团队功能

**为什么这么砍？** 探索阶段唯一要回答的问题是"AI对话能否产出比人类自己写的更好的MRD初稿"。如果答案是No，再精美的架构也救不了；如果答案是Yes，演进到v0.5一周内就能做到。

### 2.3 PMF判定指标（决定要不要进入v0.5）

让3个真实业务方各跑1轮完整对话，统计：

| 指标 | 通过线 | 含义 |
|---|---|---|
| **完成率** | 3/3 都跑到生成MRD | 对话不会卡死 |
| **用户净改写率** | < 50% | AI版本至少一半内容能直接用 |
| **关键字段命中率** | O和KA的核心信息提取准确率 > 80% | Extractor质量过关 |
| **业务方主观评分** | 4/5以上："比我自己写省时间" | 真实价值感 |
| **追问次数** | 平均 < 8 轮 | 不会太啰嗦 |

**任何一项不达标都不要进v0.5，回去改Prompt和State Schema。**

---

## 3. v0.1 详细设计

### 3.1 State Schema（核心资产）

```python
from pydantic import BaseModel
from typing import Literal, Optional
from datetime import datetime

class BackgroundSlot(BaseModel):
    raw_text: str = ""              # 用户原话
    structured: Optional[str] = None # AI提炼的一句话
    confidence: float = 0.0          # 0-1，AI对自己提炼的把握
    source_turns: list[int] = []     # 来自第几轮对话

class ObjectiveSlot(BaseModel):
    statement: Optional[str] = None  # 一句话O
    metric: Optional[str] = None     # 衡量指标，如"DAU"
    baseline: Optional[str] = None   # 当前值
    target: Optional[str] = None     # 目标值
    is_validated: bool = False       # 是否经Critic通过（v0.5启用）

class KeyActionSlot(BaseModel):
    id: str
    description: str
    linked_objective_id: Optional[str] = None  # 必须绑定O
    priority: Optional[Literal["P0", "P1", "P2"]] = None
    open_questions: list[str] = []

class MRDState(BaseModel):
    session_id: str
    schema_version: str = "0.1.0"   # ADR-005
    stage: Literal[
        "icebreaker", "background", "objective",
        "ka_drilling", "review", "completed"
    ] = "icebreaker"
    background: BackgroundSlot = BackgroundSlot()
    objective: ObjectiveSlot = ObjectiveSlot()
    key_actions: list[KeyActionSlot] = []
    chat_history: list[dict] = []    # {role, content, ts}
    user_edits: list[dict] = []      # {field, ai_version, user_version, ts}
    created_at: datetime
    updated_at: datetime
```

**Schema设计原则**：
- 每个字段都有 `confidence` 或 `is_validated`，让Critic和UI都能基于"成熟度"做决策
- `source_turns` 让我们能从结构化字段反查到原始对话，这是debug和数据飞轮的关键
- `user_edits` 是数据飞轮的入口，从Day 1就要记录

### 3.2 LangGraph 图结构

```
                    ┌─────────────┐
   user_message ───►│ Interviewer │◄────┐
                    └──────┬──────┘     │
                           │            │
                           ▼            │
                    ┌─────────────┐     │
                    │  Extractor  │     │ (loop)
                    └──────┬──────┘     │
                           │            │
                           ▼            │
                    ┌─────────────┐     │
                    │   Drafter   │     │
                    └──────┬──────┘     │
                           │            │
                           ▼            │
                    ┌─────────────┐     │
                    │ Rule Check  │─────┘ (incomplete)
                    └──────┬──────┘
                           │ (complete)
                           ▼
                    ┌─────────────┐
                    │   END       │
                    └─────────────┘
```

- **Interviewer**：唯一面向用户的Agent。System Prompt强调"5 Whys / 不要堆问题 / 一次只问一件事"。
- **Extractor**：Node。`response_format=json_schema`，强类型输出，直接更新State。
- **Drafter**：Node。把State渲染为Markdown，**不调用LLM**（v0.1用Jinja2模板足够）。
- **Rule Check**：Node。纯Python代码，检查必填字段是否齐全。

### 3.3 双栏UI（v0.1用Streamlit即可）

```
┌──────────────────────────┬──────────────────────────┐
│ 左栏：Chat（流式）        │ 右栏：MRD Doc（按State）  │
│                          │                          │
│ Bot: 你好...             │ # 需求文档               │
│ User: 加签到换积分        │ ## 业务背景              │
│ Bot: 这是为了提升DAU...   │ _待确认..._              │
│                          │ ## 业务目标              │
│ ▶️ AI正在思考...           │ _待确认..._              │
│                          │ ## 关键功能              │
│                          │ - 签到换积分（待绑定O）   │
└──────────────────────────┴──────────────────────────┘
                            ▲
                    用户可在此直接编辑
                    编辑后 → user_edits 入库
```

**关键交互**：
- 右栏可编辑（`st.text_area` 或 Streamlit-Quill），用户编辑后触发 `on_change` → 计算diff → 写 `user_edits`
- 用户编辑期间**暂停AI主动渲染**（避免抢光标）
- 用户保存后，把人类版本同步回State，下一轮AI基于人类版本继续

### 3.4 Prompt 起步模板（仅Interviewer需要）

```yaml
# prompts/interviewer_v0.1.yaml
system: |
  你是资深产品经理，正在帮一位业务方梳理需求。

  # 你的工作方式
  - 一次只问一个问题，不堆叠
  - 用5 Whys追问"为什么"，但不超过3层
  - 当用户给出KA（具体功能）时，先问"这是为了什么O（业务目标）"
  - 当O模糊时，问衡量指标和当前基线
  - 不要急于生成文档，先把信息问清楚

  # 当前已知信息
  {{ state_summary }}

  # 当前缺失字段
  {{ missing_fields }}

  # 你的下一步
  根据"缺失字段"中优先级最高的一项发起追问，话术口语化、有同理心。
```

Prompt用yaml存git，每次commit即一次版本（v1.0再上Registry）。

---

## 4. v0.5 增量设计（PMF后再启动）

### 4.1 加 Critic Agent

**触发条件**：v0.1的PMF指标达标，且用户Edit Diff显示"O和KA不匹配"是高频问题。

**职责**：
- 监听State变化（每轮对话后被调用）
- 对比 KA 列表 与 O：用逆向推导问"不做这个KA能否实现O？做更轻的KA能否实现O？"
- 输出 `CritiqueResult { passed: bool, issues: list[str], suggested_questions: list[str] }`
- 不直接面对用户，把 `suggested_questions` 交给 Interviewer 委婉转达

**Pragmatic Threshold（ADR-004）**：
```python
class CriticContext(BaseModel):
    consecutive_pushbacks: int = 0  # 同一字段连续打回次数

# 规则：
# - 同一字段被Critic打回 >= 2 次仍无法解决
# - 自动转为"待验证假设"，写入文档专用区
# - Interviewer话术：「这部分我们先记为待验证假设，进入下一项」
```

### 4.2 加 Episodic Memory

只存"用户偏好"这一类轻量数据，例如：
- 用户A倾向简短背景
- 用户B喜欢KA带优先级标记

用SQLite，schema极简。**不要存对话原文**（隐私+无用）。

### 4.3 数据飞轮第一环闭合

```
用户Edit → user_edits表 → 每周人工Review →
  ├─ 标为"AI错误" → 进入Bad Case回归集
  ├─ 标为"AI对但用户改风格" → 进入风格偏好库
  └─ 标为"AI比用户好" → 进入正样本展示库（用于团队Demo）
```

每周Review是**人工**做，不要早期上自动分类（容易出错且不可解释）。

---

## 5. v1.0 增量设计（产品化）

**触发条件**：单团队稳定使用、有外部团队要求接入"合规检查/成本预估"等扩展能力。

### 5.1 抽出 Event Bus

**为什么v1.0才做？** v0.1只有3-4类内部事件，直接函数调用更清晰。当扩展节点超过6个、或需要异步/外部系统订阅时，再抽 Event Bus。

候选实现：
- 轻量：Python `asyncio.Queue` + Pub/Sub装饰器
- 中量：Redis Streams
- 重量：Kafka（**不推荐**，对这个场景过重）

### 5.2 Prompt Registry

从git+yaml升级到 LangSmith Hub 或自建简易Registry，支持：
- 版本管理
- A/B测试（按session_id hash分流）
- 灰度发布

### 5.3 自动评估Pipeline

每次Prompt变更 → 跑历史Bad Case回归集 → LLM-as-Judge打分 → 报告 → 人工卡口决定是否上线。

---

## 6. v2.0 远景（平台化）

**触发条件**：跨团队推广、企业级合规要求。

- 多租户隔离（State / Memory / Prompt 全部按tenant_id分区）
- RAG（积累的MRD作为知识库）
- 协同编辑（CRDT或OT）
- 微调专有模型（用累积的Diff数据集SFT/DPO）
- 合规检查 / 成本预估 / 竞品分析等可插拔Agent

**这一档的设计留白，到时候情况可能完全变了。**

---

## 7. 架构决策记录（ADR）

### ADR-001：选择 LangGraph 而非 AutoGen / CrewAI

**决策**：使用 LangGraph 作为Agent编排框架。

**理由**：
- LangGraph 原生支持状态机、循环（Cycles）、Human-in-the-loop
- Checkpointer机制天然适合长对话/可恢复
- 与 LangSmith 集成零成本
- AutoGen/CrewAI更偏"Agent互相对话"，对我们这种强结构化State场景反而不顺

**反方意见**：LangGraph API还在演进，breaking change风险高。
**应对**：版本锁死，重要升级时跑全量回归集再升。

---

### ADR-002：Extractor 和 Drafter 做成 Node 而非 Agent

**决策**：v0.1 全系统只有 Interviewer 一个真正的Agent，Extractor/Drafter/Rule-Check 都是Node。

**理由**：
- Extractor：任务边界清晰（结构化输出），用 `response_format=json_schema` 比"Agent式自由发挥"更可靠
- Drafter：v0.1 用Jinja2模板渲染，根本不需要LLM
- 减少Agent间Context传递的信息损耗
- Token消耗降低 60%+
- 调试链路短

**反方意见**：未来Drafter可能需要"风格化润色"，那时还是要LLM。
**应对**：到时候再升级为Node内调用LLM，或独立成Agent，**不预先抽象**。

---

### ADR-003：RAG 推迟到 v1.2

**决策**：v0.1 / v0.5 / v1.0 都不引入向量数据库。

**理由**：
- 项目Day 0没有任何高质量MRD可检索
- 早期检索质量差会反向污染LLM
- 增加一层延迟和故障点
- 调试时无法区分"Prompt问题"还是"检索问题"

**反方意见**：业务术语库（"DAU/MAU/留存率"等黑话）需要RAG。
**应对**：v0.1 用静态术语表（一个yaml文件）注入Prompt即可，几十个词不需要向量库。

---

### ADR-004：Critic 必须有 Pragmatic Threshold

**决策**：Critic Agent 同一字段连续打回 ≥ 2 次仍无解，自动降级为"待验证假设"。

**理由**：
- 真实业务需求很多本身就是探索性的（"我们试试社区功能看能不能提升留存"）
- LLM的"严谨追问"在这种场景下变成抬杠
- 用户疲劳是产品级风险，不只是体验问题
- OKR本身就允许O是探索性的，KR才必须可衡量 —— 我们不该比OKR还严

**反方意见**：阈值=2是拍脑袋的。
**应对**：v0.5上线后用真实数据校准，可能调到1或3。

---

### ADR-005：State Schema 的版本演化策略

**决策**：State Schema 用 Pydantic，版本号写入 State 本身（`schema_version` 字段），breaking change 时写迁移脚本。

**理由**：
- 探索阶段Schema必然频繁变
- 不能让"加字段"破坏历史会话
- Pydantic + 版本号 + 迁移函数 是最轻量的方案

**迁移规则**：
- 加字段（带默认值）：不算breaking，不升版本
- 改字段语义/类型/必填性：算breaking，版本号+1，写迁移函数
- 删字段：先标deprecated一个版本，下一版本再删

---

## 8. 技术栈速查

| 层 | v0.1 | v1.0+ |
|---|---|---|
| Agent编排 | LangGraph | LangGraph |
| LLM (Interviewer/Critic) | Claude 3.5 Sonnet 或 GPT-4o | 同 |
| LLM (Extractor) | GPT-4o-mini 或 Qwen 2.5 | 同 + 微调候选 |
| 结构化输出 | OpenAI `json_schema` / Anthropic `tool_use` | 同 |
| State 持久化 | LangGraph Checkpointer (SQLite) | Postgres |
| 工作记忆 | 内存 dict | Redis |
| 情景记忆 | — | SQLite → Postgres |
| 语义记忆 | — | Pinecone / pgvector (v1.2+) |
| 可观测 | LangSmith | LangSmith / Langfuse |
| Prompt管理 | git + yaml | + LangSmith Hub |
| 前端 | Streamlit | Next.js + Vercel AI SDK |
| BFF | — | Next.js API Routes |

---

## 9. 探索阶段的"停损"清单

如果出现以下任一信号，**停下来重估**，不要硬推v0.5：

- [ ] 3个业务方跑完，没有人愿意再用第二次
- [ ] 用户Edit后，Diff内容显示AI版本的核心信息**完全错误**（不只是风格问题）
- [ ] 平均对话轮数 > 15 仍未收敛
- [ ] Token成本/单MRD > $1（探索期可接受 < $0.5）
- [ ] 业务方反馈"我自己写还更快"
- [ ] 你发现自己改Prompt超过20次还没收敛 → 可能是State Schema没设计对，回到第3.1节

---

## 10. 下一步

**本周（v0.1 Day 1-3）**：
1. 跟2-3位真实业务方做"无AI访谈"，录音 → 整理出当前他们写MRD最慢/最痛的环节是什么
2. 基于访谈，确认 State Schema 的字段是否需要调整
3. 写出 Interviewer 的第一版 Prompt

**下周（v0.1 Day 4-10）**：
1. 搭LangGraph骨架（3 Node + 1主循环）
2. Streamlit双栏UI
3. 接LangSmith
4. 找第一位业务方跑通，记录所有问题

**两周后**：
- 走完3个业务方的真实场景测试
- 对照第2.3节的PMF判定指标
- 决定：进入v0.5 / 调整v0.1 / 停损

---

**文档版本**：v2.0
**最后更新**：2026-05-24
**下次重审触发**：v0.1 Day 10 后，或PMF指标统计完成时
