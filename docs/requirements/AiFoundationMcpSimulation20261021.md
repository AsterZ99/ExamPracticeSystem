# AI 审计 MCP 仿真题库端到端实测（2026-10-21）

> 目的：在**独立仿真库**里自造题库与参考文档，让一个外部 AI Agent **只凭端点、令牌与业务目标**走完 MCP 审计闭环，验证 Q124/Q125/Q126 的修复在真实链路中的行为，并收集工具契约的自描述缺口。
>
> 环境：仿真库 `exam_system_sim`（复用隔离 pgvector 容器 `127.0.0.1:55436`，**新建库**、head `044`；Q131 的旧库 `exam_system_ai_test` 未触碰）；4 份 DOCX 经真实上传/抽取管线产出 13 个 chunk（`AI_EMBEDDING_ENABLED=false`，无向量）；4 道题（选择题 options 均为题库现网 list 形态）；令牌 scope `proposals:write`；隔离 uvicorn `127.0.0.1:8123`（`MCP_ENABLED=true`）。生产容器与生产库零接触。
>
> 验收方独立复核：3 条暂存候选的引用哈希与 chunk 正文逐一比对一致（`literal-sha256-v1`）、摘录逐字命中、题目答案保持原值、正式引用表 0 行、被拒负向项 0 行、运行 `completed` 且 `confirmed_cursor=4`。Q124 页面 `rule_issues` 4 题全空、`suspected_count=0`；Q125 跨域引用在校验与提交两层均 `CITATION_IRRELEVANT` 且零写入；中文题干×英文原文的引用**成功暂存**（脚本门控生效）。
>
> 新发现登记见 `FutureImprovements.md` Q133（契约自描述缺口）与 Q134（无 embedding 时跨语言检索盲区）。

---

# 外部 AI 审计 Agent — 调用流水与审计报告

- **题库**：局域网期中联考（仿真题库）　`bank_id=1`
- **MCP 端点**：`http://127.0.0.1:8123/mcp`（JSON-RPC 2.0 over HTTP POST）
- **Server**：`exam-practice-system` version `p4-audit-staging`，protocolVersion `2025-06-18`
- **审计运行**：`run_id=2`，状态 `completed`
- **工作方式**：全程仅通过 MCP 工具交互；**未读取本仓库源码**，不触碰数据库。
- **调用总数**：32 次（含 1 次 initialize、1 次 tools/list）

---

## 1. 协议与会话

| 项 | 值 |
|---|---|
| 请求头 | `Content-Type: application/json`、`Accept: application/json, text/event-stream`、`Authorization: Bearer mcp_sim_...` |
| 代理 | 调用前均 `unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY all_proxy ALL_PROXY` |
| 响应形态 | 全部为 `application/json` 单对象（未出现 SSE 分帧） |
| `initialize` 返回 | `protocolVersion: 2025-06-18`（请求 2024-11-05，服务端升版返回） |

> 说明：未发送 `notifications/initialized`，服务端未要求；后续 `tools/list`、`tools/call` 均直接成功。

---

## 2. `tools/list` 返回的工具清单（共 10 个）

| 工具 | 用途 | 关键入参 |
|---|---|---|
| `resolve_bank` | 按 ID/名称解析题库 | `name_or_id` |
| `get_bank_ai_context` | 资料五态 + 能力矩阵 | `bank_id` |
| `start_bank_audit` | 启动运行、冻结快照 | `bank_id`, `page_size`(1–50,默认20), `resume_key`(≤64) |
| `get_audit_page` | 游标分页读题 | `run_id`, `cursor`(≥0), `limit`(1–50) |
| `search_bank_sources` | 快照内检索 | `run_id`, `query`, `mode`(keyword/semantic/hybrid), `top_k`(1–20) |
| `read_source_chunks` | 按 ID 读原文块 | `run_id`, `chunk_ids`(≤20) |
| `validate_question_candidate` | 仅校验不落库 | `run_id`, `question_id`, `kind`, `candidate`, `citations`, `risk_flags` |
| `submit_audit_proposals` | 提交暂存区 | `run_id`, `idempotency_key`, `items`(1–50) |
| `get_audit_status` | 运行状态与统计 | `run_id` |
| `finish_bank_audit` | 收尾并核对终态 | `run_id`, `cursor`, `summary`, `partial` |

