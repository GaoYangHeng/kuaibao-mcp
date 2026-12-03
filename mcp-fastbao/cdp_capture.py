#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直连真实快保登录页，用 Edge CDP 抓 token；不经过任何本地代理。"""
import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

import websocket

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROFILE = os.path.join(ROOT, "tmp", "edge_login_profile_cdp")
LOGIN_URL = "https://kbc-prod.dtinsure.com/ucs/login?tenantId=T0001&fromApp=kbApp"
CDP_PORT = 9222

sys.path.insert(0, HERE)
import login_proxy  # 只复用凭据落盘函数，不启动代理


def screen_geometry():
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        sw = ctypes.windll.user32.GetSystemMetrics(0)
        sh = ctypes.windll.user32.GetSystemMetrics(1)
    except Exception:
        sw, sh = 1920, 1080
    h = sh - 100  # 上下各留 50px
    if h < 200:
        h = 200
    w = int(h * 9 / 16)
    if w > sw:
        w = sw
        h = int(w * 16 / 9)
    return sw, sh, w, h, (sw - w) // 2, (sh - h) // 2


def edge_exe():
    for p in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if os.path.exists(p):
            return p
    return None


def launch_edge(url=None):
    exe = edge_exe()
    if not exe:
        raise RuntimeError("找不到 Edge")
    url = url or LOGIN_URL
    sw, sh, w, h, x, y = screen_geometry()
    args = [exe,
            "--remote-debugging-port=%d" % CDP_PORT,
            "--remote-allow-origins=*",
            "--user-data-dir=" + PROFILE,
            "--no-first-run", "--no-default-browser-check",
            "--force-device-scale-factor=1",
            "--window-position=%d,%d" % (x, y),
            "--window-size=%d,%d" % (w, h),
            "--app=" + url]
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, creationflags=flags, cwd=HERE,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return w, h


SUCCESS_HTML = (
    "<!doctype html><html><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<title>登录成功</title></head>"
    "<body style='margin:0;height:100vh;background:#f5f6f8;color:#1a1a1a;"
    "font-family:-apple-system,Segoe UI,Microsoft YaHei,sans-serif;"
    "display:flex;align-items:center;justify-content:center'>"
    "<div style='text-align:center;line-height:1.9'>"
    "<div style='font-size:44px;color:#07c160;margin-bottom:18px'>&#10003;</div>"
    "<div style='font-size:17px'>登录成功，请返回到 Agent</div>"
    "</div></body></html>"
)


# 注入到页面最早期：hook 路由跳转，tempPage 一出现就同步替换，杜绝闪烁。
# 凭据从 URL query 提取后放进 window.__KUAIBAO_CRED__，供 Python 侧读取；
# 同时把标题/正文同步替换，SPA 还没渲染就被换掉。
INTERCEPT_JS = r"""
(function(){
  if (window.__KUAIBAO_HOOKED__) return;
  window.__KUAIBAO_HOOKED__ = true;
  var SUCCESS = %s;
  function finish(url){
    var token = '', uid = '', tid = 'T0001';
    try{
      var p = new URL(String(url), location.href).searchParams;
      token = p.get('token') || '';
      uid = p.get('id') || p.get('userId') || '';
      tid = p.get('tenantId') || 'T0001';
    }catch(e){}
    window.__KUAIBAO_CRED__ = {token:token, userId:uid, tenantId:tid};
    // 凭据编进成功页 title，Python 从 CDP /json/list 读取（无需 websocket 往返）
    var html = SUCCESS.replace('<title>登录成功</title>',
      '<title>KUAIBAO|' + token + '|' + uid + '|' + tid + '</title>');
    try{
      document.open(); document.write(html); document.close();
    }catch(e){
      document.title = 'KUAIBAO|' + token + '|' + uid + '|' + tid;
      document.body.innerHTML = html;
    }
  }
  function check(url){
    if (url && String(url).indexOf('tempPage') >= 0) finish(String(url));
  }
  var op = history.pushState, orp = history.replaceState;
  history.pushState = function(state,title,url){ check(url); return op.apply(this, arguments); };
  history.replaceState = function(state,title,url){ check(url); return orp.apply(this, arguments); };
})()
""" % json.dumps(SUCCESS_HTML)


def _show_success(send):
    """登录成功后直接导航到独立成功页，彻底离开 SPA，避免被重新渲染回临时页。"""
    time.sleep(0.6)  # 等登录跳转完成，避免被后续导航覆盖
    success_url = "file:///" + os.path.join(
        ROOT, "tmp", "login_success.html").replace("\\", "/")
    send("Page.navigate", {"url": success_url})


