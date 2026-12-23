---
name: dsh-providers-hub-channels
description: |
  Channel-level operations for the dsh-providers-hub plugin: account pool of 18 login-state channels, credential refresh, check-in and credit claiming, permanent credit locking, aggregate routing, local OpenAI gateway 8326. Covers why an account is idle, edits not taking effect, credits not claimed, aggregate ignoring a provider, 8326 unreachable. Triggers: providers-hub, channel, account pool, account-pool, login expired, check-in, one-click claim, locked permanent credits, aggregate, auto, no-expiry credits, 8326, DSH_OPENAI_GATEWAY, model blacklist, display list, doubao, trae credits, creditMultiplier, ide_user_ent_usage, qoder, gemini proxy, state.json. Boundary: DSH-internal bili kernel and TTFT -> dsh-gateway-management; New API -> dsh-newapi-gateway.
  dsh-providers-hub 插件的渠道级运维：18 个登录态渠道的账号池、凭据刷新、签到领额度、积分锁定、聚合路由（aggregate）接线、本机 OpenAI 网关 8326。管：某渠道账号为什么不干活 / 改了账号没生效 / 额度没领到 / 聚合不用这家 / 8326 连不上。触发词：providers-hub、渠道、账号池、account-pool、登录态过期、签到、一键领取积分、锁定永久积分、聚合、aggregate、auto、无临期积分、8326、DSH_OPENAI_GATEWAY、模型黑名单、显示列表、豆包、trae 积分、creditMultiplier、ide_user_ent_usage、qoder、gemini 代理、state.json。边界：DSH 内部 bili 内核与 TTFT → dsh-gateway-management；New API → dsh-newapi-gateway。
license: MIT
user-invocable: true
disable-model-invocation: false
metadata:
  version: 2.0.0
  language_support: [en, zh]
  verified: 2026-12-23
---
# providers-hub Channel Operations

## 0 Three-layer ownership

login-state provider → **providers-hub adapters (25 for 18 channels)** → **8326 gateway** (this skill) → **New API :3000** (dsh-newapi-gateway) → llm-pi-ai.

| Symptom | Owner |
|---|---|
| Login expired / check-in not credited / account pool not reloaded / aggregate ignores this provider / 8326 unreachable | this skill |
| Model list short / deleted model returns / `.credentials.yaml` error / DSH won't start / slow TTFT | dsh-gateway-management |
| Channel down / quota exhausted / adding a vendor / request logs | dsh-newapi-gateway |

**Authoritative source**: the plugin README (1124 lines, ships with the plugin and changes on upgrade) — use anchors only: install/upgrade L43-176｜18 channels L383-521｜claim L523-541｜Gemini L542-606｜aggregate L607-763｜8326 L764-862｜env vars L903-931｜backup dedup L932-1085｜Docker L784-814｜dev L1086-1124. **`docs/implementation-notes.md` is not in the package**; accio notes are at `docs/agent-notes/providers-accio.md`.
Other sources: `%USERPROFILE%\.dsh\profiles\desktop\node_modules\dsh-providers-hub\lib\*.js`; `$DSH_HOME\jet-hub\state.json`.

## 1 Three-minute self-check

```powershell
(Get-Content "$env:USERPROFILE\.dsh\profiles\desktop\node_modules\dsh-providers-hub\package.json" -Raw | ConvertFrom-Json).version
$s = Get-Content "$env:USERPROFILE\.dsh\jet-hub\state.json" -Raw | ConvertFrom-Json
$s.accounts.PSObject.Properties | % { "{0,-14} accounts {1,2}" -f $_.Name, @($_.Value).Count }
(Invoke-WebRequest http://127.0.0.1:8326/v1/models -TimeoutSec 5).StatusCode
Select-String "$env:USERPROFILE\.dsh\profiles\desktop\node_modules\dsh-providers-hub\lib\aggregate-expiry.js" -Pattern 'WIRED_EXPIRY_PROVIDERS' -Context 0,3
```
8326 returning **401 is normal** (no Bearer); 200 is abnormal; connection refused = not started.

## 2 18-channel matrix

| id | Login | Credits | Limits |
|---|---|---|---|
| codearts | browser callback | balance+check-in | quota not exportable (§6) |
| buddy | browser auth+poll | balance+check-in+tasks+locked permanent | images ✅ |
| workbuddy | same | balance+locked permanent | no check-in |
| lobsterai | browser callback | balance+check-in | no image support |
| qoder / qodercn | device-code poll | balance+daily claim | physical single-device lock `SAME_PERSON_ALREADY_CLAIMED`; quota runs out fast; cn `QUEUE` at peak |
| trae | browser callback | balance+check-in | prefix cache always 0 |
| cline | WorkOS device code | balance | only in AGGREGATE_CHANNELS, not in the whitelist |
| loomy | SMS code | balance two pools+daily+newbie tasks | the only one that cannot auto-renew |
| raccoon | WeChat scan/SMS | balance+one-time login reward | no reliable expiry → not in aggregate by default |
| minimax / minimaxintl | OAuth device code+PKCE | balance+daily check-in | some models support images |
| zcode | OAuth device code | balance+daily claim | quota bucket per model; needs browser-produced verification params |
| opencode | — | balance | no expiry time |
| gemini | browser callback | balance | needs proxy (§7) |
| officeace | Huawei Cloud OAuth PKCE | balance+auto claim | no manual check-in entry |
| accio | browser callback | balance in three buckets | no check-in; `multimodal:false` silently ignores images and hallucinates |
| qiniu | paste API Key | none | usage only in console |