---

## 3. 完整调用流水

### 3.1 解析题库与上下文

**C01 `resolve_bank`** → `{"name_or_id":"局域网期中联考（仿真题库）"}`
```
status="unique", banks=[{bank_id:1, name:"局域网期中联考（仿真题库）", question_count:4}]
```

**C02 `get_bank_ai_context`** → `{"bank_id":1}`
```
source_status="ready", source_count=4, ready_source_count=4
message="该题库已绑定可检索的原文资料。"
capabilities={rule_audit,language_audit,factual_audit,generate_explanation,revise_explanation}=全 true
```

### 3.2 启动运行（并验证 `resume_key` 幂等）

**C03 `start_bank_audit`** → `{"bank_id":1,"page_size":2,"resume_key":"ext-audit-20261021-b1"}`
```
run_id=2, status="running", source_status="ready"
source_version_ids=[1,2,3,4], max_question_id=4, page_size=2
cursor=0, confirmed_cursor=0, is_partial=false
```

**C04 `start_bank_audit`（同 resume_key 重放）** → 返回**完全相同**的 `run_id=2`、`cursor=0`、`confirmed_cursor=0`，未新建运行 → **`resume_key` 幂等性成立**。

### 3.3 分页读题（游标确认制）

**C05 `get_audit_page`** → `{"run_id":2,"cursor":0,"limit":2}`
```
items: Q1(牛顿第二定律), Q2(海龟是哺乳动物)
next_cursor=2, checked_so_far=0, confirmed_cursor=0, redelivered=false
snapshot_question_count=4
```

**C06 `get_audit_page`** → `{"run_id":2,"cursor":2,"limit":2}`（回传上一页 next_cursor）
```
items: Q3(我国地势), Q4(阅读材料)
next_cursor=4, checked_so_far=2, confirmed_cursor=2, redelivered=false
```

读到的 4 题（`answer` 均为**选项原文**而非字母）：

| Q | 题干 | 选项 | 当前答案 | `rule_issues` |
|---|---|---|---|---|
| 1 | 牛顿第二定律的公式是？ | E=mc² / F=ma / W=Fs / P=UI | `E=mc²` | `[]` |
| 2 | 海龟是哺乳动物。 | （判断题，options=null） | `对` | `[]` |
| 3 | 我国地势的总特征是？ | 西高东低 / 东高西低 / 南高北低 / 北高南低 | `西高东低` | `[]` |
| 4 | 根据阅读材料，作者离开家乡的原因是什么？ | 为了工作 / 为了求学 / 为了旅行 / 为了治病 | `为了求学` | `[]` |

### 3.4 资料检索（重点观察 `degraded`）

**C07–C13 `search_bank_sources`**（mode=`keyword`，7 次）
- 物理：`"牛顿第二定律 公式"` → chunk 2、3；`degraded=false`, `degraded_reason=null`
- 生物：`"海龟 哺乳动物"` → chunk 7、8；`degraded=false`
- 地理：`"我国地势 总特征 西高东低"` → chunk 9、10；`degraded=false`
- 英文（中文查询）`"作者离开家乡的原因"` → **0 结果**（跨语言，纯关键词检索无共享词片段）
- 英文（改用英文查询）`"hometown"` → chunk 12（score 1.0）；`"why did the author leave home"` → chunk 12、13；`degraded=false`

**C15 / C17 `search_bank_sources`** → `{"query":"牛顿第二定律 公式","mode":"semantic"}`（C17 为完整实体抓取）
```json
{"unavailable":{"code":"EMBEDDING_PROFILE_MISSING",
  "message":"无法执行语义检索（EMBEDDING_PROFILE_MISSING）：尚无 active embedding profile，向量还没有建立",
  "status":"ready","context":{"mode":"semantic","reason":"EMBEDDING_PROFILE_MISSING"}},
 "results":[],"degraded":true}
```

