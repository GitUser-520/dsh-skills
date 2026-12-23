---
name: bili-compression-routing
description: |
  Diagnose and fix a provider channel whose requests bypass the bili compression layer: a long session reports prompt is too long because the request never entered compression. Root cause: the adapter uses an isolated connection pool (undiciFetch), bypassing the hook installed on globalThis.fetch. Covers symptom triage, log criteria, code localization, patch site, endpoint registration, real-machine verification, rollback, encrypted-body exceptions. Triggers: prompt is too long, CONTEXT_WINDOW_EXCEEDED, DIRECT (uncompressed), takeover gate, isolated pool, undiciFetch, globalThis.fetch, channelFetch, getChannelFetcher, modelEndpointPatterns. Kernel patches/ports/restart -> dsh-gateway-management; probe construction -> gateway-diagnosis-discipline.
  厂商渠道「请求绕过压缩层」的排查与修复：长会话报 prompt is too long，请求根本没进 bili 压缩。根因 = 适配器走隔离连接池（undiciFetch），绕开压缩钩子所装的 globalThis.fetch。覆盖：症状识别、日志判据、代码定位、补丁落点、端点注册、真机验证、回滚、加密 body 例外。触发词：prompt is too long、CONTEXT_WINDOW_EXCEEDED、内容过长请精简、长会话报错、压缩没生效、绕过压缩、DIRECT (uncompressed)、takeover gate、隔离连接池、undiciFetch、globalThis.fetch、channelFetch、getChannelFetcher、modelEndpointPatterns。内核补丁/端口/重启 → dsh-gateway-management；探针构造 → gateway-diagnosis-discipline。
license: MIT
user-invocable: true
disable-model-invocation: false
metadata:
  version: 2.0.0
  language_support: [en, zh]
  verified: 2026-12-23
---
# Request Bypassing the Compression Layer: Diagnosis and Fix

## 0 Root cause in one line

bili compression only hooks `globalThis.fetch`. If an adapter builds its own connection pool (`undiciFetch` from the `undici` package), it never enters compression — even though the function is also named fetch.

## 1 Three-way symptom triage

| Symptom | Root cause | Go to |
|---|---|---|
| Same session, switching provider works, this one says too long | This provider never entered compression | §2 |
| Every provider says too long | Compression layer down / process not started | dsh-gateway-management |
| A brand-new session says too long | Session content corrupted | Create a new session |

**Decisive action**: switch the same session to a provider known to be compressed (trae) and run one turn — if it works, the problem is locked to this provider's path.

## 2 Log criteria

`%USERPROFILE%\.local\state\billion-context\bili.log`

| Log line | Meaning |
|---|---|
| `forward POST → https://xxx` | Entered compression (followed by `request: N msgs, inbound=…, outbound=…`) |
| `request sent DIRECT (uncompressed) — … is not a recognized model endpoint` | Endpoint not registered, passed straight through |
| `takeover gate refused … no active initiator attribution` | Endpoint matched but no attribution |
| `request: N msgs, inbound=43.0MiB, outbound=410.6KiB` | Compression succeeded |

Zero hits = the request never reached the compression layer.

## 3 Three-step code localization (`…\dsh-providers-hub\lib\`)

1. grep the adapter for `getChannelFetcher|undiciFetch|fetch\(`: using `getChannelFetcher` → isolated pool → bypass; using `fetch` directly → global fetch (this is what trae does).
2. `channel-http-client.js`: `proxyFetch(input, init, proxy, isolatedPool)` uses `undiciFetch` whenever a pool is passed (channelFetch always passes one); `isGlobalFetchStubbed()` is always false in production.
3. `billion-context\dist\agent\dsh-native.js`: `var INTERCEPT_FLAG = Symbol.for("billion-context.native-fetch-intercept");` only rewrites `globalThis.fetch`.

Bypass requires all three: ① adapter uses getChannelFetcher; ② pool is `isolated:true`; ③ hook only patches global fetch.

## 4 Fix

