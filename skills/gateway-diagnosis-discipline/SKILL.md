---
name: gateway-diagnosis-discipline
description: |
  Evidence discipline for gateway troubleshooting: how to build probes that do not lie, how to bisect by layer, how to read middle-layer logs, how to separate symptom from root cause, and how to prove a fix actually loaded. Triggers: flaky probes, side request, passthrough, TRANSPORT, upstream returned no events, zero events, patch had no effect, bisect, A/B control, bili.log, degenerate-turn, stream silent, kernel patch, allowApply, verify return shape. Vendor error codes -> dsh-model-reverse-proxy; gateway operations -> dsh-gateway-management.
  网关排障的取证纪律：怎么构造不骗人的探针、怎么分层 bisect、怎么读中间层日志、怎么区分症状与根因、修完怎么证明真修好了。触发词：探针假阴性、探活不准、测出来坏了但能用、side request、passthrough、TRANSPORT、upstream returned no events、零事件、零字符、打补丁没用、修了但没好、症状缓解、根因、分层排查、bisect、A&B 对照、日志取证、bili.log、acp-loop、degenerate-turn、stream silent、内核补丁、patch 被洗、allowApply、verify 返回结构。只管怎么查。厂商错误码 → dsh-model-reverse-proxy；网关运维 → dsh-gateway-management。
license: MIT
user-invocable: true
disable-model-invocation: false
metadata:
  version: 2.0.0
  language_support: [en, zh]
  verified: 2026-12-23
---
# Gateway Diagnosis Discipline

## 0 Three iron rules

1. **Probes lie, in two ways**: wrong path (not the real chain), wrong size (request too small and gets downgraded).
2. **Symptom relief ≠ root cause removed** (millisecond failure → 7-second failure is still just a changed failure).
3. **A changed error shape is intelligence in itself**: record the raw text, the latency, and which attempt reproduced it.

## 1 Building probes: five traps

**1.1 Size trap (most hidden)**: `max_tokens <= 200` makes bili treat the call as a side request → passthrough, out of the compression path.
```
side request (max_tokens<=200) → passthrough + tag strip only, kernel state untouched
```
→ Any ablation / A-B run done with a small budget is void. Real path: `inbound=503B, outbound=18.1KiB, local=210ms`. **Probes must use `max_tokens >= 4096`.**

**1.2 Path trap**: probing a private SSE provider (trae) via the 8326 generic exit → 100% false negative; the list-models endpoint ≠ able to call; web login session ≠ IDE credential; `gateway|` bucket ≠ `direct|` bucket.

**1.3 Shape trap**: must stream + parse `error` inside `data:` frames (HTTP 200 can still hide an error); never set `max_tokens` to 1 (a thinking model spends the whole budget on reasoning → false UNKNOWN); a single sample is untrustworthy, repeat 3 times.

**1.4 Baseline trap**: the same command must also hit a known-healthy control. Control passes → problem is the target; control also fails → probe or shared path is the culprit.

**1.5 Evidence ranking**: real traffic (ledger `direct|` + log tail) > full-size probe > small probe > list-models. **Never probe the provider that is running the current session.**

## 2 Layered bisect

Chain: DSH host → 8326 exit → bili compression kernel → egress rewrite → upstream private endpoint.

**2.2 Decisive move: hit upstream directly**, building the request with the adapter's own exported functions (do not hand-write headers):
```js
import { traeSOLOHeaders, transformToSOLOBody } from 'file:///…/dsh-providers-hub/lib/trae.js';
```
| Direct upstream | Through middle layer | Conclusion |
|---|---|---|
| works | fails | Middle-layer problem, keep bisecting |
| works | works | Self-healed or only reproduces with specific parameters |
| fails | fails | Upstream/account problem, stop fiddling with middle layers |

**2.3 Rewrite-module idempotence**: A = body as-is / B = run the transform on already-transformed fields. B also fine → module is idempotent, hypothesis rejected. Idempotence guard example: `if (typeof content === "string")`.

**2.4 Ablation**: copy the full field list from the log `keys=...`, then drop one field at a time (FULL → drop X → swap value Y → minimal control). All 200 with events → body side cleared, fault is in response parsing.

**2.5** Every time a hypothesis is ruled out, write one line on the spot: "hypothesis X excluded, because Y".

## 3 Log forensics (bili.log)