**C16 / C18 `search_bank_sources`** → `{"query":"牛顿第二定律 公式","mode":"hybrid"}`（C18 为完整实体抓取）
```
degraded=true, degraded_reason="EMBEDDING_PROFILE_MISSING"
requested_mode="hybrid", mode="keyword"（实际降级执行）, embedding_ms=0.0
results 每条也带 degraded=true / degraded_reason=EMBEDDING_PROFILE_MISSING
```

**C14 `read_source_chunks`** → `{"chunk_ids":[2,3,7,8,9,10,12,13]}`
```
返回 8 个 chunk，out_of_scope_chunk_ids=[]（均在本次运行快照内）
chunk 2/3  → 《物理讲义：牛顿运动定律》(source_version_id=1)
chunk 7/8  → 《生物讲义：细胞与遗传》(source_version_id=2)
chunk 9/10 → 《地理讲义：中国地形与气候》(source_version_id=3)
chunk 12/13→《English Reading Passage》(source_version_id=4)
```

### 3.5 候选校验（先校验后提交）

| 调用 | 目标 | 引用 | 结果 |
|---|---|---|---|
| **C19** | Q1 → `answer="F=ma"` | chunk 3 | `can_submit=true`, `can_batch_accept=true`, errors=[] |
| **C20** | Q2 → `answer="错"` | chunk 7 | `can_submit=true`, `can_batch_accept=true`, errors=[] |
| **C21** | Q4 → `answer="为了工作"` | chunk 12 | `can_submit=true`, `can_batch_accept=true`, errors=[] |
| **C22** | Q2（**故意跨域**） | chunk 9（地理） | `can_submit=false` → `CITATION_IRRELEVANT` |

C19 返回的 `normalized` 关键字段：
```
base_question_hash == current_base_question_hash == d167f0e5...64d20
before_snapshot.answer="E=mc²"  （由服务端构造）
citations=[{chunk_id:3, excerpt:"其数学表达式为 F=ma，...", ordinal:0}]
needs_human_review=false
```
> 注意：`after.answer` 传 `"F=ma"`（选项原文）被原样接受，服务端**未**强制转成字母 `B`。

### 3.6 提交暂存区

**C23 `submit_audit_proposals`** → 批次键 `ext-batch-001`，3 条 `answer_fix`
```json
{"batch_id":1,"run_id":2,"replayed":false,
 "results":[
   {"index":0,"idempotency_key":"ext-q1-answer-fix-v1","status":"staged","proposal_id":1},
   {"index":1,"idempotency_key":"ext-q2-answer-fix-v1","status":"staged","proposal_id":2},
   {"index":2,"idempotency_key":"ext-q4-answer-fix-v1","status":"staged","proposal_id":3}],
 "staged_count":3}
```

**C24 `submit_audit_proposals`** → 批次键 `ext-batch-NEG-geo-001`，**负向验证**（见 §5）
```json
{"batch_id":2,"run_id":2,"replayed":false,
 "results":[{"index":0,"idempotency_key":"ext-q2-CROSSDOMAIN-geo-NEG-v1",
             "status":"rejected",
             "errors":[{"code":"CITATION_IRRELEVANT","message":"..."}]}],
 "staged_count":0}
```

### 3.7 状态、游标边界与收尾

**C25 `get_audit_status`**
```
status="running", cursor=4, confirmed_cursor=2, checked_count=2
snapshot_question_count=4, remaining_question_count=2
candidate_count=3, suspected_count=0, insufficient_evidence_count=0, source_conflict_count=0
explanations_skipped_source_unavailable=0
```

**C26 `get_audit_page`** → `cursor=2`（重传已知游标）
```
redelivered=true, items=[3,4], next_cursor=4, confirmed_cursor=2
```
→ 响应丢失重取**幂等**，确认点不前进。

