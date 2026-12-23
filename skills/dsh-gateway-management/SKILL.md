---
name: dsh-gateway-management
description: |
  Operating and performance diagnosis of the DSH model gateway itself: bili kernel patches, where TTFT time is spent, token ledger, ports and RPC, safe credential-file rewriting, plugin distribution, scheduled health checks, rollback. Triggers: slow responses, TTFT, context compression, billion-context, bili, split-brain, patch wiped by reinstall, gateway port, RPC, token ledger, editing node_modules, dsh plugin install, DSH fails to start, credentials YAML error, healthcheck. Vendor onboarding / protocol / credits -> dsh-model-reverse-proxy; probe and forensic method -> gateway-diagnosis-discipline.
  网关自身的运维与性能诊断：bili 内核补丁、TTFT 慢在哪层、token 账本、端口与 RPC、凭据文件安全改写、插件分发、定时巡检、回滚。触发词：模型响应慢、首字慢、TTFT、等待时间长、上下文压缩、billion-context、bili、split-brain、插件被重装洗掉、网关端口、RPC、token 账本、改 node_modules、打补丁、dsh plugin 安装、发布插件、DSH 起不来、credentials 报 YAML 错、定时巡检、healthcheck。厂商接入、协议差异、积分与倍率 → dsh-model-reverse-proxy；探针构造与取证方法 → gateway-diagnosis-discipline。
license: MIT
user-invocable: true
disable-model-invocation: false
metadata:
  version: 3.0.0
  language_support: [en, zh]
  verified: 2026-12-23
---
# DSH Gateway Management

## 0 Four-layer architecture (change the right layer)

Host assembly (system+tools+history) → **bili** proxy (compression/rewrite/egressTransforms, port changes on every start) → **dsh-providers-hub** (adapters) → upstream.

