# MCP 客户端接入指南（Exam Practice System）

本系统通过 **MCP（Model Context Protocol）** 暴露「资料检索 / 题目审核 / 候选提交」工具，供
Claude Code、OpenCode、Codex 等 Agent 客户端在内网调用。

> 适用版本：`feat/ai-foundation`（迁移 `045` 起）。管理入口：管理后台 → **MCP 访问**（`/admin/mcp-access`）。

## 1. 前置开关（缺一不可）

服务端 `.env`：

```bash
MCP_ENABLED=true          # 关掉时所有 /mcp 请求返回 503 FEATURE_DISABLED
AI_SOURCE_ENABLED=true    # 资料库接口与检索的闸门
```

改完 `docker compose up -d --force-recreate backend frontend` 生效；**先确认镜像 tag 与库版本一致**（`latest` 可能已指向更新镜像，重建会换到新代码）。

## 2. 令牌与 scope

管理后台 → MCP 访问 → **创建令牌**，选择 scope（层级 `proposals:write ⊃ questions:read ⊃ sources:read`，
高 level 令牌可调用所有 ≤ 自己 level 的工具）：

| scope | level | 可调用工具 |
|---|---|---|
| `sources:read` | 1 | `resolve_bank`、`get_bank_ai_context`、`search_bank_sources`、`read_source_chunks` |
| `questions:read` | 2 | 上述 + `start_bank_audit`、`get_audit_status`、`finish_bank_audit`、`get_audit_page` |
| `proposals:write` | 3 | 上述 + `validate_question_candidate`、`submit_audit_proposals`、`withdraw_audit_proposal` |

> **明文只在创建时返回一次**；关闭弹窗后无法再查看，忘记请撤销重发。
> 审核是「开跑 → 读页 → 收尾」的闭环，因此三个运行类工具与 `get_audit_page` 同为 level 2。

### 2.1 撤回候选（`withdraw_audit_proposal`）

审核过程中，Agent 可撤回**本次运行**里自己提交、且**尚未审结**的候选（例如发现提交错了）。
边界如下：

| 项 | 说明 |
|---|---|
| 所需 scope | `proposals:write`（level 3） |
| 可撤回对象 | 仅归属当前令牌的 `run_id`、且 `status=pending` 的候选条目 |
| 撤回效果 | **物理删除**该候选（其 citations 随外键级联删除），**候选内容不留痕**；`mcp_audit_events` 只留一条调用审计（工具名、状态、`resource_id`=run_id、耗时），不保存 `after_payload` 等正文 |
| 不可撤回 | 已审结候选（`accepted` / `rejected` / `conflict` / `invalid`）不能撤回，必须走管理员驳回流程 |
| 越界报错 | 条目不存在或不属于该运行 → `PROPOSAL_NOT_FOUND`；`status≠pending` → `PROPOSAL_NOT_PENDING` |

> 也就是说，「某令牌在某 run 撤回过一条」可被审计追溯，但**被撤回候选的具体内容本身不可恢复**
> （不触碰题目、不保留已审结记录）。这是有意为之的设计边界，审核者需知悉。

## 3. 连接方式

| 项 | 值 |
|---|---|
| 端点 | `POST http://<内网IP>:4074/mcp`（经前端 Nginx 转发到后端 `:8000/mcp`） |
| 认证 | `Authorization: Bearer <令牌明文>` |
| 协议版本 | `2025-06-18` |
| 传输 | 无状态 Streamable HTTP；**无 SSE、无会话 ID**；通知类请求返回 `202` |
| 工具数 | 11 个 |

> 也可直连后端 `http://<内网IP>:8000/mcp`（绕过 Nginx，仅排障用）。生产客户端建议用 `:4074/mcp`。

## 4. curl 三步自检

```bash
IP=192.168.5.5
TOKEN=mcp_xxxxxxxxxxxxxxxx

# ① 初始化（服务端返回 protocolVersion / serverInfo / capabilities）
curl -sS -X POST "http://$IP:4074/mcp" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"curl","version":"1.0"}}}'

# ② 列工具（应有 11 个）
curl -sS -X POST "http://$IP:4074/mcp" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}'

# ③ 调一个只读工具（resolve_bank 需要 bank_id 或题库名，按实际替换）
curl -sS -X POST "http://$IP:4074/mcp" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"resolve_bank","arguments":{"name_or_id":"示例题库"}}}'
```

## 5. 客户端配置示例

**通用 `mcpServers`（Claude Code / 多数客户端）**

```json
{
  "mcpServers": {
    "exam": {
      "type": "http",
      "url": "http://192.168.5.5:4074/mcp",
      "headers": { "Authorization": "Bearer mcp_xxxxxxxx" }
    }
  }
}
```

**Claude Code**

```bash
claude mcp add-json exam '{"type":"http","url":"http://192.168.5.5:4074/mcp","headers":{"Authorization":"Bearer mcp_xxxxxxxx"}}'
```

**OpenCode**

```bash
opencode mcp add exam --url http://192.168.5.5:4074/mcp --header "Authorization: Bearer mcp_xxxxxxxx"
```

**Codex**（字段名随版本变化，以 `codex mcp add --help` 为准）

```toml
# ~/.codex/config.toml
[mcp_servers.exam]
url = "http://192.168.5.5:4074/mcp"
# 认证头按当前版本填写；旧版可能是 headers = { Authorization = "Bearer ..." }
```

## 6. 排错表

| 现象 | 原因 | 处理 |
|---|---|---|
| `503` + `FEATURE_DISABLED` | `MCP_ENABLED=false`（MCP 闸门） | 打开开关并重建 backend |
| `/api/v1/source-documents` 不可用（REST 上传/管理资料被闸门拦截） | `AI_SOURCE_ENABLED=false`；**MCP 工具不检查该闸门**，已存资料仍可检索、/mcp 仍可连 | 需要上传/管理资料时打开开关 |
| `401` + `MALFORMED` | 缺 `Authorization` 或不是 `Bearer` | 补请求头 |
| `401` + `UNKNOWN` | 令牌不存在/已被物理删除 | 重新创建 |
| `401` + `REVOKED` | 令牌已撤销 | 重新创建 |
| `401` + `EXPIRED` | 令牌已过期 | 重新创建 |
| HTTP `200` + `result.isError=true` + `code=SCOPE_NOT_ALLOWED` | scope 级别不够（MCP 用 JSON-RPC 错误，不是 HTTP 403） | 用更高 level 的令牌 |
| `405` / 返回 HTML | Nginx 未转发 `/mcp`（旧前端镜像） | 重建 frontend 镜像；应急可在容器内改 `nginx.conf` 后 `nginx -s reload` |
| 连接超时 | 反向代理读超时 | 已配置 `proxy_read_timeout 120s`，确认镜像版本 |

## 7. 安全提示

- 令牌明文等同密码，不要写入仓库或聊天记录。
- 撤销后 Agent 立即 401；令牌行保留用于审计，可在管理页对已撤销/已过期令牌执行「删除」物删
  （审计事件自带 `token_prefix`，删除后仍可按前缀追溯）。
- 内网 HTTP 场景请限制令牌有效期，并在旁路系统做好访问控制。