| Log line | Meaning |
|---|---|
| `upstream stream truncated (no completion event; round 1, 0 text chars + 0 reasoning chars received)` | Upstream sent no event at all; not lost text in parsing |
| `upstream truncated with no visible output reaching the client; retrying fetch once` | Kernel saw no visible output → retry |
| `stream silent 15000ms — holding client with SSE keep-alive (#1647)` | Link alive but upstream sends no first event |
| `[degenerate-turn] plugin-passthrough-openai: turn ended stop with zero visible text and zero tool calls` | Empty turn (attribute per `sess=`) |
| `side request (max_tokens<=200) → passthrough` | Probe never used the main path (§1.1) |
| `[egress:<id>] stage=initial in=… out=… (no-op, tags=0)` | Rewrite judged no change |
| `[invariant-judge] I2 violation: mid-history-drop @N` | Fold boundary cut between call/result (known) |
| `fold-reconcile resent history drifted: N covered id(s) missing` | Fold drift |

Three attribution rules: ① aggregate by `sess=` (88 degenerate turns all from one session → not a global fault); ② read the timeline, not the count; ③ **absence of logs ≠ nothing happened** (with debug off grep returns zero; look at `[egress:...]` in/out).
**Run `bili_doctor` first** (verdict / needsPatch / patchesApplied / truncation rate / localMs p50-p99 / db and WAL / compression ratio) before deciding which layer to inspect.

## 4 Fix discipline

**4.1 Gates**: if `bili_patch` returns `{"ok":false,"gated":true,"note":"allowApply is false …"}` → **call the library directly**; do not flip the global `allowApply`:
```js
import { apply, verify } from 'file:///<profile>/node_modules/dsh-bili-probe/lib/kernel.js';
apply(path, { dryRun: false, backupPath: '<task dir>\\_备份\\<change>-<date>\\x.bak' });
```
`apply()` has five safeguards: anchor count → `absent` skipped / `drifted` abandons the whole file (`"Refuse partial application: a half-patched bundle is worse than none."`) → `copyFileSync` before write → `node --check` after write with auto-rollback on syntax error. **`verify()` returns `{path, exists, size, patches:[{id,title,applied,anchorCount,status}]}`** (not `{applied:[],missing:[]}`). Run `dryRun:true` first to see drifted.

**4.2 Seven patch ids**: `sse-flat-terminal` / `sse-flat-usage` / `toolcalls-guard` / `normalize-guard` / `catch-fallback` / `dsml-name` / `dsml-hold-partial`.
`sse-flat-terminal` body: `/*__biliHardening:sse-flat-terminal*/if(typeof ev["finish_reason"]==="string"&&ev["finish_reason"].length>0)sawTerminal=true;`

**4.3 Restart triple proof**: PID changed / `dist\index.js` LastWriteTime+Length changed / `bili_doctor` shows `needsPatch:false`. Pitfall: `[Management.ManagementDateTimeConverter]::ToDateTime($_.CreationDate)` throws on WMI dmtfDate; do not use it.

**4.4 If the symptom changed, reopen diagnosis**: after patching, `TRANSPORT` persists → do not roll back, do not declare success. Record the behavior change → reclassify (cannot parse terminal frame → upstream sends no first event, a different problem) → bisect again per §2. **"The patch is necessary but not sufficient" is a common ending.**

**4.5 Ban list**: `passthrough: true` / `x-bili-passthrough: 1` / `x-bili-plugin-bypass: 1` (skip compression); deleting `modelEndpointPatterns` entries (`protocol=null`); lowering `reasoning_effort` (invalidates the whole prompt cache); narrowing `maxContextLimit` (cost > gain).
**`modelEndpointPatterns` only accepts `{match, wire}`, `wire ∈ ["anthropic","openai","responses","google","commandcode"]`. There is no `ingressTransforms`/`responseTransforms`/`streamTransforms`.**

## 5 Record discipline

① When a conclusion is overturned, do not delete the old one: add `## ★★ <time> re-check: overturns the conclusion above` at the top; ② one line per excluded hypothesis; ③ changes to DSH/plugin/kernel → write `更新覆盖防范.md` (absolute path + anchor + new text + verification + rollback); ④ temp scripts go to `%TEMP%`, deleted at the end; ⑤ one branch doc per sub-problem, main `进度.md` keeps only pointers.

## 6 Quick reference

