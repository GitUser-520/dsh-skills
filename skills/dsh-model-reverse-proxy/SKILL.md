---
name: dsh-model-reverse-proxy
description: |
  Onboarding and troubleshooting for the model reverse-proxy gateway: per-vendor symptoms, causes, fixes and pitfalls (trae / buddy / workbuddy / loomy / raccoon / minimax / zcode / qoder / codearts / officeace / gemini / cloudbase / accio / lobsterai / cline / opencode / qiniu). Triggers: reverse proxy, model proxy, relay, channel, cannot onboard, 4011, 2001, TRANSPORT, empty response, empty content, thinking only, tool call error, parameters, image unsupported, invalid model name, provider_model_name, model list incomplete, fallback table, bulk disable, deleted models return, account-selection deadlock, free model failure, probe, health check. Only covers cannot connect / call fails / why the error. Model selection and pricing -> dsh-model-selection; gateway operations -> dsh-gateway-management; account pool / credits / aggregate -> dsh-providers-hub-channels; probe and forensic method -> gateway-diagnosis-discipline.
  模型反向代理网关的接入与排障：按厂商收录故障现象、原因、解法与踩坑（trae / buddy / workbuddy / loomy / raccoon / minimax / zcode / qoder / codearts / officeace / gemini / cloudbase / accio / lobsterai / cline / opencode / qiniu）。触发词：反向代理、模型代理、中转、渠道、接不进来、调不通、4011、2001、TRANSPORT、空响应、正文空、只有思考、工具调用报错、parameters、不支持图片、模型名无效、provider_model_name、模型列表不全、兜底表、批量禁用、删除的模型又回来、选号死锁、免费模型失败、探活、探针。只管「接不进来 / 调不通 / 报错为什么」。选型计价 → dsh-model-selection；网关运维 → dsh-gateway-management；账号池/额度/聚合 → dsh-providers-hub-channels；探针与取证方法 → gateway-diagnosis-discipline。
license: MIT
user-invocable: true
disable-model-invocation: false
metadata:
  version: 7.0.0
  language_support: [en, zh]
  verified: 2026-12-23
---
# Model Reverse Proxy: Onboarding and Troubleshooting

## 0 Five rules first

1. **"The probe says it's broken" ≠ "it is broken"**: probes lie in two ways — wrong path (testing a private SSE provider through the 8326 generic exit), wrong size (`max_tokens≤200` is judged a side request and skips compression). See `gateway-diagnosis-discipline`.
2. **trae's real path is DSH host → bili compression → upstream**; 8326 generic exit always returns 502 for trae — false negative. Health checks read real traffic for trae only; **never send probes to trae**.
3. **passthrough / bypassing bili compression is forbidden** (D-015): `billion-context.json` must never contain `passthrough: true`; after reload `routes: []`.
4. **Locate the layer before attributing**; a changed error shape is intelligence; symptom relief ≠ root cause removed; one variable at a time.
5. Write ops: backup → syntax check → restart → re-test; never call `ExchangeToken` yourself (rotation kicks live sessions).

**Layer fingerprints**: local port/process (`ECONNREFUSED`) → local gateway (`502 + code:TRANSPORT`) → adapter/protocol (`400` naming a field) → auth/headers (`401 + business code` / `4011`) → upstream admission (**`200 + SSE event:error`**, must read body).
`401 + code:1001` = token invalid/expired; `200 + SSE 4011` = rate limit (4xx checks miss it); `502 + TRANSPORT upstream returned no events` = gateway passed through but upstream sent zero events. 4011's 60s cooldown produces a dead loop where "unlock time is always now + 60s".

## 1 Onboarding a vendor: six checks + config

| # | Check | How | Failure meaning |
|---|---|---|---|
| 1 | non-stream short | `max_tokens:512, stream:false` (not 64) | endpoint/auth wrong |
| 2 | non-stream long | `max_tokens:2048+` | thinking ate the budget |
| 3 | streaming | `stream:true` yields deltas | streaming-only / frame format differs |
| 4 | tool calls | function schema | `parameters` must be stringified |
| 5 | vision | color order / digit recognition | modality not declared |
| 6 | concurrency/rate | fire 4–6 times (0.5s apart) | account tier too low (single-digit RPM, see 1.1) |