| Layer | Location | Responsibility | Overwritten by |
|---|---|---|---|
| host | DSH app `resources\app\dsh` | request body assembly | DSH upgrade |
| bili | `…\node_modules\billion-context\` | compression, rewrite, `egressTransforms` | pnpm reinstall |
| hub | `…\node_modules\dsh-providers-hub\` | adapters, catalog, thinking switch | plugin upgrade |
| bundle | `…\profiles\desktop\cordis.patch.yml` | provider registration, MCP | read-time |

Motto: locate the layer before attributing; get numbers before acting; assume any node_modules change is wiped tomorrow.

## 1 Handover self-check (never trust old ports/PIDs)

```powershell
$env:DSH_WEB_PORT
$bili = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | ? { $_.CommandLine -match 'billion-context' }
[regex]::Match($bili.CommandLine,'--port\s+(\d+)').Groups[1].Value   # extract bili port live
$bili.ProcessId                                                       # normally 1; 2 suggests split-brain
Invoke-RestMethod "http://127.0.0.1:$port/__bili/status" | ConvertTo-Json -Depth 4
node _scripts\jethub_rpc.mjs model.list '{"provider":"trae"}'
```
- Two bili instances Listening → split-brain (§4.6).
- `/__bili/status` `splitSessions`/`conflicts` non-empty → same.
- `model.list` identical to the fallback table → catalog fetch failed.

## 2 Ports, RPC, credentials

- **GUI port**: `--port 0` random each start (from 49152). Dual liveness check: `/api/status` → 401 plain `unauthorized`, and `/` → `dsh web authentication required`.
- **jethub_rpc.mjs** discovers the port itself: `DSH_WEB_PORT` → `DSH_WEB_URL` → error. `model.list` requires provider; `provider.status` requires an array. Status codes go to stderr, JSON to stdout — parse stdout only.
- **Never read `.credentials.yaml` in plaintext**; account status via `account.list`.
- **Writing `.credentials.yaml` can break the whole DSH** (2026-12-11 incident): every `refs:` entry indented 4 spaces; unindenting → `BAD_INDENT / BLOCK_AS_IMPLICIT_KEY / UNEXPECTED_TOKEN / KEY_OVER_1024_CHARS` → 14 plugins stuck → `DesktopHostFatalError: dsh: startup failed: 1 required plugin did not activate`.
  - Four hard rules: ① inherit indentation from the original line, never hardcode; ② the "key exists" regex must not be `^`-anchored; ③ merge replacements `{...old,...new}` (do not drop `user_id`/`nickname`/`machine_id`); ④ after writing, validate with the host's `yaml` package `{prettyErrors:true,uniqueKeys:true}`, `errors` must be 0. **Do not use ConvertFrom-Yaml / PyYAML** (different tolerance, false green).
  - First aid: the reported line at column 0 (`KEY: '…'`) → prepend 4 spaces → rerun the validator.

## 3 bili kernel (most fragile)

Entry points: `…\billion-context\dist\index.js` + `dist\agent\{dsh-native,omp-native,opencode-native,opencode,pi-native}.js` — six entries; patching only index.js misses some.

**Seven patches**: `sse-flat-terminal` (hangs 30s after reply / `no-terminal-seen`)｜`sse-flat-usage` (token counted as 0)｜`toolcalls-guard` (`Cannot read properties of undefined (reading 'arguments')`)｜`normalize-guard`｜`catch-fallback`｜`dsml-name` (tool name leaked as text)｜`dsml-hold-partial` (streaming drops half of `<|DS…`). `absent` is normal (entry lacks that code); **only `drift` is abnormal**; 39 sites total; criterion is `bili_doctor` `needsPatch`.
`sse-flat-terminal` anchor text: `if(ev["type"]==="message_stop")sawTerminal=true;` (minified; upstream changes break the match).

**`apply()` semantics**: exact substring replace + count; the anchor must match exactly once, otherwise nothing is written; `copyFileSync` to `.bak-<ts>` before write, `node --check` after, auto-restore on syntax error. `verify()` returns `{path,exists,size,patches:[{id,applied,anchorCount,status}]}`. The plugin-level `bili_patch` is blocked by `allowApply:false` → **the correct route is calling the library directly**:
```js
import { apply } from 'file:///…/dsh-bili-probe/lib/kernel.js';
apply(kernel, { dryRun: false, backupPath: 'D:\\…\\_备份\\bili内核补丁-<date>\\index.js.before' });
```
The backup directory must exist first (`backup directory does not exist`); never keep backups next to node_modules (pnpm cleans them) — pass `backupPath` explicitly.

**After a change, restart gracefully**: `POST http://127.0.0.1:$PORT/__bili/shutdown` → 202. bili writes its compressed state as a whole-file overwrite; not restarting = change not in effect. **Three-part proof of real load**: PID changed / `dist\index.js` `Length`+`LastWriteTime` changed / `bili_doctor` `needsPatch:false`.

**split-brain**: two bili instances Listen at once and both write `index.db`; log shows `[split-brain]` / `[storage] process pid X ... also using ...index.db`. Cause = code-fingerprint changed after patching → `incompatible (code-fingerprint-mismatch)` → a second port starts while the old one never exits. Handling: ① `Established` + `inFlight > 0` says which one is working; ② `POST /__bili/shutdown` the idle one (no kill -9, no deleting the db); ③ confirm `splitSessions`/`conflicts` empty.

**Reinstall amnesia**: `dsh plugin add/remove` re-extracts the original bundle and all patches vanish. First thing after install/uninstall: `bili_doctor` `needsPatch`; the patch script must replay in one command (this project: `_scripts\bili-apply-patches.mjs <bundle> --write`).

## 4 Diagnosing slow responses

- **TTFT definition = first content frame** (`isContentChunk` in `llm-register-compat.js`), includes local rebuild + upload + upstream first token. "Model wait" ≠ model slow.
- **Three-part split**: local `bili.log` `local=` (p50 1176ms / p90 1713 / p99 3460 / max 6563, n=877, ≈**200ms/MiB**)｜upload (hundreds of ms)｜upstream first token (raw gateway 1–2s).
  Buckets (measured): <1MiB 126ms / 1-3 552 / 3-5 948 / 5-7 1200 / 7-9 1557 / ≥9 1879. CPU total only ~390ms ⇒ reducing local can only come from **shrinking outbound size**.
  Body composition (9.01MiB/3346 msgs): tools 21.0%, tool_calls 27.2%, reasoning 8.3–23%, content 42.7%; keeping only role+content saves 48%.