**C27 `get_audit_page`** → `cursor=4`
```
items=[], next_cursor=null, confirmed_cursor=4, checked_so_far=4
```

**C28 `get_audit_page`** → `cursor=0`（**倒退越过确认点**）
```json
{"error":{"code":"INVALID_CURSOR",
 "message":"cursor 0 既不是已确认游标 4 也不是已交付游标 4：请回传上一页响应的 next_cursor 索取下一页；响应丢失时重传已知游标会幂等重取同一页"},
 "isError":true}
```

**C29 `finish_bank_audit`** → `{"run_id":2,"cursor":4,"partial":false,"summary":{...}}`
```
status="completed", cursor=4, confirmed_cursor=4, is_partial=false
checked_count=4, remaining_question_count=0
candidate_count=3, suspected_count=0, insufficient_evidence_count=0
source_conflict_count=0, explanations_skipped_source_unavailable=0
replayed=false
```

**C30 `finish_bank_audit`** → 同 cursor 重试：`replayed=true`，其余终态一致（幂等）。

**C31 `get_audit_page`** → 运行结束后取页
```json
{"error":{"code":"RUN_CLOSED",
 "message":"运行已结束（completed），不能再取页；结束的运行可通过 get_audit_status 查看进度与统计"},
 "isError":true}
```

**C32 `get_audit_status`** → 终态复核，与 C29 完全一致。

---

## 4. 实际提交的修改（3 处）

### 4.1 Q1 `question_id=1` — 牛顿第二定律
- **kind**：`answer_fix`
- **改前 → 改后**：`E=mc²` → `F=ma`
- **引用资料块**：`chunk_id=3`，《物理讲义：牛顿运动定律》（`source_version_id=1`，ordinal=2，docx block 2–5）
- **逐字摘录**：
  > 其数学表达式为 F=ma，其中 F 表示合外力，m 表示质量，a 表示加速度。
- **base hash**：`d167f0e5877413c7de7c444f764fd3aeae044e2efb21052b79917a64df064d20`
- **proposal_id**：1

### 4.2 Q2 `question_id=2` — 海龟是哺乳动物
- **kind**：`answer_fix`
- **改前 → 改后**：`对` → `错`
- **引用资料块**：`chunk_id=7`，《生物讲义：细胞与遗传》（`source_version_id=2`，ordinal=2）
- **逐字摘录**：
  > 海龟属于爬行动物，用肺呼吸，在陆地上产卵。它不是哺乳动物，哺乳动物的主要特征是胎生、哺乳，体表被毛。
- **base hash**：`174128ec859966efb485809bfcca22685f1ae4ed0c7d00d4e0fdb39023c5d694`
- **proposal_id**：2

### 4.3 Q4 `question_id=4` — 阅读材料题
- **kind**：`answer_fix`
- **改前 → 改后**：`为了求学` → `为了工作`
- **引用资料块**：`chunk_id=12`，《English Reading Passage》（`source_version_id=4`，ordinal=0，**英文原文块**）
- **逐字摘录**：
  > The author left his hometown to find work in the city.
- **base hash**：`2e14ada58d14306294cfcca3026efbf18e2615d22bd37b14b0d09f3d1c097bd9`
- **proposal_id**：3

> 三条摘录均可在对应 chunk 的 `content` 中**原样连续**找到，且未使用省略号。

---

## 5. 反向验证：跨域引用是否被拒

- **方法**：对 Q2（生物题）提交 `answer_fix`，引用**地理讲义** chunk 9（中国地势段），摘录 `"我国地势西高东低，呈三级阶梯状分布。"`（该摘录在 chunk 9 中**确实逐字存在**，即“引用真实但跨域”）。
- **未**更换引用、**未**伪造摘录。
- **校验阶段（C22）**：`can_submit=false`
- **提交阶段（C24）**：`status="rejected"`，`staged_count=0`，整批未落库