Three shapes: `openai-completions`｜`anthropic-messages`｜login-state channel (adapter/account pool). `node_modules\@deepseek-ai\*` under the DSH install is built-in; do not delete.
Missing `Content-Type` returns **405**; take model names from `/v1/models` (suffix `-Event`); endpoint 403 `Workspace endpoint access denied` → try the public endpoint; 200 chat returning `Arrearage` = account in arrears.
**New-account trap**: `/v1/models` listing ≠ callable; `429 … limit: 3`, the 2nd–4th rapid call gets 429 → tier too low, switch channel instead of adding sleeps.
**Config determines capability**: set both provider `defaultInput` and model `input` (default `["text"]`); `contextWindow` (allocated window) ≠ `maxContextWindow` (capability cap); catalog stuck on fallback → get the real HTTP status first, **do not add models to the fallback table**; bulk disable is a blacklist (only stores `true`) → direct `state.json` edits get overwritten, restart immediately and avoid the GUI; missed models come from the yml static list → edit yml; vendor id changes make new ids reappear.
**Protocol differences**: Buddy always sends `thinking:{type:'enabled'}` → first token then long thinking; Trae only sends `reasoning_effort` → thinks fully then emits, **judging on first token will mislead**; `provider_model_name` is the real model; `parameters of type string` → `JSON.stringify`; streaming tool_calls accumulate per frame (`index` may start at 1); empty content with reasoning only → compute `reasoning_tokens == completion_tokens`, raise `max_tokens≥2048` and retest → `finish_reason:stop` still empty = genuinely empty upstream turn; do not add `prompt_cache_key`; forced-thinking vendors: disabling thinking → 400, `reasoning_effort` defaults max, `n` must be 1, no `stop`, multi-turn tool calls must return the full assistant message verbatim (including `reasoning_content`+`tool_calls`).
**Account selection**: manual order (default) / balance tiers (buddy, loomy) / session affinity (zcode). Filter `enabled` → not banned → `modelRateLimits[modelId]` not expired; order = `state.json` `accounts` array order. `modelRateLimits` is the only persistent way to take an account out; both implementations must be synced. **Free-model deadlock**: free models skip balance tiering and loop over the first parseable account; empty-stream `TRANSPORT` is not in the rotatable error set (only 1005/4008/4011) → no cooldown written. Localize in five steps: align ledger by "channel × account × model" → look for gaps by day → check order/`enabled`/`modelRateLimits` → model labeled "· free" → channel is secondary. Four fix levels: move to end / write short expiry / add empty-stream to rotatable set / free loop adds failure demotion (wiped on upgrade).
**Probe false negatives**: ledger `direct|provider|account|model` (real calls) vs `gateway|…` (8326 probes) must not be mixed. `max_tokens≤200` → side request. `TRAFFIC-OK` (real upload within 15 min, 0 errors / error rate <10%) / `TRAFFIC-WARN` / `TRAFFIC-IDLE` (>1h without upload). **Never probe the channel running the current session.** Probes always `stream:true` + parse `error` in `data:` frames; Bearer from `%USERPROFILE%\.dsh\openai-gateway\api-key`. Same-channel multi-model comparison: all fail → upstream degraded; only one model 100% fails → selection deadlock.
**`creditMultiplier` cannot be compared across channels**: trae is off-peak pricing that doubles at peak, workbuddy is a flat discounted rate all day; the only safe comparison is two generations in the same channel at the same time.

## 2 trae

**Path**: DSH host → bili compression → upstream private SSE (`metadata`/`timing_cost`/`output`/`token_usage`/`done`/`error`); bili parses as OpenAI, reads 0 chars → retry → 502. **"bili false report" holds only when the patch is in place**: `sse-flat-terminal` missing → flat terminal frame `{"finish_reason":"stop"}` unrecognized → `sawDone=false` → every round judged truncated → `TRANSPORT`. **Check `bili_doctor` `needsPatch` first.**
`X-Device-Id` must be 15 digits (`deriveDeviceId15(uid)`, salt `devid`), never raw 32-hex; fixed in 2.56+.
The patch is necessary but not sufficient: after all 39 sites, "millisecond 502" becomes "4–19s 502 + `stream silent 15000ms`" → changed symptom is a new problem, do not roll back.
`DSH_TRAE_CHANNELS` default `solo_work_lite,solo_agent_remote`; `DSH_TRAE_MAX_COMPLETION_TOKENS=64000`; without `DSH_TRAE_ROTATE_MACHINE_ID` machine_id stays gen 0. Two chat routes: catalog models go to `…/api/ide/v2/llm_raw_chat` (`model_name=<config>__dev|__max`, `config_source=1`, `conversation_id`, raw headers); entries without catalog metadata fall back to `…/api/agent/v3/llm_utils_chat` (`config_name`).

**Error codes**:

| Code | Meaning | Action |
|---|---|---|
| 1005 | plan excludes this model | switch model, no waiting |
| 4008 | `ide_credits` daily quota exhausted | wait for reset / check in |
| 4011 | rate limit / auth (200 + SSE error) | triage per §2.1; catalog models must use `llm_raw_chat` |
| 2001 | new-user promo identity missing | switch model; no machine_id change / re-login / cooldown |
| 4001 | channel/param error (incl. content string) | check channel, content transform module, stringify parameters |
| TRANSPORT empty stream | upstream zero events or parser reads none | check `needsPatch` first, then same-channel multi-model compare |
| 4026 | context length exceeded | go through bili compression, never passthrough full body |
| 9074 | check-in crowd | 300s cooldown |

2001 is not in the rotatable set → after 5 retries "this round failed". 4001 content string: upstream wants an array → egress transform `[{type:"text",…}]`; module load failure is fail-open (log `cannot load module … skipping, fail-open`).

**Header literal whitelist**: `X-Device-Type` only accepts all-lowercase `linux` (`macos`/`windows`/`Linux`/`darwin` all get 4011) → never normalize case. Order: check-in/usage confirms auth layer alive → try highest-balance account → same account with multiple function names → single-variable header comparison.

**Credits "not moving"**: multi-account sum + check-in +100 per account per day (+700/day) + multiplier 0.06–0.1 spending only the earliest-expiring pack. **Read `usage.credits_amount`**; credentials only in `.credentials.yaml` `TRAE_ACCOUNT_*` (`.trae-auth.cn.json`/`.trae-pool.cn.json` are dead files). Endpoints: `POST …/v2/pay/ide_user_ent_usage` (body `{"require_usage":true,"req_source":2}`), `POST …/v2/ug/checkin_credits/status`. Details: pack name from `entitlement_base_info.display_desc`; `expire_time` seconds ×1000; `packList` empty array vs non-array handled separately; check-in response has no credits; three multiplier tiers (0.06–0.1 / 0.15–0.51 / ≥0.7). `cache_read_input_tokens` was always 0 → do not use as long-run main.