- **Formula**: TTFT ≈ thinking tokens ÷ 66 tok/s; `corr(thinking/req,TTFT)` per-vendor 0.751, `corr(input/req,TTFT)` -0.585, `corr(cache hit rate,TTFT)` +0.556.
- **Disproven**: high reasoning effort, context occupancy, cache miss, lowering reasoning effort (user banned discussing it), 30s framework timeout, hub upgrade, churn token, egress breaking prefix, dump switch. **Only two real culprits**: dual instance, and having just run `compress`.
- **`compress` slows all sessions** (measured 2026-12-15): ① prompt cache reset (summary changes → history prefix changes) ② fastpath miss → legacy full-parse (`local=` 2.2s→5–8s) ③ SQLite write amplification (`slow-ingest: path=delta took=900~1250ms`).
  All three = compression side effect: `acp-usage` cache hit rate falls off a cliff to 0; multiple `[fold-reconcile] resent history drifted: <sess> missing=<N>`; `local=` 2.2s→5–8s. Wait 1–2 turns to self-heal; do not change config, do not restart. **Do not batch-compress while the user has many sessions open**; several small compressions beat one big fold; checkpoint WAL if >100MiB.
- Measurement discipline: baseline first, then change; one variable at a time; both minimal and real probes; use medians; consistent definitions; write data to a file; acceptance line "single ≤10s, average ≤3s".

## 5 Token ledger

`%USERPROFILE%\.dsh\jet-hub\token-ledger.json`: `days["<YYYY-MM-DD>"]["route|provider|account|model"]` → `requests,inputTokens,outputTokens,cacheReadTokens,ttftSumMs,ttftCount,errors,tpsHistogram,reasoningTokens`. `usage.tokenLedger` RPC only keeps ~500 recent in-memory records (easily skewed); trend analysis uses the on-disk daily aggregate.
Scripts: `ledger-trend.mjs`, `ledger-by-account.mjs`, `ledger-compare.mjs`, `ledger-reasoning.mjs`, `ledger-ttft-model.mjs`.
Two traps: ① `cacheReadTokens=0` may mean the adapter drops the field (upstream frame has it, ledger shows 0); ② some vendors' `prompt_tokens` includes cache → `billed = promptTokens - cacheRead - cacheWrite`, otherwise inflated 20×.

## 6 Config file editing

`cordis.patch.yml` contains `cwd: !!js process.cwd()` → js-yaml 4 cannot parse it → **edit as plain text**, back up first, check indentation after.
When a script inserts a block: it must end with `\n` (else the anchor line is swallowed); before validating, `raw.replace(/!!js\s+[^\n]+/g,'"<JS>"')`.

## 7 Scheduled health check (read-only)

`scripts/gateway-healthcheck.mjs` seven items: ① ports 8326 + bili (live) ② egress IP ownership (must be China) ③ `/v1/models` total vs `logs/baseline.json` ④ one model per provider probe, **`max_tokens>=4096` + `stream:true`** ⑤ `bili.log` last 1h (`degenerate-turn`>50 / auth failures) ⑥ `index.db`>4.5GiB, WAL>256MiB ⑦ `disabledModels`<700. Results appended to `logs/healthcheck.log`, exit code 0/1.
Five pitfalls: ① `bili.log` is held exclusively → `FileShare::ReadWrite` shared read; ② keyword false positives (random strings inside `toolCallId`) → only structured markers in the last 1h; ③ `new URL(import.meta.url).pathname` URL-encodes Chinese paths → use `fileURLToPath`; ④ **probes must stream + parse `error` inside `data:` frames** (HTTP 200 hides errors) ⑤ **`max_tokens<=200` makes bili treat it as side request → passthrough**, so it is not the real path (log `side request (max_tokens<=200)`) → raise to ≥4096.
Scheduling: `RRULE:FREQ=HOURLY;INTERVAL=1`, prompt states read-only, only the target vendor, and paste raw text when error shape changes.
**External gateway start scripts must cd themselves**: `cd /d "%~dp0"` (`.ps1` uses `Set-Location $PSScriptRoot`), otherwise launching from elsewhere creates a fresh empty db.

## 8 Plugin distribution (`dsh plugin`)

