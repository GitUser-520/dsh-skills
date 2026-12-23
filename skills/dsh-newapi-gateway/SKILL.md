---
name: dsh-newapi-gateway
description: |
  Deployment, channel onboarding, token management, quota routing and troubleshooting of the New API relay gateway (an independent system outside DSH). Aggregates providers-hub login-state channels plus external API quotas into one unified exit and feeds it back to DSH. Triggers: new-api, newapi, relay gateway, unified exit, channel, token, quota routing, auto_ban, channel auto-disabled, one-api.db, third-party quota, CloudBase, MoMA. DSH-internal bili kernel / adapters / credentials -> dsh-gateway-management.
  New API 中转网关（DSH 外部独立系统）的部署、渠道接入、令牌管理、额度路由与故障诊断。把 providers-hub 登录态渠道 + 各家 API 额度汇总成统一出口再喂回 DSH。触发词：new-api、newapi、中转网关、统一出口、渠道、令牌、额度路由、降级链、auto_ban、渠道被自动禁用、one-api.db、接第三方额度、CloudBase、MoMA、多厂商额度汇总、请求日志。DSH 内部的 bili 内核/适配器/凭据 → dsh-gateway-management。
license: MIT
user-invocable: true
disable-model-invocation: false
metadata:
  version: 2.0.0
  language_support: [en, zh]
  verified: 2026-12-23
---
# New API Relay Gateway

## 0 Boundary and architecture

**Owns the layer outside DSH** (separate process / db / web console). Inside DSH — bili patches, adapters, `.credentials.yaml`, TTFT breakdown — belong to `dsh-gateway-management`.

```
login-state provider → providers-hub adapter → 8326 gateway (channel id=1) → New API :3000 (one-api.db) → DSH llm-pi-ai / any OpenAI client
```

| Symptom | Owner |
|---|---|
| Model list short / deleted then returns / credential YAML error / DSH won't start | dsh-gateway-management |
| Channel down / quota gone / adding a vendor / viewing request logs | this skill |

## 1 Local state (2026-12-11)