**Patch** (`channelFetch` in `channel-http-client.js`, after the `isGlobalFetchStubbed()` branch and before `getChannelTransport`):

```js
if (options.forceIsolatedPool !== true
    && effectivePreview.mode === 'direct'
    && isModelChatEndpointUrl(urlStr)) {
  return await hostFetchModelCall(channel, urlStr, init, effectivePreview);
}
```

- URL match: `MODEL_CHAT_PATH_SUFFIX = /(?:^|\/)?(?:v\d+\/)?(?:chat\/completions|completions|messages|responses)\/?$/` (`messages` covers Anthropic); exclude `/__bili/`, `/__acp/`, and paths whose first segment is `bili`.
- `hostFetchModelCall` must read **runtime** `globalThis.fetch`, not the module-top `INITIAL_NATIVE_FETCH` snapshot (that is the pre-hook version). Re-throw on abort; wrap the rest in `ChannelTransportError('direct_connect', …)`.
- **Endpoint registration (the other half; skip it and the patch is wasted)**: add `{ "match": "https://…/v2/chat/completions", "wire": "openai" }` to `modelEndpointPatterns` in `~\.config\billion-context\billion-context.json`; for Anthropic Messages use `anthropic`. Match = origin exact + pathname prefix; first matching pattern in the gate returns `true`.
- `POST …/__bili/config/reload` only hot-reloads routes/compress/compat/egressTransforms and **does not refresh declaredPatterns** → adding a pattern requires a DSH restart.

## 5 Verification

Restart DSH → switch to that provider and run a long session → check the log: `forward POST → …` with `inbound=43.0MiB, outbound=410.6KiB`. `inbound == outbound` = no compression.

## 6 Providers a patch cannot help

Compression must parse the messages array. If the adapter matches `encrypt|wasm|Encode=` it is an encrypted path (e.g. qoder default `api2.qoder.sh/algo/api/v2/service/pro/sse/agent_chat_generation?Encode=1`, qoder-wasm). Set `wire` per protocol: minimax speaks Anthropic Messages (`/mavis/api/v1/llm/v1/messages`) → `wire: anthropic`.

## 7 Rollback

Copy `…\_备份\buddy绕bili修复-20261223\channel-http-client.js.bak` back in place → restart DSH. `dsh plugin` / pnpm reinstall wipes the patch: record the method in the task's `更新覆盖防范.md`, re-run verification after upgrades.

## 8 Quick reference

| Symptom | Verdict |
|---|---|
| One provider too long, others fine | That provider bypasses → §2 |
| `is not a recognized model endpoint` | Endpoint not registered → §4 |
| `inbound == outbound` | No compression |
| grep hits `encrypt\|wasm` | Encrypted body, patch ineffective |

**One-liner**: first prove with logs whether the request reached the compression layer, then identify by code which fetch it uses, finally prove the fix with the inbound/outbound delta.

---

# 请求绕过压缩层：排查与修复

## 0 根因一句话

bili 压缩只在 `globalThis.fetch` 这一层接管。适配器自建连接池（`undici` 包的 `undiciFetch`）就永远不进压缩 —— 哪怕函数名也叫 fetch。

## 1 症状三选一

| 现象 | 根因 | 去向 |
|---|---|---|
| 同一会话换别家能跑，这家 too long | 这家没进压缩 | 本 skill §2 |
| 所有厂商都 too long | 压缩层挂了 / 进程没起 | dsh-gateway-management |
| 刚开会话就 too long | 会话内容坏 | 新建会话 |

**决定性动作**：同一会话切到已知会压缩的厂商（trae）跑一轮 —— 能跑就锁定这家链路。

## 2 日志判据

`~\.local\state\billion-context\bili.log`

| 日志原文 | 含义 |
|---|---|
| `forward POST → https://xxx` | 进了压缩层（后跟 `request: N msgs, inbound=…, outbound=…`） |
| `request sent DIRECT (uncompressed) — … is not a recognized model endpoint` | 端点没注册，放行直连 |
| `takeover gate refused … no active initiator attribution` | 端点匹配但无归属 |
| `request: N msgs, inbound=43.0MiB, outbound=410.6KiB` | 压缩成功 |