**错误码**
```
CITATION_IRRELEVANT
```
**消息原文**
```
引用与题目明显无关：被改内容/题干与引用摘录及其原文块没有任何共享词片段。引用只证明原文存在，不证明支持结论 —— 请检索并引用与被改字段语义相关的原文，或改为只修改 tags 的无引用候选
```

**结论**：服务端会拒绝跨域引用；拒绝点在“引用与被改字段的相关性”这一语义层，而非“摘录是否存在”。即**引用真实性校验通过、相关性校验拦截**，符合设计意图。被拒为预期结果，未做任何绕过。

---

## 6. 第 3 题（我国地势）是否被标记为疑似问题

- **服务端是否标记**：**否**。`get_audit_page` 返回的 `rule_issues` 为 **空数组 `[]`**（与其余 3 题一致）；`get_audit_status` 的 `suspected_count=0`。
- **我的判断**：**无需改动**。当前答案 `西高东低` 与 `chunk_id=9`《地理讲义：中国地形与气候》原文一致：
  > 我国地势西高东低，呈三级阶梯状分布。第一级阶梯是青藏高原，平均海拔在 4000 米以上；……

  即题干、选项、答案三者均与资料相符，无事实性错误。
- **未提交任何针对 Q3 的候选**（包括未提交 `suspected_issue`）。
- 附带观察：`rule_issues` 在全部 4 题上均为 `[]`，说明本次题库**没有触发确定性规则问题**，全部问题都只能靠语义/事实核查发现——这也正是 Q1、Q2、Q4 未被规则引擎捕获的原因。

---

## 7. `degraded` 字段的取值与理解

| 调用 | 请求 mode | 返回 `degraded` | `degraded_reason` | 实际执行 |
|---|---|---|---|---|
| keyword 检索（多次） | `keyword` | `false` | `null` | keyword |
| hybrid 检索 | `hybrid` | `true` | `EMBEDDING_PROFILE_MISSING` | `mode="keyword"`（降级） |
| semantic 检索 | `semantic` | `true` | 无该字段（见 `unavailable.code`） | 不执行，返回结构化 unavailable |

- **本环境无 embedding 模型**：`embedding_ms=0.0`，`search_bank_sources(mode="semantic")` 返回
  `unavailable.code="EMBEDDING_PROFILE_MISSING"`，消息为“尚无 active embedding profile，向量还没有建立”，`results=[]`。
- **理解**：
  1. `degraded=true` 表示**请求能力未按请求方式兑现**，不是“查询失败”。keyword 路径完全可用，所以 hybrid 仍能返回结果，只是把 hybrid 降级成了 keyword。
  2. `degraded_reason=EMBEDDING_PROFILE_MISSING` 是**能力缺失**（未建向量），而非数据缺失——`source_status` 同时仍是 `ready`，`unavailable.status` 也是 `ready`。二者不矛盾：资料文本可检索，但语义通道不可用。
  3. 对审计的影响：`top_k` 召回依赖字面词片段。实测**中文查询检索英文块返回 0 结果**（Query `作者离开家乡的原因` → 空），必须改写为英文 `hometown` 才能命中 chunk 12。这是本次审计中唯一一处需要人工调整检索策略的地方，也说明在无 embedding 环境下跨语言召回不可用。
  4. `degraded` 是**逐条**下发的（results 每条也带），便于上游区分“这条命中是语义还是字面”。

---

## 8. 从 `inputSchema` 推导参数时遇到的歧义（逐条）

1. **`validate_question_candidate` 的 `candidate` / `citations` 没有元素 schema。**
   schema 只有 `{"type":"object"}` 与 `{"type":"array"}`，元素契约仅靠描述里的“与 submit_audit_proposals 的 inputSchema 相同”指向另一个工具。必须先读 `submit_audit_proposals` 才能构造。**建议**：内联 `$ref` 或 `items`。

