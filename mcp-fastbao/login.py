#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快保（大童）手机端登录程序

接口来源：kbc-prod.dtinsure.com/ucs/ 手机端登录 H5 bundle 逆向。
已实测：补齐设备请求头后，接口正常响应（返回"账户存在风险，请使用短信快捷登录"
说明字段与请求头全部正确，仅账号风控/验证码问题）。

用法：
    python login.py 手机号 密码 [租户ID]
例：
    python login.py 13800138000 yourpassword T0001

说明：
  - T0001 租户密码为明文；其他租户密码为 MD5(hex)
  - 腾讯滑块验证码 ticket/randstr 需从浏览器/App 抓包获取，
    可通过环境变量 KUAIBAO_TICKET / KUAIBAO_RANDSTR 传入；
    无验证码时先试空值，若被风控拦截需补验证码。
  - 登录成功后打印 token 与完整响应，把 token 写入环境变量 KUAIBAO_TOKEN 供 MCP 使用。
"""
import sys, os, json, hashlib, urllib.request, urllib.error

BASE = "https://kbc-prod.dtinsure.com/gateway/kbc-ucs/api"
LOGIN_URL = BASE + "/noauth/user/login"
SMS_LOGIN_URL = BASE + "/noauth/user/operation/login"
SMS_CODE_URL = BASE + "/noauth/user/phone/send/captcha"

TENANT = sys.argv[3] if len(sys.argv) > 3 else os.environ.get("KUAIBAO_TENANT_ID", "T0001")


def device_headers():
    """H5 axios 拦截器构造的请求头（逆向确认，实测有效）"""
    return {
        "Content-Type": "application/json",
        "tenantId": TENANT,
        "clientType": "h5",
        "devicetype": os.environ.get("KUAIBAO_DEVICETYPE", "7"),
        "imei": os.environ.get("KUAIBAO_IMEI", "863623051234567"),
        "osversion": os.environ.get("KUAIBAO_OSVER", "13"),
        "osname": os.environ.get("KUAIBAO_OSNAME", "android"),
        "appversion": os.environ.get("KUAIBAO_APPVER", "6.2.5"),
        "apptype": "kxb",
        "Accept": "application/json",
        "Origin": "https://kbc-prod.dtinsure.com",
        "Referer": "https://kbc-prod.dtinsure.com/ucs/loginByPassword",
    }


def post(url, body):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=device_headers(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.read().decode("utf-8", "replace")
    except Exception as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False)


def encrypt_password(pwd):
    # T0001 明文；其他租户 MD5 hex（逆向自 loginByPassword.vue）
    if TENANT == "T0001":
        return pwd
    return hashlib.md5(pwd.encode("utf-8")).hexdigest()


def find_token(obj):
    """从响应里递归找 token 字段"""
    found = {}
    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, (dict, list)):
                    walk(v, path + "." + k)
                elif any(t in k.lower() for t in ("token", "accesstoken", "secret")):
                    found[path + "." + k] = v
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, path + f"[{i}]")
    walk(obj)
    return found


def do_password_login(phone, password):
    body = {
        "phone": phone,
        "password": encrypt_password(password),
        "type": 0,
        "dataType": "0",
        "ticket": os.environ.get("KUAIBAO_TICKET", ""),
        "randstr": os.environ.get("KUAIBAO_RANDSTR", ""),
    }
    print(f"[*] 账号密码登录 {phone} (租户 {TENANT}, 密码{'明文' if TENANT=='T0001' else 'MD5'})")
    raw = post(LOGIN_URL, body)
    return raw


def device_body():
    """bundle commonMethods 注入的设备字段（实测：缺这些报「请求参数非法」）"""
    return {
        "os": "Android",
        "userAgent": os.environ.get("KUAIBAO_UA",
            "Mozilla/5.0 (Linux; Android 14; ELZ-AN10 Build/HONORELZ-AN10; wv) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.6778.260 "
            "Mobile Safari/537.36 kuaibao/6.2.5"),
        "deviceId": os.environ.get("KUAIBAO_IMEI", "0e7f569db21f8287"),
        "model": "ELZ-AN10",
        "deviceType": "7",
        "registerFrom": "normal",
    }


def do_sms_code(phone, ticket="", randstr=""):
    """发送短信验证码。腾讯滑块 ticket/randstr 必填（实测「图形验证码为必填项」）"""
    body = {"phone": phone, "captchaPurpose": "login",
            "ticket": ticket, "randstr": randstr, **device_body()}
    print(f"[*] 发送短信验证码 {phone}")
    return post(SMS_CODE_URL, body)


def do_sms_login(phone, code):
    body = {"phone": phone, "code": code, "type": 1, "dataType": "0", **device_body()}
    print(f"[*] 短信登录 {phone}")
    return post(SMS_LOGIN_URL, body)


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    phone, password = sys.argv[1], sys.argv[2]

    mode = os.environ.get("KUAIBAO_LOGIN_MODE", "password")
    if mode == "sms_send":
        print(do_sms_code(phone, os.environ.get("KUAIBAO_TICKET", ""),
                          os.environ.get("KUAIBAO_RANDSTR", "")))
        return
    if mode == "sms":
        print(do_sms_login(phone, password))  # password 位置传验证码
        return

    raw = do_password_login(phone, password)
    print("=== 原始响应 ===")
    print(raw)
    try:
        obj = json.loads(raw)
        tokens = find_token(obj)
        if tokens:
            print("=== 找到 token ===")
            for k, v in tokens.items():
                print(f"export KUAIBAO_TOKEN={v}")
        else:
            msg = obj.get("resp_msg", "") if isinstance(obj, dict) else ""
            if "风险" in msg or "短信" in msg or "验证码" in msg:
                print("\n[!] 密码登录被风控拦截。可选：")
                print("    1) 设置 KUAIBAO_TICKET / KUAIBAO_RANDSTR（从浏览器抓腾讯验证码）")
                print("    2) 用短信登录：KUAIBAO_LOGIN_MODE=sms_send python login.py 手机号 任意")
    except Exception:
        pass


if __name__ == "__main__":
    main()
