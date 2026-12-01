"""本地网页界面：左侧拖文件 → 右侧挑数据 → 下方汇总表 → 导出 Excel。

只用标准库起服务，不引入 Flask/FastAPI，双击就能跑：
    python server.py            # 自动开浏览器
    python server.py --no-open  # 只起服务
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import ThreadingHTTPServer
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
# 允许用环境变量换数据目录：方便并行开一个演示实例，不碰正式会话
WORK_DIR = Path(os.environ.get("STAT_AGENT_WORK") or (ROOT / "work"))

from agent.workspace import Workspace  # noqa: E402

MAX_UPLOAD = 400 * 1024 * 1024  # 400 MB

STATE_LOCK = threading.Lock()
WS = Workspace(WORK_DIR / "uploads")
JOB: dict = {"state": "idle", "pct": 0.0, "msg": "", "error": ""}


def _json_default(o):
    return str(o)


def _parse_pages(text) -> list[int] | None:
    """'1-20,35' → [1..20, 35]"""
    if not text:
        return None
    out: set[int] = set()
    for part in str(text).replace("，", ",").split(","):
        part = part.strip().replace("－", "-").replace("—", "-")
        if not part:
            continue
        try:
            if "-" in part:
                lo, hi = part.split("-", 1)
                out.update(range(int(lo), int(hi) + 1))
            else:
                out.add(int(part))
        except ValueError:
            continue
    return sorted(out) if out else None


class Handler(BaseHTTPRequestHandler):
    server_version = "stat-agent"

    # ------------------------------------------------ 工具

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # 浏览器切页/关标签，不算错误

    def _json(self, obj, code: int = 200) -> None:
        try:
            payload = json.dumps(obj, ensure_ascii=False, default=_json_default).encode("utf-8")
        except Exception as e:  # noqa: BLE001
            payload = json.dumps({"ok": False, "error": f"序列化失败：{e}"}).encode("utf-8")
            code = 500
        try:
            self._send(code, payload)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def log_message(self, fmt, *args):  # 静音：只保留自己的日志
        pass

    # ------------------------------------------------ 路由

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            if path in ("/", "/index.html"):
                return self._file(WEB_DIR / "index.html", "text/html; charset=utf-8")
            if path == "/api/status":
                with STATE_LOCK:
                    snap = dict(JOB)
                return self._json(snap)
            if path == "/api/snapshot":
                with STATE_LOCK:
                    snap = {"ok": True, **WS.snapshot()}
                return self._json(snap)
            if path == "/api/template-preview":
                with STATE_LOCK:
                    return self._json(WS.template_preview())
            if path == "/api/source-image":
                qs = urllib.parse.parse_qs(parsed.query)
                name = (qs.get("name") or [""])[0]
                try:
                    page = int((qs.get("page") or ["1"])[0])
                except ValueError:
                    page = 1
                with STATE_LOCK:
                    data = WS.source_page_png(name, page)
                return self._send(200, data, "image/png")
            if path.startswith("/static/"):
                rel = path[len("/static/"):]
                target = (WEB_DIR / rel).resolve()
                if WEB_DIR.resolve() in target.parents or target.parent == WEB_DIR.resolve():
                    return self._file(target, mimetypes.guess_type(str(target))[0] or "text/plain")
                return self._json({"ok": False, "error": "forbidden"}, 403)
            return self._json({"ok": False, "error": "not found"}, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if path == "/api/upload":
                return self._upload(qs)
            if path == "/api/role":
                data = self._body()
                with STATE_LOCK:
                    WS.set_role(data.get("name", ""), data.get("role", "source"))
                    return self._json({"ok": True, **WS.snapshot()})
            if path == "/api/remove":
                data = self._body()
                with STATE_LOCK:
                    WS.remove(data.get("name", ""))
                    return self._json({"ok": True, **WS.snapshot()})
            if path == "/api/clear":
                data = self._body()
                role = data.get("role") if isinstance(data, dict) else None
                if role not in (None, "", "source", "all"):
                    role = None
                with STATE_LOCK:
                    n = WS.clear(None if role in (None, "", "all") else role)
                    JOB.update({"state": "idle", "pct": 0.0, "msg": "", "error": ""})
                    return self._json({"ok": True, "cleared": n, **WS.snapshot()})
            if path == "/api/analyze":
                return self._analyze()
            if path == "/api/build":
                data = self._body()
                with STATE_LOCK:
                    return self._json({"ok": True, **WS.build(
                        keys=data.get("keys") or [],
                        year_range=data.get("yearRange"),
                        min_score=float(data.get("minScore") or 85),
                        overrides=data.get("overrides") or {},
                    )})
            if path == "/api/export":
                return self._export()
            if path == "/api/export-tables":
                return self._export_tables()
            if path == "/api/write-block":
                return self._write_block()
            if path == "/api/write-smart":
                return self._write_smart()
            if path == "/api/write-batch":
                return self._write_batch()
            if path == "/api/toggle-merge":
                return self._toggle_merge()
            return self._json({"ok": False, "error": "not found"}, 404)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self._json({"ok": False, "error": f"{type(e).__name__}: {e}"}, 500)

    # ------------------------------------------------ 具体接口

    def _file(self, p: Path, ctype: str) -> None:
        if not p.exists():
            return self._json({"ok": False, "error": f"missing {p.name}"}, 404)
        return self._send(200, p.read_bytes(), ctype)

    def _upload(self, qs) -> None:
        name = (qs.get("name") or ["file"])[0]
        name = Path(name).name  # 防目录穿越
        name = re.sub(r'[\\/:*?"<>|]', "_", name)
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return self._json({"ok": False, "error": "空文件"}, 400)
        if n > MAX_UPLOAD:
            return self._json({"ok": False, "error": "文件太大（>400MB）"}, 413)
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        WS.workdir.mkdir(parents=True, exist_ok=True)
        dest = WS.workdir / name
        remaining = n
        with dest.open("wb") as f:
            while remaining > 0:
                chunk = self.rfile.read(min(1 << 20, remaining))
                if not chunk:
                    break
                f.write(chunk)
                remaining -= len(chunk)
        with STATE_LOCK:
            try:
                role = (qs.get("role") or [None])[0]
                ref = WS.add(dest, name=name, role=role)
            except ValueError as e:
                dest.unlink(missing_ok=True)
                return self._json({"ok": False, "error": str(e)}, 400)
            return self._json({"ok": True, "file": ref.public(), "files": [f.public() for f in WS.files]})

    def _analyze(self) -> None:
        data = self._body()
        pages = _parse_pages(data.get("pages"))
        year_hint = data.get("yearHint")
        try:
            year_hint = int(year_hint) if year_hint else None
        except (TypeError, ValueError):
            year_hint = None
        with STATE_LOCK:
            if JOB["state"] == "running":
                return self._json({"ok": False, "error": "正在分析中"}, 409)
            JOB.update({"state": "running", "pct": 0.0, "msg": "开始分析", "error": ""})

        def progress(pct: float, msg: str) -> None:
            JOB["pct"] = round(min(0.999, max(0.0, pct)), 3)
            JOB["msg"] = msg

        def run() -> None:
            try:
                # 注意：这里绝不能持有 STATE_LOCK —— 一次分析可能几十分钟，
                # 拿着锁会让 /api/status 也跟着阻塞，界面就成了“卡死”。
                WS.analyze(progress=progress, pages=pages, year_hint=year_hint)
                with STATE_LOCK:
                    JOB.update({"state": "done", "pct": 1.0, "msg": "分析完成"})
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                with STATE_LOCK:
                    JOB.update({"state": "error", "error": f"{type(e).__name__}: {e}"})

        threading.Thread(target=run, daemon=True).start()
        return self._json({"ok": True, "state": "running"})

    def _export_tables(self) -> None:
        data = self._body()
        with STATE_LOCK:
            blob, fname = WS.export_tables(data.get("indices"),
                                           rows=data.get("rows"),
                                           cols=data.get("cols"))
        quoted = urllib.parse.quote(fname)
        return self._send(
            200, blob,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            {"Content-Disposition": f"attachment; filename=tables.xlsx; filename*=UTF-8''{quoted}"},
        )

    def _write_block(self) -> None:
        data = self._body()
        with STATE_LOCK:
            blob, fname = WS.write_block_into_template(
                int(data.get("tableIdx") or 0),
                rows=data.get("rows"),
                cols=data.get("cols"),
                sheet=data.get("sheet"),
                cell=(data.get("cell") or "A1").strip().upper(),
                header=bool(data.get("header", True)),
            )
        quoted = urllib.parse.quote(fname)
        return self._send(
            200, blob,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            {"Content-Disposition": f"attachment; filename=block.xlsx; filename*=UTF-8''{quoted}"},
        )

    def _toggle_merge(self) -> None:
        data = self._body()
        with STATE_LOCK:
            WS.merge_years = bool(data.get("on", True))
            snap = {"ok": True, **WS.snapshot()}
        return self._json(snap)

    def _write_batch(self) -> None:
        data = self._body()
        dry = bool(data.get("dry"))
        with STATE_LOCK:
            blob, fname, report = WS.write_blocks_batch(
                data.get("items") or [],
                overwrite=bool(data.get("overwrite")),
                dry=dry,
            )
        if dry:
            return self._json({"ok": True, "report": report})
        quoted = urllib.parse.quote(fname)
        return self._send(
            200, blob,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            {
                "Content-Disposition": f"attachment; filename=batch.xlsx; filename*=UTF-8''{quoted}",
                "X-Write-Report": urllib.parse.quote(json.dumps(report, ensure_ascii=False)),
            },
        )

    def _write_smart(self) -> None:
        data = self._body()
        with STATE_LOCK:
            blob, fname, report = WS.write_block_smart(
                int(data.get("tableIdx") or 0),
                sheet=(data.get("sheet") or "").strip(),
                rows=data.get("rows"),
                cols=data.get("cols"),
                overwrite=bool(data.get("overwrite")),
                year=data.get("year"),
                col=data.get("col"),
            )
        quoted = urllib.parse.quote(fname)
        return self._send(
            200, blob,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            {
                "Content-Disposition": f"attachment; filename=smart.xlsx; filename*=UTF-8''{quoted}",
                "X-Write-Report": urllib.parse.quote(json.dumps(report, ensure_ascii=False)),
            },
        )

    def _export(self) -> None:
        data = self._body()
        with STATE_LOCK:
            blob, fname = WS.export(keys=data.get("keys") or [],
                                    year_range=data.get("yearRange"),
                                    min_score=float(data.get("minScore") or 85),
                                    overrides=data.get("overrides") or {})
        quoted = urllib.parse.quote(fname)
        return self._send(
            200, blob,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            {"Content-Disposition": f"attachment; filename=result.xlsx; filename*=UTF-8''{quoted}"},
        )


def _already_running(port: int = 8777) -> bool:
    """8777 上已经有一份自己在跑？那就别再起第二个。"""
    import socket

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5) as s:
            s.sendall(b"GET /api/status HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
            data = s.recv(200)
        return b"state" in data
    except OSError:
        return False


def _ensure_stdio() -> None:
    """pythonw 启动时没有控制台，sys.stdout 是 None，print 会直接崩。
    这种情况把输出接到 work/server.log，方便排查。"""
    import sys

    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        WORK_DIR.mkdir(parents=True, exist_ok=True)
        f = open(WORK_DIR / "server.log", "a", encoding="utf-8", buffering=1)
    except OSError:
        import io

        f = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def main() -> int:
    _ensure_stdio()
    ap = argparse.ArgumentParser(description="stat-agent 网页界面")
    ap.add_argument("-p", "--port", type=int, default=8777)
    ap.add_argument("--no-open", action="store_true")
    args = ap.parse_args()

    if not args.no_open and _already_running(args.port):
        url = f"http://127.0.0.1:{args.port}/"
        print(f"已经在运行了：{url}")
        webbrowser.open(url)
        return 0

    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")

    try:
        n = WS.restore()
        if n:
            print(f"  （已恢复上次的 {n} 个文件，点「重新分析」即可重新读取）")
    except Exception as e:  # noqa: BLE001
        print("  恢复上次文件失败：", e)

    port = args.port
    for candidate in range(port, port + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            port = candidate
            break
        except OSError:
            continue
    else:
        print("没有可用端口")
        return 1

    url = f"http://127.0.0.1:{port}/"
    print("=" * 56)
    print("  stat-agent 界面已启动")
    print(f"  {url}")
    print("  关闭这个窗口即结束（或按 Ctrl+C）")
    print("=" * 56)
    if not args.no_open:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
