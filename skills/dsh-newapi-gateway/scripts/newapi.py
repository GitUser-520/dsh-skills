#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
newapi.py — New API 网关的只读运维 / 有限写入 CLI

设计原则：
  * 只读命令随便跑，绝不改状态
  * 写入命令必须显式带 --apply，默认 dry-run
  * 所有路径相对推导，整个 new-api 目录可搬（可用 NEWAPI_HOME 指定）

用法：
  python newapi.py status
  python newapi.py channels
  python newapi.py tokens
  python newapi.py models [--provider buddy]
  python newapi.py logs [--limit 20]
  python newapi.py probe <model> [--max-tokens 64]
  python newapi.py key                     # 打印可直接调用的 sk- key
  python newapi.py chan-add --name X --base http://127.0.0.1:8326 --key-env DSH_GW_KEY
  python newapi.py chan-add ... --apply
  python newapi.py chan-test <id>
"""
import argparse
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

# 节点名/模型名含中文或 emoji 时不能炸
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = os.environ.get("NEWAPI_BASE", "http://127.0.0.1:3000")
HOME = Path(os.environ.get("NEWAPI_HOME", str(Path.home() / "new-api")))
DB = HOME / "one-api.db"
EXE_GLOB = "new-api-*.exe"


# ---------------------------------------------------------------- 基础工具

def _req(path, method="GET", body=None, token=None, timeout=30):
    """发一个请求，返回 (status, parsed_or_text)。不抛异常。

    path 以 http:// 或 https:// 开头时当作完整 URL 用（chan-test 直连上游要靠这个）。
    """
    if path.startswith(("http://", "https://")):
        url = path
    else:
        url = BASE.rstrip("/") + path
    data = None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                return r.status, json.loads(raw)
            except json.JSONDecodeError:
                return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, raw
    except Exception as e:                                    # noqa: BLE001
        return 0, f"{type(e).__name__}: {e}"


def _db():
    """只读打开。写库一律走 HTTP API，不碰这个连接。"""
    if not DB.exists():
        sys.exit(f"数据库不存在: {DB}")
    return sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)


def _login():
    """登录拿 access_token。凭据来源按优先级：环境变量 > 同级文件 > 报错。"""
    user = os.environ.get("NEWAPI_USER", "root")
    pw = os.environ.get("NEWAPI_PASS")
    if not pw:
        pf = HOME / "admin-pass.txt"
        if pf.exists():
            pw = pf.read_text(encoding="utf-8").strip()
    if not pw:
        sys.exit("缺密码：设 NEWAPI_PASS，或把密码写进 " + str(HOME / "admin-pass.txt"))
    st, j = _req("/api/user/login", "POST", {"username": user, "password": pw})
    if st != 200 or not isinstance(j, dict) or not j.get("success"):
        sys.exit(f"登录失败 HTTP={st} {j}")
    tok = (j.get("data") or {}).get("access_token")
    if not tok:
        sys.exit("登录成功但没拿到 access_token")
    return tok


# ---------------------------------------------------------------- 只读命令

def cmd_status(_a):
    st, j = _req("/api/status")
    if st != 200 or not isinstance(j, dict):
        print(f"服务不可达 HTTP={st}  {BASE}")
        print("检查：netstat -ano | findstr :3000   或双击桌面「New API 网关」")
        return 1
    d = j.get("data") or {}
    print(f"服务      : {BASE}")
    print(f"版本      : {d.get('version')}")
    print(f"已初始化  : {d.get('setup')}")
    print(f"系统名    : {d.get('system_name')}")
    print(f"自用模式  : {d.get('self_use_mode_enabled')}")
    print(f"注册开放  : {d.get('register_enabled')}")
    print(f"启动时刻  : {d.get('start_time')}")

    # 顺带报渠道数与模型数
    tok = _login()
    _, cj = _req("/api/channel/?p=0", token=tok)
    items = ((cj or {}).get("data") or {}).get("items") or []
    print(f"渠道数    : {len(items)}")
    for it in items:
        ms = (it.get("models") or "").split(",")
        ms = [m for m in ms if m.strip()]
        flag = "启用" if it.get("status") == 1 else "停用"
        print(f"  #{it.get('id')} {it.get('name')}  {flag}  "
              f"base={it.get('base_url')}  {len(ms)} 模型  auto_ban={it.get('auto_ban')}")
    return 0


def cmd_channels(_a):
    tok = _login()
    st, j = _req("/api/channel/?p=0", token=tok)
    if st != 200:
        print(f"HTTP {st} {j}")
        return 1
    d = (j.get("data") or {})
    print(f"total = {d.get('total')}")
    for it in d.get("items") or []:
        ms = [m for m in (it.get("models") or "").split(",") if m.strip()]
        print(f"\n#{it.get('id')}  {it.get('name')}")
        print(f"  type      = {it.get('type')}   (1 = OpenAI 兼容)")
        print(f"  base_url  = {it.get('base_url')}")
        print(f"  status    = {it.get('status')}   priority = {it.get('priority')}  weight = {it.get('weight')}")
        print(f"  auto_ban  = {it.get('auto_ban')}")
        print(f"  group     = {it.get('group')}")
        print(f"  models    = {len(ms)} 个")
        if len(ms) <= 8:
            for m in ms:
                print(f"      {m}")
        else:
            for m in ms[:5]:
                print(f"      {m}")
            print(f"      ... 另 {len(ms) - 5} 个")
    return 0


def cmd_tokens(_a):
    """令牌 key 在库里是裸值（无 sk- 前缀），接口返回的是打码的。"""
    con = _db()
    cur = con.cursor()
    cur.execute("SELECT id,name,key,status,unlimited_quota,remain_quota,used_quota,expired_time "
                "FROM tokens ORDER BY id")
    rows = cur.fetchall()
    con.close()
    print(f"共 {len(rows)} 个令牌（key 列为裸值，调用时需自己加 sk- 前缀）")
    for r in rows:
        exp = r[7]
        exp_s = "永不过期" if exp == -1 else str(exp)
        unl = "无限额度" if r[4] else f"剩余 {r[5]}"
        print(f"\nid={r[0]}  {r[1]}  status={r[3]}")
        print(f"  完整 key : sk-{r[2]}")
        print(f"  额度     : {unl}   已用 {r[6]}")
        print(f"  过期     : {exp_s}")
    return 0


def cmd_key(_a):
    """只打印最新一个可用令牌的完整 key，方便管道喂给别的脚本。"""
    con = _db()
    cur = con.cursor()
    cur.execute("SELECT key FROM tokens WHERE status=1 ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    con.close()
    if not row:
        print("没有可用令牌", file=sys.stderr)
        return 1
    print("sk-" + row[0])
    return 0


def cmd_models(a):
    """从渠道配置里汇总模型，或从 /v1/models 实时拉。"""
    tok = _login()
    _, cj = _req("/api/channel/?p=0", token=tok)
    items = ((cj or {}).get("data") or {}).get("items") or []
    seen = []
    for it in items:
        if it.get("status") != 1:
            continue
        for m in (it.get("models") or "").split(","):
            m = m.strip()
            if m and m not in seen:
                seen.append(m)
    if a.provider:
        seen = [m for m in seen if m.startswith(a.provider + "/")]
    print(f"模型 {len(seen)} 个")
    by = {}
    for m in seen:
        p = m.split("/")[0] if "/" in m else "(无前缀)"
        by.setdefault(p, []).append(m)
    for p in sorted(by):
        print(f"\n[{p}] {len(by[p])} 个")
        for m in by[p]:
            print(f"  {m}")
    return 0


def cmd_logs(a):
    tok = _login()
    st, j = _req(f"/api/log/?p=0&page_size={a.limit}", token=tok)
    if st != 200:
        print(f"HTTP {st} {j}")
        return 1
    d = (j.get("data") or {})
    items = d.get("items") or d.get("logs") or []
    print(f"最近 {len(items)} 条（total={d.get('total')}）")
    for it in items:
        print(f"\n{it.get('created_at')}  {it.get('type')}")
        print(f"  模型   : {it.get('model_name')}")
        print(f"  渠道   : {it.get('channel')}  令牌: {it.get('token_name')}")
        print(f"  用量   : {it.get('prompt_tokens')} / {it.get('completion_tokens')}")
        print(f"  耗时   : {it.get('use_time')}s")
        if it.get("content"):
            print(f"  内容   : {str(it.get('content'))[:200]}")
    return 0


def cmd_probe(a):
    """通过 new-api 真实调一次模型。这是唯一能证明整条链路通的命令。"""
    con = _db()
    cur = con.cursor()
    cur.execute("SELECT key FROM tokens WHERE status=1 ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    con.close()
    if not row:
        print("没有可用令牌", file=sys.stderr)
        return 1
    sk = "sk-" + row[0]
    body = {
        "model": a.model,
        "messages": [{"role": "user", "content": a.prompt}],
        "max_tokens": a.max_tokens,
        "stream": False,
    }
    import time
    t0 = time.time()
    st, j = _req("/v1/chat/completions", "POST", body, token=sk, timeout=a.timeout)
    dt = int((time.time() - t0) * 1000)
    if st != 200:
        print(f"HTTP {st}  {dt}ms")
        print(json.dumps(j, ensure_ascii=False, indent=2)[:1500])
        return 1
    ch = (j.get("choices") or [{}])[0]
    msg = ch.get("message") or {}
    u = j.get("usage") or {}
    print(f"HTTP 200  {dt}ms")
    print(f"模型      : {j.get('model')}")
    print(f"finish    : {ch.get('finish_reason')}")
    print(f"正文      : {msg.get('content')!r}")
    if msg.get("reasoning_content"):
        print(f"推理(前80): {msg.get('reasoning_content')[:80]!r}")
    print(f"用量      : prompt={u.get('prompt_tokens')} completion={u.get('completion_tokens')} "
          f"reasoning={u.get('reasoning_tokens', (u.get('completion_tokens_details') or {}).get('reasoning_tokens'))}")
    if msg.get("content") is None and ch.get("finish_reason") == "length":
        print("\n⚠️ 正文为 null 且 finish_reason=length —— 推理 token 把预算吃光了，"
              "把 --max-tokens 提到 512 以上再试")
    return 0


# ---------------------------------------------------------------- 写入命令

def cmd_chan_add(a):
    """建渠道。必须包一层 {mode, channel}，直接传对象会报 channel cannot be empty。"""
    key = os.environ.get(a.key_env) if a.key_env else a.key
    if not key:
        sys.exit(f"缺上游 key：用 --key-env {a.key_env or 'VAR'} 或 --key <value>")
    if a.models_file:
        models = Path(a.models_file).read_text(encoding="utf-8").strip()
    elif a.models:
        models = a.models
    else:
        # 从上游自己拉
        st, j = _req(a.base.rstrip("/") + "/v1/models", token=key, timeout=60)
        if st != 200 or not isinstance(j, dict):
            sys.exit(f"拉上游模型失败 HTTP={st} {str(j)[:300]}（也可用 --models 直接给）")
        models = ",".join(m["id"] for m in (j.get("data") or []))
    n = len([m for m in models.split(",") if m.strip()])

    payload = {
        "mode": "single",
        "channel": {
            "name": a.name,
            "type": 1,
            "key": key,
            "base_url": a.base,
            "models": models,
            "group": "default",
            "status": 1,
            "priority": a.priority,
            "weight": 1,
            "auto_ban": 0,          # 故意关：防止一个模型失败连坐整条渠道
        },
    }
    print(f"将要创建渠道：name={a.name} base={a.base} {n} 个模型 auto_ban=0")
    if not a.apply:
        print("\n[dry-run] 加 --apply 才真写")
        return 0
    tok = _login()
    st, j = _req("/api/channel/", "POST", payload, token=tok)
    print(f"HTTP {st}  {json.dumps(j, ensure_ascii=False)}")
    return 0 if st == 200 and (j or {}).get("success") else 1


def cmd_chan_test(a):
    """用渠道自己的 key 直连它的 base_url，不经过 new-api 转发。

    注意：/api/channel/<id> 返回的 key 是打码的，直连一定 401。
    真 key 只能从 SQLite 的 channels 表取。
    """
    con = _db()
    cur = con.cursor()
    cur.execute("SELECT name,base_url,key,models,status FROM channels WHERE id=?", (a.id,))
    row = cur.fetchone()
    con.close()
    if not row:
        print(f"渠道 #{a.id} 不存在")
        return 1
    name, base, key, models, status = row
    base = (base or "").rstrip("/")
    ms = [m for m in (models or "").split(",") if m.strip()]
    if not ms:
        print("该渠道没有模型")
        return 1
    target = a.model or ms[0]
    print(f"渠道 #{a.id} {name}  base={base}  status={status}")
    print(f"key 长度={len(key or '')}（库内完整值）")
    print(f"直连测试 {target} ...")
    body = {"model": target, "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 16, "stream": False}
    st2, j2 = _req(base + "/v1/chat/completions", "POST", body, token=key, timeout=90)
    if st2 == 200:
        print(f"HTTP 200 ✓  {j2.get('model')}")
        return 0
    print(f"HTTP {st2} ✗")
    print(json.dumps(j2, ensure_ascii=False, indent=2)[:1200] if isinstance(j2, dict) else str(j2)[:1200])
    return 1


# ---------------------------------------------------------------- 入口

def main():
    p = argparse.ArgumentParser(description="New API 网关运维 CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("channels").set_defaults(fn=cmd_channels)
    sub.add_parser("tokens").set_defaults(fn=cmd_tokens)
    sub.add_parser("key").set_defaults(fn=cmd_key)

    m = sub.add_parser("models"); m.add_argument("--provider"); m.set_defaults(fn=cmd_models)
    lg = sub.add_parser("logs"); lg.add_argument("--limit", type=int, default=20); lg.set_defaults(fn=cmd_logs)

    pr = sub.add_parser("probe")
    pr.add_argument("model")
    pr.add_argument("--max-tokens", type=int, default=64)
    pr.add_argument("--timeout", type=int, default=120)
    pr.add_argument("--prompt", default="只回答两个字：通了")
    pr.set_defaults(fn=cmd_probe)

    ca = sub.add_parser("chan-add")
    ca.add_argument("--name", required=True)
    ca.add_argument("--base", required=True)
    ca.add_argument("--key"); ca.add_argument("--key-env")
    ca.add_argument("--models"); ca.add_argument("--models-file")
    ca.add_argument("--priority", type=int, default=10)
    ca.add_argument("--apply", action="store_true")
    ca.set_defaults(fn=cmd_chan_add)

    ct = sub.add_parser("chan-test")
    ct.add_argument("id", type=int)
    ct.add_argument("--model")
    ct.set_defaults(fn=cmd_chan_test)

    a = p.parse_args()
    sys.exit(a.fn(a) or 0)


if __name__ == "__main__":
    main()