| Symptom | Check first |
|---|---|
| Probes all dead but the user says it works | §1.2 path; read `direct\|` bucket |
| Changed params, nothing changed | §1.1 whether side request |
| Upstream 200 but zero events | §3.1 `0 text chars`; §2.2 direct control |
| Patched yet still the same | §4.3 triple proof; §4.4 reclassify |
| Same command, two different results | §1.3 repeat 3 times |
| All providers down together | Suspect probe / shared path first |
| Wants to bypass compression for speed | §4.5 all banned |
| Patch script `TypeError … reading 'length'` | §4.1 verify() return shape |

**One-liner**: first prove the probe uses the real path, then prove the fault is in the middle layer, then let the logs say which stage lost what; after fixing, prove it loaded with PID + file time + doctor, then re-judge — a changed symptom is a new problem.

---

# 网关诊断纪律

## 0 三条铁律

1. **探针会撒谎，两种撒法**：路径错（测的不是真实链路）、尺寸错（请求小到被降级）。
2. **症状缓解 ≠ 根因消除**（毫秒失败 → 7 秒失败也只是变了）。
3. **错误形态变化本身就是情报**：记原文、记耗时、记第几次复现。

## 1 探针构造：五个坑

**1.1 尺寸陷阱（最隐蔽）**：`max_tokens <= 200` 被 bili 判 side request → passthrough，不进压缩链路。
```
side request (max_tokens<=200) → passthrough + tag strip only, kernel state untouched
```
→ 用小预算做过的消融/A-B 全作废。真实链路：`inbound=503B, outbound=18.1KiB, local=210ms`。**探活 `max_tokens >= 4096`。**

**1.2 路径陷阱**：8326 通用出口探私有 SSE 渠道（trae）→ 100% 假阴性；列模型接口 ≠ 能调；网页登录态 ≠ IDE 凭据；`gateway|` 桶 ≠ `direct|` 桶。

**1.3 形态陷阱**：必须流式 + 解析 `data:` 帧内 `error`（HTTP 200 也藏错）；`max_tokens` 别写 1（思考型模型预算全给推理 → 假 UNKNOWN）；单次结果不可信，复测 3 次。

**1.4 基线陷阱**：同一条命令必须打一个已知健康的对照组。对照组正常 → 问题在目标；也挂 → 探针或公共链路。

**1.5 证据分级**：真实流量（账本 `direct|` + 日志尾段）> 全尺寸探针 > 小尺寸探针 > 列模型接口。**正在跑当前会话的渠道别探它。**

## 2 分层 bisect

链路：DSH 本体 → 8326 出口 → bili 压缩内核 → egress 改写 → 上游私有端点。

**2.2 决定性做法：直连上游**，用适配器自己的导出函数造请求（别手写 header）：
```js
import { traeSOLOHeaders, transformToSOLOBody } from 'file:///…/dsh-providers-hub/lib/trae.js';
```
| 直连上游 | 经中间层 | 结论 |
|---|---|---|
| 成功 | 失败 | 中间层问题，继续切 |
| 成功 | 成功 | 已自愈或只在特定参数复现 |
| 失败 | 失败 | 上游/账号问题，别折腾中间层 |

**2.3 改写模块幂等性**：A 原样 body / B 对已转换字段再转一次。B 也正常 → 模块幂等，假设推翻。幂等守卫样例：`if (typeof content === "string")`。

**2.4 消融**：先从日志 `keys=...` 抄全量字段，再一次摘一个（FULL → 去 X → 换值 Y → 最小对照）。全 200 且有事件 → body 侧排除，故障在响应解析。

**2.5** 每排除一个假设，当场记一行「假设 X 已排除，依据 Y」。

## 3 日志取证（bili.log）

| 日志原文 | 含义 |
|---|---|
| `upstream stream truncated (no completion event; round 1, 0 text chars + 0 reasoning chars received)` | 上游一个事件都没发，不是解析丢字 |
| `upstream truncated with no visible output reaching the client; retrying fetch once` | 内核判定无可见输出 → 重试 |
| `stream silent 15000ms — holding client with SSE keep-alive (#1647)` | 链路通但上游不发首事件 |
| `[degenerate-turn] plugin-passthrough-openai: turn ended stop with zero visible text and zero tool calls` | 空回合（按 sess 归因） |
| `side request (max_tokens<=200) → passthrough` | 探针没走主链路（§1.1） |
| `[egress:<id>] stage=initial in=… out=… (no-op, tags=0)` | 改写判定没改动 |
| `[invariant-judge] I2 violation: mid-history-drop @N` | 折叠边界切在调用/结果中间（已知） |
| `fold-reconcile resent history drifted: N covered id(s) missing` | 折叠漂移 |

