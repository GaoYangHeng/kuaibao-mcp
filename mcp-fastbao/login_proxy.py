#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""快保登录页本地反向代理（仅 Python 标准库）。

内置浏览器访问 http://127.0.0.1:<port>/ucs/loginByPassword ，
本代理把流量原样转发到 https://kbc-prod.dtinsure.com ，
在转发过程中无侵入地捕获 token / userId / tenantId 并落盘。

只监听 127.0.0.1，绝不绑定 0.0.0.0。
"""
import argparse
import datetime
import gzip
import json
import os
import re
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = "https://kbc-prod.dtinsure.com"
UPSTREAM_HOST = "kbc-prod.dtinsure.com"
DEFAULT_PORT = 8765

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TMP = os.path.join(ROOT, "tmp")
TOKEN_FILE = os.path.join(TMP, "kuaibao_token.json")
ENV_FILE = os.path.join(TMP, "kuaibao_env.sh")

# 模块级凭据缓存，受 LOCK 保护。
CRED = {"token": "", "userId": "", "tenantId": "", "captured_at": ""}
LOCK = threading.RLock()

# 请求侧不放转发的逐跳头；Accept-Encoding 强制 identity。
DROP_REQ_HEADERS = {
    "host", "connection", "accept-encoding", "content-length",
    "transfer-encoding", "keep-alive", "proxy-connection",
    "proxy-authenticate", "proxy-authorization", "upgrade", "te",
    "trailer", "expect",
}

# 响应侧需要删除的头（否则内置浏览器会拦截 localhost 资源 / iframe）。
DROP_RESP_HEADERS = {
    "content-security-policy", "content-security-policy-report-only",
    "strict-transport-security", "x-frame-options",
    "content-length", "content-encoding", "transfer-encoding",
    "connection", "keep-alive", "proxy-authenticate",
    "proxy-authorization", "upgrade", "te", "trailer",
}


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------
def get_port(value=None):
    if value is None:
        value = os.environ.get("KUAIBAO_LOGIN_PORT", DEFAULT_PORT)
    return int(value)


def local_base(port):
    return "http://127.0.0.1:%d" % get_port(port)


def _rewrite_str(text, port):
    base = local_base(port)
    # 顺序很重要：先带协议的，再裸的 //host，避免生成 https://http://...
    for old in ("https://" + UPSTREAM_HOST, "http://" + UPSTREAM_HOST, "//" + UPSTREAM_HOST):
        text = text.replace(old, base)
    return text


def _rewrite_bytes(data, port):
    base = local_base(port).encode("ascii")
    for old in ("https://" + UPSTREAM_HOST, "http://" + UPSTREAM_HOST, "//" + UPSTREAM_HOST):
        data = data.replace(old.encode("ascii"), base)
    return data


def _fix_set_cookie(value):
    """让上游 Cookie 能在 http://127.0.0.1 上被保存。"""
    value = re.sub(r"(?:^|;)\s*Secure(?:\s*=\s*[^;]*)?", "", value, flags=re.I)
    value = re.sub(r";\s*SameSite\s*=\s*None\b", "; SameSite=Lax", value, flags=re.I)
    # 上游设置的 Domain=kbc-prod... 在 localhost 下会被浏览器拒绝，改为 host-only。
    value = re.sub(r";\s*Domain\s*=\s*[^;]*", "", value, flags=re.I)
    value = re.sub(r";\s*Partitioned\b", "", value, flags=re.I)
    value = re.sub(r";\s*;", ";", value).lstrip("; ").strip()
    return value


def _looks_json(data, content_type):
    if "json" in (content_type or "").lower():
        return True
    return data.lstrip()[:1] in (b"{", b"[")


def _is_text(content_type, data):
    ct = (content_type or "").lower()
    for marker in ("text/", "html", "javascript", "ecmascript", "json",
                   "xml", "css", "svg", "urlencoded"):
        if marker in ct:
            return True
    if not ct:
        head = data[:512].lower()
        if b"<html" in head or b"<!doctype" in head:
            return True
    return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁止 urllib 自动跟随 3xx，交给浏览器处理。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# --------------------------------------------------------------------------