零命中 = 请求没到压缩层。

## 3 代码三步定位（`…\dsh-providers-hub\lib\`）

1. 适配器 grep `getChannelFetcher|undiciFetch|fetch\(`：用 `getChannelFetcher` → 隔离池 → 绕过；直接用 `fetch` → 走全局 fetch（trae 就是这种）。
2. `channel-http-client.js`：`proxyFetch(input, init, proxy, isolatedPool)` 只要传了池子（channelFetch 恒传）就走 `undiciFetch`；`isGlobalFetchStubbed()` 生产恒 false。
3. `billion-context\dist\agent\dsh-native.js`：`var INTERCEPT_FLAG = Symbol.for("billion-context.native-fetch-intercept");` 只改写 `globalThis.fetch`。

三条件同时成立才绕过：① 适配器用 getChannelFetcher；② 池 `isolated:true`；③ 钩子只装全局 fetch。

## 4 修复

**补丁**（`channel-http-client.js` 的 `channelFetch`，`isGlobalFetchStubbed()` 分支之后、`getChannelTransport` 之前）：

```js
if (options.forceIsolatedPool !== true
    && effectivePreview.mode === 'direct'
    && isModelChatEndpointUrl(urlStr)) {
  return await hostFetchModelCall(channel, urlStr, init, effectivePreview);
}
```

- URL 判定：`MODEL_CHAT_PATH_SUFFIX = /(?:^|\/)?(?:v\d+\/)?(?:chat\/completions|completions|messages|responses)\/?$/`（`messages` 给 Anthropic）；排除 `/__bili/`、`/__acp/`、首段为 `bili` 的路径。
- `hostFetchModelCall` 里必须取**运行时** `globalThis.fetch`，别用模块顶部 `INITIAL_NATIVE_FETCH` 快照（那是装钩子前的版本）。abort 直抛，其余包 `ChannelTransportError('direct_connect', …)`。
- **端点注册（另一半，缺它白改）**：`~\.config\billion-context\billion-context.json` 的 `modelEndpointPatterns` 加 `{ "match": "https://…/v2/chat/completions", "wire": "openai" }`；Anthropic Messages 系填 `anthropic`。匹配 = origin 全等 + pathname 前缀；闸门第一行命中 pattern 直接 `return true`。
- `POST …/__bili/config/reload` 只热重载 routes/compress/compat/egressTransforms，**不刷新 declaredPatterns** → 加 pattern 必须重启 DSH。

## 5 验证

重启 DSH → 切该厂商跑长会话 → 查日志：`forward POST → …` 且 `inbound=43.0MiB, outbound=410.6KiB`。`inbound == outbound` = 没压缩。

## 6 补了也没用的渠道

压缩层要解析 messages 数组。适配器 grep `encrypt|wasm|Encode=` 命中即加密链路（例：qoder 默认 `api2.qoder.sh/algo/api/v2/service/pro/sse/agent_chat_generation?Encode=1`，qoder-wasm）。协议不同 `wire` 填对：minimax 走 Anthropic Messages（`/mavis/api/v1/llm/v1/messages`）→ `wire: anthropic`。

## 7 回滚

`…\网关管理工程\_备份\buddy绕bili修复-20261223\channel-http-client.js.bak` 复制回原位 → 重启 DSH。`dsh plugin` / pnpm 重装会洗掉补丁：方法记在任务目录 `更新覆盖防范.md`，升级后先跑验证。

## 8 速查

| 现象 | 判定 |
|---|---|
| 一家 too long、别家能跑 | 这家绕过 → §2 |
| `is not a recognized model endpoint` | 端点没注册 → §4 |
| `inbound == outbound` | 没压缩 |
| grep 到 `encrypt\|wasm` | 加密 body，补丁无效 |

**一句话**：先用日志证明请求「到没到压缩层」，再用代码确认「走哪条 fetch」，最后用 inbound/outbound 差值证明修好。