- **qoder device lock**: once the first account on a machine claims, the rest report `SAME_PERSON_ALREADY_CLAIMED`; re-login does nothing, only separate devices.
- **trae prefix cache always 0** (since 2026-10-26 `cache_read_input_tokens`=0; control group buddy 97.6%): long context recomputes everything each step; `prompt_cache_key` ineffective → do not use as long-run main.
- **zcode verification params**: `ZCODE_CHROME_PATH` absolute path (candidate chain env → SCOOP → PATH derived → ~/scoop → system Chrome/Chromium/Brave/Edge), **must restart `dsh web` after setting** so the new process inherits it.
- **zcode buckets**: 8M split into `GLM-5.3` 3M / `GLM-5.3-Flash` 5M (`capabilities: ["model:<model>"]`); one model exhausted marks only that model; unrestricted general quota makes all available.

## 3 Account pool

**`account-pool.js:498` has `if (this.loaded) return`** → in-memory copy, never re-reads disk. **Editing `state.json` requires a DSH restart** (or re-login in GUI). Per-profile permanent-credit locks are stored separately in `jet-hub\*.json`; do not merge them.

**Backup import deduplicates in three layers** (`src/backup.ts importBackup({mode:'merge'})`): ① existing `id`; ② existing identity (provider + identity field); ③ duplicate ids inside the backup file. Plugin login ids are random (`shortId()` e.g. `buddy-a1b2c3d4`), third-party files use deterministic hashes → matching id alone is not enough. Identity fields: `user_id`(CodeBuddy/WorkBuddy/LobsterAI/Raccoon/ZCode)、`uid`(Qoder/TRAE)、`userid`(Loomy)、`account_id`(Cline/MiniMax)、`sub`(Gemini, never email)、`api_key`(OpenCode account slot only).
- Gemini uses `sub` only; OpenCode anonymous slot `api_key` is always `public` → no identity, falls back to id; rotated tokens cannot be identities; undecidable → skip as "cannot determine".
- Modes `replace` / `merge`; only missing credentials are written, existing ones are not overwritten.

## 4 Quota

**One-click claim**: the title-bar "一键领取积分" processes in order; the summary lists units separately (ZCode is tokens, the rest are credits) — never sum across units (`+100.00MToken, +100积分` is not a bug).
**Lock permanent credits** (buddy/workbuddy/loomy): expiry within **<15 days** counts as temporary (spent first), the rest permanent; after locking only temporary is spent, and an empty wallet errors explicitly.
**Display list**: per-provider per-model switch, blacklist style defaulting to show-all, isolated per provider.

### 4.1 Doubao (full-chain measured 2026-12-22)

Plugin 2.56.261217 ships 10 doubao libs (doubao.js/-adapter/-bdms/-conversation/-cookie/-credits/-signin/-upstream); check-in is **pure HTTP, zero browser**. `fetch failed` is mostly Kaspersky MITM; `710010702` = no claimable campaign today (not a fault).

| Leg | Endpoint | Requirement |
|---|---|---|
| check-in | `POST https://www.doubao.com/alice/ug/campaign/landing/checkin` | must carry `a_bogus` signature (query `&a_bogus=`), body `{"scene":"pc_incentive_task_mvp_v3"}`, auth via cookie |
| status | `POST …/alice/ug/campaign/landing/get` | same signature; only enriches copy, cannot short-circuit check-in |
| balance | `POST https://www.doubao.com/alice/commerce/sale/subscription/overview/` | body `{"product_line":"membership"}`, **must be POST, GET is 404** |

