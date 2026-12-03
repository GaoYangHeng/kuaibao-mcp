#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直连真实快保登录页：Edge 手机尺寸窗口 + CDP 抓 token，不经过代理。"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CAPTURE_SCRIPT = os.path.join(HERE, "cdp_capture.py")
TOKEN_FILE = os.path.join(ROOT, "tmp", "kuaibao_token.json")
PID_FILE = os.path.join(ROOT, "tmp", "cdp_capture.pid")
LOGIN_URL = "https://kbc-prod.dtinsure.com/ucs/login?tenantId=T0001&fromApp=kbApp"
CDP_PORT = 9222


def _open(url, timeout=2):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(url, timeout=timeout)


def cdp_alive():
    try:
        with _open("http://127.0.0.1:%d/json/version" % CDP_PORT) as r:
            return r.status == 200
    except Exception:
        return False


def masked(value):
    s = str(value or "")
    if len(s) <= 4:
        return "****" if s else ""
    return s[:4] + "****" + s[-4:]


def status():
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return {"logged_in": False, "token_masked": "", "userid_masked": "",
                "tenant_id": "", "captured_at": ""}
    return {
        "logged_in": bool(d.get("token")),
        "token_masked": masked(d.get("token")),
        "userid_masked": masked(d.get("userId") or d.get("userid")),
        "tenant_id": d.get("tenantId") or d.get("tenantid") or "",
        "captured_at": d.get("captured_at", ""),
    }


def _pid_alive(pid):
    if not pid:
        return False
    try:
        if sys.platform == "win32":
            import ctypes
            h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return False
            ctypes.windll.kernel32.CloseHandle(h)
            return True
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def capture_alive():
    """抓取进程是否真的在跑——不能只看 CDP 端口，Edge 残留也会占端口。"""
    try:
        with open(PID_FILE) as f:
            pid = int(f.read().strip())
    except Exception:
        return False
    return _pid_alive(pid)


def ensure_capture():
    if capture_alive() and cdp_alive():
        return True
    # 旧抓取进程不在但 Edge 残留占着端口时，先清掉再重启，避免窗口孤立。
    if cdp_alive() and not capture_alive():
        try:
            import subprocess as _sp
            out = _sp.check_output(
                ["netstat", "-ano", "-p", "TCP"], text=True, timeout=5)
            for line in out.splitlines():
                if "127.0.0.1:%d" % CDP_PORT in line and "LISTENING" in line:
                    pid = line.split()[-1]
                    if pid.isdigit():
                        _sp.run(["taskkill", "/PID", pid, "/F"],
                                stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
        except Exception:
            pass
        time.sleep(0.5)
    args = [sys.executable, CAPTURE_SCRIPT]
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        proc = subprocess.Popen(args, creationflags=flags, cwd=HERE,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with open(PID_FILE, "w") as f:
            f.write(str(proc.pid))
    except OSError as e:
        print("[!] 启动抓取进程失败: %s" % e, flush=True)
        return False
    for _ in range(80):
        if cdp_alive() and capture_alive():
            return True
        time.sleep(0.25)
    print("[!] CDP 启动超时", flush=True)
    return False


def main():
    p = argparse.ArgumentParser(description="快保直连登录入口（Edge CDP 抓 token）")
    p.add_argument("--status", action="store_true", help="打印脱敏状态")
    p.add_argument("--reset", action="store_true", help="清除本地凭据")
    args = p.parse_args()

    if args.status:
        print(json.dumps(status(), ensure_ascii=False))
        return
    if args.reset:
        try:
            os.remove(TOKEN_FILE)
        except OSError:
            pass
        print('{"ok": true}')
        return
    if not ensure_capture():
        sys.exit(1)
    print("LOGIN_URL=" + LOGIN_URL)
    print("STATUS_URL=local")
    print("CDP=%d" % CDP_PORT)


if __name__ == "__main__":
    main()