# 凭据捕获 / 存储
# --------------------------------------------------------------------------
def _canon_key(key):
    s = re.sub(r"[^a-z0-9]", "", str(key).lower())
    if s in ("token", "accesstoken"):
        return "token"
    if s == "userid":
        return "userId"
    if s == "tenantid":
        return "tenantId"
    return None


def _valid_token(value):
    if value is None or isinstance(value, (dict, list, tuple, bool)):
        return False
    return len(str(value)) >= 16


def _capture_pairs(pairs):
    """从 (key, value) 序列中取第一组合法凭据。"""
    token = userid = tenantid = None
    for key, value in pairs:
        canon = _canon_key(key)
        if canon is None or value is None:
            continue
        value = value if isinstance(value, str) else str(value)
        if not value:
            continue
        if canon == "token":
            if _valid_token(value) and token is None:
                token = value
        elif canon == "userId" and userid is None:
            userid = value
        elif canon == "tenantId" and tenantid is None:
            tenantid = value
    return token, userid, tenantid


def _capture_obj(obj):
    """递归扫描 JSON（含 datas 等嵌套结构）。"""
    found = {}

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                canon = _canon_key(key)
                if canon == "token" and _valid_token(value) and "token" not in found:
                    found["token"] = str(value)
                elif (canon == "userId" and value
                      and not isinstance(value, (dict, list, tuple))
                      and "userId" not in found):
                    found["userId"] = str(value)
                elif (canon == "tenantId" and value
                      and not isinstance(value, (dict, list, tuple))
                      and "tenantId" not in found):
                    found["tenantId"] = str(value)
                if isinstance(value, (dict, list)):
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(obj)
    return found.get("token"), found.get("userId"), found.get("tenantId")