| Item | Value |
|---|---|
| Program | `<install dir>\new-api-v1.0.0-rc.52.exe` (145709568 B, SHA256 `9971be7b60c1bdbc829106be0a33a1da2096b8bceb21489841c4fc8b07724559`) |
| Database | `one-api.db` in the same dir (**at root, not under `data\`**) |
| Launcher | `start.cmd` (pure ASCII, 11 lines, CRLF) |
| Console | `http://127.0.0.1:3000`, root / password in `admin-pass.txt` |
| CLI | `scripts\newapi.py` (shipped with this skill) |
| Channel in use | id=1 `DSH-8326` → `http://127.0.0.1:8326`, 133 models, `auto_ban=0` |

**Why new-api**: no Docker/WSL on this machine, C: is tight → single exe only; CLIProxyAPI overlaps providers-hub, LiteLLM has no console, router routing incomplete. **Decisive: rc.52 fixes #8345** (a local error no longer disables the whole channel). **Do not use anything below rc.52.**

## 2 Deployment

```powershell
$base = "https://ghfast.top/https://github.com/QuantumNous/new-api/releases/download/v1.0.0-rc.52"
aria2c -x4 -s4 -d $dir -o checksums-windows.txt "$base/checksums-windows.txt"
aria2c -x16 -s16 -k1M --continue -d $dir -o new-api-v1.0.0-rc.52.exe "$base/new-api-v1.0.0-rc.52.exe"
```
Mirror 429 is normal (aria2 segment retry finishes it). Verify Length + SHA256; delete on mismatch.
Start: `Start-Process -FilePath $exe -WorkingDirectory $dir -ArgumentList "--port","3000" -RedirectStandardOutput stdout.log -RedirectStandardError stderr.log -PassThru -WindowStyle Hidden`. The exe **only accepts `--port` / `--log-dir` / `--version` / `--help`** (no `--host`). Ready when log shows `ready in … ms` and `[SYS] New API v1.0.0-rc.52 started`.

**Two instant-exit traps**: ① `SESSION_COOKIE_SECURE=true` must be paired with `SESSION_COOKIE_TRUSTED_URL`, else stderr `SESSION_COOKIE_SECURE=true requires SESSION_COOKIE_TRUSTED_URL`, empty stdout, no db created; ② create the `--log-dir` directory first. `TRUSTED_PROXIES=none` can be used alone.
**Initialization**: `POST /api/setup` `{username,password,confirmPassword,selfUseModeEnabled:true,demoSiteEnabled:false}`, password 8–128 chars; on success `setup:true`; save the password to `admin-pass.txt` (the CLI reads it).

## 3 API truths

- **Auth is Bearer, not Cookie**: `POST /api/user/login` → `data.access_token`; must send `Authorization: Bearer` (cookie → 401); **old token dies after a service restart**.
- **Channel list is `data.items`**, not `data` (otherwise `.Count` gives 4).
- **Creating a channel must wrap `{mode:"single", channel:{…}}`**: `type:1`, `models` comma-separated string, `auto_ban:0`, `priority`, `weight`, `group:"default"`, `status:1`, `base_url`, `key`.
- **`auto_ban=0` is deliberate** (do not set 1): one failing model would blacklist the whole channel.
- **Token keys are stored bare and masked by the API**: `/api/token/<id>/key` is 404; a custom key on create is ignored. Read SQLite: `SELECT key FROM tokens WHERE status=1 ORDER BY id DESC LIMIT 1`, then add `sk-` yourself when calling. Channel keys live in `channels` likewise.
- Tables: `channels`(id,name,type,key,base_url,models,status,priority,auto_ban,used_quota) / `tokens`(id,name,key,status,unlimited_quota,remain_quota,used_quota,expired_time=-1) / `users` / `logs` / `options`. For read-only use `file:…?mode=ro`; **never write the db directly while the service is running**.

## 4 Ops CLI (`scripts\newapi.py`)

```powershell
$env:NEWAPI_PASS = "<console password>"   # or put it in new-api\admin-pass.txt
```
Commands: `status`, `channels`, `tokens` (prints full sk- key), `key`, `models [--provider X]`, `logs [--limit N]`, `probe <model> [--max-tokens N]` (the only proof the path works), `chan-test <id> [--model X]`, `chan-add … [--apply]` (**dry-run by default**).
`probe --max-tokens` **≥512** (thinking models burn reasoning tokens first; 20 gives `content:null` + `finish_reason:length`). Measured: `probe "buddy/deepseek-v4.1-flash" --max-tokens 600` → HTTP 200, finish stop, text "通了".

## 5 Adding a vendor

Three steps (zero code if OpenAI-compatible): get `base_url`+`api_key` → `newapi.py chan-add --name … --base … --key-env … --apply` → take the key from the console tokens page, point the client at `http://127.0.0.1:3000/v1`.
- **Tencent CloudBase**: up to 1e9 tokens / 6 months (WeChat mini-program growth plan); must use `@cloudbase/js-sdk` — direct HTTP returns `AI_CHANNEL_NOT_ALLOWED` → local relay `127.0.0.1:8329` (see `dsh-model-reverse-proxy` §2.8).
- **China Mobile MoMA**: 25M tokens / 30 days, `https://moma.cmecloud.cn/v1`, rate limit 3000 tokens/min, own models only, real-name required.
- **Huawei CodeArts**: triple deadlock (quota not exportable / WAF 403 by UA `TM.00000001` / refresh_token single-use rotation) → not viable.
- Wiring to DSH: in `cordis.patch.yml` under `llm-pi-ai` add `newapi: {api: openai-completions, baseURL: http://127.0.0.1:3000/v1, apiKeyEnv: NEWAPI_KEY, displayName: NewAPI 总闸, models: [...]}`; api may be `openai-completions` / `openai-responses` / `anthropic-messages`. **Finish all edits, then restart DSH once.**

## 6 Troubleshooting

| Symptom | Root cause → fix |
|---|---|
| Exits on start, `requires SESSION_COOKIE_TRUSTED_URL` | Set both variables together or neither |
| Shortcut does nothing | Port 3000 taken / exe moved → `netstat -ano \| findstr :3000`; check `start.cmd` `%~dp0` |
| `channel cannot be empty` | Missing the `{mode,channel}` wrapper |
| `Invalid token` | Key missing `sk-` |
| Direct channel-key call 401 | API masks it → read `channels` table |
| List `.Count`=4 | Use `data.items` |
| content null + `finish_reason:length` | Reasoning ate the budget → `max_tokens≥512` |
| One model failing disables the whole channel | `auto_ban=1` → set 0 |
| Console reachable from LAN | Listening on `::` (exe has no `--host`) → firewall allow localhost only |
| API 401 after restart | access_token dies with the process → log in again; `sk-` tokens unaffected |

## 7 Discipline

Write the db through the HTTP API, never direct UPDATE (a running service overwrites via WAL); `chan-add` dry-run by default; back up `cordis.patch.yml` and validate with the host yaml package; keep `auto_ban=0`; verify SHA256 before starting.

**One-liner**: this layer answers "where does quota come from, which path it takes, how to degrade on failure"; the DSH layer answers "how login state is kept, how history is compressed, why it is slow".

---

# New API 中转网关

## 0 边界与架构

**管 DSH 外面那一层**（独立进程/库/网页后台）；DSH 内部的 bili 补丁、适配器、`.credentials.yaml`、TTFT 拆解归 `dsh-gateway-management`。

```
登录态 provider → providers-hub 适配器 → 8326 网关（渠道 id=1）→ New API :3000（one-api.db）→ DSH llm-pi-ai / 任意 OpenAI 客户端
```

| 症状 | 归谁 |
|---|---|
| 模型列表少 / 删了又回来 / 凭据 YAML 报错 / DSH 起不来 | dsh-gateway-management |
| 渠道挂 / 额度用完 / 加新厂商 / 看请求日志 | 本 skill |

## 1 本机现状（2026-12-11）

| 项 | 值 |
|---|---|
| 程序 | `<安装目录>\new-api-v1.0.0-rc.52.exe`（145709568 B，SHA256 `9971be7b60c1bdbc829106be0a33a1da2096b8bceb21489841c4fc8b07724559`） |
| 数据库 | 同目录 `one-api.db`（**在根，不在 `data\`**） |
| 启动器 | `start.cmd`（纯 ASCII，11 行，CRLF） |
| 后台 | `http://127.0.0.1:3000`，root / 密码见 `admin-pass.txt` |
| CLI | `scripts\newapi.py`（本 skill 自带） |
| 已接渠道 | id=1 `DSH-8326` → `http://127.0.0.1:8326`，133 模型，`auto_ban=0` |

**为什么选 new-api**：本机无 Docker/WSL、C 盘紧 → 只能单 exe；CLIProxyAPI 与 providers-hub 重叠、LiteLLM 无后台、router 路由不全。**决定性：rc.52 修 #8345**（本地错误不再连坐禁用渠道）。**低于 rc.52 别用。**

## 2 部署

```powershell
$base = "https://ghfast.top/https://github.com/QuantumNous/new-api/releases/download/v1.0.0-rc.52"
aria2c -x4 -s4 -d $dir -o checksums-windows.txt "$base/checksums-windows.txt"
aria2c -x16 -s16 -k1M --continue -d $dir -o new-api-v1.0.0-rc.52.exe "$base/new-api-v1.0.0-rc.52.exe"
```
镜像 429 正常（aria2 分片重试能下完）。校验 Length + SHA256，不符就删。
启动：`Start-Process -FilePath $exe -WorkingDirectory $dir -ArgumentList "--port","3000" -RedirectStandardOutput stdout.log -RedirectStandardError stderr.log -PassThru -WindowStyle Hidden`。exe **只认 `--port` / `--log-dir` / `--version` / `--help`**（无 `--host`）。就绪判据：日志 `ready in … ms`，且 `[SYS] New API v1.0.0-rc.52 started`。

**两个秒退坑**：① `SESSION_COOKIE_SECURE=true` 必须配 `SESSION_COOKIE_TRUSTED_URL`，否则 stderr `SESSION_COOKIE_SECURE=true requires SESSION_COOKIE_TRUSTED_URL`、stdout 空、db 不生成；② `--log-dir` 目录先建。可单独用 `TRUSTED_PROXIES=none`。
**初始化**：`POST /api/setup` `{username,password,confirmPassword,selfUseModeEnabled:true,demoSiteEnabled:false}`，密码 8~128 位；成功后 `setup:true`，密码写 `admin-pass.txt`（CLI 会读）。

## 3 接口真相

- **鉴权 Bearer 不是 Cookie**：`POST /api/user/login` → `data.access_token`；必须 `Authorization: Bearer`（cookie 401）；**服务重启后旧 token 失效**。
- **渠道列表走 `data.items`**，不是 `data`（否则 `.Count` 得 4）。
- **建渠道必须包 `{mode:"single", channel:{…}}`**：`type:1`、`models` 逗号分隔字符串、`auto_ban:0`、`priority`、`weight`、`group:"default"`、`status:1`、`base_url`、`key`。
- **`auto_ban=0` 是刻意的**（别改 1）：否则一个模型失败会拉黑整条渠道。
- **令牌 key 库里是裸值，接口返回打码**：`/api/token/<id>/key` 404；创建时自定义 key 被忽略。只读 SQLite：`SELECT key FROM tokens WHERE status=1 ORDER BY id DESC LIMIT 1`，调用时自己加 `sk-`。渠道 key 同理在 `channels` 表。
- 表：`channels`(id,name,type,key,base_url,models,status,priority,auto_ban,used_quota) / `tokens`(id,name,key,status,unlimited_quota,remain_quota,used_quota,expired_time=-1) / `users` / `logs` / `options`。只读用 `file:…?mode=ro`，**服务跑着别直接写库**。

## 4 运维 CLI（`scripts\newapi.py`）

```powershell
$env:NEWAPI_PASS = "<后台密码>"   # 或写进 new-api\admin-pass.txt
```
命令：`status`、`channels`、`tokens`（打印完整 sk- key）、`key`、`models [--provider X]`、`logs [--limit N]`、`probe <model> [--max-tokens N]`（唯一能证明链路通的手段）、`chan-test <id> [--model X]`、`chan-add … [--apply]`（**默认 dry-run**）。
`probe` 的 `--max-tokens` 用 **≥512**（种模型先烧推理 token，给 20 会 `content:null` + `finish_reason:length`）。实测：`probe "buddy/deepseek-v4.1-flash" --max-tokens 600` → HTTP 200、finish stop、正文「通了」。

## 5 接新厂商

三步（OpenAI 兼容即零代码）：拿到 `base_url`+`api_key` → `newapi.py chan-add --name … --base … --key-env … --apply` → 后台令牌页拿 key，客户端指 `http://127.0.0.1:3000/v1`。
- **腾讯 CloudBase**：最高 10 亿 token/6 月（微信小程序成长计划）；必须走 `@cloudbase/js-sdk`，直连 HTTP 报 `AI_CHANNEL_NOT_ALLOWED` → 本机中转 `127.0.0.1:8329`（详 `dsh-model-reverse-proxy` §2.8）。
- **中国移动 MoMA**：2500 万 token/30 天，`https://moma.cmecloud.cn/v1`，限流 3000 tokens/min，仅自营模型，需实名。
- **华为云码道**：三重死结（额度不可导出 / WAF 按 UA 403 `TM.00000001` / refresh_token 一次性轮换）→ 不可行。
- 接到 DSH：`cordis.patch.yml` 的 `llm-pi-ai` 加 `newapi: {api: openai-completions, baseURL: http://127.0.0.1:3000/v1, apiKeyEnv: NEWAPI_KEY, displayName: NewAPI 总闸, models: [...]}`；api 可选 `openai-completions` / `openai-responses` / `anthropic-messages`。**改完一次配齐再重启 DSH。**

## 6 故障速查

| 症状 | 根因 → 正解 |
|---|---|
| 启动即退，`requires SESSION_COOKIE_TRUSTED_URL` | 两个变量成对设或都别设 |
| 快捷方式没反应 | 3000 被占 / exe 移走 → `netstat -ano \| findstr :3000`，检查 `start.cmd` 的 `%~dp0` |
| `channel cannot be empty` | 没包 `{mode,channel}` |
| `Invalid token` | key 少 `sk-` |
| 渠道 key 直连 401 | 接口打码 → 读 `channels` 表 |
| 列表 `.Count`=4 | 走 `data.items` |
| 正文 null + `finish_reason:length` | 推理吃光预算 → `max_tokens≥512` |
| 一个模型挂导致整条渠道不可用 | `auto_ban=1` → 改 0 |
| 局域网能访问后台 | 监听 `::`（exe 无 `--host`）→ 防火墙只放行本机 |
| 重启后 API 401 | access_token 随进程失效 → 重新登录；`sk-` 令牌不受影响 |

## 7 纪律

写库走 HTTP API，不直接 UPDATE（服务跑着会被 WAL 覆盖）；`chan-add` 默认 dry-run；改 `cordis.patch.yml` 先备份并用宿主 yaml 包验证；`auto_ban` 保持 0；先校验 SHA256 再启动。

**一句话**：这一层解决「额度从哪来、走哪条路、挂了怎么降级」；DSH 那层解决「登录态怎么维持、历史怎么压缩、为什么慢」。