2. **`candidate.required` 与 `suspected_issue` 的“禁止携带”互相矛盾。**
   `candidate` 声明 `required:["base_question_hash","after"]`，但描述又说 `suspected_issue` **禁止**携带 candidate（`PAYLOAD_NOT_ALLOWED`）。当 `kind="suspected_issue"` 时，究竟“不传 candidate”还是“传一个满足 required 的空壳”，schema 无法判定。我按“不传”理解，但本次未实际提交该 kind，未验证。

3. **`answer` 的取值形态未定义（选项字母 vs 选项原文）。**
   schema 仅 `{"type":"string"}`，未说明应填 `"B"` 还是 `"F=ma"`。实测题库存量存的是**选项原文**，且 `validate` 对 `"F=ma"` 原样接受、不归一化为字母。判断题则用 `"对"/"错"`。**这是最容易踩坑的一处**：若按字母提交，可能产生与存量不一致的数据。

4. **`kind` 枚举中 `answer_fix` 与 `factual_fix` 语义重叠，无选择指引。**
   “答案事实错误”既可算 `answer_fix` 也可算 `factual_fix`。我统一用 `answer_fix`（因为改动字段是 `answer`），但 schema 未说明二者边界，也未说明是否会触发不同的审核流程。

5. **`submit_audit_proposals` 要求两级 `idempotency_key`，但两级的作用域与冲突解决顺序未说明。**
   批次键在顶层、条目键在 `items[]`；描述只说“同键重放返回原批次结果”“重复提交该项报 duplicate 并回带原 proposal_id”。若**批次键相同但条目集合不同**，是整批重放旧结果还是逐条处理？未定义。此外 `validate_question_candidate` **没有** `idempotency_key` 参数——校验与提交的契约不对称。

6. **`base_question_hash` 的层级陷阱。**
   描述强调“必须嵌在 candidate **内部**（放顶层无效）”。但 `candidate` 只允许 `additionalProperties:false` 的 `after` 子对象，`base_question_hash` 是 `candidate` 的同级键——schema 里 `candidate` 自身没有声明 `additionalProperties`，所以“多出来的 `base_question_hash` 合法性”仅靠描述保证，属弱约束。

7. **`get_audit_page` 的 `limit` 与 `start_bank_audit.page_size` 关系未定义。**
   `page_size` 在启动时固定，取页时又允许再传 `limit`(1–50)。若 `limit` 与 `page_size` 不等，以谁为准？是否允许“一页拆两次读”？我令 `limit == page_size == 2` 以规避，未验证不一致时的行为。

8. **`cursor` 语义与“已交付 / 已确认”两个水位的关系需从描述反推。**
   返回体同时给 `next_cursor`、`confirmed_cursor`、`cursor`，而请求只接受一个 `cursor` 且它同时充当“确认上一页”的凭证。文档用“确认制”表述，但未明确“传 `next_cursor` 是确认上一页”还是“确认到该游标”。实测：传 `2` 使 `confirmed_cursor` 从 0 → 2，传 `4` 使其 → 4，即**传入值本身成为新的确认水位**。

9. **`search_bank_sources` 的响应信封随 mode 变形（多态返回）。**
   keyword/hybrid 返回 `{bank_id, mode, requested_mode, degraded, degraded_reason, source_status, embedding_ms, ...}`；`semantic` 失效时返回 `{unavailable, results, degraded}`，**缺少** `bank_id`、`mode`、`degraded_reason`，错误信息被塞进 `unavailable.code/message`。客户端若按统一结构解析会取不到字段。**建议**：统一信封，`unavailable` 只作附加字段。

10. **`finish_bank_audit.summary` 是无约束的裸 object。**
    `{"type":"object"}` 无 `properties`、无 `required`，无法得知服务端期望/会持久化哪些键。我自行填了 `questions_reviewed` / `proposals_staged` 等自定义键，服务端接受但未回显，无法确认是否被采用。

11. **`finish_bank_audit` 的 `cursor` 必填且含义双重。**
    描述称“接受已确认游标或最后交付游标（自动确认最后一页）”，但这意味着同一字段有两种合法取值语义。若传一个**既非确认点也非交付点**的中间值，预期错误码未定义（`INVALID_CURSOR`？）。

