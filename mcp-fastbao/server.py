#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快保（大童保险服务）客户数据 MCP Server — 明文直连版

依据 2026-12-02 完整抓包（54MB）修正：
kbc-pm / kbc-uoc / kbc-pv 业务接口全部是明文 JSON，
只需 token / tenantId / userId 三个头，不需要国密签名。
国密桥（gateway_cli.js）仅用于 kbc-ucs noauth 登录，已从客户链路移除。

用法：
    set KUAIBAO_TOKEN=<token>
    set KUAIBAO_USERID=<userid>
    python server.py

MCP transport: stdio (JSON-RPC 2.0)，零第三方依赖。
"""
import os
import sys
import json
import time
import subprocess
import urllib.request
import urllib.parse
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOKEN_FILE = os.path.join(ROOT, "tmp", "kuaibao_token.json")
DEFAULT_TENANT_ID = "T0001"

# 凭据缓存：文件 mtime/size 或环境变量变化时才重新读取。
_CRED_CACHE = None
_CRED_CACHE_KEY = None

def _load_cred(force=False):
    """返回当前凭据：本地登录代理写的文件优先于环境变量。"""
    global _CRED_CACHE, _CRED_CACHE_KEY
    file_key = None
    try:
        st = os.stat(TOKEN_FILE)
        file_key = (st.st_mtime_ns, st.st_size)
    except OSError:
        pass
    env_key = (os.environ.get("KUAIBAO_TOKEN", ""), os.environ.get("KUAIBAO_USERID", ""),
               os.environ.get("KUAIBAO_TENANT_ID", ""))
    cache_key = (file_key, env_key)
    if not force and _CRED_CACHE is not None and _CRED_CACHE_KEY == cache_key:
        return _CRED_CACHE
    cred = {
        "token": os.environ.get("KUAIBAO_TOKEN", "").strip(),
        "userId": os.environ.get("KUAIBAO_USERID", "").strip(),
        "tenantId": os.environ.get("KUAIBAO_TENANT_ID", DEFAULT_TENANT_ID).strip() or DEFAULT_TENANT_ID,
        "captured_at": "",
        "source": "env",
    }
    if file_key is not None:
        try:
            with open(TOKEN_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                token = str(data.get("token") or "").strip()
                if token:
                    cred["token"] = token
                    cred["userId"] = str(data.get("userId") or data.get("userid") or "").strip()
                    cred["tenantId"] = (str(data.get("tenantId") or data.get("tenantid") or "").strip()
                                        or DEFAULT_TENANT_ID)
                    cred["captured_at"] = str(data.get("captured_at") or "")
                    cred["source"] = "file"
        except Exception:
            pass
    _CRED_CACHE = cred
    _CRED_CACHE_KEY = cache_key
    return cred

def _cred():
    return _load_cred(force=False)

def _mask(value):
    """仅供展示：前 4 后 4，中间打码。"""
    s = str(value or "")
    if not s:
        return ""
    if len(s) <= 4:
        return "****"
    if len(s) <= 8:
        return s[:2] + "****" + s[-2:]
    return s[:4] + "****" + s[-4:]

HOST = "https://kbc-prod.dtinsure.com/gateway"
BASES = {
    "pm": HOST + "/kbc-pm/api",
    "ucs": HOST + "/kbc-ucs/api",
    "uoc": HOST + "/kbc-uoc/api",
    "pv": HOST + "/kbc-pv",
}

SERVER_INFO = {"name": "kuaibao-customer-mcp", "version": "2.0.0"}

# 不用系统代理（环境里残留的 127.0.0.1:40000 会害死直连）
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

TOOLS = [
    {"name": "list_customers", "description": "当前登录人名下客户列表（分页）。total 约 1331。", "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 20},
        "keyWord": {"type": "string", "default": ""}, "tabType": {"type": "integer", "default": 1},
        "initial": {"type": "string", "default": ""}, "noReachFlag": {"type": "string", "default": "Y"}}}},
    {"name": "customer_overview", "description": "客户总览统计：总数/成交/托管/活跃度分布/月度新增。", "inputSchema": {"type": "object", "properties": {
        "queryType": {"type": "string", "default": "1"}}}},
    {"name": "followup_summary", "description": "待跟进保单数/客户续保数/生日客户数。", "inputSchema": {"type": "object", "properties": {
        "queryType": {"type": "string", "default": "1"}}}},
    {"name": "get_customer_detail", "description": "客户基本信息：姓名/证件/手机号掩码与密文/生日/客户等级/星级。", "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "get_host_tab_info", "description": "客户托管主页信息：家庭保单数/年缴保费/成员数/uocCustomerId。", "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "get_portrait_labels", "description": "客户画像标签：核心/风险/业务三类。", "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "get_service_records", "description": "客户服务记录。", "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "get_agent_behavior", "description": "客户互动记录（按月份）。", "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}, "dateFilter": {"type": "string", "description": "如 2026-12"}}, "required": ["customerId"]}},
    {"name": "get_customer_info", "description": "客户主要信息：unionId/nickName/visitorId/托管时间。", "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "list_opportunities", "description": "商机/机会客户分页列表（约 514 条）。", "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 10},
        "keyWord": {"type": "string", "default": ""}, "opportunityType": {"type": "integer", "default": 1},
        "sortType": {"type": "string", "default": "3"}, "isDesc": {"type": "integer", "default": 1}}}},
    {"name": "list_family_pool", "description": "家庭池客户分页列表（约 855 条）。", "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 10},
        "keyword": {"type": "string", "default": ""}, "sortType": {"type": "string", "default": "9"}}}},
    {"name": "get_family_insured", "description": "家庭被保险人列表。需先由 get_host_tab_info 拿到 uocCustomerId。", "inputSchema": {"type": "object", "properties": {
        "uocCustomerId": {"type": "string"}}, "required": ["uocCustomerId"]}},
    {"name": "get_family_policies", "description": "家庭保单列表。需 uocCustomerId。", "inputSchema": {"type": "object", "properties": {
        "uocCustomerId": {"type": "string"}}, "required": ["uocCustomerId"]}},
    {"name": "get_family_security", "description": "家庭保障检视数据。需 hostCustomerId 与 customerId。", "inputSchema": {"type": "object", "properties": {
        "hostCustomerId": {"type": "string"}, "customerId": {"type": "string"}}, "required": ["hostCustomerId", "customerId"]}},
    {"name": "get_family_policies_masked", "description": "家庭保单明细（含投保人/被保人完整姓名、身份证号、手机号），返回时自动脱敏（首尾各留3位）。需 uocCustomerId。", "inputSchema": {"type": "object", "properties": {
        "uocCustomerId": {"type": "string"}}, "required": ["uocCustomerId"]}},
    {"name": "get_host_policies", "description": "【全量托管保单】含平台自动+手动导入+手动录入三类，inputSource 区分来源。需 customerId（户主）。这是查保单的完整入口，优先于 get_family_policies。", "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}, "masked": {"type": "boolean", "default": True, "description": "是否脱敏，默认 true"}}, "required": ["customerId"]}},
    {"name": "get_renewal_customers", "description": "续保客户列表（约39人）。", "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 20}, "initial": {"type": "string", "default": ""}}}},
    {"name": "get_birthday_customers", "description": "本月生日客户列表（约16人）。", "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 20}, "initial": {"type": "string", "default": ""}}}},
    {"name": "get_followup_customers", "description": "待跟进客户列表。", "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 20}, "initial": {"type": "string", "default": ""}}}},
    {"name": "raw_request", "description": "通用请求：调用任意已逆向出的接口。base 选 pm/uoc/pv/ucs，path 为相对路径。", "inputSchema": {"type": "object", "properties": {
        "base": {"type": "string", "enum": ["pm", "uoc", "pv", "ucs"]}, "path": {"type": "string"},
        "method": {"type": "string", "enum": ["GET", "POST"], "default": "POST"},
        "params": {"type": "object", "default": {}}}, "required": ["base", "path"]}},
    {"name": "prepare_login", "description": "准备浏览器登录：拉起本地代理并返回登录链接（不自动打开浏览器，由 Agent 用内置浏览器打开 login_url）。", "inputSchema": {"type": "object", "properties": {
        "port": {"type": "integer", "default": 8765, "description": "本地登录代理端口"}}}},
    {"name": "get_login_status", "description": "查询本地登录代理状态，返回脱敏信息，绝不包含明文 token。", "inputSchema": {"type": "object", "properties": {
        "port": {"type": "integer", "default": 8765, "description": "本地登录代理端口"}}}},
    {"name": "wait_for_login", "description": "每秒轮询登录状态，直到登录成功或超时（最长 300 秒）。", "inputSchema": {"type": "object", "properties": {
        "timeout": {"type": "integer", "default": 120, "maximum": 300, "description": "等待秒数"},
        "port": {"type": "integer", "default": 8765, "description": "本地登录代理端口"}}}},
    {"name": "apply_login", "description": "强制重载本地凭据并调用客户接口验证登录是否生效。", "inputSchema": {"type": "object", "properties": {
        "port": {"type": "integer", "default": 8765, "description": "本地登录代理端口"}}}},
]

# 工具 -> (base, path, body 构造器)
def _cid(a): return {"customerId": a["customerId"]}

def _body(name, a):
    cred = _cred()
    userid = cred["userId"]
    tenant_id = cred["tenantId"]
    if name == "list_customers":
        return {"pageSize": a.get("pageSize", 20), "pageNum": a.get("pageNum", 1),
                "param": {"initial": a.get("initial", ""), "tabType": a.get("tabType", 1),
                          "keyWord": a.get("keyWord", ""), "noReachFlag": a.get("noReachFlag", "Y")}, "sort": ""}
    if name == "customer_overview": return {"queryType": a.get("queryType", "1")}
    if name == "followup_summary": return {"queryType": a.get("queryType", "1")}
    if name == "get_service_records": return {"type": 0, "agentId": userid, "customerId": a["customerId"]}
    if name == "get_agent_behavior":
        import datetime
        return {"pageNum": 1, "pageSize": 200, "type": 0, "userId": userid,
                "customerId": a["customerId"], "tenantId": tenant_id,
                "dateFilter": a.get("dateFilter", datetime.date.today().strftime("%Y-%m"))}
    if name == "list_opportunities":
        return {"pageNum": a.get("pageNum", 1), "pageSize": a.get("pageSize", 10),
                "param": {"isDesc": a.get("isDesc", 1), "keyword": a.get("keyWord", ""),
                          "opportunityType": a.get("opportunityType", 1), "sortType": a.get("sortType", "3")}}
    if name == "list_family_pool":
        return {"pageNum": a.get("pageNum", 1), "pageSize": a.get("pageSize", 10),
                "param": {"keyword": a.get("keyword", ""), "sortType": a.get("sortType", "9")}}
    if name == "get_family_insured": return {"uocCustomerId": a["uocCustomerId"], "userId": userid}
    if name in ("get_family_policies", "get_family_policies_masked"):
        return {"param": {"uocCustomerId": a["uocCustomerId"], "userId": userid,
                          "policyStatus": "", "customerId": ""}, "pageSize": 999, "pageNum": 1}
    if name == "get_family_security": return {"hostCustomerId": a["hostCustomerId"], "customerId": a["customerId"]}
    if name in ("get_renewal_customers", "get_birthday_customers", "get_followup_customers"):
        return {"pageNum": a.get("pageNum", 1), "pageSize": a.get("pageSize", 20),
                "param": {"initial": a.get("initial", "")}, "sort": ""}
    if name == "raw_request": return dict(a.get("params") or {})
    return _cid(a)

ROUTES = {
    "list_customers": ("pm", "/crm/customer/getCustomerPage"),
    "customer_overview": ("pm", "/crm/starMap/getCustomerOverview"),
    "followup_summary": ("pm", "/crm/starMap/getCustomerFollowUp"),
    "get_customer_detail": ("pm", "/crm/customer/getBaseInfo"),
    "get_host_tab_info": ("pm", "/crm/customer/getHostTabInfo"),
    "get_portrait_labels": ("pm", "/crm/customer/label/getPortraitLabels"),
    "get_service_records": ("pm", "/crm/customer/listServiceRecords"),
    "get_agent_behavior": ("pm", "/crm/customer/getAgentBehavior"),
    "get_customer_info": ("pm", "/customer/getCustomerInfo"),
    "list_opportunities": ("pm", "/crm/starMap/chance/page"),
    "list_family_pool": ("pm", "/crm/family/pool/page"),
    "get_family_insured": ("uoc", "/uoc/policy/selectFamilyInsuredList"),
    "get_family_policies": ("uoc", "/uoc/policy/selectFamilyPolicyList"),
    "get_family_policies_masked": ("uoc", "/uoc/policy/selectFamilyPolicyList"),
    "get_family_security": ("pv", "/v3/getFamilySecurity"),
    "get_renewal_customers": ("pm", "/crm/renewal/getCustomerList"),
    "get_birthday_customers": ("pm", "/crm/starMap/getBirthdayCustomerPage"),
    "get_followup_customers": ("pm", "/crm/followup/getCustomerList"),
}
# 返回前必须脱敏的工具（明文不出进程）
MASK_TOOLS = {"get_family_policies_masked"}

def http_request(base, path, method, params):
    cred = _cred()
    if not cred["token"]:
        return {"error": "未设置 KUAIBAO_TOKEN，也未检测到本地登录凭据。先调用 prepare_login 拿链接让用户登录。"}
    url = BASES[base] + (path if path.startswith("/") else "/" + path)
    headers = {"Content-Type": "application/json;charset=UTF-8", "token": cred["token"],
               "tenantId": cred["tenantId"], "userId": cred["userId"], "User-Agent": "okhttp/4.9.3"}
    data = None
    if method == "GET":
        params = params or {}
        if params:
            url += "?" + urllib.parse.urlencode(params)
    else:
        data = json.dumps(params or {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _OPENER.open(req, timeout=30) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return {"error": "HTTP %s" % e.code, "raw": e.read().decode("utf-8", "replace")[:2000]}
    except Exception as e:
        return {"error": "请求失败: %s" % e}
    try:
        return json.loads(raw)
    except Exception:
        return {"raw": raw[:10000]}

# ---------- 浏览器登录对接（MCP 只给链接，绝不自己打开浏览器） ----------
STATUS_UNREACHABLE = "本地登录代理未运行，请先调用 prepare_login"
NO_CRED_ERROR = "未设置 KUAIBAO_TOKEN，也未检测到本地登录凭据。先调用 prepare_login 拿链接让用户登录。"
_STATUS_SENSITIVE = ("token", "secret", "password", "cookie", "authorization", "credential")
_STATUS_ALLOW = {"logged_in", "loggedin", "userid_masked", "captured_at", "tenant_id",
                 "message", "status", "updated_at", "code", "proxy", "port"}

def _as_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

def _status_url(port):
    return "http://127.0.0.1:%d/__login/status" % port

def _decode_stream(stream):
    if stream is None:
        return ""
    if isinstance(stream, bytes):
        return stream.decode("utf-8", "replace")
    return str(stream)

def _scrub_text(value):
    if not isinstance(value, str):
        return value
    token = _cred().get("token") or ""
    return value.replace(token, "****") if token else value

def _parse_login_urls(output, port):
    login_url = "https://kbc-prod.dtinsure.com/ucs/login?tenantId=T0001&fromApp=kbApp"
    status_url = _status_url(port)
    for line in (output or "").splitlines():
        line = line.strip()
        if "LOGIN_URL=" in line:
            value = line.split("LOGIN_URL=", 1)[1].strip()
            if value:
                login_url = value
        if "STATUS_URL=" in line:
            value = line.split("STATUS_URL=", 1)[1].strip()
            if value:
                status_url = value
    return login_url, status_url

def _prepare_login(port=8765):
    port = _as_int(port, 8765)
    script = os.path.join(HERE, "browser_login.py")
    env = os.environ.copy()
    env["KUAIBAO_LOGIN_PORT"] = str(port)
    output = ""
    # 先按 --port 调用；若 helper 不识别该参数，退回仅用环境变量传端口。
    for cmd in ([sys.executable, script, "--port", str(port)], [sys.executable, script]):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=15,
                               encoding="utf-8", errors="replace", env=env, cwd=HERE)
        except subprocess.TimeoutExpired as e:
            output = _decode_stream(e.stdout) + "\n" + _decode_stream(e.stderr)
            break
        except Exception as e:
            output = "启动登录代理失败: %s" % e
            break
        output = _decode_stream(p.stdout) + "\n" + _decode_stream(p.stderr)
        if p.returncode == 0 or "unrecognized arguments" not in output:
            break
    login_url, status_url = _parse_login_urls(output, port)
    return {"login_url": login_url, "status_url": status_url,
            "message": "请用内置浏览器打开 login_url，登录后调用 get_login_status 或 wait_for_login",
            "proxy": "running"}

def _sanitize_status(data):
    """白名单 + 打码：明文 token 绝不返回给 MCP 调用方。"""
    out = {}
    if not isinstance(data, dict):
        return out
    for key, value in data.items():
        kl = str(key).lower()
        if any(s in kl for s in _STATUS_SENSITIVE):
            continue
        if kl in ("userid", "user_id", "uid"):
            out["userid_masked"] = _mask(value)
            continue
        if kl in _STATUS_ALLOW or str(key) in _STATUS_ALLOW:
            if isinstance(value, dict):
                out[key] = _sanitize_status(value)
            elif isinstance(value, list):
                out[key] = [_sanitize_status(x) if isinstance(x, dict) else _scrub_text(x)
                            for x in value[:20]]
            else:
                out[key] = _scrub_text(value)
    if "logged_in" not in out and "loggedin" in out:
        out["logged_in"] = out["loggedin"]
    return out

def _get_status_raw(port):
    """直连模式：状态来自本地凭据文件，不再查本地代理。"""
    try:
        with open(TOKEN_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None
        token = str(data.get("token") or "")
        return {
            "logged_in": bool(token),
            "token_masked": _mask(token),
            "userid_masked": _mask(data.get("userId") or data.get("userid")),
            "tenant_id": data.get("tenantId") or data.get("tenantid") or "",
            "captured_at": data.get("captured_at", ""),
        }
    except Exception:
        return None

def _status_result(port):
    raw = _get_status_raw(port)
    if raw is None:
        return {"logged_in": False,
                "message": "未检测到本地凭据。先调用 prepare_login 打开登录页。"}
    result = _sanitize_status(raw)
    result.setdefault("logged_in", False)
    return result

def _wait_for_login(timeout=120, port=8765):
    timeout = max(1, min(_as_int(timeout, 120), 300))
    end = time.time() + timeout
    last = {"logged_in": False, "error": STATUS_UNREACHABLE}
    while time.time() < end:
        last = _status_result(port)
        if last.get("logged_in"):
            return last
        time.sleep(1)
    return {"logged_in": False, "error": "等待登录超时"}

def _apply_login(port=8765):
    cred = _load_cred(force=True)
    if not cred.get("token"):
        return {"ok": False, "error": NO_CRED_ERROR}
    result = call_tool("list_customers", {"pageNum": 1, "pageSize": 1})
    if isinstance(result, dict) and "error" in result:
        return {"ok": False, "error": _scrub_text(str(result["error"]))[:500]}
    total = None
    if isinstance(result, dict):
        for container in (result, result.get("datas"), result.get("data")):
            if isinstance(container, dict) and "total" in container:
                total = container["total"]
                break
    return {"ok": True, "total": total, "userid_masked": _mask(cred.get("userId"))}

def call_tool(name, arguments):
    arguments = arguments or {}
    if name == "prepare_login":
        return _prepare_login(arguments.get("port", 8765))
    if name == "get_login_status":
        return _status_result(_as_int(arguments.get("port", 8765), 8765))
    if name == "wait_for_login":
        return _wait_for_login(arguments.get("timeout", 120), arguments.get("port", 8765))
    if name == "apply_login":
        return _apply_login(arguments.get("port", 8765))
    if name == "get_host_policies":
        cid = arguments.get("customerId")
        if not cid:
            return {"error": "缺少 customerId"}
        # 第一步：拿家庭成员 ID 列表
        flt = http_request("pm", "/policy/host/pageFilter", "POST", {"hostCustomerId": cid})
        if "error" in flt:
            return flt
        fd = flt.get("datas", {})
        insured = [x["customerId"] for x in fd.get("insuredFamilyList", [])]
        insurees = [x["customerId"] for x in fd.get("insureFamilyList", [])]
        # 第二步：拉全量托管保单
        body = {"pageNum": 1, "pageSize": 500,
                "param": {"hostCustomerId": cid, "insuredIdList": insured, "insureIdList": insurees}}
        result = http_request("pm", "/policy/host/pageForView", "POST", body)
        if arguments.get("masked", True) and isinstance(result, dict):
            import sensitive
            result = sensitive.scrub_policy(result)
        return result
    if name not in ROUTES:
        return {"error": "未知工具: %s" % name}
    base, path = ROUTES[name]
    result = http_request(base, path, "POST", _body(name, arguments))
    if name in MASK_TOOLS:
        import sensitive
        result = sensitive.scrub_policy(result)
    if isinstance(result, dict) and "resp_code" in result:
        code = str(result.get("resp_code"))
        if code not in ("0", "200"):
            return {"error": "业务错误 %s: %s" % (code, result.get("resp_msg", "")), "raw": result}
    return result

def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": msg.get("params", {}).get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {"listChanged": False}}, "serverInfo": SERVER_INFO}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        p = msg.get("params", {})
        try:
            data = call_tool(p.get("name"), p.get("arguments", {}))
            is_err = isinstance(data, dict) and "error" in data
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                "isError": is_err}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": "工具执行异常: %s" % e}], "isError": True}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if mid is not None:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "未知方法: %s" % method}}
    return None

def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        resp = handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()

if __name__ == "__main__":
    main()