def _poll_from_url(send):
    """读凭据：注入脚本已同步把成功页写好，这里只负责把凭据落盘。"""
    try:
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % CDP_PORT, timeout=2) as r:
            targets = json.load(r)
    except Exception:
        return False
    for t in targets:
        title = t.get("title", "")
        url = t.get("url", "")
        # 注入脚本拦截成功后，凭据编进 title：KUAIBAO|token|uid|tid
        if title.startswith("KUAIBAO|"):
            parts = title.split("|")
            if len(parts) >= 3 and parts[1] and parts[2]:
                login_proxy.set_credentials(parts[1], parts[2],
                                            parts[3] if len(parts) > 3 else "T0001")
                return True
        # 兜底：没拦住但页面已是 tempPage，从 URL 提取并主动切成功页
        if "tempPage" in url:
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            tok = (q.get("token") or [""])[0]
            uid = (q.get("id") or q.get("userId") or [""])[0]
            tid = (q.get("tenantId") or ["T0001"])[0]
            if tok and uid:
                login_proxy.set_credentials(tok, uid, tid)
                _show_success(send)
                return True
    return False


def find_page(timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/json/list" % CDP_PORT,
                                        timeout=2) as r:
                targets = json.load(r)
            for t in targets:
                if t.get("type") == "page" and "dtinsure.com" in t.get("url", ""):
                    return t["webSocketDebuggerUrl"]
        except Exception:
            pass
        time.sleep(0.4)
    return None


def capture(timeout=1800):
    ws_url = find_page()
    if not ws_url:
        raise RuntimeError("没找到 Edge CDP 页面")
    ws = websocket.create_connection(ws_url, timeout=5, suppress_origin=True)

    def send(method, params=None):
        mid = send.counter
        send.counter += 1
        ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return mid

    send.counter = 1
    ws.settimeout(0.5)  # 让 recv 周期性超时，好轮询 URL
    _, _, w, h, _, _ = screen_geometry()
    send("Network.enable")
    send("Page.enable")
    # 页面刚打开就注入路由 hook，tempPage 出现的瞬间同步替换，无闪烁。
    send("Page.addScriptToEvaluateOnNewDocument", {"source": INTERCEPT_JS})
    send("Runtime.evaluate", {"expression": INTERCEPT_JS})
    send("Emulation.setDeviceMetricsOverride", {
        "width": w, "height": h, "deviceScaleFactor": 1,
        "mobile": True, "screenWidth": w, "screenHeight": h})
    send("Emulation.setTouchEmulationEnabled", {"enabled": True})

    requests = {}
    pending = {}
    end = time.time() + timeout
    saved = False
    last_poll = 0
    while time.time() < end:
        try:
            msg = json.loads(ws.recv())
        except Exception:
            msg = None
        if time.time() - last_poll >= 1.0:
            last_poll = time.time()
            if _poll_from_url(send):
                saved = True
                break
        if msg is None:
            continue
        mid = msg.get("id")
        if mid in pending:
            url = pending.pop(mid)
            body = (msg.get("result") or {}).get("body", "")
            try:
                obj = json.loads(body)
            except Exception:
                continue
            t, u, d = login_proxy._capture_obj(obj)
            if login_proxy.set_credentials(t, u, d):
                saved = True
                # 不立即 break：登录响应往往只有 token，userId 在随后的
                # getUserInfo 响应里，继续监听补齐，直到三项齐全。
                cur = login_proxy.CRED
                if cur.get("token") and cur.get("userId") and cur.get("tenantId"):
                    _show_success(send)
                    break
            continue
        method = msg.get("method")
        params = msg.get("params") or {}
        if method == "Network.requestWillBeSent":
            req = params.get("request") or {}
            rid = params.get("requestId")
            url = req.get("url", "")
            requests[rid] = url
            pairs = list((req.get("headers") or {}).items())
            for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).items():
                for value in v:
                    pairs.append((k, value))
            t, u, d = login_proxy._capture_pairs(pairs)
            if not t and req.get("postData"):
                try:
                    t, u, d = login_proxy._capture_obj(json.loads(req["postData"]))
                except Exception:
                    pass
            if login_proxy.set_credentials(t, u, d):
                saved = True
                cur = login_proxy.CRED
                if cur.get("token") and cur.get("userId") and cur.get("tenantId"):
                    _show_success(send)
                    break
        elif method == "Network.responseReceived":
            rid = params.get("requestId")
            url = requests.get(rid, "")
            if any(k in url for k in ("/login", "/captcha", "/user/")):
                pending[send("Network.getResponseBody", {"requestId": rid})] = url
    ws.close()
    return saved


def main():
    pid_file = os.path.join(ROOT, "tmp", "cdp_capture.pid")
    try:
        with open(pid_file, "w") as f:
            f.write(str(os.getpid()))
    except Exception:
        pass
    w, h = launch_edge()
    print("LOGIN_URL=%s" % LOGIN_URL, flush=True)
    print("CDP=%d" % CDP_PORT, flush=True)
    print("VIEWPORT=%dx%d" % (w, h), flush=True)
    ok = capture()
    if ok:
        print("STATUS=credential_captured", flush=True)
    else:
        print("STATUS=timeout", flush=True)


if __name__ == "__main__":
    main()