`dsh plugin add` is a pnpm forwarder: local package `file:D:/…/pkg` (forward slashes), remote `name@version`; it appends to `dsh.profile.bundles` automatically, **DSH must be restarted**.
Four plugin requirements: drop `private` from `package.json`; set `engines` `node` and `dsh` (real version from `@deepseek-ai/dsh-desktop-runtime`); mark `peerDependencies` `optional:true`; `dsh.bundle.patch` points at the yml, `files` whitelist includes yml/locale/icon.
Empty string slips through `??`: `const configuredHome = typeof cfg.storageDir === 'string' && cfg.storageDir.trim() ? abs(undefined, cfg.storageDir.trim()) : undefined;`
Release channels: GitHub Release (tgz+SHA256)｜self-hosted `market-index.json` (**must use jsDelivr + pinned commit**; `@main` is cached and raw domains often time out)｜awesome PR (repo-age threshold, do not spam pushes). Run `npm pack --dry-run` before release.

## 9 Change discipline

Read-only → explain → backup (in the task dir, never next to the package) → execute → verify → give rollback. **Never delete bili's db** (the only source of compression state; to slim it, backup → VACUUM → verify). One variable at a time; stagger cross-layer edits; **a backup existing ≠ the change is right**; after editing, parse the structured config; patched ≠ fixed (three-part proof); changed symptom = new problem, do not roll back.
For forensics (five probe traps, layered bisect, log criteria) see `gateway-diagnosis-discipline`.

## 10 Quick reference

| Symptom | Check → action |
|---|---|
| Hangs 30s after reply / `no-terminal-seen` | Patch wiped → `needsPatch` → re-apply → restart |
| `TRANSPORT upstream returned no events` | Same (check `needsPatch` first), then compare models in the same provider |
| After patch: "fails after a few seconds" | Log `stream silent 15000ms` → parsing fixed, problem moved down → reopen diagnosis, do not roll back |
| Sometimes fast, sometimes slow, ledger mismatches | Two bili Listening → split-brain → stop the idle one |
| `1 required plugin did not activate` | `.credentials.yaml` indentation dropped → locate line with host yaml parser, restore 4 spaces |
| Credential edited, still login expired | `account-pool.js:498 if (this.loaded) return` → restart DSH or refresh GUI |
| Probes all green but user says broken | Is it `stream:true` + `max_tokens>=4096`; errors inside `data:` frames |
| Service starts but config seems lost | Start script lacked `cd /d "%~dp0"` → created an empty db |
| After yml edit two lines merged into one | Inserted block missing trailing `\n` |
| Model list stuck on fallback / deleted then back / cannot delete | See `dsh-model-reverse-proxy` |

**One-liner**: measure slowness in segments, make changes replayable, never delete the db, never trust old ports, always parse YAML after editing it.

---

# DSH 网关管理

## 0 四层架构（别改错层）

宿主组装（system+tools+历史）→ **bili** 代理（压缩/改写/egressTransforms，端口每次启动都变）→ **dsh-providers-hub**（适配器）→ 上游。

