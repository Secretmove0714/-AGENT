# 货物管理多 Agent 设计

## 1. 架构目标

将原有单 Agent 工具调用流程拆分为：

- 1 个主管 Agent
- 3 个业务 Agent
- 1 个确定性风险控制 Agent
- 1 个确定性执行与回读校验服务

模型负责理解用户语言、补全槽位和生成操作提案，不直接决定库存事实，
也不能直接修改库存。

## 2. 功能需求

| 编号 | 需求 |
|---|---|
| FR-01 | 识别查询、预警、入库、出库、调拨和盘点意图 |
| FR-02 | 合并会话上下文并补充缺失槽位 |
| FR-03 | 主管 Agent 将会话分派给对应业务 Agent |
| FR-04 | Agent 之间传递结构化 `ActionProposal`，不依赖自由文本 |
| FR-05 | 查询 Agent 只能使用只读工具 |
| FR-06 | 仓储 Agent 只能生成操作提案，不能执行库存变更 |
| FR-07 | 盘点 Agent 只能输出账面清单或生成盘点调整提案 |
| FR-08 | 所有写入提案必须经过风险控制 Agent |
| FR-09 | 超配额和超金额操作必须生成审批工单 |
| FR-10 | 人工审批后重新检查库存和风险条件 |
| FR-11 | 只有执行服务可以调用库存写入方法 |
| FR-12 | 写入成功后必须执行回读校验 |
| FR-13 | 每个请求记录 `trace_id`、Agent 交接和工具调用 |
| FR-14 | 模型不可用时规则路径仍可运行 |

## 3. 非功能需求

- 单次请求最多进行 3 次 Agent 转交。
- 单个 Agent 最多调用 8 次工具。
- 写操作必须在 5 秒内完成或明确返回失败。
- 同一会话内同一动作在 300 秒内只能执行一次。
- PostgreSQL 模式不得超卖，库存批次不得为负。
- Agent trace 和业务审计必须持久化。
- `/chat`、`/approve`、`/reject`、`/dashboard` 保持兼容。

## 4. Agent 权限边界

| Agent | 可读取 | 可生成提案 | 可写库存 | 可审批 |
|---|---:|---:|---:|---:|
| `orchestrator_agent` | 是 | 否 | 否 | 否 |
| `inventory_query_agent` | 是 | 否 | 否 | 否 |
| `knowledge_agent` | 是 | 否 | 否 | 否 |
| `warehouse_operations_agent` | 是 | 是 | 否 | 否 |
| `inventory_control_agent` | 是 | 是 | 否 | 否 |
| `risk_control_agent` | 是 | 否 | 否 | 否 |
| `execution_service` | 是 | 否 | 是 | 否 |

权限注册表可以通过 `GET /agents` 查询。

## 5. 业务硬约束

- 库存事实只来自 `Store` 或 PostgreSQL。
- 禁止无效 SKU、仓库、零数量和负数。
- 禁止同仓调拨。
- 禁止库存不足时出库或调拨。
- 禁止模型直接调用 `apply_*`。
- 禁止业务 Agent 绕过风险控制 Agent。
- 禁止未审批提案进入执行服务。
- 禁止审批时跳过库存与配额复核。
- 禁止执行后跳过回读校验。

## 5.1 Web 访问边界

- 用户以昵称和密码登录；密码使用加盐 PBKDF2 哈希，不保存明文。
- 自助注册可创建员工账号；审批人账号必须提供独立审批人注册码。
- Session 使用 HMAC 签名，并包含唯一令牌 ID、用户 ID 和 Session 版本。
- 会话存储键按服务端用户 ID 隔离，客户端不能读取其他账号的历史。
- 注销后令牌立即写入撤销表，旧 Cookie 不能再次访问业务 API。
- `warehouse_keeper` 可以执行普通业务，但不能审批和驳回工单。
- `supervisor` 可以审批和驳回工单。
- 申请人不能审批或驳回自己的工单。
- 不提供管理员登录入口，浏览器也不能通过请求体伪造角色。
- 业务页面和 API 均要求登录，写请求还要求同源 `Origin`。
- 员工后台只显示个人调用记录；主管后台可以查看全量记录和账号目录。

## 6. 工作分配

### Orchestrator Agent

负责意图路由、上下文合并、Agent 分派、转交次数控制和结果汇总；
不持有写工具，不生成风险结论。

### Inventory Query Agent

允许使用 `query_stock`、`stock_alert`，负责库存查询、临期预警和低库存扫描。

### Knowledge Agent

只读检索本地仓储制度、操作规范、审批规则和使用说明，回答时返回知识片段和来源文件；
不能调用库存写方法，也不能参与审批。

### Warehouse Operations Agent

负责把入库、出库和调拨需求转换成结构化提案；不执行库存写入。

### Inventory Control Agent

负责账面盘点清单和盘点调整提案；不直接调整库存。

### Risk Control Agent

使用确定性 `RiskGate` 判断 `ALLOW`、`NEED_APPROVAL` 或 `REJECT`，
创建审批工单，并在人工审批后再次核验。

### Execution Service

只接受风险控制 Agent 放行的 `ApprovedProposal`，调用原有
`_guarded_write` 完成事务、幂等和回读校验。

## 7. 数据契约

`ActionProposal` 包含：

- `proposal_id`
- `trace_id`
- `intent`
- `slots`
- `operator`
- `session_id`
- `role`
- `agent`

`RiskDecision` 包含：

- `decision`
- `reasons`
- `checks`
- `ticket_id`

每个 trace 事件包含序号、时间、来源 Agent、目标 Agent、动作、状态和详情。

## 8. 验收标准

1. 查询请求只经过主管和查询 Agent。
2. 写入请求经过主管、业务 Agent、风控和执行服务。
3. 被阻断或待审批的请求不进入执行服务。
4. 重复请求不重复扣减库存。
5. 人工审批后再次检查库存。
6. 审批通过只执行一次并完成回读校验。
7. 每个请求可以通过 `trace_id` 重建链路。
8. 模型无法绕过硬阻断。
9. 模型不可用时标准业务仍可完成。
10. 自动化测试和独立验收程序全部通过。
