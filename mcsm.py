#!/usr/bin/env python3
"""MCSManager 10: https://github.com/MCSManager/Documentation/tree/main/zh_cn/apis"""

import argparse
import json
import os
import sys
import tempfile
import time
import tomllib
from pathlib import Path, PurePosixPath
from urllib.parse import quote, urlsplit

import requests

PANEL = ""
config = {}
CFG = Path.home() / ".config/mcsm-py/config.toml"


class Error(Exception):
    pass


def require(ok, msg):
    if not ok:
        raise Error(msg)


def safe(path):
    require(
        path
        and ".." not in path.split("/")
        and "\\" not in path
        and not any(ord(x) < 32 for x in path),
        "无效路径",
    )
    return "/" + str(PurePosixPath("/" + path.lstrip("/"))).lstrip("/")


def origin(url):
    url = url.rstrip("/")
    u = urlsplit(url)
    require(
        u.scheme == "https"
        and u.hostname
        and not u.username
        and not u.password
        and "@" not in u.netloc
        and not u.path
        and not u.query
        and not u.fragment
        and not any(ch in url for ch in (" ", chr(92), chr(10), chr(13), chr(9))),
        "需要 HTTPS 地址，不能带路径、凭据或参数",
    )
    return url


def endpoint(ids):
    # Never trust the transfer host supplied by the API. Pin each node locally.
    url = config.get("nodes", {}).get(ids["daemonId"])
    require(url, "请先在 [nodes] 中配置对应节点的 HTTPS 地址")
    return origin(url)


def select(rows, name):
    hits = [x for x in rows if name in (x["name"], x["uuid"])]
    require(len(hits) == 1, "实例不存在或重名，请用完整 UUID")
    return hits[0]


def api(route, method="GET", body=None, **query):
    r = session.request(
        method,
        PANEL + "/api/" + route,
        params=dict(query, apikey=key),
        json=body,
        timeout=(6, 35),
        allow_redirects=False,
    )
    require(r.status_code == 200, f"{route} HTTP {r.status_code}")
    j = r.json()
    require(
        j.get("status") == 200, f"{route} API {j.get('status')}，检查权限、路径或限流"
    )
    return j["data"]


def instances():
    out = []
    page = 1
    while True:
        groups = api(
            "service/remote_services_instances_global",
            page=page,
            page_size=50,
            instance_name="",
        )
        for node, group in groups.items():
            if page > 1 and page > int(group["maxPage"]):
                continue
            for x in group["instances"]:
                out.append(
                    {
                        "name": x["config"]["nickname"],
                        "uuid": x["instanceUuid"],
                        "daemonId": node,
                        "status": {
                            0: "stopped",
                            1: "stopping",
                            2: "starting",
                            3: "running",
                        }.get(x["status"], "unknown"),
                        "players": x["info"].get("currentPlayers")
                        if (x.get("info") or {}).get("mcPingOnline")
                        else None,
                    }
                )
        if all(page >= int(g["maxPage"]) for g in groups.values()):
            return out
        page += 1


def listing(ids, path):
    out = []
    for page in range(10000):
        d = api(
            "files/list", **ids, target=path, page=page, page_size=100, file_name=""
        )
        out.extend(d["items"])
        if len(out) >= int(d["total"]):
            return out
        require(d["items"], "目录分页不完整")
        time.sleep(0.15)
    raise Error("目录过大")


def transfer(ids, path, local, upload):
    endpoint(ids)
    if upload:
        require(
            local.is_file() and local.stat().st_size <= 128 * 1024**2,
            "仅支持 128 MiB 以内的常规文件",
        )
        require(safe(local.name) == "/" + local.name, "无效文件名")
        require(
            all(x["name"] != local.name for x in listing(ids, path)),
            "同名文件已存在，拒绝覆盖",
        )
        t = api("files/upload", **ids, upload_dir=path)
        url = endpoint(ids) + "/upload/" + quote(t["password"], safe="")
        with local.open("rb") as f:
            r = session.post(
                url,
                params={"overwrite": "false", "unzip": "false"},
                files={"file": (local.name, f, "application/octet-stream")},
                timeout=(8, 120),
                allow_redirects=False,
            )
        if r.status_code != 200:
            msg = next(
                (
                    s
                    for s in (
                        "No task found",
                        "Invalid destination",
                        "Malformed file name",
                        "Empty File",
                        "No file found",
                        "No instance found",
                        "ENOENT",
                        "EACCES",
                        "Internal Server Error",
                        "ENOSPC",
                        "EPERM",
                        "EXDEV",
                        "Cannot",
                        "Forbidden",
                    )
                    if s in r.text
                ),
                "unknown",
            )
            raise Error(f"上传 HTTP {r.status_code}: {msg}")
        require(
            any(
                x["name"] == local.name and int(x["size"]) == local.stat().st_size
                for x in listing(ids, path)
            ),
            "未确认上传结果，请先查目录",
        )
    else:
        require(not os.path.lexists(local), "目标文件已存在")
        remote = PurePosixPath(path)
        sizes = [
            int(x["size"])
            for x in listing(ids, str(remote.parent))
            if x["name"] == remote.name
        ]
        require(len(sizes) == 1, "源文件不存在")
        t = api("files/download", **ids, file_name=path)
        url = (
            endpoint(ids)
            + "/download/"
            + quote(t["password"], safe="")
            + "/"
            + quote(PurePosixPath(path).name, safe="")
        )
        with session.get(
            url, timeout=(8, 120), stream=True, allow_redirects=False
        ) as r:
            require(r.status_code == 200, f"下载响应异常 HTTP {r.status_code}")
            with tempfile.NamedTemporaryFile(dir=local.parent) as f:
                for b in r.iter_content(262144):
                    f.write(b)
                require(f.tell() == sizes[0], "下载大小与目录记录不符，未保存")
                f.flush()
                os.link(f.name, local)
    return {"ok": True, "bytes": local.stat().st_size}