def _atomic_write(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".kuaibao_", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _persist_locked():
    _atomic_write(
        TOKEN_FILE,
        (json.dumps(CRED, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    _atomic_write(
        ENV_FILE,
        ("export KUAIBAO_TOKEN=%s\n" % CRED.get("token", "")
         + "export KUAIBAO_USERID=%s\n" % CRED.get("userId", "")
         + "export KUAIBAO_TENANT_ID=%s\n" % CRED.get("tenantId", "")).encode("utf-8"),
    )


def set_credentials(token=None, userId=None, tenantId=None):
    """合并新凭据并原子落盘；返回是否发生变化。"""
    with LOCK:
        changed = False
        if token and _valid_token(token) and str(token) != CRED["token"]:
            CRED["token"] = str(token)
            changed = True
        if userId and str(userId) != CRED["userId"]:
            CRED["userId"] = str(userId)
            changed = True
        if tenantId and str(tenantId) != CRED["tenantId"]:
            CRED["tenantId"] = str(tenantId)
            changed = True
        if changed:
            CRED["captured_at"] = datetime.datetime.now().isoformat(timespec="seconds")
            # 没有 token 时不要覆盖磁盘上已有的真实凭据；全新环境则照常落盘。
            has_disk_creds = os.path.exists(TOKEN_FILE) or os.path.exists(ENV_FILE)
            if CRED["token"] or not has_disk_creds:
                _persist_locked()
        return changed


def _load_existing():
    """启动时仅载入 token.json；env.sh 里的旧 token 不视为已登录状态。"""
    try:
        if os.path.isfile(TOKEN_FILE):
            with open(TOKEN_FILE, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            for key in ("token", "userId", "tenantId", "captured_at"):
                if data.get(key):
                    CRED[key] = str(data[key])
    except (OSError, ValueError):
        pass


def _mask(value):
    value = value or ""
    if len(value) <= 8:
        return value[:2] + "****" + value[-2:] if len(value) > 4 else "****"
    return value[:4] + "****" + value[-4:]


def status():
    with LOCK:
        return {
            "logged_in": bool(CRED.get("token")),
            "token_masked": _mask(CRED.get("token", "")),
            "userid_masked": _mask(CRED.get("userId", "")),
            "tenant_id": CRED.get("tenantId", ""),
            "captured_at": CRED.get("captured_at", ""),
        }


def reset_credentials():
    with LOCK:
        for key in CRED:
            CRED[key] = ""
        for path in (TOKEN_FILE, ENV_FILE):
            try:
                os.remove(path)
            except OSError:
                pass


_load_existing()


# --------------------------------------------------------------------------
# HTTP 处理
# --------------------------------------------------------------------------
class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "KuaibaoLoginProxy/1.0"

    def log_message(self, fmt, *args):
        # 保持输出干净；如需调试可改成 sys.stderr.write。
        pass

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_OPTIONS(self):
        self._dispatch("OPTIONS")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def do_PATCH(self):
        self._dispatch("PATCH")

    def _send_json(self, code, obj):
        payload = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _read_body(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            chunks = []
            while True:
                line = self.rfile.readline().strip()
                try:
                    size = int(line.split(b";", 1)[0], 16)
                except ValueError:
                    break
                if size == 0:
                    while self.rfile.readline().strip():
                        pass
                    break
                chunks.append(self.rfile.read(size))
                self.rfile.read(2)  # CRLF
            return b"".join(chunks)
        length = self.headers.get("Content-Length")
        if length:
            try:
                size = int(length)
            except ValueError:
                size = 0
            if size > 0:
                return self.rfile.read(size)
        return b""

    def _dispatch(self, method):
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/__login/phone":
            self._phone_view()
        elif parsed.path.startswith("/__login/"):
            self._admin(method, parsed.path)
        else:
            self._proxy(method, parsed)

    def _phone_view(self):
        """把手机登录页收进居中的 9:16 区域，避免整屏铺满。"""
        html = """<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>快保登录</title><style>
html,body{margin:0;width:100%;height:100%;background:#161616;font-family:system-ui,-apple-system,"Microsoft YaHei",sans-serif;display:flex;align-items:center;justify-content:center;overflow:hidden}
.phone{width:min(calc(100vh * 9 / 16),100vw);height:min(100vh,calc(100vw * 16 / 9));background:#fff;border-radius:0;overflow:hidden;border:0;box-shadow:none}
.phone iframe{display:block;width:100%;height:100%;border:0}
</style></head><body><div class="phone"><iframe src="/ucs/loginByPassword" title="快保登录" sandbox="allow-scripts allow-same-origin allow-forms allow-popups"></iframe></div></body></html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(html)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _admin(self, method, path):
        body = self._read_body()
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            self._send_json(403, {"error": "local only"})
            return
        if method == "GET" and path == "/__login/status":
            self._send_json(200, status())
            return
        if method == "POST" and path == "/__login/reset":
            reset_credentials()
            self._send_json(200, {"ok": True})
            return
        if method == "POST" and path == "/__login/test_capture":
            try:
                data = json.loads(body.decode("utf-8")) if body else {}
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {"error": "invalid json"})
                return
            token = data.get("token") or data.get("accessToken") or data.get("access_token")
            userid = data.get("userId") or data.get("userid")
            tenantid = data.get("tenantId") or data.get("tenantid")
            set_credentials(token, userid, tenantid)
            self._send_json(200, status())
            return
        self._send_json(404, {"error": "not found"})

    def _proxy(self, method, parsed):
        port = self.server.proxy_port
        target_path = parsed.path or "/"
        if parsed.query:
            target_path += "?" + parsed.query
        if parsed.scheme and parsed.netloc:  # 兼容绝对形式请求行
            target_path = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
        target = UPSTREAM + target_path

        body = self._read_body()

        # 请求侧捕获：请求头 + query + JSON 请求体
        pairs = list(self.headers.items())
        for key, values in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items():
            for value in values:
                pairs.append((key, value))
        token, userid, tenantid = _capture_pairs(pairs)
        content_type = self.headers.get("Content-Type", "")
        json_body = None
        if body and _looks_json(body, content_type):
            try:
                json_body = json.loads(body.decode("utf-8", "replace"))
            except (ValueError, UnicodeDecodeError):
                json_body = None
            if json_body is not None:
                t2, u2, d2 = _capture_obj(json_body)
                token = token or t2
                userid = userid or u2
                tenantid = tenantid or d2
        set_credentials(token, userid, tenantid)

        # 转发请求头
        headers = {}
        local = local_base(port)
        for key, value in self.headers.items():
            if key.lower() not in DROP_REQ_HEADERS:
                headers[key] = value
        # 浏览器看到的是 localhost，服务端校验 Origin/Referer 时必须是真实域名，
        # 否则 noauth 登录类接口会以 401/400 拒绝，前端弹「登录已失效」。
        for key in list(headers):
            lower = key.lower()
            value = headers[key]
            if lower == "origin" and value.startswith(local):
                headers[key] = UPSTREAM
            elif lower == "referer" and value.startswith(local):
                headers[key] = UPSTREAM + value[len(local):]
        headers["Accept-Encoding"] = "identity"

        request = urllib.request.Request(
            target, data=(body if body else None), headers=headers, method=method
        )
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect()
        )
        try:
            response = opener.open(request, timeout=60)
        except urllib.error.HTTPError as error:
            # 3xx / 4xx / 5xx 都作为普通响应转发给浏览器
            response = error
        except (urllib.error.URLError, OSError) as error:
            self._send_json(502, {"error": "upstream unreachable: %s" % error})
            return

        try:
            raw = response.read()
        finally:
            try:
                response.close()
            except OSError:
                pass

        encoding = (response.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding:
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
        elif "deflate" in encoding:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                pass

        # 响应侧捕获：JSON 响应体（含 datas 嵌套）
        response_ct = response.headers.get("Content-Type", "")
        if raw and _looks_json(raw, response_ct):
            try:
                obj = json.loads(raw.decode("utf-8", "replace"))
            except (ValueError, UnicodeDecodeError):
                obj = None
            if obj is not None:
                t3, u3, d3 = _capture_obj(obj)
                set_credentials(t3, u3, d3)

        if raw and _is_text(response_ct, raw):
            raw = _rewrite_bytes(raw, port)

        outgoing = []
        for key, value in response.headers.items():
            lower = key.lower()
            if lower in DROP_RESP_HEADERS:
                continue
            if lower == "set-cookie":
                value = _fix_set_cookie(value)
            elif lower == "location":
                value = _rewrite_str(value, port)
            outgoing.append((key, value))

        code = getattr(response, "code", None) or getattr(response, "status", 200)
        reason = getattr(response, "reason", None) or getattr(response, "msg", "")
        if isinstance(reason, bytes):
            reason = reason.decode("latin-1", "replace")
        try:
            self.send_response(code, str(reason))
            for key, value in outgoing:
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if method != "HEAD":
                self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass


class ProxyServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(port=None, background=False):
    """启动代理。background=True 返回 (server, thread)；否则阻塞运行。"""
    real_port = get_port(port)
    server = ProxyServer(("127.0.0.1", real_port), ProxyHandler)
    server.proxy_port = real_port
    if background:
        thread = threading.Thread(
            target=server.serve_forever, name="kuaibao-login-proxy", daemon=True
        )
        thread.start()
        return server, thread
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return server, None


def main():
    parser = argparse.ArgumentParser(description="快保登录页本地反向代理")
    parser.add_argument("--foreground", action="store_true", help="阻塞运行代理")
    parser.add_argument("--port", type=int, default=None, help="监听端口")
    args = parser.parse_args()
    port = get_port(args.port)
    if args.foreground:
        print("[*] login proxy listening on 127.0.0.1:%d" % port, flush=True)
        serve(port, background=False)
    else:
        print("LOGIN_URL=%s/__login/phone" % local_base(port))
        print("STATUS_URL=%s/__login/status" % local_base(port))


if __name__ == "__main__":
    main()
