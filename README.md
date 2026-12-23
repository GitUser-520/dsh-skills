# DSH Self-Made Skills (Bilingual)

Curated, battle-tested skills distilled while building and operating a local DeepSeek Harness (DSH) gateway stack: billion-context compression, dsh-providers-hub adapters, a local OpenAI exit, and a New API relay. Every skill is written for an AI agent as the reader: criteria, commands, exact error strings, and rollback paths — no filler.

Each `SKILL.md` is bilingual: **English first, Chinese second**, separated by a `---` rule. The YAML front matter carries both descriptions (English line, then Chinese line).

> 中文说明见下方。每一篇 `SKILL.md` 都是**英文在前、中文在后**，中间以 `---` 分隔；front matter 里的 `description` 两行，第一行英文、第二行中文。

## Skills / 技能清单

| Skill | English | 中文 |
|---|---|---|
| `bili-compression-routing` | Diagnose and fix a provider whose requests bypass the bili compression layer (isolated undici pool vs `globalThis.fetch` hook). | 厂商渠道「请求绕过压缩层」的排查与修复：隔离连接池绕开 `globalThis.fetch` 钩子。 |
| `gateway-diagnosis-discipline` | Probe construction, layered bisect, log forensics, proof that a fix really loaded. | 网关排障的取证纪律：探针五坑、分层 bisect、日志判据、重启三件套。 |
| `dsh-gateway-management` | Operating the gateway: bili kernel patches, TTFT breakdown, token ledger, ports/RPC, credential YAML safety, plugin distribution, scheduled health checks. | 网关自身运维与性能诊断：bili 补丁、TTFT 分段、token 账本、端口 RPC、凭据改写、插件分发、巡检。 |
| `dsh-model-reverse-proxy` | Vendor-by-vendor onboarding and troubleshooting, including the trae 4011 `llm_raw_chat` route fix. | 模型反代按厂商排障：含 trae 4011 假限流与 `llm_raw_chat` 路由修法。 |
| `dsh-newapi-gateway` | New API relay outside DSH: deployment, channels, tokens, quota routing. | DSH 外部的 New API 中转：部署、渠道、令牌、额度路由。 |
| `dsh-providers-hub-channels` | 18 login-state channels: account pool, check-in/credits, aggregate routing, gateway 8326. | providers-hub 渠道运维：18 家账号池、签到领额度、聚合路由、8326。 |

## Install / 安装

Copy `skills/<name>/` into your DSH skills directory (default `~/.dsh/skills/`), keeping `SKILL.md` (and `scripts/` where present).

```powershell
Copy-Item -Recurse -Force .\skills\<name> "$env:USERPROFILE\.dsh\skills\<name>"
```

把它们复制到 `~/.dsh/skills/` 即可，`SKILL.md` 与 `scripts/` 一起保留。

## Notes / 注意

- Commands use placeholders such as `<task dir>`, `<profile>`, `<date>`, `<changelog>`; adapt paths to your machine.
- Skills reference specific internals of DSH, `billion-context`, and `dsh-providers-hub` as observed on one Windows install (DSH desktop, `dsh-providers-hub` 2.56.x). Version numbers and paths drift — treat criteria and methods as the stable part.
- 路径、端口、版本号按实际环境替换；判据与方法才是稳定部分。

## License / 许可

MIT — see [LICENSE](LICENSE).