- Signature: `doubao-bdms.js` runs the bundled official SDK (`doubao-bdms-sdk.173db50026.js`, sha256 pinned) inside `node:vm` calling `frontierSign` → `{'X-Bogus':…}`; before 2026-11-25 it was headless Chromium, that comment is stale.
- Balance needs no signature; `total_remaining_amount` is a comma-formatted string (`"4,003"`), `end_time` in ms; `category===3` is gifted.
- Device ids `device_id`/`web_id`/`tea_uuid` are deterministically derived (19 digits) from `accountKey` (=`sessionid`); **do not change accountKey**.
- Three states: `code:0 && checked_in:true`→claimed; `idempotent:true && checked_in:false`→already-claimed; `code:710010702`→inactive (check tomorrow); `code:710012001`→login expired (re-import cookie); anything else failed.
- **TLS interception**: local Kaspersky MITM (`issuer: Kaspersky Anti-Virus Personal Root Certificate`), 5 of 12 calls cut → node `SELF_SIGNED_CERT_IN_CHAIN`. curl reads the system store, Node undici does not. Fix: hand-write a script with `node --use-system-ca` (Node 24.22.1 supports it); **the DSH host process cannot change startup args → panel claim still fails probabilistically, just retry (check-in is idempotent)**. Do not disable Kaspersky scanning, do not set `NODE_TLS_REJECT_UNAUTHORIZED=0`.
- Parsing credentials: `DOUBAO_ACCOUNT_*` in `.credentials.yaml` are single-quoted multi-line folded scalars; direct JSON.parse blows up (`Bad control character`) → take the first content from the key line, join continuation lines indented >4 with `' '`, strip the outer single quotes, then JSON.parse.
- Argument shapes: `probeDoubaoSession(rawCredential, opts)` wants a **JSON string**; `fetchDoubaoBalanceDetailed(credential, opts)` wants an **object**.
- Local account `doubao-101ce7fd` (`DOUBAO_ACCOUNT_94FCA350`, `refreshable:false`): balance `"0"`, `summaries: []` → not in the membership quota system; status `code:0` no campaign → nothing to claim right now (not a code bug).
- Cookie import: never let headless / short paths / junctions read the Edge default profile (wipes the whole store) → back up `Network\Cookies`+`Local State` first; Edge v20 App-Bound needs `MicrosoftEdgeElevationService` (COM activate `{1FCBE96C-1697-43AF-9140-2897C7C69767}`, no UAC); use a temporary extension `--load-extension` + `chrome.cookies.getAll({})`, `host_permissions` must include both http and https `*.doubao.com`. Import: `jethub_rpc.mjs account.create`, payload `{provider:'doubao',mode:'cookie',cookie}`.
- Switches: `autoCheckinExcluded` (default in-chain false) / `COSTLY_CHECKIN_PROVIDERS = new Set(['zcode','doubao'])` (no retry on failure) / `doc.doubaoEnabled` tri-state (true force on / false force off / absent follow registry).

### 4.2 TRAE credits "not moving"

Three effects stacked: ① the UI sums all accounts (7 accounts 9804.47, lowest single 297); ② check-in adds +100 per account per day (+700/day) offsetting consumption; ③ `creditMultiplier` 0.06 is tiny and only the earliest-expiring pack (100-credit packs) is consumed, single requests cost single-digit credits.
**Read `usage.credits_amount` (= used), not the total balance.** Credentials live only in `.credentials.yaml` `TRAE_ACCOUNT_*`; `.trae-auth.cn.json`(11-04) / `.trae-pool.cn.json`(11-06) are dead files (`code:1001`/401, `out-of-credit` are stale caches).
Endpoints (read-only): `POST https://api.trae.cn/trae/api/v2/pay/ide_user_ent_usage` body `{"require_usage":true,"req_source":2}` → `user_entitlement_pack_list[]`, balance = ∑(credits_limit − credits_amount); `POST …/v2/ug/checkin_credits/status` body `{}` → `{checked_in,credits,enable}`.
Details: pack name from `entitlement_base_info.display_desc` (not `base.name`); `expire_time` is in seconds ×1000; `yearly_expire_time` always 0; `packList` empty array = true 0, non-array = structural anomaly (handle separately); the check-in claim response carries no credit amount, query status afterwards; `TRAE_CHECKIN_BUSY_CODE=9074` (300s cooldown).
Multiplier tiers: 0.06–0.1 (`deepseek-v4.1-flash` 0.06 / `mimo-v2.6-flash` 0.06 / `Doubao-Seed-Code` 0.06 / `glm-5.3-flash` 0.08 / `qwen3.8-flash` 0.08 / `DeepSeek-V4-Flash` 0.1); 0.15–0.51 (`mimo-v2.6-pro` 0.15 … `glm-5v-turbo` 0.51); 0.7+ (`glm-5` 0.7, `kimi-k3` 1.83, `qwen3.8-max` 1.5).
Codes: `1005` plan excludes model (switch model); `4008` daily quota exhausted (wait for reset / check in).

### 4.3 Qoder two sites, two ways to die

| Site | Error | Meaning | Action |
|---|---|---|---|
| qoder | `code:"QUOTA_EXCEEDED"` + `pricingUrl` | quota truly exhausted | buy plan / wait for reset |
| qodercn | `code:"QUEUE"` "queue wait timeout", streaming hangs 90s with 0 bytes | free tier has no peak priority | off-peak / upgrade |

Criteria: the two codes appear only in `qoder|` / `qodercn|` buckets; probe with `--max-time 20` non-streaming; do not put Qoder in the default model or health-check probes; official FAQ states Pro trial is one account per person. In `state.json`, an expired `modelRateLimits` timestamp ≠ unlimited (rate-limit marks do not cover empty quota or queue full).

## 5 Aggregate routing

