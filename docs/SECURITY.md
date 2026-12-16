# 安全设计与失败策略

## 身份与密码

- 个人密码使用 Argon2id（安装 `argon2-cffi` 时）加盐哈希；旧 PBKDF2 哈希在成功
  登录时透明升级，未知账号执行等价成本校验。
- 兼容角色密码使用 `secrets.compare_digest` 恒定时间比较。
- Session Cookie 为 HMAC-SHA256 签名，`HttpOnly`、`SameSite=Lax`，HTTPS/生产
  环境加 `Secure`。
- 每次请求校验撤销表、账号状态、角色和 `session_version`。

## 审批邀请

- 注册码由 `secrets.token_urlsafe(24)` 生成，数据库只存 SHA-256 哈希。
- 创建时返回一次明文；列表与审计只显示邀请 ID 和状态。
- 过期、撤销、次数耗尽和错误码均拒绝；消耗与创建账号处于同一事务/写锁。
- 注册失败导致头像落盘失败时，回滚已消耗的邀请次数。

## 请求来源与限流

- 所有 Cookie 写接口必须同源：校验 `Origin`、`Sec-Fetch-Site`，并拒绝伪造身份字段。
- 登录、注册、聊天、知识检索、知识重载和模型调用有滑动窗口限流/配额。
- 默认共享存储为 SQLite（多 Worker 同机共享）；配置 PostgreSQL 时自动改用
  `PgRateLimiter`。内存实现仅用于测试。
- 仅显式配置 `TRUSTED_PROXIES` 时信任 `X-Forwarded-*`。

### CSRF Token 评估

当前防线为严格同源 `Origin` 校验、`SameSite=Lax`、`HttpOnly`、无跨域 CORS、
JSON API 和严格 CSP。对于常规浏览器部署，攻击者无法从跨站页面伪造匹配的
`Origin`，因此未默认强制额外 CSRF Token 以保持既有接口兼容。残余风险是同一
站点下其他子域被攻陷或代理改写 `Origin` 的场景；后续可在不破坏旧客户端的前提下
增加双提交 Token 开关，并在前端统一附带 `X-CSRF-Token`。

## 仓库授权与模型边界

- 仓库集合只来自服务端账号库；请求体不能指定。
- 调拨同时检查调出仓和调入仓；查询、盘点、审批同样校验。
- 模型只获得只读工具和提案工具，无法获得 `apply_*`；执行前由 `RiskGate` 与
  `_guarded_write` 双重校验。
- 模型调用受请求预算、重试退避、熔断、共享配额和降级策略约束。

## 头像上传

- 保留 2 MB 上限与 JPG/PNG/WebP 格式白名单，校验真实文件签名。
- PNG 即使没有 Pillow 也校验块 CRC、像素上限、完整 zlib 解压与行过滤，重建时
  只保留必要块；有 Pillow 时 JPG/WebP 完整解码后无 EXIF 重编码，限制单边
  4096 像素、总像素 1600 万。
- 文件名由服务器用户 ID 生成，存储路径校验在头像目录内。

## 审计失败策略

| 场景 | 行为 |
|---|---|
| 主审计（PostgreSQL/JSONL）失败 | 结构化错误日志、指标递增、健康降级，切换 JSONL 回退 |
| 回退也失败，普通事件 | 保留内存应急队列，健康保持降级并显式记录 |
| 回退也失败，关键事件 | 抛出 `AuditWriteError` |
| 库存执行前 `write_started` 审计失败 | 释放幂等占位，阻断库存写入 |
| 库存已写入后审计/幂等确认失败 | 返回“请核查单据”的明确错误，保留占位避免静默重复扣减 |
| 审批后审计失败 | 返回错误并保持审计降级信号，就绪探针失败，便于告警与人工核对 |

## 内容安全

- CSP 为 `default-src 'self'; script-src 'self'; style-src 'self'`，不含
  `unsafe-inline` 和外部 CDN。
- 四页面 CSS/JS 已拆分为静态模块；OpenAPI 文档使用自托管查看器。
- 响应包含 `X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、
  `Permissions-Policy`、COOP/CORP 和 HTTPS HSTS。