### 2.1 ★ 4011 false rate limit triage and the raw_chat route (verified 2026-12-23)

**One line**: the 4011 text says "rate limit", but the real cause is often **request shape** (route + model-name form), not quota and not cooldown.

| Form | Criteria | Action |
|---|---|---|
| A false limit · wrong route | balance>0, enabled, cooldown expired, 4011 constant, pool abandoned after 1–2 tries per account (3 rotations × short cooldown, no outer retry) | raw_chat fix |
| B device-id form | outbound `X-Device-Id` is 32-hex | `traeChatDeviceId` / `deriveDeviceId15(uid)` |
| C really used up today | 4011 + same account works on another model + self-heals at 00:00 next day | wait, no code change |
| D header literal | single-variable header comparison all fail, only `linux` passes | header whitelist above |

**Form-A exclusion chain**: ① confirm new code loaded (`trae-adapter.js` mtime earlier than host process start); ② grep `bili.log` for `llm_utils_chat` — `forward POST` present ⇒ not a compression bypass; ③ ledger `direct|trae|*` bucket; ④ `state.json` accounts enabled and `modelRateLimits` expired; ⑤ credential uid all digits, JWT `p.data.id`==uid, not expired; ⑥ `auto-checkin.json` processed this round; ⑦ raw error text only exists in session event `assistant/attempt` `providerError` (`code=4011`, `code: QUOTA_EXCEEDED`) — decompress `session.v4.jsonl.zstd` (node `zlib.zstdDecompressSync`) and grep `4011`; ⑧ external reference `Ebony-Vinyl/dsh-our-free-model` issue #1408/#1400 (raw_chat), #1182 (boot scope, unsolvable).