**Wiring is a compile-time whitelist**: what actually takes effect is `WIRED_EXPIRY_PROVIDERS` in `src/aggregate-expiry.ts`, not `AGGREGATE_CHANNELS`; adding only the latter = invalid wiring, zero errors, zero logs.
- Currently 9: buddy / workbuddy / loomy / codearts / zcode / lobsterai / trae / accio / officeace.
- 7 with no reliable expiry excluded by default: qoder / qodercn / cline / raccoon / minimax / gemini / opencode (can be enabled per item manually, ranked after expiry-capable ones).
- Adding a channel requires three changes: `aggregate-expiry.ts` `WIRED_EXPIRY_PROVIDERS` + `aggregate-adapter.ts` `AGGREGATE_CHANNELS` + `provider-expiry.ts` `createProviderExpiry()` (`tests/unit/expiry-runtime-parity.spec.ts` locks parity).
- Two Autos: `aggregate/auto` (actively maintained, 9 providers, respects refuse-rotation switch, **has candidate-level failure switching**) vs `jet-hub-auto/auto` (previous gen, 5 hardcoded, no failure switching, `zero-output-guard.ts`); the model blacklist cannot turn off old auto. Once `jet-hub-auto/auto` appears in `dead-models.json` there is no UI recovery.
- Candidate order: by expiry (default, refreshed every 2 min while the panel is open — not a background timer) / by manual (strict order: dragged items all rank before undragged; saves on release). The two are saved separately. Context window takes the max among candidates (failure switching covers); reasoning tiers take the union, default high, translated per candidate.
- The `· <channel>` next to a model name is the preferred channel, not where it actually went; real history is in the usage badge.

## 6 codearts not viable

Quota not exportable (official FAQ) / WAF 403 by UA `TM.00000001` / refresh_token single-use rotation. `providerClosed.codearts=true`, 9 models disabled, 0 accounts. Alternative: `officeace` (Huawei Cloud OAuth PKCE, no manual check-in).

## 7 Gemini needs a proxy

The browser reads WinINET system proxy; the plugin's Node fetch/undici reads neither → browser auth works, panel fails.
- Option ① (recommended): Gemini panel → account card "Proxy" → fill address → "Test connection" → save; per-account; applies to login/renewal/credits/chat; the test hits Google endpoints (hitting ip-api gives false positive); affects Gemini only (separate from opencode proxy).
- Option ②: set `HTTPS_PROXY`/`HTTP_PROXY` before starting dsh so the new process inherits it.

## 8 Old package name `dsh-codearts-auth` upgrade

Profile `package.json` needs two places updated together: the `dependencies` key + `dsh.profile.bundles[]`. Both old / only one changed → `N entry did not activate`, `skippedBundles`, Jet Hub UI gone. Correct fix: `dsh plugin --profile <name> remove dsh-codearts-auth` + `add <repo url>`, per profile. First place to look in troubleshooting is the host log's `N entry did not activate`.

## 9 Local OpenAI gateway 8326