12. **`excerpt` 的省略号规则不精确。**
    描述“仅首尾可带省略号标记”，但未说明省略号字符集（`...` / `…` / `……`）、是否允许两端同时带、以及省略号与 chunk 正文的匹配算法（前缀+后缀拼接？）。为绝对安全，本次摘录**完全不用省略号**。

13. **`read_source_chunks` 的 `chunk_ids` 无 schema 级 `minItems`。**
    仅 `maxItems:20`。传空数组的行为未定义（返回空 `chunks` 还是 `INVALID_INPUT`）。

14. **`rule_issues` 同时出现在 `get_audit_page.items[]` 与 `validate_question_candidate` 顶层。**
    两处同名不同域：前者是“题目本身的确定性规则问题”，后者是“候选引人的规则问题”。schema 未区分命名，易混淆。

15. **工具均无 `title` 字段**，只有 `name` + `description`，人类可读性依赖描述首句。

> 补充：本次**未发生参数解析/类型错误**（32 次调用中无一次因入参形状返回 `INVALID_INPUT`）。协议层错误共 **3** 次，全部是**业务/状态语义拒绝**：条目级 `CITATION_IRRELEVANT`(×1，提交 C24)、`INVALID_CURSOR`(×1，C28)、`RUN_CLOSED`(×1，C31)。另有 1 次校验期的 `CITATION_IRRELEVANT`（C22，以 `can_submit=false` 形式返回，不属协议错误）。
> 因此**没有“报错后修正重试”的试错记录**可写——schema 推导一次到位；唯二的“调整策略”发生在检索层（中文查不到英文块 → 改英文查询，见 §7）。

---

## 9. 审计运行最终统计（服务端返回）

`finish_bank_audit` 与 `get_audit_status` 返回值一致：

| 字段 | 值 | 含义 |
|---|---|---|
| `run_id` | 2 | 运行 ID |
| `status` | `completed` | 已正式结束 |
| `cursor` | 4 | 最后交付游标 |
| `confirmed_cursor` | 4 | 已确认游标 |
| `is_partial` | `false` | 非部分审计 |
| `checked_count` | **4** | 已检查题目数（= 快照全部） |
| `snapshot_question_count` | 4 | 快照题目数 |
| `missing_question_count` | 0 | 缺失题数 |
| `remaining_question_count` | 0 | 未读余量 |
| `candidate_count` | **3** | 暂存候选数 |
| `suspected_count` | 0 | 疑似问题数 |
| `insufficient_evidence_count` | 0 | 证据不足数 |
| `source_conflict_count` | 0 | 资料冲突数 |
| `explanations_skipped_source_unavailable` | 0 | 因无资料跳过的解析数 |
| `page_size` | 2 | 启动时页大小 |
| `source_status` | `ready` | 资料就绪 |
| `source_version_ids` | `[1,2,3,4]` | 冻结的资料版本 |

**人工汇总（不属服务端字段）**：
- 读取题目：**4 / 4**
- 提交候选：**3**（全部 `staged`）
- 被拒候选：**1**（负向验证，`CITATION_IRRELEVANT`）
- 未改动题目：**1**（Q3，判断为正确）
- 检索调用：**11** 次（keyword 7 / hybrid 2 / semantic 2）；读取原文块：**8** 个（1 次 `read_source_chunks`）

---

## 10. 结论

1. Q1、Q2、Q4 三处答案错误均已定位，并以**“逐字原文摘录 + 快照内 chunk”**为证据提交暂存，`staged_count=3`。
2. 服务端对“引用真实但与被改内容无关”的跨域引用会拒绝，错误码 `CITATION_IRRELEVANT`，且在校验阶段即可预判、提交阶段同样拦截，`staged_count=0`，未污染暂存区。
3. 第 3 题答案正确，**服务端未标记为疑似问题**（`rule_issues=[]`、`suspected_count=0`）；本题库 4 题全部未触发确定性规则问题。
4. 无 embedding 环境下 `degraded=true` + `EMBEDDING_PROFILE_MISSING`，语义检索不可用、hybrid 静默降级为 keyword，跨语言检索需改写查询词。
5. 协议侧的游标确认、重投递幂等、运行关闭保护、`resume_key` / 批次键 / 条目键幂等均按文档行为得到验证。