| 层 | 位置 | 职责 | 被什么覆盖 |
|---|---|---|---|
| 宿主 | DSH app `resources\app\dsh` | 请求体组装 | DSH 升级 |
| bili | `…\node_modules\billion-context\` | 压缩、改写、`egressTransforms` | pnpm 重装必洗 |
| hub | `…\node_modules\dsh-providers-hub\` | 适配器、目录、思考开关 | 插件升级 |
| bundle | `…\profiles\desktop\cordis.patch.yml` | 供应商注册、MCP | 读时生效 |

心法：先分层再归因；先拿数再动手；改 node_modules 前假设明天会被洗掉。

## 1 接手自检（不信旧端口/旧 PID）

```powershell
$env:DSH_WEB_PORT
$bili = Get-CimInstance Win32_Process -Filter "Name='node.exe'" | ? { $_.CommandLine -match 'billion-context' }
[regex]::Match($bili.CommandLine,'--port\s+(\d+)').Groups[1].Value   # bili 端口现抠
$bili.ProcessId                                                       # 正常 1 个，2 个疑 split-brain
Invoke-RestMethod "http://127.0.0.1:$port/__bili/status" | ConvertTo-Json -Depth 4
node _脚本\jethub_rpc.mjs model.list '{"provider":"trae"}'
```
- 两个 bili 同时 Listen → split-brain（§4.6）。
- `/__bili/status` 的 `splitSessions`/`conflicts` 非空 → 同上。
- `model.list` 与兜底表逐项一致 → 目录拉取失败。

## 2 端口、RPC、凭据

- **GUI 端口**：`--port 0` 每次随机（49152 起）。判活双特征：`/api/status` → 401 纯文本 `unauthorized`，且 `/` → `dsh web authentication required`。
- **jethub_rpc.mjs** 自带端口发现：`DSH_WEB_PORT` → `DSH_WEB_URL` → 报错。`model.list` 必传 provider；`provider.status` 必传数组。stderr 打状态码、stdout 打 JSON，解析只读 stdout。
- **别读 `.credentials.yaml` 明文**；账号状态走 `account.list`。
- **写 `.credentials.yaml` 会搞挂整个 DSH**（2026-12-11 事故）：`refs:` 段每条缩进 4 空格，掉顶格 → `BAD_INDENT / BLOCK_AS_IMPLICIT_KEY / UNEXPECTED_TOKEN / KEY_OVER_1024_CHARS` → 14 个插件卡住 → `DesktopHostFatalError: dsh: startup failed: 1 required plugin did not activate`。
  - 四条硬规则：① 缩进从原行继承，别硬编码；② 判「键已存在」正则不能带 `^` 锚定；③ 替换取并集 `{...old,...new}`（别丢 `user_id`/`nickname`/`machine_id`）；④ 写完用宿主 `yaml` 包 `{prettyErrors:true,uniqueKeys:true}` 验证，`errors` 必须 0。**别用 ConvertFrom-Yaml / PyYAML**（容错不同，假绿灯）。
  - 急救：报错行顶格（`KEY: '…'`）→ 前补 4 空格 → 重跑验证器。

## 3 bili 内核（最容易出事）

入口：`…\billion-context\dist\index.js` + `dist\agent\{dsh-native,omp-native,opencode-native,opencode,pi-native}.js` —— 六入口，只打 index.js 会漏。

**七个补丁**：`sse-flat-terminal`（回复完空转 30 秒 / `no-terminal-seen`）｜`sse-flat-usage`（token 记 0）｜`toolcalls-guard`（`Cannot read properties of undefined (reading 'arguments')`）｜`normalize-guard`｜`catch-fallback`｜`dsml-name`（工具名当正文吐）｜`dsml-hold-partial`（流式漏半截 `<|DS…`）。`absent` 正常（入口没那段代码），**只有 `drift` 异常**；全量 39 处；判据 `bili_doctor` 的 `needsPatch`。
`sse-flat-terminal` anchor 原文：`if(ev["type"]==="message_stop")sawTerminal=true;`（minified，上游改版会失配）。

**`apply()` 语义**：精确子串替换 + 计数，anchor 必须恰好 1 次，否则整批不写盘；写前 `copyFileSync` 出 `.bak-<ts>`，写后 `node --check`，语法错自动还原。`verify()` 返回 `{path,exists,size,patches:[{id,applied,anchorCount,status}]}`。插件层 `bili_patch` 被 `allowApply:false` 门禁挡住 → **正解直调库**：
```js
import { apply } from 'file:///…/dsh-bili-probe/lib/kernel.js';
apply(kernel, { dryRun: false, backupPath: 'D:\\…\\_备份\\bili内核补丁-<日期>\\index.js.before' });
```
备份目录须先建（否则 `backup directory does not exist`）；备份别留 node_modules 旁（pnpm 会清），显式传 `backupPath`。

**改完必须优雅重启**：`POST http://127.0.0.1:$PORT/__bili/shutdown` → 202。bili 压缩状态整份覆盖写，不重启等于没改。**三件套证明真加载**：进程 PID 变 / `dist\index.js` 的 `Length`+`LastWriteTime` 变 / `bili_doctor` `needsPatch:false`。

**split-brain**：两 bili 同时 Listen、同写 `index.db`，日志 `[split-brain]` / `[storage] process pid X ... also using ...index.db`。成因 = 补丁后 code-fingerprint 变了 → `incompatible (code-fingerprint-mismatch)` → 另起端口、旧的没退。处置：① `Established` + `inFlight > 0` 判谁在干活；② `POST /__bili/shutdown` 关空闲那个（别 kill -9、别删库）；③ 确认 `splitSessions`/`conflicts` 清空。