`GET /v1/models`、`/v1/reasoning-efforts`、`POST /v1/chat/completions`、`POST /v1/responses`. Auth `Authorization: Bearer` (`DSH_OPENAI_GATEWAY_API_KEY` or `$DSH_HOME\openai-gateway\api-key`). Opening in a browser returns 401, which is normal.
- Invalid port / wildcard host (`0.0.0.0`/`::`) → logs error and skips startup; Docker binds loopback by default (bind the container's own IP instead); request body cap **300 MiB** (413 `request_too_large`); keep-alive idle **120s**.
- Disable: `DSH_OPENAI_GATEWAY_ENABLED=0` or the settings toggle (`gatewayEnabled` in `state.json`).

## 10 Environment variables

`DSH_OPENAI_GATEWAY_ENABLED/HOST/PORT/API_KEY`、`DSH_HIDE_MODELS_WITHOUT_ACCOUNT`、`DSH_REASONING_LOOP_GUARD/AUTO_RESUME/AUTO_RESUME_MAX`(default 2)、`DSH_TRAE_CHANNELS`(default `solo_work_lite,solo_agent_remote`)、`DSH_TRAE_MAX_COMPLETION_TOKENS`(64000)、`ZCODE_CHROME_PATH`、`DSH_ZCODE_INTERNAL_CARRIER`、`DSH_TRAE_ROTATE_MACHINE_ID`。

## 11 Quick reference

| Symptom | First suspect → action |
|---|---|
| Edited `state.json`, no reaction | In-memory cache → restart DSH |
| A channel invisible in aggregate | Only edited `AGGREGATE_CHANNELS` → check `WIRED_EXPIRY_PROVIDERS` |
| Aggregate has candidates but won't use them | No expiry → excluded by default → enable manually |
| One model exhausted makes the whole account unusable | zcode buckets → check general quota |
| Second qoder account cannot claim | Device lock → separate machine |
| trae long context takes minutes per step / credits not moving | Prefix cache always 0 / §4.2 |
| trae balance `code:1001` / out-of-credit | Read a dead file → use `.credentials.yaml` |
| Doubao check-in `fetch failed` intermittently | Kaspersky MITM → `node --use-system-ca`; panel can only retry |
| Doubao `710010702` | No campaign, not a fault |
| Doubao balance 0 / 404 | Account has no plan / used GET |
| Doubao cookie import wiped the whole store | Read Edge default profile → back up first, use temp extension |
| loomy login expired | SMS cannot auto-renew → manual re-login |
| 8326 open 401 / 413 | Expected / history has big images → new session |
| accio answers off-topic despite image | Model `multimodal:false` → switch model |
| Gemini browser auth OK, panel fails | undici ignores system proxy → account card proxy |
| Jet Hub gone after upgrade | Two old package-name spots in profile → `dsh plugin remove/add` |
| Imported backup has duplicate accounts | Dedup by id only → three-layer dedup |

## 12 Discipline

Read the matching README section first; restart DSH after editing `state.json`; three changes when adding a channel; never touch `jet-hub-auto/auto` in `dead-models.json`; never bind 8326 to a wildcard; upgrades overwrite lib (keep patches as scripts); configure Gemini proxy per account only; before declaring Doubao dead check the error code (`710010702` / `fetch failed` → do not re-login, do not delete account); do not disable Kaspersky HTTPS scanning, do not set `NODE_TLS_REJECT_UNAUTHORIZED=0`.

**One-liner**: this layer answers "how accounts are kept, how credits are claimed, how aggregate picks, how 8326 stays reachable".

---

# providers-hub 渠道运维

## 0 三层归属

登录态 provider → **providers-hub 适配器（25 个，18 渠道）** → **8326 网关**（本 skill）→ **New API :3000**（dsh-newapi-gateway）→ llm-pi-ai。

| 症状 | 归谁 |
|---|---|
| 登录态过期 / 签到没领到 / 账号池不重读 / 聚合不用这家 / 8326 连不通 | 本 skill |
| 模型列表少 / 删了又回来 / `.credentials.yaml` 报错 / DSH 起不来 / TTFT 慢 | dsh-gateway-management |
| 渠道挂 / 额度完 / 加新厂商 / 请求日志 | dsh-newapi-gateway |

**权威源**：插件 README（1124 行，属插件包、升级会变）只给锚点：安装升级 L43-176｜18 渠道 L383-521｜领取 L523-541｜Gemini L542-606｜聚合 L607-763｜8326 L764-862｜环境变量 L903-931｜备份判重 L932-1085｜Docker L784-814｜开发 L1086-1124。**`docs/implementation-notes.md` 不在包内**；accio 实测在 `docs/agent-notes/providers-accio.md`。
其它源：`%USERPROFILE%\.dsh\profiles\desktop\node_modules\dsh-providers-hub\lib\*.js`；`$DSH_HOME\jet-hub\state.json`。

## 1 三分钟自检

```powershell
(Get-Content "$env:USERPROFILE\.dsh\profiles\desktop\node_modules\dsh-providers-hub\package.json" -Raw | ConvertFrom-Json).version
$s = Get-Content "$env:USERPROFILE\.dsh\jet-hub\state.json" -Raw | ConvertFrom-Json
$s.accounts.PSObject.Properties | % { "{0,-14} 账号 {1,2}" -f $_.Name, @($_.Value).Count }
(Invoke-WebRequest http://127.0.0.1:8326/v1/models -TimeoutSec 5).StatusCode
Select-String "$env:USERPROFILE\.dsh\profiles\desktop\node_modules\dsh-providers-hub\lib\aggregate-expiry.js" -Pattern 'WIRED_EXPIRY_PROVIDERS' -Context 0,3
```
8326 返回 **401 正常**（无 Bearer）；200 异常；连接被拒 = 没起。

## 2 18 渠道矩阵

| id | 登录 | 积分 | 限制 |
|---|---|---|---|
| codearts | 浏览器回调 | 余额+签到 | 额度不可导出（§6） |
| buddy | 浏览器授权+轮询 | 余额+签到+任务+锁定永久 | 图片✅ |
| workbuddy | 同上 | 余额+锁定永久 | 无签到 |
| lobsterai | 浏览器回调 | 余额+签到 | 不支持图片 |
| qoder / qodercn | 设备码轮询 | 余额+每日领取 | 物理单设备锁 `SAME_PERSON_ALREADY_CLAIMED`；额度会烧光；cn 高峰 `QUEUE` |
| trae | 浏览器回调 | 余额+签到 | 前缀缓存恒 0 |
| cline | WorkOS 设备码 | 余额 | 只进过 AGGREGATE_CHANNELS，未进白名单 |
| loomy | 短信验证码 | 余额两池+每日+新手任务 | 唯一不能自动续期 |
| raccoon | 微信扫码/短信 | 余额+一次性登录奖励 | 无可靠到期 → 聚合默认不参与 |
| minimax / minimaxintl | OAuth 设备码+PKCE | 余额+每日签到 | 部分模型支持图片 |
| zcode | OAuth 设备码 | 余额+每日领取 | 额度按模型分桶；需浏览器产验证参数 |
| opencode | — | 余额 | 无到期时刻 |
| gemini | 浏览器回调 | 余额 | 必须过墙（§7） |
| officeace | 华为云 OAuth PKCE | 余额+自动领取 | 无手动签到入口 |
| accio | 浏览器回调 | 余额三类桶 | 无签到；`multimodal:false` 静默忽略图片并幻觉 |
| qiniu | 粘贴 API Key | 无 | 用量只在控制台 |

- **qoder 设备锁**：同机第一个账号领完后其余 `SAME_PERSON_ALREADY_CLAIMED`，重登无用，只能分设备。
- **trae 前缀缓存恒 0**（2026-10-26 起 `cache_read_input_tokens`=0，对照组 buddy 97.6%），长上下文每步全量重算；`prompt_cache_key` 无效 → 别当长跑主力。
- **zcode 验证参数**：`ZCODE_CHROME_PATH` 绝对路径（候选链 env → SCOOP → PATH 反推 → ~/scoop → 系统 Chrome/Chromium/Brave/Edge），**设完必须重启 `dsh web`** 且新进程继承。
- **zcode 分桶**：8M 分 `GLM-5.3` 3M / `GLM-5.3-Flash` 5M（`capabilities: ["model:<模型>"]`），某模型烧光只标该模型；有不限定模型的通用额度则都可用。

## 3 账号池

**`account-pool.js:498` 的 `if (this.loaded) return`** → 进程内存旧副本，永不重读盘。**改 `state.json` 必须重启 DSH**（或 GUI 重新登录）。多 profile 永久积分锁定单独存 `jet-hub\*.json`，别合并。

**合并导入三层判重**（`src/backup.ts importBackup({mode:'merge'})`）：① 已有 `id`；② 已有身份（provider+身份字段）；③ 备份文件内部重复 id。插件登录 id 随机（`shortId()` 如 `buddy-a1b2c3d4`），第三方文件是确定性哈希 → 只按 id 不够。身份字段：`user_id`(CodeBuddy/WorkBuddy/LobsterAI/Raccoon/ZCode)、`uid`(Qoder/TRAE)、`userid`(Loomy)、`account_id`(Cline/MiniMax)、`sub`(Gemini，不取 email)、`api_key`(OpenCode 仅账号槽)。
- Gemini 只认 `sub`；OpenCode 匿名槽 `api_key` 恒为 `public` → 不产生身份，退回按 id；轮换令牌不能当身份；判不出按「无法判断」跳过。
- 模式 `replace` / `merge`，只写要新增的凭据，已有不覆盖。

## 4 额度

**一键领取**：标题栏「一键领取积分」顺序处理；汇总按单位分列（ZCode 是 token，其余积分），不跨量纲求和（`+100.00MToken, +100积分` 不是 bug）。
**锁定永久积分**（buddy/workbuddy/loomy）：距扣费截止 **<15 天**算临时（优先消耗），其余永久；锁定后只烧临时，用完明确报错。
**显示列表**：每 provider 逐模型开关，黑名单制默认全显示，按 provider 隔离。

### 4.1 豆包（2026-12-22 全链路实测）

插件 2.56.261217 自带 10 个豆包 lib（doubao.js/-adapter/-bdms/-conversation/-cookie/-credits/-signin/-upstream）；签到是**纯 HTTP，零浏览器**。`fetch failed` 多是卡巴斯基 MITM；`710010702` = 今天没有可领活动（非故障）。

| 腿 | 端点 | 要求 |
|---|---|---|
| 签到 | `POST https://www.doubao.com/alice/ug/campaign/landing/checkin` | 必须带 `a_bogus` 签名（query `&a_bogus=`），body `{"scene":"pc_incentive_task_mvp_v3"}`，鉴权靠 cookie |
| 状态 | `POST …/alice/ug/campaign/landing/get` | 同签名；只丰富文案，不能短路签到 |
| 余额 | `POST https://www.doubao.com/alice/commerce/sale/subscription/overview/` | body `{"product_line":"membership"}`，**必须 POST，GET 404** |

- 签名：`doubao-bdms.js` 把内置官方 SDK（`doubao-bdms-sdk.173db50026.js`，sha256 钉扎）丢 `node:vm` 跑 `frontierSign` → `{'X-Bogus':…}`；2026-11-25 前是 headless Chromium，那段注释已过时。
- 余额不需要签名；`total_remaining_amount` 是带千分位字符串（`"4,003"`），`end_time` 毫秒；`category===3` 赠送。
- 设备号 `device_id`/`web_id`/`tea_uuid` 由 `accountKey`(=`sessionid`) 确定性派生（19 位），**别改 accountKey**。
- 三态：`code:0 && checked_in:true`→claimed；`idempotent:true && checked_in:false`→already-claimed；`code:710010702`→inactive（明天再看）；`code:710012001`→登录过期（重导 cookie）；其余 failed。
- **TLS 劫持**：本机卡巴斯基 MITM（`issuer: Kaspersky Anti-Virus Personal Root Certificate`），12 次里 5 次被掐 → 节点 `SELF_SIGNED_CERT_IN_CHAIN`。curl 读系统证书库、Node undici 不读。修法：手写脚本 `node --use-system-ca`（Node 24.22.1 支持）；**DSH 宿主进程改不了启动参数 → 面板领取仍会概率失败，重试即可（签到幂等）**。别关卡巴扫描、别设 `NODE_TLS_REJECT_UNAUTHORIZED=0`。
- 解析凭据：`.credentials.yaml` 的 `DOUBAO_ACCOUNT_*` 是单引号跨行折叠标量，直接 JSON.parse 炸（`Bad control character`）→ 从键行取首次内容，收缩进 >4 的续行 `join(' ')`，去首尾单引号再 JSON.parse。
- 入参形状：`probeDoubaoSession(rawCredential, opts)` 要 **JSON 字符串**；`fetchDoubaoBalanceDetailed(credential, opts)` 要 **对象**。
- 本机账号 `doubao-101ce7fd`（`DOUBAO_ACCOUNT_94FCA350`，`refreshable:false`）：余额 `"0"`、`summaries: []` → 不在会员额度体系内；状态 `code:0` 无活动 → 当前领不到任何积分（不是代码问题）。
- 导入 cookie：别用 headless/短路径/junction 读 Edge 默认 profile（会清空整库）→ 先备份 `Network\Cookies`+`Local State`；Edge v20 App-Bound 需 `MicrosoftEdgeElevationService`（COM 激活 `{1FCBE96C-1697-43AF-9140-2897C7C69767}`，不用 UAC）；走临时扩展 `--load-extension` + `chrome.cookies.getAll({})`，`host_permissions` 同时含 http 与 https 的 `*.doubao.com`。导入：`jethub_rpc.mjs account.create`，payload `{provider:'doubao',mode:'cookie',cookie}`。
- 开关：`autoCheckinExcluded`（默认进链 false）/ `COSTLY_CHECKIN_PROVIDERS = new Set(['zcode','doubao'])`（失败不重试）/ `doc.doubaoEnabled` 三态（true 强制开 / false 强制关 / 缺省跟随 registry）。

### 4.2 TRAE 积分「不动」

三条叠加：① 界面是多账号加总（7 个账号 9804.47，最低单号 297）；② 签到每号每天 +100（合计 +700/天）把消耗补平；③ `creditMultiplier` 0.06 极低 + 只扣 `expire_time` 最早的包（100 分包），单次个位数积分。
**看 `usage.credits_amount`（= used），别看总余额。** 凭据只在 `.credentials.yaml` 的 `TRAE_ACCOUNT_*`；`.trae-auth.cn.json`(11-04) / `.trae-pool.cn.json`(11-06) 是死文件（`code:1001`/401、`out-of-credit` 是陈旧缓存）。
端点（只读）：`POST https://api.trae.cn/trae/api/v2/pay/ide_user_ent_usage` body `{"require_usage":true,"req_source":2}` → `user_entitlement_pack_list[]`，余额 = ∑(credits_limit − credits_amount)；`POST …/v2/ug/checkin_credits/status` body `{}` → `{checked_in,credits,enable}`。
细节：包名取 `entitlement_base_info.display_desc`（不是 `base.name`）；`expire_time` 秒级×1000；`yearly_expire_time` 恒 0；`packList` 空数组=真 0、非数组=结构异常（分开处理）；签到 claim 响应不含积分数，要补查 status；`TRAE_CHECKIN_BUSY_CODE=9074`（冷却 300s）。
倍率档：0.06~0.1（`deepseek-v4.1-flash` 0.06 / `mimo-v2.6-flash` 0.06 / `Doubao-Seed-Code` 0.06 / `glm-5.3-flash` 0.08 / `qwen3.8-flash` 0.08 / `DeepSeek-V4-Flash` 0.1）；0.15~0.51（`mimo-v2.6-pro` 0.15 … `glm-5v-turbo` 0.51）；0.7+（`glm-5` 0.7、`kimi-k3` 1.83、`qwen3.8-max` 1.5）。
码：`1005` 套餐不含此模型（换模型）；`4008` 日配额耗尽（等重置/签到）。

### 4.3 Qoder 两站两种死法

| 站 | 报错 | 含义 | 应对 |
|---|---|---|---|
| qoder | `code:"QUOTA_EXCEEDED"` + `pricingUrl` | 额度真烧光 | 买套餐/等重置 |
| qodercn | `code:"QUEUE"`「排队等待超时」，流式 90 秒 0 字节挂死 | 免费档无高峰期优先响应 | 换非高峰/升级 |

判据：两码分别只在 `qoder|` / `qodercn|` 桶；探活 `--max-time 20` 且非流式；别把 Qoder 放默认模型/巡检探针；官方 FAQ 明写 Pro 试用每位用户仅限一个账号。`state.json` 里 `modelRateLimits` 时间戳过期 ≠ 没被限（限速标记管不到额度空/队列满）。

## 5 聚合路由（aggregate）

**接线是编译期白名单**：真正生效的是 `src/aggregate-expiry.ts` 的 `WIRED_EXPIRY_PROVIDERS`，不是 `AGGREGATE_CHANNELS`；只加后者 = 无效接线零报错零日志。
- 当前 9 家：buddy / workbuddy / loomy / codearts / zcode / lobsterai / trae / accio / officeace。
- 7 家无可靠到期默认不参与：qoder / qodercn / cline / raccoon / minimax / gemini / opencode（可逐条手工打开，排在能算临期的之后）。
- 接新渠道三处同改：`aggregate-expiry.ts` `WIRED_EXPIRY_PROVIDERS` + `aggregate-adapter.ts` `AGGREGATE_CHANNELS` + `provider-expiry.ts` `createProviderExpiry()`（`tests/unit/expiry-runtime-parity.spec.ts` 锁一致性）。
- 两个 Auto：`aggregate/auto`（活跃维护，9 家，尊重拒绝轮换开关，**有候选级失败切换**）vs `jet-hub-auto/auto`（上一代 5 家硬编码，无失败切换，`zero-output-guard.ts`）；模型黑名单关不掉旧 auto。`dead-models.json` 出现 `jet-hub-auto/auto` 后无界面可恢复。
- 候选顺序：按临期（默认，面板打开期间每 2 分钟刷新，不是后台定时器）/ 按手工（严格序：拖过的全排在没拖过的之前；松手即保存）。两种分别保存。上下文窗口取候选最大值（失败切换兜住）；思考档位取并集、默认 high、逐候选翻译。
- 模型名旁 `· <渠道>` 是首选渠道，不是实际发往渠道；真实历史看用量徽标。

## 6 codearts 不可行

额度不可导出（官方 FAQ）/ WAF 按 UA 403 `TM.00000001` / refresh_token 一次性轮换。`providerClosed.codearts=true`、9 模型禁用、账号 0。替代：`officeace`（华为云 OAuth PKCE，无手动签到）。

## 7 Gemini 必须过墙

浏览器读 WinINET 系统代理；插件 Node fetch/undici 两者都不读 → 浏览器能授权、面板失败。
- 配法①（推荐）：Gemini 面板 → 账号卡片「代理」→ 填地址 →「测试连接」→ 保存；每账号独立；作用登录/续期/积分/对话；测试打的是 Google 端点（打 ip-api 会假阳性）；只作用于 Gemini（与 opencode 代理独立）。
- 配法②：启动 dsh 前设 `HTTPS_PROXY`/`HTTP_PROXY`，新进程继承。

## 8 旧包名 `dsh-codearts-auth` 升级

profile `package.json` 两处必须同改：`dependencies` 键 + `dsh.profile.bundles[]`。两处都旧 / 只改一处 → `N entry did not activate`、`skippedBundles`、Jet Hub 界面消失。正解：`dsh plugin --profile <name> remove dsh-codearts-auth` + `add <仓库地址>`，逐个 profile 走。排障第一现场是宿主日志的 `N entry did not activate`。

## 9 本机 OpenAI 网关 8326

`GET /v1/models`、`/v1/reasoning-efforts`、`POST /v1/chat/completions`、`POST /v1/responses`。鉴权 `Authorization: Bearer`（`DSH_OPENAI_GATEWAY_API_KEY` 或 `$DSH_HOME\openai-gateway\api-key`）。浏览器直接开 401 正常。
- 非法端口/通配 host(`0.0.0.0`/`::`) → 记录错误并跳过启动；Docker 默认只绑回环（要绑容器自身 IP）；请求体上限 **300 MiB**（413 `request_too_large`）；keep-alive 空闲 **120s**。
- 关闭：`DSH_OPENAI_GATEWAY_ENABLED=0` 或设置页开关（`state.json` 的 `gatewayEnabled`）。

## 10 环境变量

`DSH_OPENAI_GATEWAY_ENABLED/HOST/PORT/API_KEY`、`DSH_HIDE_MODELS_WITHOUT_ACCOUNT`、`DSH_REASONING_LOOP_GUARD/AUTO_RESUME/AUTO_RESUME_MAX`(默认 2)、`DSH_TRAE_CHANNELS`(默认 `solo_work_lite,solo_agent_remote`)、`DSH_TRAE_MAX_COMPLETION_TOKENS`(64000)、`ZCODE_CHROME_PATH`、`DSH_ZCODE_INTERNAL_CARRIER`、`DSH_TRAE_ROTATE_MACHINE_ID`。

## 11 速查

| 现象 | 第一嫌疑人 → 动作 |
|---|---|
| 改 `state.json` 没反应 | 内存缓存 → 重启 DSH |
| 某渠道在聚合里看不到 | 只改了 `AGGREGATE_CHANNELS` → 查 `WIRED_EXPIRY_PROVIDERS` |
| 聚合有候选但不用 | 无临期默认不参与 → 手工打开 |
| 某模型烧光整个号不可用 | zcode 分桶 → 查通用额度 |
| 第二个 qoder 号领不到 | 设备锁 → 分设备 |
| trae 长上下文单步几分钟 / 积分不动 | 前缀缓存恒 0 / §4.2 |
| trae 查余额 `code:1001` / out-of-credit | 读了死文件 → 用 `.credentials.yaml` |
| 豆包签到 `fetch failed` 时好时坏 | 卡巴斯基 MITM → `node --use-system-ca`；面板只能重试 |
| 豆包 `710010702` | 无活动，不是故障 |
| 豆包余额 0 / 404 | 账号无套餐 / 用了 GET |
| 豆包 cookie 导入后整库被清 | 读了 Edge 默认 profile → 先备份、走临时扩展 |
| loomy 登录过期 | 短信不能自动续期 → 手动重登 |
| 8326 打开 401 / 413 | 预期 / 历史有大图 → 新会话 |
| accio 有图却答非所问 | 模型 `multimodal:false` → 换模型 |
| Gemini 浏览器能授权回面板失败 | undici 不读系统代理 → 账号卡片配代理 |
| 升级后 Jet Hub 消失 | profile 两处旧包名 → `dsh plugin remove/add` |
| 导入备份账号重复 | 只按 id 判重 → 三层判重 |

## 12 纪律

先读 README 对应段；改 `state.json` 后重启 DSH；接新渠道三处同改；别碰 `dead-models.json` 的 `jet-hub-auto/auto`；8326 别绑通配；升级会覆盖 lib（补丁留脚本）；Gemini 只配账号级代理；判豆包挂了先看错误码（`710010702` / `fetch failed` 不重登不删号）；别关卡巴 HTTPS 扫描、别设 `NODE_TLS_REJECT_UNAUTHORIZED=0`。

**一句话**：这一层管「账号怎么维持、额度怎么领、聚合怎么选、8326 怎么通」。