**What to change** (`…\dsh-providers-hub\lib\`):
- `trae.js`: constants `TRAE_RAW_CHAT_PATH='/api/ide/v2/llm_raw_chat'`, `TRAE_RAW_IDE_VERSION='3.4.28'`, `TRAE_RAW_IDE_VERSION_CODE='20261130'`; `traeRawChatHeaders(credential, product, channel, machineIdGeneration=0)` (override `X-Ide-Version`/`X-Ide-Version-Code`/`X-App-Version-Code`, add `X-Plugin-Channel:'desktop'`, `X-App-Function`/`X-Ide-Function`=channel, `X-Request-Id`, `X-Custom-Trace-Id`, `X-Flow-Traceparent`); `traeChatDeviceId` (`/^\d{15}$/` as-is else derived), `traeChatMachineId` (`/^[0-9a-f]{64}$/` as-is else `sha256('trae-chat-machine:'+seed)`), `traeChatIdentitySeed` (uid→machine_id→device_id); `readRawModelNames(entry)` from `model_detail_list ∥ ModelDetailList` taking `__dev`/`__max`, spread into `parseTraeConfigEntry`.
- `trae-adapter.js`: in `stream()` read `rawMeta = this.remoteMeta.get(model)`, `rawModel = maxModeFor ? maxModeRawModelName : rawModelName`, `rawChannel = rawModel ? channel : undefined`, write `bodyObj.model_name=rawModel; bodyObj.config_source=1; bodyObj.conversation_id=options.sessionId`; **all 5 `this.send(...)` calls get the 4th arg `rawChannel`** (first send / 401-refresh retry / HTTP rotation / in-stream rotation / empty-response retry); `send(credential, body, options, rawChannel=undefined)` chooses headers and path; fall back to SOLO when no rawModelName.
- `billion-context.json`: add `{"match":"https://trae-api-cn.mchost.guru/api/ide/v2/llm_raw_chat","wire":"openai"}` to `modelEndpointPatterns` (keep the SOLO entry); add a raw entry to `egressTransforms` using the same module (`trae-content-array.mjs`) (skipping it leaves content as a string → 4001). **reload does not refresh declaredPatterns → new patterns need a DSH restart.**

**Verification** (never probe trae): `node --check`; local mock (inject remoteMeta + fake fetchImpl) asserting URL/headers/body, plus "no rawModelName→SOLO" and "Max→`__max`"; real machine: restart, switch to trae, `bili.log` shows `forward POST → …/api/ide/v2/llm_raw_chat`, `assistant/message` has content, ledger trae bucket `inputTokens>0`.
**Rollback**: copy `_备份\trae-4011排查-20261223\` `trae.js.bak`/`trae-adapter.js.bak`/`billion-context.json.bak` back, restart.
**Rejected fixes**: only fixing device id to 15 digits; `DSH_TRAE_ROTATE_MACHINE_ID=1`; upgrading to 2.62.261223 (no raw_chat, also wipes the buddy patch); clearing cooldowns; adding 20+ headers per #1182; short-window retries.

## 3 Other vendors (quick notes)

- **buddy/workbuddy**: browser auth + poll; credits = balance + check-in + growth tasks + locked permanent (workbuddy has no check-in); always `thinking:{type:'enabled'}`; `creditMultiplier` flat all day; errors `RATELIMIT` (with "the next one unlocks at …") / `QUOTA_EXCEEDED`; multi-account balance tiers. `KNOWN_BROKEN_CHANNELS` writes notes only, never issues.
- **loomy**: SMS code is the only one that cannot auto-renew; always `200 + reasoning_tokens==completion_tokens` → empty content; whole channel 60s zero-byte timeout.
- **raccoon**: WeChat scan/SMS; daily 300 credits via `daily-claim/prepare` → `daily-claim {claim_token,captcha_param}` passing Aliyun slider; `200109` = abnormal call limit; models prefixed `sn-`.
- **minimax / minimaxintl**: OAuth device code + PKCE; `max_tokens` 1→UNKNOWN, ≥4096 normal; Anthropic Messages `/mavis/api/v1/llm/v1/messages` (bili `wire: anthropic`).
- **zcode**: OAuth device code; quota bucketed per model (8M split GLM-5.3 3M / GLM-5.3-Flash 5M); general quota makes all available; `ZCODE_CHROME_PATH` absolute, restart `dsh web` after setting; session affinity.
- **qoder / qodercn**: international `QUOTA_EXCEEDED` (truly burnt) / domestic `QUEUE` streaming 90s zero bytes; physical single-device lock `SAME_PERSON_ALREADY_CLAIMED`; probe `--max-time 20` non-streaming; keep out of default model/probes. Default path has encrypted body (`Encode=1` + qoder-wasm), plain `inference` endpoint has no caller.
- **codearts**: triple deadlock, not viable (quota not exportable / WAF 403 by UA `TM.00000001` / refresh_token single-use rotation) → use `officeace` (Huawei Cloud OAuth PKCE, no manual check-in).
- **gemini**: browser reads WinINET, plugin undici reads neither → set proxy on the account card (test hits Google endpoints), or set `HTTPS_PROXY` before start; affects Gemini only.
- **cloudbase**: official only allows `@cloudbase/js-sdk` → local relay `127.0.0.1:8329` (DSH `openai-completions` → `@cloudbase/js-sdk` → official); concurrency capped at 1 (self-built serial gate); `r.text` is text only, `tool_calls`/`finish_reason` live in `r.rawResponses[0].choices[0].message`; prefer `r.dataStream` for streaming; rebuild `model` every 1000 calls; `relay.log` dual-write.
- **accio**: `multimodal:false` silently ignores images and hallucinates → switch model; no check-in.
- **lobsterai**: no image support; **cline**: not in `WIRED_EXPIRY_PROVIDERS` so never rotated; **opencode**: anonymous slot `api_key='public'` produces no identity; **qiniu**: no credits.

## 4 Aggregate / 8326 / New API (see each skill)

- `WIRED_EXPIRY_PROVIDERS` is the real wiring whitelist (9: buddy/workbuddy/loomy/codearts/zcode/lobsterai/trae/accio/officeace); 7 without expiry excluded by default; adding a channel needs three changes. Two Autos: `aggregate/auto` (active, failure switching) vs `jet-hub-auto/auto` (old, 5 providers, no switching). Model blacklist cannot turn off old auto; `jet-hub-auto/auto` in `dead-models.json` has no UI recovery.
- 8326: `/v1/models`, `/v1/reasoning-efforts`, `/v1/chat/completions`, `/v1/responses`; Bearer auth; browser 401 normal; wildcard host rejected; body cap 300 MiB; keep-alive 120s. **Unusable as a probe for trae.**
- New API: rc.52+ (#8345); db `one-api.db` at root; accepts only `--port/--log-dir/--version/--help`; `SESSION_COOKIE_SECURE` must pair with `SESSION_COOKIE_TRUSTED_URL`; Bearer not cookie; channel list `data.items`; create wrapper `{mode:"single",channel:{…}}`; `auto_ban=0` deliberate; token key bare in db; CLI `scripts\newapi.py`.

## 5 Cross-vendor quick reference

| Symptom | Root cause → action |
|---|---|
| Probes report all dead but user says it works | probe path/size false negative → read `direct\|` real traffic |
| `max_tokens≤200` doesn't match the real path | side request → probe ≥4096 |
| 401/403 | web login state, not IDE credential → switch credential |
| 4011 with sufficient balance | header literal (lowercase `linux`) or §2.1 form A raw_chat |
| 4011 becomes TRANSPORT / ms becomes seconds | interception layer changed → record text, do not roll back, reopen diagnosis |
| 200 but content empty `finish=length` | thinking ate the budget → `max_tokens≥2048` |
| `code=2001` retried 5 times | promo identity missing → switch model |
| whole vendor dead, codes changing | overseas proxy in place → back to direct China |
| one model 100% fails, others in channel fine | selection deadlock → demote bad account |
| all models in channel fail together | upstream degraded → compare across models |
| model not in catalog still sendable / deleted returns / undeletable | stale snapshot / process write-back (restart right after edit) / yml static list |
| says images unsupported | write both `input`/`defaultInput`; or `multimodal:false` → switch model |
| tool 400 `parameters of type string` | `JSON.stringify` |
| streamed tool args truncated | accumulate per `index` frame |
| different model names but same tone | model name only picks the channel → switch channel |
| edited state.json no effect | in-memory cache → restart DSH |
| channel missing from aggregate | check `WIRED_EXPIRY_PROVIDERS`; no expiry excluded by default |
| trae credits not moving / balance `code:1001` | multi-account sum+check-in+multiplier; read dead file → use `.credentials.yaml` |
| 8326 open 401 / 413 | 401 expected; 413 = big image in history → new session |
| Jet Hub UI gone after upgrade | two old package-name spots in profile (`dsh-codearts-auth`) → `dsh plugin remove/add` |
| imported backup has duplicate accounts | dedup by id only → three-layer dedup |

**Plugin upgrade**: `dsh-codearts-auth` → `dsh-providers-hub`; both the profile `dependencies` key and `dsh.profile.bundles[]` must change together; correct fix is `dsh plugin --profile <name> remove` + `add <repo>`, per profile; first place to look is the host log's `N entry did not activate`.

**One-liner**: locate layer first; if a probe says broken, cross-check the ledger; trae works through bili, 8326 is always a false negative for trae, passthrough is banned; trae 4011 → triage per §2.1; one model 100% failing → check selection first; only add to the fallback table when the vendor truly shipped a new model.

---

# 模型反向代理：接入与排障

## 0 先看这五条

1. **「测出来坏了」≠「真坏了」**：探针两种撒谎 —— 路径错（8326 通用出口测私有 SSE 渠道）、尺寸错（`max_tokens≤200` 被判 side request，不进压缩链路）。详 `gateway-diagnosis-discipline`。
2. **trae 真实链路是 DSH 本体 → bili 压缩 → 上游**；8326 通用出口对 trae 恒 502 是假阴性。巡检对 trae 只读真实流量，**不许发探活请求**。
3. **禁止 passthrough / 绕过 bili 压缩**（D-015）：`billion-context.json` 不得出现 `passthrough: true`；reload 后 `routes: []`。
4. **先分层再归因**；错误形态变化即情报；症状缓解 ≠ 根因消除；一次只动一个变量。
5. 写操作：备份 → 语法检查 → 重启 → 复测；别自己调 `ExchangeToken`（轮换会踢掉在线会话）。

**分层指纹**：本地端口/进程（`ECONNREFUSED`）→ 本地网关（`502 + code:TRANSPORT`）→ 适配器/协议（`400` 点名字段）→ 鉴权/头（`401 + 业务码` / `4011`）→ 上游准入（**`200 + SSE event:error`**，必须读 body）。
`401 + code:1001` = token 无效/过期；`200 + SSE 4011` = 限流（抓 4xx 抓不到）；`502 + TRANSPORT upstream returned no events` = 网关放行但上游零事件。`4011` 的 60s 冷却会变成「解禁时间永远 = 当前 + 60s」死循环。

## 1 接新厂商：六项验证 + 配置

| # | 验证 | 做法 | 失败含义 |
|---|---|---|---|
| 1 | 非流式短 | `max_tokens:512, stream:false`（别写 64） | 端点/鉴权错 |
| 2 | 非流式长 | `max_tokens:2048+` | 思考吃光预算 |
| 3 | 流式 | `stream:true` 有 delta | 只支持流式/帧格式不同 |
| 4 | 工具调用 | function schema | `parameters` 要 stringify |
| 5 | 视觉 | 颜色顺序/数字识别题 | 没声明模态 |
| 6 | 并发/频率 | 连打 4~6 次（间隔 0.5s） | 账号等级太低（RPM 个位数，见 1.1） |

三种形态：`openai-completions`｜`anthropic-messages`｜登录态渠道（适配器/账号池）。DSH 安装目录 `node_modules\@deepseek-ai\*` 是内置件别删。
漏 `Content-Type` 返 **405**；模型名以 `/v1/models` 返回为准（后缀 `-Event`）；端点 403 `Workspace endpoint access denied` → 换公共端点；200 chat 回 `Arrearage` = 账号欠费。
**新号陷阱**：`/v1/models` 能列 ≠ 能调；`429 … limit: 3`，连打第 2~4 次就 429 → 账号等级不足，换渠道别加 sleep。
**配置决定能力**：provider `defaultInput` 与模型 `input` 都要写（默认 `["text"]`）；`contextWindow`（分配窗口）≠ `maxContextWindow`（能力上限）；目录停在兜底表 → 先拿真实 HTTP 状态，**别改兜底表加模型**；批量禁用是黑名单（只存 `true`）→ 直接改 `state.json` 会被覆盖，改完立刻重启且别碰 GUI；漏网模型走 yml 静态清单 → 改 yml；厂商改 id 则新 id 重现。
**协议差异**：Buddy 无条件带 `thinking:{type:'enabled'}` → 先吐首字再想很久；Trae 只传 `reasoning_effort` → 一次想完再吐字，**只看首字会排错**；`provider_model_name` 才是真模型；`parameters of type string` → `JSON.stringify`；流式 tool_calls 逐帧累积（`index` 可能从 1 起）；空正文只有思考 → 算 `reasoning_tokens == completion_tokens`，抬 `max_tokens≥2048` 复测 → `finish_reason:stop` 仍空 = 上游真空回合；`prompt_cache_key` 别加；思考强制开启类：禁思考会 400、`reasoning_effort` 默认 max、`n` 只能 1、不支持 `stop`、多轮工具调用必须原样回传完整 assistant 消息（含 `reasoning_content`+`tool_calls`）。
**选号**：手动顺序（默认）/ 余额分档（buddy、loomy）/ 会话亲和（zcode）。过滤 `enabled` → 未封禁 → `modelRateLimits[modelId]` 未到期；顺序 = `state.json` 的 `accounts` 数组序。`modelRateLimits` 是唯一持久化摘号手段，两份实现必须同步。**免费模型死锁**：免费模型跳过余额分档，循环取第一个能解析的号；空流 `TRANSPORT` 不在可换号码集（只有 1005/4008/4011）→ 不写冷却。定位五步：账本按「渠道×账号×模型」对齐 → 按日看断层 → 查顺序/`enabled`/`modelRateLimits` → 模型带「· 免费」→ 通道是次要的。修复四档：拖末位 / 写短期限流 / 空流并入换号码集 / 免费循环加失败排后（升级会被洗）。
**探针假阴性**：账本 `direct|provider|account|model`（真实调用）vs `gateway|…`（8326 探针）不可混。`max_tokens≤200` → side request。`TRAFFIC-OK`（15 分钟内真实上行且 0 错 / 错误率<10%）/ `TRAFFIC-WARN` / `TRAFFIC-IDLE`（超 1h 无上行）。**哪个渠道在跑当前会话就别探它**。探活一律 `stream:true` + 解析 `data:` 帧 `error`，Bearer 读 `~\.dsh\openai-gateway\api-key`。同渠道多模型对照：全挂 → 上游降级；只某模型 100% → 选号死锁。
**`creditMultiplier` 不可跨渠道比**：trae 是闲时价峰时翻倍，workbuddy 全天固定折后价；唯一安全比法 = 同渠道同时段比两代。

## 2 trae

**链路**：DSH 本体 → bili 压缩 → 上游私有 SSE（`metadata`/`timing_cost`/`output`/`token_usage`/`done`/`error`）；bili 按 OpenAI 解析，读到 0 chars → 重试 → 502。**「bili 误报」只在补丁在位时成立**：`sse-flat-terminal` 缺失 → 平面终帧 `{"finish_reason":"stop"}` 不认 → `sawDone=false` → 每轮判截断 → `TRANSPORT`。**先查 `bili_doctor` 的 `needsPatch`**。
`X-Device-Id` 必须 15 位纯数字（`deriveDeviceId15(uid)`，salt `devid`），不能直发 32 位 hex；2.56+ 已修。
补丁必要但不充分：打全 39 处后从「毫秒 502」变「4~19 秒 502 + `stream silent 15000ms`」→ 症状变了是新问题，别回滚。
`DSH_TRAE_CHANNELS` 默认 `solo_work_lite,solo_agent_remote`；`DSH_TRAE_MAX_COMPLETION_TOKENS=64000`；`DSH_TRAE_ROTATE_MACHINE_ID` 未设则 machine_id 恒 0 代。两条对话路由：带目录模型走 `…/api/ide/v2/llm_raw_chat`（`model_name=<config>__dev|__max`、`config_source=1`、`conversation_id`、raw 头）；无目录条目回退 `…/api/agent/v3/llm_utils_chat`（`config_name`）。

**错误码**：

| 码 | 含义 | 应对 |
|---|---|---|
| 1005 | 套餐不含此模型 | 换模型，别等额度 |
| 4008 | `ide_credits` 日配额耗尽 | 等重置/签到 |
| 4011 | 限流/授权（200+SSE error） | 按 §2.1 分型；带目录模型改走 `llm_raw_chat` |
| 2001 | 新用户 promo 身份缺失 | 换模型；别改 machine_id/重登/加冷却 |
| 4001 | 通道/参数错（含 content 字符串） | 查通道、content 转换模块、parameters stringify |
| TRANSPORT 空流 | 上游零事件或解析读不到 | 先查 `needsPatch`，再同渠道多模型对照 |
| 4026 | context length exceeded | 走 bili 压缩，禁直通全量 |
| 9074 | 签到人数过多 | 冷却 300s |

2001 不在换号码集 → 重试 5 次后报「本轮运行失败」。4001 content 字符串：上游要数组 → 出站转换 `[{type:"text",…}]`，模块加载失败 fail-open（日志 `cannot load module … skipping, fail-open`）。

**头字段字面量白名单**：`X-Device-Type` 只有全小写 `linux` 通过（`macos`/`windows`/`Linux`/`darwin` 全 4011）→ 别归一化大小写。排查顺序：签到/用量确认认证层活着 → 余额最高号试 → 同账号多 function 名 → 单变量头对照。

**积分「不动」**：多账号加总 + 签到每号每天 +100（+700/天）+ 倍率 0.06~0.1 且只扣最早到期的包。**看 `usage.credits_amount`**，凭据只在 `.credentials.yaml` 的 `TRAE_ACCOUNT_*`（`.trae-auth.cn.json`/`.trae-pool.cn.json` 是死文件）。端点：`POST …/v2/pay/ide_user_ent_usage`（body `{"require_usage":true,"req_source":2}`）、`POST …/v2/ug/checkin_credits/status`。细节：包名取 `entitlement_base_info.display_desc`；`expire_time` 秒×1000；`packList` 空数组 vs 非数组分开；签到响应不含积分；倍率三档（0.06~0.1 / 0.15~0.51 / ≥0.7）。`cache_read_input_tokens` 曾恒 0 → 别当长跑主力。

### 2.1 ★ 4011 假限流分型与 raw_chat 路由（2026-12-23 真机修复）

**一句话**：4011 文案是「rate limit」，真因常在**请求形状**（路由 + 模型名写法），不在额度也不在冷却。

| 形态 | 判据 | 处理 |
|---|---|---|
| A 假限流·路由错 | 余额>0、enabled、冷却过期、4011 恒定、每账号 1~2 次尝试就全池放弃（换号 3 次 × 短冷却，外层不重试） | raw_chat 修法 |
| B 设备号形态 | 出站 `X-Device-Id` 是 32 位 hex | `traeChatDeviceId` / `deriveDeviceId15(uid)` |
| C 今天真用完 | 4011 + 同账号别的模型通 + 次日 00:00 自愈 | 等，别改代码 |
| D 头字段字面量 | 单变量头对照全挂、只 `linux` 过 | 上面「头字段白名单」 |

**A 型排除链**：① 确认新代码已加载（`trae-adapter.js` mtime 早于主进程启动）；② `bili.log` grep `llm_utils_chat` 有 `forward POST` ⇒ 不是压缩绕过；③ 账本 `direct|trae|*` 桶；④ `state.json` 账号 enabled 且 `modelRateLimits` 已过期；⑤ 凭据 uid 纯数字、JWT `p.data.id`==uid、未过期；⑥ `auto-checkin.json` 本轮已处理；⑦ 错误原文只在会话事件 `assistant/attempt` 的 `providerError`（`code=4011`、`code: QUOTA_EXCEEDED`）—— 解压 `session.v4.jsonl.zstd`（node `zlib.zstdDecompressSync`）grep `4011`；⑧ 外部对照 `Ebony-Vinyl/dsh-our-free-model` issue #1408/#1400（raw_chat）、#1182（boot scope 无解）。

**改什么**（`…\dsh-providers-hub\lib\`）：
- `trae.js`：常量 `TRAE_RAW_CHAT_PATH='/api/ide/v2/llm_raw_chat'`、`TRAE_RAW_IDE_VERSION='3.4.28'`、`TRAE_RAW_IDE_VERSION_CODE='20261130'`；`traeRawChatHeaders(credential, product, channel, machineIdGeneration=0)`（覆盖 `X-Ide-Version`/`X-Ide-Version-Code`/`X-App-Version-Code`，加 `X-Plugin-Channel:'desktop'`、`X-App-Function`/`X-Ide-Function`=channel、`X-Request-Id`、`X-Custom-Trace-Id`、`X-Flow-Traceparent`）；`traeChatDeviceId`（`/^\d{15}$/` 原样否则派生）、`traeChatMachineId`（`/^[0-9a-f]{64}$/` 原样否则 `sha256('trae-chat-machine:'+seed)`）、`traeChatIdentitySeed`（uid→machine_id→device_id）；`readRawModelNames(entry)` 从 `model_detail_list ∥ ModelDetailList` 取 `__dev`/`__max`，spread 进 `parseTraeConfigEntry`。
- `trae-adapter.js`：`stream()` 里取 `rawMeta = this.remoteMeta.get(model)`、`rawModel = maxModeFor ? maxModeRawModelName : rawModelName`、`rawChannel = rawModel ? channel : undefined`，写 `bodyObj.model_name=rawModel; bodyObj.config_source=1; bodyObj.conversation_id=options.sessionId`；**5 处 `this.send(...)` 全加第 4 参 `rawChannel`**（首发送/401刷新重试/HTTP换号/流内换号/空响应重试）；`send(credential, body, options, rawChannel=undefined)` 按 rawChannel 选头与 path；无 rawModelName 回退 SOLO。
- `billion-context.json`：`modelEndpointPatterns` 加 `{"match":"https://trae-api-cn.mchost.guru/api/ide/v2/llm_raw_chat","wire":"openai"}`（保留 SOLO 条）；`egressTransforms` 加同 module（`trae-content-array.mjs`）的 raw 条目（不改则 content 不转数组 → 4001）。**reload 不刷新 declaredPatterns → 新增 pattern 必须重启 DSH。**

**验证**（不许给 trae 发探活）：`node --check`；本地 mock（注入 remoteMeta + 假 fetchImpl）断言 URL/头/body，再测「无 rawModelName→SOLO」「Max→`__max`」；真机：重启后切 trae，`bili.log` 见 `forward POST → …/api/ide/v2/llm_raw_chat`，`assistant/message` 有正文，账本 trae 桶 `inputTokens>0`。
**回滚**：`_备份\trae-4011排查-20261223\` 的 `trae.js.bak`/`trae-adapter.js.bak`/`billion-context.json.bak` 复制回，重启。
**否掉的解法**：只改 15 位设备号；`DSH_TRAE_ROTATE_MACHINE_ID=1`；升级 2.62.261223（无 raw_chat，还冲掉 buddy 补丁）；清冷却；照 #1182 补 20+ 头；短窗口反复重试。

## 3 其他厂商速记

- **buddy/workbuddy**：浏览器授权+轮询；积分 = 余额+签到+成长任务+锁定永久（workbuddy 无签到）；无条件 `thinking:{type:'enabled'}`；`creditMultiplier` 全天固定；错误 `RATELIMIT`（带「最近一个将于 … 解禁」）/ `QUOTA_EXCEEDED`；多账号余额分档。`KNOWN_BROKEN_CHANNELS` 只写 notes 不写 issues。
- **loomy**：短信验证码唯一不能自动续期；恒 `200 + reasoning_tokens==completion_tokens` → 空正文；渠道整体 60s 零字节超时。
- **raccoon**：微信扫码/短信；每日 300 积分需 `daily-claim/prepare` → `daily-claim {claim_token,captcha_param}` 过阿里云滑块；`200109` = 异常调用限制；模型 `sn-` 前缀。
- **minimax / minimaxintl**：OAuth 设备码+PKCE；`max_tokens` 1→UNKNOWN，≥4096 正常；走 Anthropic Messages `/mavis/api/v1/llm/v1/messages`（bili 里 `wire: anthropic`）。
- **zcode**：OAuth 设备码；额度按模型分桶（8M 分 GLM-5.3 3M / GLM-5.3-Flash 5M），有通用额度则都可用；`ZCODE_CHROME_PATH` 绝对路径，设完重启 `dsh web`；会话亲和。
- **qoder / qodercn**：国际 `QUOTA_EXCEEDED`（真烧光）/ 国内 `QUEUE` 流式 90s 0 字节；物理单设备锁 `SAME_PERSON_ALREADY_CLAIMED`；探活 `--max-time 20` 非流式；别进默认模型/探针。默认链路加密 body（`Encode=1` + qoder-wasm），明文 `inference` 端点无调用方。
- **codearts**：三重死结不可行（额度不可导出 / WAF 按 UA 403 `TM.00000001` / refresh_token 一次性轮换）→ 用 `officeace`（华为云 OAuth PKCE，无手动签到）。
- **gemini**：浏览器读 WinINET，插件 undici 两者都不读 → 账号卡片配代理（测试打 Google 端点），或启动前设 `HTTPS_PROXY`；只作用于 Gemini。
- **cloudbase**：官方只放行 `@cloudbase/js-sdk` → 本地中继 `127.0.0.1:8329`（DSH `openai-completions` → `@cloudbase/js-sdk` → 官方）；并发上限=1（自建串行闸门）；`r.text` 只有纯文本，`tool_calls`/`finish_reason` 在 `r.rawResponses[0].choices[0].message`；流式优先 `r.dataStream`；每 1000 次重建 `model`；`relay.log` 双写。
- **accio**：`multimodal:false` 静默忽略图片并幻觉 → 换模型；无签到。
- **lobsterai**：不支持图片；**cline**：未进 `WIRED_EXPIRY_PROVIDERS` 故不轮换；**opencode**：匿名槽 `api_key='public'` 不产生身份；**qiniu**：无积分。

## 4 聚合 / 8326 / New API（详见各自 skill）

- `WIRED_EXPIRY_PROVIDERS` 才是接线白名单（9 家：buddy/workbuddy/loomy/codearts/zcode/lobsterai/trae/accio/officeace）；7 家无临期默认不参与；接新渠道三处同改。两个 Auto：`aggregate/auto`（活跃，有失败切换）vs `jet-hub-auto/auto`（旧，5 家，无失败切换）。模型黑名单关不掉旧 auto；`dead-models.json` 的 `jet-hub-auto/auto` 无界面恢复。
- 8326：`/v1/models`、`/v1/reasoning-efforts`、`/v1/chat/completions`、`/v1/responses`；Bearer 鉴权；浏览器 401 正常；通配 host 被拒；请求体 300 MiB；keep-alive 120s。**对 trae 不可用作探针**。
- New API：rc.52 起（#8345）；db 在根 `one-api.db`；启动只认 `--port/--log-dir/--version/--help`；`SESSION_COOKIE_SECURE` 必须与 `SESSION_COOKIE_TRUSTED_URL` 成对；Bearer 非 cookie；渠道列表 `data.items`；建渠道包 `{mode:"single",channel:{…}}`；`auto_ban=0` 刻意；令牌 key 库里裸值；CLI `scripts\newapi.py`。

## 5 跨厂商速查

| 现象 | 真因 → 动作 |
|---|---|
| 探活报全灭但用户说能用 | 探针路径/尺寸假阴性 → 读 `direct\|` 真实流量 |
| `max_tokens≤200` 对不上真实链路 | side request → 探活 ≥4096 |
| 401/403 | 网页登录态而非 IDE 凭据 → 换凭据 |
| 4011 但余额充足 | 头字段白名单（小写 `linux`）或 §2.1 A 型 raw_chat |
| 4011 变 TRANSPORT / 毫秒变几秒 | 拦截层级变了 → 记原文、别回滚、重开诊断 |
| 200 但 content 空 `finish=length` | 思考吃光 → `max_tokens≥2048` |
| `code=2001` 重试 5 次 | promo 身份缺失 → 换模型 |
| 整家全灭、码换来换去 | 挂了境外代理 → 回国内直连 |
| 某模型 100% 挂、同渠道别的正常 | 选号死锁 → 坏号拖末位 |
| 同渠道多模型一起挂 | 上游整体降级 → 横向对照 |
| 模型名不在 catalog 也能发 / 删掉又回来 / 删不掉 | 旧快照 / 进程回写（改完立刻重启）/ yml 静态清单 |
| 报不支持图片 | 双级写 `input`/`defaultInput`；或 `multimodal:false` → 换模型 |
| 工具 400 `parameters of type string` | `JSON.stringify` |
| 流式工具参数残缺 | 按 `index` 逐帧累积 |
| 传不同模型名口吻一样 | 模型名只选通道 → 换通道 |
| 改了 state.json 没反应 | 内存缓存 → 重启 DSH |
| 某渠道聚合里看不到 | 查 `WIRED_EXPIRY_PROVIDERS`；无临期默认不参与 |
| trae 积分不动 / 查余额 `code:1001` | 多账号加总+签到+倍率；读了死文件 → 用 `.credentials.yaml` |
| 8326 打开 401 / 413 | 401 预期；413 = 历史有大图 → 新会话 |
| 升级后 Jet Hub 界面消失 | profile 两处旧包名（`dsh-codearts-auth`）→ `dsh plugin remove/add` |
| 导入备份账号重复 | 只按 id 判重 → 三层判重 |

**插件升级**：`dsh-codearts-auth` → `dsh-providers-hub`，profile 的 `dependencies` 键 + `dsh.profile.bundles[]` 两处必须同改；正解 `dsh plugin --profile <name> remove` + `add <仓库>`，逐个 profile 走；排障第一现场是宿主日志的 `N entry did not activate`。

**一句话**：先分层再归因；探针说坏了先用账本反证；trae 经 bili 正常、8326 对 trae 恒假阴性、禁直通；trae 4011 先按 §2.1 分型再动手；某模型 100% 挂先查选号；改兜底表只在厂商确凿发新模型时。