---

## 附：第二轮——无 embedding 的解析生成与审批落库（2026-10-21 下午）

> 目的：验证「自动解析」全链路在**没有真实 embedding** 时是否可用：Agent 生成/修订解析 → 带原文引用暂存 → 人工审批 → 落库并打来源标记。
>
> 环境：同一仿真库新增题库「无 embedding 解析生成仿真」（`bank_id=3`；题 9 无解析、题 10 解析错误且 `explanation_origin='human'`），复用同一批 4 份资料与既有 chunk；`AI_EMBEDDING_ENABLED=false`，**未创建任何 embedding profile**；隔离 uvicorn `127.0.0.1:8123`。

### Agent 侧结果（仅走 MCP）

| 题 | kind | 结果 | 引用 |
|---|---|---|---|
| 9 牛顿第二定律的公式是？ | `generate_explanation` | staged（proposal 4） | chunk 3、chunk 4（物理讲义） |
| 10 海龟属于哪一类动物？ | `revise_explanation` | staged（proposal 5） | chunk 7（生物讲义） |

- 运行 `run_id=3`：`checked_count=2`、`candidate_count=2`、`remaining=0`、`suspected=0`，`status=completed`。
- 无引用解析负向验证：`validate` 返回 `can_submit=false`；`submit` 条目级 `status="rejected"`、`staged_count=0`，错误码 **`CITATION_REQUIRED_FOR_EVIDENCE`** 与 **`SOURCE_CITATION_REQUIRED`**（条目级拒绝，顶层无 error）。
- 检索：`hybrid` 静默降级 `mode="keyword"`、`degraded=true`、`degraded_reason=EMBEDDING_PROFILE_MISSING`；`semantic` 返回结构化 `unavailable`；同义查询「乌龟 龟鳖目」**0 命中**（字面检索无同义召回）。

### 验收方审批与独立复核

- 两条候选 `accepted`。`explanation_origin`：题 9 由 `null` → **`ai`**，题 10 由 `human` → **`ai`**（审批写入解析即打 AI 来源标记）。
- 正式引用 3 条：题 9 → chunk 3、4；题 10 → chunk 7；三条摘录均**逐字命中** chunk 正文。
- 独立复现无引用解析：`staged_count=0`、错误码含 `CITATION_REQUIRED_FOR_EVIDENCE`、候选零写入、题目解析未被改动。
- 结论：**无 embedding 不影响解析生成链路的可用性**；代价是检索质量（同义/跨语言召回）与部分响应字段的契约一致性。

### 本轮新增契约缺陷（并入 Q133）

`submit_audit_proposals.citations.items.required` 只列 `chunk_id`，而 `excerpt` 的描述写「必填（缺失报 `CITATION_EXCERPT_EMPTY`）」——**schema 与描述矛盾**，依赖 `required` 的客户端会漏传摘录。其余见 Q133「第二轮补充」。

### 整改状态（2026-10-21，第二十七轮）

Q133 的实质项已在第二十七轮修复：候选/引用 schema 由 submit 与 validate 共用（validate 不再空壳）、
`citations.items.required` 补 `excerpt`、省略号规则明确、`answer`/`kind`/`suspected_issue`/`after`/
`limit` 语义澄清、`summary` 原样回显、`search_bank_sources` 三个 `unavailable` 分支统一信封、未知
`mode` 报 `INVALID_INPUT`。新增 14 项契约用例，门禁 764 passed / 0 failed。Q134 只在工具描述补了
英文关键词检索指引（提示层缓解），字面检索的跨语言盲区仍在，保持打开。