三条归因纪律：① 按 `sess=` 聚合（88 条 degenerate 全来自一个会话 → 不是全局故障）；② 看时间轴不看计数；③ **抓不到日志 ≠ 没发生**（debug 未开时 grep 零命中，去 `[egress:...]` 看 in/out）。
**先跑 `bili_doctor`**（verdict / needsPatch / patchesApplied / 截断率 / localMs p50-p99 / db 与 WAL / 压缩比）再决定查哪层。

## 4 修复纪律

**4.1 门禁**：`bili_patch` 报 `{"ok":false,"gated":true,"note":"allowApply is false …"}` → **直调库**，别改全局 `allowApply`：
```js
import { apply, verify } from 'file:///<profile>/node_modules/dsh-bili-probe/lib/kernel.js';
apply(path, { dryRun: false, backupPath: '<任务目录>\\_备份\\<改动名>-<日期>\\x.bak' });
```
`apply()` 五重保险：anchor 计数 → `absent` 跳过 / `drifted` 整文件放弃（`"Refuse partial application: a half-patched bundle is worse than none."`）→ 写前 copyFileSync → 写后 `node --check` 失败自动回滚。**`verify()` 返回 `{path, exists, size, patches:[{id,title,applied,anchorCount,status}]}`**（不是 `{applied:[],missing:[]}`）。先 `dryRun:true` 看 drifted。

**4.2 七补丁 id**：`sse-flat-terminal` / `sse-flat-usage` / `toolcalls-guard` / `normalize-guard` / `catch-fallback` / `dsml-name` / `dsml-hold-partial`。
`sse-flat-terminal` 本体：`/*__biliHardening:sse-flat-terminal*/if(typeof ev["finish_reason"]==="string"&&ev["finish_reason"].length>0)sawTerminal=true;`

**4.3 重启三件套**：PID 变 / `dist\index.js` 的 LastWriteTime+Length 变 / `bili_doctor` `needsPatch:false`。坑：`[Management.ManagementDateTimeConverter]::ToDateTime($_.CreationDate)` 对 WMI dmtfDate 会抛错，别用。

**4.4 症状变了就重开诊断**：打补丁后 `TRANSPORT` 还在 → 别回滚、别宣布修好。记行为变化 → 重新分类（解析不到终帧 → 上游不发首事件，是另一个问题）→ 按 §2 重新 bisect。**「补丁必要但不充分」是常见结局。**

**4.5 禁用清单**：`passthrough: true` / `x-bili-passthrough: 1` / `x-bili-plugin-bypass: 1`（跳过压缩）；删 `modelEndpointPatterns` 条目（`protocol=null`）；降 `reasoning_effort`（prompt cache 全失效）；收窄 `maxContextLimit`（耗时 > 收益）。
**`modelEndpointPatterns` 只接受 `{match, wire}`，`wire ∈ ["anthropic","openai","responses","google","commandcode"]`。不存在 `ingressTransforms`/`responseTransforms`/`streamTransforms`。**

## 5 记录纪律

① 结论被推翻时别删旧结论，顶部加 `## ★★ <时间> 复查：推翻了上面的结论`；② 每排除一个假设记一行；③ 改 DSH/插件/内核 → 写 `更新覆盖防范.md`（绝对路径+锚点+改成什么+验证+回滚）；④ 临时脚本落 `%TEMP%`，收尾删；⑤ 一个子问题一个分支文档，主 `进度.md` 只留指针。

## 6 速查

| 现象 | 先查 |
|---|---|
| 探活全灭但用户说能用 | §1.2 路径；读 `direct\|` 桶 |
| 改了参数没变 | §1.1 是否 side request |
| 上游 200 但零事件 | §3.1 `0 text chars`；§2.2 直连对照 |
| 打了补丁还是老样子 | §4.3 三件套；§4.4 重新分类 |
| 同一命令两次结果不同 | §1.3 复测 3 次 |
| 全部渠道一起挂 | 先怀疑探针/公共链路 |
| 想绕开压缩提效 | §4.5 全是禁用项 |
| 补丁脚本 `TypeError … reading 'length'` | §4.1 verify() 返回结构 |

**一句话**：先证明探针走的是真实链路，再证明故障在中间层，再让日志说出哪个环节丢了什么；修完用 PID + 文件时间 + doctor 三件套证明加载，然后重新判断 —— 症状变了就是新问题。