def players(x):
    import socket
    import struct

    require(x["status"] == "running", "实例未运行")
    game = config.get("games", {}).get(x["uuid"])
    if not game:
        require(x["players"] is not None, "面板未返回有效在线人数，请配置 [games]")
        return {"name": x["name"], "online": x["players"], "source": "panel"}
    h = game["host"].encode("idna").decode("ascii")
    p = game["port"]
    require(
        0 < p < 65536 and game["edition"] in ("bedrock", "java"), "检查游戏地址和类型"
    )
    if game["edition"] == "bedrock":
        magic = bytes.fromhex("00ffff00fefefefefdfdfdfd12345678")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(5)
            s.connect((h, p))
            s.send(
                b"\x01"
                + struct.pack(">Q", int(time.time() * 1000))
                + magic
                + os.urandom(8)
            )
            data = s.recv(4096)
            require(data[:1] == b"\x1c" and data[17:33] == magic, "基岩服状态包异常")
            fields = data[35:].split(b";")
            online, limit = int(fields[4]), int(fields[5])
    else:

        def var(n):
            return bytes([n]) if n < 128 else bytes([128 + n % 128]) + var(n // 128)

        with socket.create_connection((h, p), 5) as s, s.makefile("rb") as f:
            b = (
                b"\0"
                + var(773)
                + var(len(h))
                + h.encode()
                + struct.pack(">H", p)
                + b"\1"
            )
            s.sendall(var(len(b)) + b + b"\1\0")

            def rd():
                n = 0
                for shift in range(0, 35, 7):
                    b = f.read(1)
                    require(b, "状态连接中断")
                    n |= (b[0] & 127) << shift
                    if b[0] < 128:
                        return n
                raise Error("状态包异常")

            require(rd() <= 2097152 and rd() == 0, "状态包异常")
            size = rd()
            require(size <= 2097152, "响应过大")
            info = json.loads(f.read(size))["players"]
            online, limit = info["online"], info["max"]
    return {
        "name": x["name"],
        "online": online,
        "maximum": limit,
        "source": "Minecraft status",
        "port": p,
    }


def replace_one(ids, path, old, new):
    require(old and old != new, "原文不能为空，且必须有变更")

    def read():
        return api("files/", "PUT", {"target": path}, **ids)

    base = read()
    require(isinstance(base, str) and base.count(old) == 1, "原文须恰好匹配一次")
    updated = base.replace(old, new, 1)
    time.sleep(1.2)
    require(read() == base, "文件已并发修改，取消写入")
    time.sleep(1.1)
    api("files/", "PUT", {"target": path, "text": updated}, **ids)
    time.sleep(1.2)
    require(read() == updated, "写后内容不一致，请人工核对，勿重复提交")
    return {"verified": True, "replaced": 1}


def main():
    global session, key, config, PANEL
    p = argparse.ArgumentParser(
        prog="mcsm",
        description="MCSManager 远程管理 · 实例用完整昵称或 UUID；写操作必须加 --yes",
    )
    p.add_argument("--version", action="version", version="mcsm-py 1.1.0")
    p.add_argument("--json", action="store_true")
    p.add_argument("--yes", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, args, desc in [
        ("status", "instance", "单服状态"),
        ("players", "instance", "查询在线人数，不发送指令"),
        ("find", "instance keyword path?", "当前目录文件名子串搜索"),
        (
            "replace",
            "instance path old new",
            "唯一匹配替换，写前复查、写后校验（非原子）",
        ),
        ("overview", "", "面板概况"),
        ("nodes", "", "节点"),
        ("list", "", "实例"),
        ("log", "instance", "读取控制台日志"),
        ("start", "instance", "启动"),
        ("stop", "instance", "正常关闭"),
        ("restart", "instance", "重启"),
        ("cmd", "instance command", "游戏控制台指令"),
        ("ls", "instance path?", "列目录"),
        ("read", "instance path", "读文本"),
        ("write", "instance path local", "用 UTF-8 文件或 - 标准输入写文本（覆盖）"),
        ("mkdir", "instance path", "创建目录"),
        ("touch", "instance path", "新建文件"),
        ("rm", "instance path", "删除指定路径"),
        ("upload", "instance local path?", "上传到目录（不覆盖）"),
        ("download", "instance path local", "下载到新文件"),
    ]:
        sp = sub.add_parser(name, help=desc, description=desc)
        for a in args.split():
            sp.add_argument(
                a.rstrip("?"),
                **({"nargs": "?", "default": "/"} if a.endswith("?") else {}),
            )
        if name == "log":
            sp.add_argument("--size", type=int, default=8192)
    p.allow_abbrev = False
    argv = sys.argv[1:]
    flags = [
        f
        for f in ["--yes", "--json"]
        if f in argv[: argv.index("--") if "--" in argv else len(argv)]
    ]
    for f in flags:
        argv.remove(f)
    a = p.parse_args(flags + argv)
    cmd = a.cmd
    if cmd not in (
        "status",
        "players",
        "find",
        "nodes",
        "overview",
        "list",
        "log",
        "ls",
        "read",
        "download",
    ):
        require(a.yes, "写操作需要 --yes")
    require(
        CFG.is_file() and not CFG.is_symlink(), "请先配置 ~/.config/mcsm-py/config.toml"
    )
    require(
        not CFG.stat().st_mode & 0o077 and CFG.stat().st_uid == os.getuid(),
        "配置必须仅本人可读",
    )
    config = tomllib.loads(CFG.read_text(encoding="utf-8"))
    PANEL = origin(config["panel_url"])
    key = os.environ.get("MCSM_API_KEY") or config.get("api_key")
    require(key, "请设置 MCSM_API_KEY 或 api_key")
    session = requests.Session()
    session.trust_env = False

    def show(x):
        if isinstance(x, str) and not a.json:
            text = x.replace(key, "[redacted]")
            if sys.stdout.isatty():
                text = "".join(ch for ch in text if ch.isprintable() or ch in "\n\t")
            sys.stdout.write(text)
            return
        print(
            json.dumps(x, ensure_ascii=False, indent=None if a.json else 2).replace(
                key, "[redacted]"
            )
        )

    if cmd == "nodes":
        return show(
            [
                {k: x.get(k) for k in ("uuid", "remarks", "available", "port")}
                for x in api("service/remote_services_list")
            ]
        )
    if cmd == "overview":
        d = api("overview")
        return show(
            {k: d.get(k) for k in ("version", "remoteCount", "specifiedDaemonVersion")}
        )
    rows = instances()
    if cmd == "list":
        return show(rows)
    x = select(rows, a.instance)
    ids = {k: x[k] for k in ("uuid", "daemonId")}
    if cmd == "status":
        return show(x)
    if cmd == "players":
        return show(players(x))
    if cmd == "log":
        require(0 < a.size <= 1048576, "size 需为 1 到 1048576 字节")
        return show(api("protected_instance/outputlog", **ids, size=a.size))
    if cmd in ("start", "stop", "restart", "cmd"):
        api(
            "protected_instance/" + {"start": "open", "cmd": "command"}.get(cmd, cmd),
            **ids,
            **({"command": a.command} if cmd == "cmd" else {}),
        )
        return show({"submitted": cmd})
    path = safe(a.path)
    if cmd == "find":
        return show(
            [
                f
                for f in listing(ids, path)
                if a.keyword.casefold() in f["name"].casefold()
            ]
        )
    if cmd == "ls":
        return show(listing(ids, path))
    if cmd in ("upload", "download"):
        return show(transfer(ids, path, Path(a.local), cmd == "upload"))
    require(path != "/", "拒绝对根目录执行该操作")
    body = {"target": path}
    if cmd == "replace":
        return show(replace_one(ids, path, a.old, a.new))
    if cmd == "read":
        return show(api("files/", "PUT", body, **ids))
    if cmd == "write":
        body["text"] = (
            sys.stdin.buffer.read() if a.local == "-" else Path(a.local).read_bytes()
        ).decode("utf-8")
        api("files/", "PUT", body, **ids)
    elif cmd == "rm":
        api("files/", "DELETE", {"targets": [path]}, **ids)
    else:
        api("files/" + cmd, "POST", body, **ids)
    show({"ok": True})


if __name__ == "__main__":
    try:
        main()
    except Error as e:
        sys.exit(str(e))
    except Exception as e:  # noqa: BLE001 - avoid exposing secrets in request URLs
        sys.exit(
            type(e).__name__ + "：操作未确认，不自动重试；请检查配置、连接和目标状态"
        )