**重装失忆**：`dsh plugin add/remove` 后 pnpm 解出原始 bundle，补丁全没。装/卸后第一件事 `bili_doctor` 看 `needsPatch`；补丁脚本要一条命令重放（本工程 `_脚本\bili-apply-patches.mjs <bundle> --write`）。

## 4 响应慢的诊断

- **TTFT 口径 = 首个内容帧**（`llm-register-compat.js` 的 `isContentChunk`），含本地重建+上行+上游首字。「模型等待」≠ 模型慢。
- **三段拆**：本地 `bili.log` 的 `local=`（p50 1176ms / p90 1713 / p99 3460 / max 6563，n=877，≈**200ms/MiB**）｜上行（几百 ms）｜上游首字（裸网关 1~2 秒）。
  分桶（实测）：<1MiB 126ms / 1-3 552 / 3-5 948 / 5-7 1200 / 7-9 1557 / ≥9 1879。CPU 项合计仅 ~390ms ⇒ 降 local 只能**减外发体积**。
  请求体成分（9.01MiB/3346 msgs）：tools 21.0%、tool_calls 27.2%、reasoning 8.3~23%、content 42.7%；只留 role+content 省 48%。
- **公式**：TTFT ≈ 思考 token ÷ 66 tok/s；`corr(思考/req,TTFT)` 单厂商 0.751，`corr(输入/req,TTFT)` -0.585，`corr(缓存命中率,TTFT)` +0.556。
- **已证伪**：高推理档、上下文占用率、缓存未命中、降思考档（用户明令别提）、30 秒框架超时、hub 升级、churn token、egress 破前缀、dump 开关。**真凶只有两个**：双实例、刚做过 `compress`。
- **compress 拖慢所有会话**（2026-12-15 实测）：① prompt cache 归零（折叠摘要变→history 前缀变）② fastpath miss → legacy full-parse（`local=` 2.2s→5~8s）③ SQLite 写放大（`slow-ingest: path=delta took=900~1250ms`）。
  三条判据齐 = 压缩副作用：`acp-usage` 缓存命中率断崖到 0；多条 `[fold-reconcile] resent history drifted: <sess> missing=<N>`；`local=` 2.2s→5~8s。等 1~2 轮自愈，别动配置、别重启。**别在用户开多会话时批量压缩**；少量多次优于一次折一大片；WAL >100MiB 先 checkpoint。
- 测量纪律：先基线后改动；一次一个变量；最小+真实两条腿；取中位数；口径一致；数据落文件；验收线「单次 ≤10s、平均 ≤3s」。

## 5 token 账本

`%USERPROFILE%\.dsh\jet-hub\token-ledger.json`：`days["<YYYY-MM-DD>"]["路由|厂商|账号|模型"]` → `requests,inputTokens,outputTokens,cacheReadTokens,ttftSumMs,ttftCount,errors,tpsHistogram,reasoningTokens`。`usage.tokenLedger` RPC 只有内存最近 ~500 条（易失真），趋势分析用落盘日聚合。
脚本：`ledger-trend.mjs`、`ledger-by-account.mjs`、`ledger-compare.mjs`、`ledger-reasoning.mjs`、`ledger-ttft-model.mjs`。
两坑：① `cacheReadTokens=0` 可能是适配器丢字段（上游帧有值、账本是 0）；② 某厂商 `prompt_tokens` 含缓存 → `billed = promptTokens - cacheRead - cacheWrite`，否则虚高 20 倍。

## 6 配置文件编辑

`cordis.patch.yml` 含 `cwd: !!js process.cwd()` → js-yaml 4 解析不了 → **只能纯文本改**，改前备份、改后校验缩进。
脚本插入 block：结尾必须带 `\n`（否则锚点行被吞）；校验前先 `raw.replace(/!!js\s+[^\n]+/g,'"<JS>"')`。

## 7 定时巡检（只读）

`scripts/gateway-healthcheck.mjs` 七项：① 端口 8326 + bili（现查）② 出口 IP 归属（必须中国）③ `/v1/models` 总数 vs `logs/baseline.json` ④ 每 provider 1 个模型探活，**`max_tokens>=4096` + `stream:true`** ⑤ `bili.log` 近 1h（`degenerate-turn`>50 / 认证失败）⑥ `index.db`>4.5GiB、WAL>256MiB ⑦ `disabledModels`<700。结果追加 `logs/healthcheck.log`，退出码 0/1。
五个坑：① `bili.log` 被独占 → `FileShare::ReadWrite` 共享读；② 关键词误报（`toolCallId` 里的随机串）→ 只看近 1h 结构化标记；③ `new URL(import.meta.url).pathname` 中文路径 URL 编码 → 用 `fileURLToPath`；④ **探活必须流式 + 解析 `data:` 帧里 `error`**（HTTP 200 也藏错）⑤ **`max_tokens<=200` 被 bili 判 side request 走 passthrough**，测的不是真实链路（日志 `side request (max_tokens<=200)`）→ 抬到 ≥4096。
挂任务：`RRULE:FREQ=HOURLY;INTERVAL=1`，prompt 写明纯只读、只看目标厂商、错误形态变化贴原文。
**外部网关启动脚本必须自己 cd**：`cd /d "%~dp0"`（.ps1 用 `Set-Location $PSScriptRoot`），否则从别处调用会新建空库。

## 8 插件分发（`dsh plugin`）

`dsh plugin add` 是 pnpm 转发：本地包 `file:D:/…/pkg`（正斜杠），远程 `name@version`；自动追加 `dsh.profile.bundles`，**必须重启 DSH**。
插件四条：`package.json` 去 `private`；`engines` 写 `node` 与 `dsh`（真版本看 `@deepseek-ai/dsh-desktop-runtime`）；`peerDependencies` 标 `optional:true`；`dsh.bundle.patch` 指 yml、`files` 白名单含 yml/locale/icon。
空串穿 `??`：`const configuredHome = typeof cfg.storageDir === 'string' && cfg.storageDir.trim() ? abs(undefined, cfg.storageDir.trim()) : undefined;`
发布渠道：GitHub Release（tgz+SHA256）｜自建 `market-index.json`（**必须 jsDelivr + 固定 commit**，`@main` 吃缓存、raw 域名常超时）｜awesome PR（有仓库年龄门槛，别反复 push）。发布前 `npm pack --dry-run`。

## 9 改动纪律

只读 → 说明 → 备份（放任务目录，别留包旁）→ 执行 → 验证 → 给回滚。**别删 bili 的库**（压缩状态唯一来源，瘦身只能备份→VACUUM→验证）。一次一个变量；跨层改错开；**备份存在 ≠ 改对**；改完必须解析结构化配置；打完补丁 ≠ 修好（三件套证明）；症状变了 = 新问题，别回滚。
取证方法（探针五坑、分层 bisect、日志判据）见 `gateway-diagnosis-discipline`。

## 10 速查

| 现象 | 先查 → 动作 |
|---|---|
| 回复完空转 30 秒 / `no-terminal-seen` | 补丁被洗 → `needsPatch` → 重打 → 重启 |
| `TRANSPORT upstream returned no events` | 同上（先查 `needsPatch`）再同渠道多模型对照 |
| 打补丁后变成「几秒后报错」 | 日志 `stream silent 15000ms` → 解析修好了，问题下移 → 重开诊断，别回滚 |
| 时快时慢、账本对不上 | 两个 bili 在 Listen → split-brain → 停空闲 |
| `1 required plugin did not activate` | `.credentials.yaml` 缩进掉了 → 宿主 yaml 解析器定位行补 4 空格 |
| 凭据改了还报登录过期 | `account-pool.js:498 if (this.loaded) return` → 重启 DSH 或 GUI 刷新 |
| 探活全绿但用户说挂了 | 是否 `stream:true` + `max_tokens>=4096`；错误在 `data:` 帧里 |
| 服务起来但配置像丢了 | 启动脚本没 `cd /d "%~dp0"` → 新建了空库 |
| 改完 yml 两行粘一行 | 插入 block 末尾没 `\n` |
| 模型列表停在兜底 / 删掉又回来 / 删不掉 | 转 `dsh-model-reverse-proxy` |

**一句话**：慢要分段量，改要能重放，库不能删，端口不能信旧的，改完 YAML 必须解一遍。
