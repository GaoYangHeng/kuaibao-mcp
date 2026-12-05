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
import re
import sys
import json
import time
import subprocess
import urllib.request
import urllib.parse
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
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
    "mpls": HOST + "/kbc-mpls/api",
}

SERVER_INFO = {"name": "kuaibao-customer-mcp", "version": "2.3.0"}

# 只读约束：底层逃生舱只允许读路径。业务接口虽然多用 POST，但路径里
# 带这些写动词的一律拒绝，避免 AI 误调用 add/save/update/delete 等接口。
_WRITE_WORDS = ("add", "create", "save", "update", "delete", "remove", "edit",
                "insert", "modify", "change", "submit", "push", "praise",
                "approve", "cancel", "reset", "mark", "upload", "init", "generate",
                "export", "download", "login", "logout", "renewalreset")
_BLOCKED_PATHS = {"/v3/report", "/v3/initreport"}

# 不用系统代理（环境里残留的 127.0.0.1:40000 会害死直连）
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

TOOLS = [
    {"name": "list_customers", "description": (
        "【用途】分页获取当前登录销售名下的客户列表。\n"
        "【触发场景】用户要浏览或查找客户、按姓名首字母或关键字筛选、翻页查看更多客户时。\n"
        "【前置依赖】需先完成登录（prepare_login + wait_for_login），未登录会返回先登录的提示。\n"
        "【参数】pageNum 页码(默认1)；pageSize 每页条数(默认20)；keyWord 姓名或手机号关键字；tabType 客户标签类型(默认1)；initial 姓名首字母；noReachFlag 未联系标记(默认Y)。\n"
        "【返回】客户分页对象，含 total(当前约1331) 与 records 列表，每条记录带 customerId；返回字段已中文化。\n"
        "【注意】只返回当前登录人名下客户；customerId 必须从返回结果中取，不要编造。"
    ), "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 20},
        "keyWord": {"type": "string", "default": ""}, "tabType": {"type": "integer", "default": 1},
        "initial": {"type": "string", "default": ""}, "noReachFlag": {"type": "string", "default": "Y"}}}},
    {"name": "customer_overview", "description": (
        "【用途】客户总览统计：客户总数、成交数、托管数、活跃度分布与月度新增趋势。\n"
        "【触发场景】用户问“我有多少客户”“客户结构/活跃度如何”“本月新增多少客户”等统计性问题时。\n"
        "【前置依赖】需已登录。\n"
        "【参数】queryType 查询类型(默认字符串“1”)，一般保持默认。\n"
        "【返回】统计聚合对象（数量与分布字段），字段已中文化。\n"
        "【注意】这是聚合统计，不返回客户明细；要看名单请用 list_customers。"
    ), "inputSchema": {"type": "object", "properties": {
        "queryType": {"type": "string", "default": "1"}}}},
    {"name": "followup_summary", "description": (
        "【用途】待跟进汇总：待跟进保单数、客户续保数、本月生日客户数。\n"
        "【触发场景】用户问“有多少要跟进”“多少客户要续保”“本月要联系谁”时应先看数量。\n"
        "【前置依赖】需已登录。\n"
        "【参数】queryType 查询类型(默认字符串“1”)。\n"
        "【返回】三项计数的汇总对象，字段已中文化。\n"
        "【注意】这里只给数量；要看具体名单分别用 get_followup_customers、get_renewal_customers、get_birthday_customers。"
    ), "inputSchema": {"type": "object", "properties": {
        "queryType": {"type": "string", "default": "1"}}}},
    {"name": "get_customer_detail", "description": (
        "【用途】客户基本档案：姓名、证件号、手机号（掩码与密文）、生日、客户等级、星级等。\n"
        "【触发场景】用户要看某个客户的基本资料或身份信息时。\n"
        "【前置依赖】需已登录；需 customerId（从 list_customers 等列表工具获取）。\n"
        "【参数】customerId 必填，客户唯一标识。\n"
        "【返回】客户基本信息对象，敏感字段已脱敏，字段已中文化。\n"
        "【注意】证件号与手机号以掩码形式返回，明文不出进程，不要试图还原或承诺提供完整号码。"
    ), "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "get_host_tab_info", "description": (
        "【用途】客户托管主页信息：家庭保单/订单数、年缴保费、家庭成员数，以及家庭类工具所需的家庭池客户ID。\n"
        "【触发场景】要拿家庭类工具的输入 ID 时调用本工具；或只需看托管汇总数字时。\n"
        "【前置依赖】需已登录；需 customerId（从 list_customers 取）。\n"
        "【参数】customerId 必填。\n"
        "【返回】托管统计对象，其中「家庭池客户ID」（实际字段为 pmCU 开头，旧文档误称 uocCustomerId）可直接作为 get_family_insured / get_family_policies / get_family_policies_masked 的输入，字段已中文化。\n"
        "【注意】实测本工具不返回名为 uocCustomerId 的字段，而是 pmCU 开头的家庭池客户ID；家庭类工具接受的就是这个值，不要按旧文档去找 uocCustomerId 字段。它和 customerId 不是同一个值，必须先取再用。本工具只给汇总数字，不要拿 memberCount 再逐个去查客户——要家庭成员名单直接调 get_family_insured，要家庭保单直接调 get_host_policies，要家庭关系/保额直接调 get_family_security。"
    ), "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "get_portrait_labels", "description": (
        "【用途】客户画像标签，分核心、风险、业务三类。\n"
        "【触发场景】想了解客户特征、偏好、风险点，做精准营销或服务分层时。\n"
        "【前置依赖】需已登录；需 customerId。\n"
        "【参数】customerId 必填。\n"
        "【返回】三类画像标签的列表或对象，字段已中文化。\n"
        "【注意】标签是系统计算结果，仅供参考，不代表绝对结论。"
    ), "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "get_service_records", "description": (
        "【用途】客户服务记录：联系、回访、投诉等服务历史。\n"
        "【触发场景】用户问“这个客户之前联系过吗”“服务记录有哪些”时。\n"
        "【前置依赖】需已登录；需 customerId；agentId 自动取当前登录人的 userId。\n"
        "【参数】customerId 必填。\n"
        "【返回】服务记录列表，含时间、类型、内容等，字段已中文化。\n"
        "【注意】只返回当前登录人相关的服务记录。"
    ), "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "get_agent_behavior", "description": (
        "【用途】客户互动行为记录，按月份查询。\n"
        "【触发场景】分析客户近期互动活跃度、查看某月触达情况时。\n"
        "【前置依赖】需已登录；需 customerId。\n"
        "【参数】customerId 必填；dateFilter 月份字符串如“2026-12”，默认取当前月。\n"
        "【返回】该月互动行为分页列表（最多200条），字段已中文化。\n"
        "【注意】月份格式必须是 YYYY-MM。"
    ), "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}, "dateFilter": {"type": "string", "description": "如 2026-12"}}, "required": ["customerId"]}},
    {"name": "get_customer_info", "description": (
        "【用途】客户主要信息：unionId、nickName、visitorId、托管时间等开放标识。\n"
        "【触发场景】需要客户在系统内的开放标识、昵称或托管起始时间时。\n"
        "【前置依赖】需已登录；需 customerId。\n"
        "【参数】customerId 必填。\n"
        "【返回】客户主要信息对象，字段已中文化。\n"
        "【注意】本工具走 /customer/getCustomerInfo，返回字段与 get_customer_detail 不同，按需选用。"
    ), "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}}, "required": ["customerId"]}},
    {"name": "list_opportunities", "description": (
        "【用途】商机/机会客户分页列表（约514条）。\n"
        "【触发场景】查看销售机会、潜在成交客户、按机会类型或排序筛选时。\n"
        "【前置依赖】需已登录。\n"
        "【参数】pageNum(默认1)、pageSize(默认10)、keyWord 关键字、opportunityType 机会类型(默认1)、sortType 排序字段(默认“3”)、isDesc 是否降序(默认1)。\n"
        "【返回】商机分页对象，含 total 与 records，字段已中文化。\n"
        "【注意】商机客户与普通客户列表不同源，不要混用。"
    ), "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 10},
        "keyWord": {"type": "string", "default": ""}, "opportunityType": {"type": "integer", "default": 1},
        "sortType": {"type": "string", "default": "3"}, "isDesc": {"type": "integer", "default": 1}}}},
    {"name": "list_family_pool", "description": (
        "【用途】家庭池客户分页列表（约855条）。\n"
        "【触发场景】查看家庭客户池、按关键字或排序筛选家庭客户时。\n"
        "【前置依赖】需已登录。\n"
        "【参数】pageNum(默认1)、pageSize(默认10)、keyword 关键字、sortType 排序字段(默认“9”)。\n"
        "【返回】家庭池分页对象，字段已中文化。\n"
        "【注意】参数名是 keyword（全小写），与 list_customers 的 keyWord 不同。"
    ), "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 10},
        "keyword": {"type": "string", "default": ""}, "sortType": {"type": "string", "default": "9"}}}},
    {"name": "get_family_insured", "description": (
        "【用途】家庭被保险人名单：这是画家庭结构/家庭树的唯一成员名单入口。\n"
        "【触发场景】用户要看「这家人有谁」「家庭成员名单」「画家庭结构」「家庭树」时，直接调本工具拿全部成员，不要先查家庭数再一个一个查客户。\n"
        "【前置依赖】需已登录；uocCustomerId 从 get_host_tab_info 或 get_customer_info 拿。\n"
        "【参数】uocCustomerId 必填；userId 自动带入当前登录人。\n"
        "【返回】被保人名单（姓名、性别、生日、保单数等），字段已中文化。\n"
        "【重要限制】本工具只返回成员名单，不含任何亲属关系字段。要「谁是谁的配偶/子女/父母」请用 get_family_security——它的 familyMembers 里有 relation 关系字段（已中文化）。但注意 relation 由客户建档时手工维护，实测错标很多（丈夫标成子女、长辈标成配偶），不能直接拿去画家庭树，必须与 get_host_policies 的投保人/被保人关系交叉验证。另外查 get_family_security 时 customerId 一定要传空串，传了具体 ID 就只回那一个人。"
    ), "inputSchema": {"type": "object", "properties": {
        "uocCustomerId": {"type": "string"}}, "required": ["uocCustomerId"]}},
    {"name": "get_family_policies", "description": (
        "【用途】家庭保单列表（家庭池接口的简版，仅覆盖平台自动同步的保单）。\n"
        "【触发场景】用户明确只要家庭池口径的保单时。**查保单默认不要用这个工具**——用户说「查某人名下保单/托管保单/所有保单」时一律用 get_host_policies，它一次拿全平台自动托管 + 手动导入 + 手动录入，不会漏手动托管。\n"
        "【前置依赖】需已登录；需 uocCustomerId（由 get_host_tab_info 获取）。\n"
        "【参数】uocCustomerId 必填。\n"
        "【返回】家庭保单列表，字段已中文化；姓名/证件号/手机号强制脱敏（历史版本曾返回明文，现已封堵），打印号保留用于对账。\n"
        "【注意】默认全量优先用 get_host_policies；本工具只作为用户明确指定家庭池口径时的子集入口。它和 get_family_policies_masked 目前返回同样的脱敏结果，保留两个名字只为兼容旧调用。"
    ), "inputSchema": {"type": "object", "properties": {
        "uocCustomerId": {"type": "string"}}, "required": ["uocCustomerId"]}},
    {"name": "get_family_security", "description": (
        "【用途】家庭保障检视数据：保额/保障缺口分析、家庭成员及亲属关系。这是唯一返回「保额」口径数据与亲属关系的工具。\n"
        "【触发场景】用户问「保额多少」「保障够不够」「保障缺口」「这家人有谁」「家庭关系/谁是谁的家人」「画家庭树要标关系」时用本工具，不要用保单工具推保额。\n"
        "【前置依赖】需已登录；hostCustomerId 为户主 customerId（从 get_customer_detail / list_customers 取）。\n"
        "【参数】hostCustomerId 必填。customerId 强烈建议传空串 \"\"（默认）——这是关键：传空 = 返回全家所有成员；一旦传了具体 customerId = 只返回那一个人。实测传户主本人 ID 只回 1 人，传空才回全家 7 人。要查全家千万不要填 customerId。\n"
        "【返回】保障检视对象，含 familyMembers（每人带 relation 亲属关系，已中文化）、riskItems（riskGap/existingCoverage 等保额与缺口），字段已中文化。\n"
        "【数据质量警告】relation 是客户建档时手工维护的，实测存在明显错标（如丈夫标成子女、长辈标成配偶），不可直接拿去画家庭树。必须与保单里的投保人/被保人关系交叉验证后再下结论；向用户呈现时要说明这是「系统标注，可能不准」。\n"
        "【重要区别】get_host_policies / get_family_policies 等保单工具只返回保费(prem)，根本不返回保额，别拿保费当保额算；要看保额只能用本工具的 existingCoverage（单位万元）。\n"
        "【实测数据质量】riskGap / riskExposure 全为 0、预估保费为 -1，说明当前接口只提供「已有保障」金额，不能据此做缺口分析。要算缺口必须生成检视报告（本 MCP 只读，不提供生成动作）。"
    ), "inputSchema": {"type": "object", "properties": {
        "hostCustomerId": {"type": "string"}, "customerId": {"type": "string", "default": "", "description": "传空串查全家（默认，强烈建议）；传具体 ID 只查该成员"}},
        "required": ["hostCustomerId"]}},
    {"name": "get_family_policies_masked", "description": (
        "【用途】家庭保单明细，含投保人/被保人完整姓名、身份证号、手机号，但返回前自动脱敏。\n"
        "【触发场景】需要展示保单明细中的人员与证件信息时。\n"
        "【前置依赖】需已登录；需 uocCustomerId（由 get_host_tab_info 获取）。\n"
        "【参数】uocCustomerId 必填。\n"
        "【返回】家庭保单明细；姓名/证件号/手机号已脱敏（首尾各留3位），打印号保留原值用于对账，字段已中文化。\n"
        "【注意】明文身份证与手机号绝不会返回，不要向用户承诺提供完整号码。本接口是订单级口径（可能含已失效保单），做有效保单统计用 get_host_policies。"
    ), "inputSchema": {"type": "object", "properties": {
        "uocCustomerId": {"type": "string"}}, "required": ["uocCustomerId"]}},
    {"name": "get_host_policies", "description": (
        "【用途】全量托管保单查询，一次返回平台自动托管 + 手动导入 + 手动录入三类全部保单，字段「托管来源」区分来源。\n"
        "【触发场景】**查保单的默认首选工具**。用户说「查某人名下保单」「托管保单」「所有保单」「家庭保单」「保单明细」时都用这个，不要用 get_family_policies（那个只查家庭池、会漏手动托管）。除非用户明确说「只看家庭池/平台自动同步的」，否则一律走全量。\n"
        "【前置依赖】需已登录；需 customerId（户主），从 list_customers 结果里取；工具内部自动先取家庭成员ID再拉全量。\n"
        "【参数】customerId 必填（户主）；masked 是否脱敏，默认 true，保持默认即可。\n"
        "【返回】全量托管保单分页对象（total 为当前有效托管保单数），默认脱敏，字段已中文化；证件地区显示中文。「托管来源」：10=平台自动、6=手动导入、5=手动录入，另见 8/0，9 暂无字典统一显示为「未确认托管来源（9）」。打印号保留原值用于对账。\n"
        "【口径差异】实测 get_host_tab_info 与 get_family_policies 的「家庭保单数」是订单级明细（如 28 条，含已失效/到期未续，保单管理状态=3）；本工具返回的是有效托管保单唯一化结果（如 15 条）。做年检、年缴保费、续期排期必须用本工具这一套，别用 28 那套。\n"
        "【重要限制】本接口只返回保费(prem)，不返回任何保额字段。用户问保额/保障缺口请改用 get_family_security；不要把保费当保额算。要家庭成员名单用 get_family_insured，要亲属关系用 get_family_security（本接口的成员列表没有 relation）。\n"
        "【效率】一次调用拿全户主+全部成员的保单，不要先查家庭数再逐个客户查保单。\n"
        "【注意】customerId 必须是户主的；保留 masked=true 以确保证件与手机号脱敏。\n"
        "【姓名口径】本工具即使脱敏也保留被保险人姓名明文（如「廖益民,李丽」）——业务上需要知道保单属于谁；get_family_policies 则把姓名首字母外全部打码。两者差异是设计如此，不是漏洞。"
    ), "inputSchema": {"type": "object", "properties": {
        "customerId": {"type": "string"}, "masked": {"type": "boolean", "default": True, "description": "是否脱敏，默认 true"}}, "required": ["customerId"]}},
    {"name": "get_renewal_customers", "description": (
        "【用途】即将续保客户列表（约39人）。\n"
        "【触发场景】跟进续保、查看哪些客户保单快到期时。\n"
        "【前置依赖】需已登录。\n"
        "【参数】pageNum(默认1)、pageSize(默认20)、initial 姓名首字母。\n"
        "【返回】续保客户分页列表，字段已中文化。\n"
        "【注意】这是名单明细；只看数量用 followup_summary。"
    ), "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 20}, "initial": {"type": "string", "default": ""}}}},
    {"name": "get_birthday_customers", "description": (
        "【用途】本月生日客户列表（约16人）。\n"
        "【触发场景】做生日关怀、查看本月过生日的客户时。\n"
        "【前置依赖】需已登录。\n"
        "【参数】pageNum(默认1)、pageSize(默认20)、initial 姓名首字母。\n"
        "【返回】本月生日客户分页列表，字段已中文化。\n"
        "【注意】仅限当前月份，跨月需重新调用。"
    ), "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 20}, "initial": {"type": "string", "default": ""}}}},
    {"name": "get_followup_customers", "description": (
        "【用途】待跟进客户列表。\n"
        "【触发场景】查看具体待跟进名单、安排回访时。\n"
        "【前置依赖】需已登录。\n"
        "【参数】pageNum(默认1)、pageSize(默认20)、initial 姓名首字母。\n"
        "【返回】待跟进客户分页列表，字段已中文化。\n"
        "【注意】只看数量用 followup_summary。"
    ), "inputSchema": {"type": "object", "properties": {
        "pageNum": {"type": "integer", "default": 1}, "pageSize": {"type": "integer", "default": 20}, "initial": {"type": "string", "default": ""}}}},
    {"name": "get_product_categories", "description": (
        "【用途】快保在售产品库的产品栏目清单：全部、计划书、高端医疗、重疾险等，返回每类对应的 menuId 与 menuType。\n"
        "【触发场景】用户问「产品库有什么分类」「在售产品有哪些栏目」，或准备用 search_products 按类别查产品时先取分类。\n"
        "【前置依赖】无需登录（noauth 公共字典接口）。\n"
        "【参数】无。\n"
        "【返回】栏目数组，含 menuId、menuType、menuName。\n"
        "【注意】search_products 的 menuId/menuType 来自这里，不要自己编。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "search_products", "description": (
        "【用途】快保在售产品库检索：按产品栏目拉取在售产品，可按关键字在本地结果里过滤产品名/公司名/标签。\n"
        "【触发场景】用户问「有什么重疾险/百万医疗/高端医疗产品」「在售产品库里有什么」「帮我找某公司的产品」时。这是查在售产品的唯一入口；客户已买什么用保单工具，不要混用。\n"
        "【前置依赖】无需登录；建议先调 get_product_categories 取 menuId/menuType，不填则默认「全部」。\n"
        "【参数】menuId 默认 249（全部）；menuType 默认 all；keyword 可选，产品名/公司名/标签包含匹配；pageNum 默认 1；pageSize 默认 20。\n"
        "【返回】产品列表（产品名称、保险公司、销售渠道、可售/停售标签、投保条件、市场标签、详情链接），字段已中文化。\n"
        "【注意】本接口不返回保额/费率等精算数据；返回的 total 字段平台固定为 0，以 list 长度为准。关键字过滤只作用于当前页，翻页需调整 pageNum。"
    ), "inputSchema": {"type": "object", "properties": {
        "menuId": {"type": "string", "default": "249", "description": "产品栏目 ID，来自 get_product_categories"},
        "menuType": {"type": "string", "default": "all", "description": "栏目类型，来自 get_product_categories"},
        "keyword": {"type": "string", "default": "", "description": "可选，按产品名/公司名/标签过滤当前页"},
        "pageNum": {"type": "integer", "default": 1},
        "pageSize": {"type": "integer", "default": 20}}}},
    {"name": "get_product_detail", "description": (
        "【用途】查单个保险产品的完整资料：产品基本信息、投保条件、保险责任(liabs)、保障计划(plans)、附加险(rideliabs)、缴费方式(payType)。\n"
        "【触发场景】用户问「XX 产品保什么」「投保年龄/职业限制」「有哪些责任/计划/缴费期」「这个产品详细条款」时。search_products 只给列表摘要，详情必须用本工具。\n"
        "【前置依赖】无需登录（公共产品库接口）；productId 从 search_products 返回的「产品ID」取。\n"
        "【参数】productId 必填。按 ID 前缀自动路由：NETPRO→互联网、SHORT→短期、MEDPRO→医疗、PRO(计划书)先解析详情链接里的真实产品ID，未知前缀再依次尝试各产品库。\n"
        "【返回】产品详情对象，字段已中文化。\n"
        "【注意】这是产品条款/责任信息，不是客户已买保单；查已买保单用 get_host_policies。"
    ), "inputSchema": {"type": "object", "properties": {
        "productId": {"type": "string"}}, "required": ["productId"]}},
    {"name": "get_product_data", "description": (
        "【用途】查产品的结构化资料清单（条款/费率/投保须知等文件按类型分组）。\n"
        "【触发场景】用户要「产品条款」「投保须知」「费率表」「产品资料列表」时。\n"
        "【前置依赖】无需登录；productId 从 search_products 获取。\n"
        "【参数】productId 必填。\n"
        "【返回】资料分组（infos/customInfos/product）与文件信息，字段已中文化。\n"
        "【注意】平台不接受额外的资料类型过滤参数，本工具一次返回全部分组；这里只给资料索引和链接，不解析 PDF/Word 正文。"
    ), "inputSchema": {"type": "object", "properties": {
        "productId": {"type": "string"}}, "required": ["productId"]}},
    {"name": "get_company_list", "description": (
        "【用途】保险公司清单（约300家），含公司编码、名称、logo。\n"
        "【触发场景】用户问「平台合作哪些保险公司」「XX 公司简称/编码是什么」时。\n"
        "【前置依赖】需已登录。\n"
        "【参数】keyword 可选，匹配公司简称、公司全称、公司编码、拼音首字母。不填返回全部约 301 家（约 14 万字符，会撑爆上下文），查具体公司务必带 keyword。\n"
        "【匹配规则】先做子串匹配（简称→全称→编码→拼音首字母），只要有子串命中就只返回这些，按字段优先级排序；完全没有子串命中时才按字符共现比例≥60%找相近结果，并提示「未精确匹配，请核对」。最多返回 20 家，超出会截断并提示补关键词。例：「太平洋」「太平洋财险」「财产」「中国太平洋财产」都能命中太平洋财险。\n"
        "【拼音限制】拼音字段只是单个首字母（如 T），不支持全拼；输「taiping」查不到，用「T」可查；编码（COM 开头）必须精确。\n"
        "【返回】保险公司列表，字段已中文化；命中不精确或结果被截断时附带「检索提示」。"
    ), "inputSchema": {"type": "object", "properties": {
        "keyword": {"type": "string", "default": "", "description": "按公司名/编码过滤"}}}},
    {"name": "get_agent_profile", "description": (
        "【用途】当前登录销售自己的权限与资质信息：姓名、userId、资格、区域、限制额度、授权区间。\n"
        "【触发场景】用户问「我是谁」「我的权限/区域/资格/额度」时。\n"
        "【前置依赖】需已登录；无需参数，身份从凭据自动带入。\n"
        "【返回】代理人档案对象，字段已中文化。\n"
        "【注意】返回里的「开始时间/结束时间」是资质首次授权区间（如 2020-09-23 ~ 2020-12-23），不是当前资格有效期；别据此判断资格已过期，是否有效看「是否受限」。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_customer_pool_stats", "description": (
        "【用途】客户池四类分布统计。\n"
        "【触发场景】问「客户池怎么分」「各类客户多少」时。\n"
        "【前置依赖】需已登录；无参数。\n"
        "【返回】四类客户池计数列表，字段已中文化。\n"
        "【口径差异】实测四类合计约 799，而客户总数 1331——差额约 532 是未归池客户。四类不是客户全集，别拿它当分布图分母；要看总数/成交/托管用 customer_overview 或 get_star_stats。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_star_stats", "description": (
        "【用途】星图客户统计：总数、星级、托管、成交/未成交客户数。\n"
        "【触发场景】问「有多少客户」「托管/成交客户分布」时。\n"
        "【前置依赖】需已登录；无参数。\n"
        "【返回】统计对象，字段已中文化。\n"
        "【口径】实测与 customer_overview 完全一致（总数/成交/未成交/托管四项），两者可互换。注意本工具的「已托管」是全客户口径（约298），get_family_pool_stats 的「已托管已成交+未成交」只含 F200 家庭（约242），两者定义不同，别相加核对。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_family_pool_stats", "description": (
        "【用途】家庭池统计：F200 客户数、未年检数、已托管已成交/未成交等分组计数。\n"
        "【触发场景】问「家庭池整体情况」「多少家庭没年检」时。\n"
        "【前置依赖】需已登录；无参数。\n"
        "【返回】统计对象，字段已中文化；每个数字带直达名单链接。\n"
        "【口径差异】F200 统计基数就是家庭池总数（855/855，一致）；但这里「已托管」只统计 F200 家庭（约242），和 get_star_stats 的全客户已托管（约298）不是同一定义，差额约 56，不要互相校验。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_visitor_stats", "description": (
        "【用途】访客统计：总访客数、今日新增、已绑定客户数。\n"
        "【触发场景】问「有多少访客」「今天新增访客」时。\n"
        "【前置依赖】需已登录；无参数。\n"
        "【返回】统计对象，字段已中文化。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_chance_detail", "description": (
        "【用途】单个商机的详情，含平台推荐产品与计划书链接。\n"
        "【触发场景】从 list_opportunities 拿到某条商机后，要看「给这个客户推荐什么产品/计划书」时。\n"
        "【前置依赖】需已登录；取 list_opportunities 结果里的 customerId 作为本工具的 mainCustomerId（列表本身没有 mainCustomerId 字段，别传空字符串）。\n"
        "【参数】mainCustomerId 必填；opportunityType 默认 1，实测只有 1 会返回推荐产品列表。\n"
        "【返回】商机详情对象，字段已中文化。"
    ), "inputSchema": {"type": "object", "properties": {
        "mainCustomerId": {"type": "string"}, "opportunityType": {"type": "integer", "default": 1}}, "required": ["mainCustomerId"]}},
    {"name": "get_report_config", "description": (
        "【用途】检视报告基础配置：分区ID、户主ID、一年期类型、是否显示智能助手。\n"
        "【触发场景】生成检视报告前确认基础配置；只读，不生成报告。\n"
        "【前置依赖】需已登录；hostCustomerId 为户主 customerId。\n"
        "【参数】hostCustomerId 必填。\n"
        "【返回】实测只有 4 个字段：分区ID、户主ID、一年期类型、显示助手标记；不含年度保费统计口径，也不含风险计算开关——别指望从这里拿到缺口计算配置。"
    ), "inputSchema": {"type": "object", "properties": {
        "hostCustomerId": {"type": "string"}}, "required": ["hostCustomerId"]}},
    {"name": "get_report_styles", "description": (
        "【用途】检视报告可用样式清单（封面图与样式编码）。\n"
        "【触发场景】问「报告有哪几套模板/样式」时。\n"
        "【前置依赖】需已登录；无参数。\n"
        "【返回】样式列表，字段已中文化。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_region_list", "description": (
        "【用途】全国行政区划树（省/市/区县），用于解释地址与地区码。\n"
        "【触发场景】用户问某地区码对应哪里、要按地区筛选/核对地址时。\n"
        "【前置依赖】无需登录（公共字典）。\n"
        "【参数】keyword 按地区名或地区编码包含匹配（如“成都”“510107”），parentId 取某节点的直接下级（如“510000”取四川各市），level 限制下钻层数（1=只要当前层、2=再下一层，不填=完整子树）。三者可组合：parentId 先定范围，keyword 再在该范围内按名称/编码收窄。\n"
        "【返回】行政区划树，节点含名称与编码。\n"
        "【注意】全量约 3429 节点/30 万字符，一次调用会撑爆上下文；查询务必带 keyword 或 parentId+level 收窄，只在需要整份导出时才不传参数。\n"
        "【数据质量】平台这份字典陈旧且非规范化：简阳市同时挂在成都与资阳下（510185/512081），双流县/郫县/彭山县等已撤建制仍在库，直辖市多一层「市辖区」伪节点（取区县级要用 level=3）。顶层缺澳门特别行政区（820000），keyword=澳门返回空，但国籍字典里有中国澳门——这不是查询错误，是平台数据缺陷。本工具只适合「编码→名称」粗翻译，不能当地址规范化依据。\n"
        "【示例】查成都市：keyword=成都；按编码反查：keyword=510107；查四川省有哪些市：parentId=510000, level=1；在四川范围内查成都：parentId=510000 + keyword=成都。"
    ), "inputSchema": {"type": "object", "properties": {
        "keyword": {"type": "string", "default": "", "description": "地区名包含匹配"},
        "parentId": {"type": "string", "default": "", "description": "父节点编码，返回其直接下级"},
        "level": {"type": "integer", "default": 0, "description": "限制返回层级，0=完整子树"}}}},
    {"name": "get_nationality_list", "description": (
        "【用途】国籍/地区字典（含中国香港、中国澳门、中国台湾）。\n"
        "【触发场景】客户建档国籍码需要翻译时。\n"
        "【前置依赖】无需登录（公共字典）。无参数。\n"
        "【返回】国籍列表，字段已中文化。\n"
        "【重要】字段「中文名称」(nameCn) 混有英文原名（如 Australia、Afghanistan），真正可用的中文在「显示名称」(showCn)（澳大利亚、阿富汗）。建档翻译必须取「显示名称」，别取「中文名称」。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "raw_request", "description": (
        "【用途】只读逃生舱：直接调用已登记为查询类的内部接口（pm/uoc/pv/ucs/mpls）。只能读，不能写。\n"
        "【触发场景】上面的封装工具覆盖不到某个接口，且你明确知道 base、path 与请求体时；不要为了「看看有没有数据」乱试路径。\n"
        "【前置依赖】需已登录；path 必须在只读白名单内（未登记路径直接拒绝），必须清楚目标接口路径与参数。\n"
        "【参数】base 选 pm/uoc/pv/ucs/mpls；path 相对路径如“/crm/customer/getBaseInfo”；method 为 GET 或 POST(默认POST)；params 请求体或查询参数对象。\n"
        "【返回】接口返回（字段已中文化；密文字段已统一剔除，但本工具不走保单专用脱敏管线，含姓名/证件/手机时 Agent 必须自行脱敏后再输出）。\n"
        "【注意】这是底层工具，用错 path 或参数会返回业务错误；写接口（add/save/update/delete/submit 等）一律拒绝。优先用上面已封装的专用工具。"
    ), "inputSchema": {"type": "object", "properties": {
        "base": {"type": "string", "enum": ["pm", "uoc", "pv", "ucs", "mpls"]}, "path": {"type": "string"},
        "method": {"type": "string", "enum": ["GET", "POST"], "default": "POST"},
        "params": {"type": "object", "default": {}}}, "required": ["base", "path"]}},
    {"name": "prepare_login", "description": (
        "【用途】启动本地登录流程：自动拉起 Edge 登录窗口并搭好 CDP 抓 token 的后台进程。\n"
        "【触发场景】尚未登录或登录已过期、需要重新登录时——这是登录流程的第一步。\n"
        "【前置依赖】无需 token（正是用来获取 token 的）；本机需已安装 Edge。\n"
        "【参数】port 本地登录代理端口(默认8765)；force 是否先清除旧凭据再登录，token 过期或换账号时传 true。\n"
        "【返回】login_url 登录页地址、status_url、proxy 状态与提示消息。\n"
        "【注意】本工具会自己弹出 Edge 窗口，Agent 千万不要再用内置浏览器打开 login_url；请提示用户在弹出的 Edge 窗口里完成登录。登录期间 Agent 必须留在当前对话里持续等待（用 get_login_status / wait_for_login 轮询），绝不能结束对话——结束对话会关闭 Edge 窗口导致登录失败。"
    ), "inputSchema": {"type": "object", "properties": {
        "port": {"type": "integer", "default": 8765, "description": "本地登录代理端口"},
        "force": {"type": "boolean", "default": False, "description": "先清除旧凭据再登录，token 过期或换账号时传 true"}}}},
    {"name": "reset_login", "description": (
        "【用途】清除本地登录凭据（token 文件与进程内缓存），用于 token 过期、换账号、或准备重新登录时。\n"
        "【触发场景】apply_login 返回 ok=false、业务接口报 401/402、或用户说「重新登录/换账号」时——先调本工具清掉旧凭据，再调 prepare_login。\n"
        "【前置依赖】无需 token；随时可调用。\n"
        "【参数】无。\n"
        "【返回】ok=true、credential_removed 是否删掉了文件，以及下一步提示。\n"
        "【注意】清凭据不会关闭 Edge 窗口；清完后所有接口会提示未登录，必须重新走 prepare_login + wait_for_login + apply_login。也可在 prepare_login 传 force=true 一步完成。"
    ), "inputSchema": {"type": "object", "properties": {}}},
    {"name": "get_login_status", "description": (
        "【用途】查询当前登录状态：是否登录、掩码后的 token 与 userId、租户、抓取时间。\n"
        "【触发场景】prepare_login 后确认用户是否已在 Edge 窗口完成登录，或排查登录问题。\n"
        "【前置依赖】通常先调用 prepare_login；未登录时返回 logged_in=false 及提示。\n"
        "【参数】port 本地登录代理端口(默认8765)。\n"
        "【返回】脱敏状态对象，绝不包含明文 token。\n"
        "【重要限制】本工具只读本地凭据文件：logged_in=true 只表示「本地存在凭据」，不代表凭据有效、更不代表没过期。今天就有 token 文件在但接口 401 的情况。必须再用 apply_login 实际调一次接口才算真正登录成功。\n"
        "【注意】查询期间 Agent 必须留在当前对话里持续等待，绝不能结束对话——结束对话会关闭 Edge 窗口导致登录失败；如尚未登录请继续等待并复查，不要让用户去别处操作或结束会话。"
    ), "inputSchema": {"type": "object", "properties": {
        "port": {"type": "integer", "default": 8765, "description": "本地登录代理端口"}}}},
    {"name": "wait_for_login", "description": (
        "【用途】阻塞式轮询登录状态，每秒查一次，直到登录成功或超时。\n"
        "【触发场景】prepare_login 后等待用户在 Edge 窗口完成登录——这是登录流程的等待步骤。\n"
        "【前置依赖】需先调用 prepare_login 弹出 Edge 窗口。\n"
        "【参数】timeout 等待秒数(默认120，最大300)；port 本地登录代理端口(默认8765)。\n"
        "【返回】检测到本地凭据即返回脱敏状态（logged_in=true）；超时返回 logged_in=false 与超时错误。\n"
        "【重要限制】本工具只轮询本地 token 文件是否存在：一旦文件在就立刻返回 logged_in=true，不会验证 token 是否有效。出现过瞬间回报「已登录」但 apply_login 却 401 的情况。所以 wait_for_login 成功后必须再调 apply_login 做真实验证，不要只凭本工具结果就告诉用户「登录成功」。\n"
        "【注意】本工具会占用整个等待时间，期间 Agent 必须留在当前对话里持续等待，绝不能结束对话——结束对话会关闭 Edge 窗口导致登录失败；超时后可再次调用或提醒用户检查 Edge 窗口。若旧凭据还在导致秒回成功，先 reset_login 或 prepare_login force=true 再等。"
    ), "inputSchema": {"type": "object", "properties": {
        "timeout": {"type": "integer", "default": 120, "maximum": 300, "description": "等待秒数"},
        "port": {"type": "integer", "default": 8765, "description": "本地登录代理端口"}}}},
    {"name": "apply_login", "description": (
        "【用途】验证登录是否真正生效：强制重载本地凭据，并实际调用一次客户接口（list_customers 第一页）检验。\n"
        "【触发场景】get_login_status 或 wait_for_login 显示已登录后做最终确认；或切换账号后验证新凭据。\n"
        "【前置依赖】需已完成登录且凭据已写入；无凭据时返回 ok=false 与提示，不会抛异常。\n"
        "【参数】port 本地登录代理端口(默认8765)，保留兼容。\n"
        "【返回】成功为 ok=true、total(客户总数)、userid_masked(掩码 userId)；无凭据为 ok=false 与 error 提示。\n"
        "【注意】这是验证步骤，不会重新拉起 Edge 窗口；若 ok=false 请回到 prepare_login 重新登录。"
    ), "inputSchema": {"type": "object", "properties": {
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
    if name == "get_family_security": return {"hostCustomerId": a["hostCustomerId"], "customerId": a.get("customerId", "")}
    if name in ("get_renewal_customers", "get_birthday_customers", "get_followup_customers"):
        return {"pageNum": a.get("pageNum", 1), "pageSize": a.get("pageSize", 20),
                "param": {"initial": a.get("initial", "")}, "sort": ""}
    if name == "get_chance_detail":
        return {"mainCustomerId": a["mainCustomerId"],
                "opportunityType": _as_int(a.get("opportunityType"), 1)}
    if name == "get_report_config":
        return {"hostCustomerId": a["hostCustomerId"]}
    if name in ("get_company_list", "get_agent_profile", "get_customer_pool_stats",
                "get_star_stats", "get_family_pool_stats", "get_visitor_stats",
                "get_report_styles"):
        return {}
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
    "get_company_list": ("pv", "/api/company/getCompanyByType"),
    "get_agent_profile": ("pm", "/agent/getAgentAuth"),
    "get_customer_pool_stats": ("pm", "/crm/customer/pool/count"),
    "get_star_stats": ("pm", "/crm/starMap/getCustomerStatistics"),
    "get_family_pool_stats": ("pm", "/crm/family/pool/index/count"),
    "get_visitor_stats": ("pm", "/visitor/bind/getStatistics"),
    "get_chance_detail": ("pm", "/crm/starMap/chance/info/get"),
    "get_report_config": ("pv", "/api/report/getReportConfig"),
    "get_report_styles": ("pv", "/api/report/style/getList"),
}
# 返回前必须脱敏的工具（明文不出进程）
# get_family_policies 历史上返回明文证件/手机号，保留工具名兼容但强制走脱敏管线。
MASK_TOOLS = {"get_family_policies", "get_family_policies_masked"}

def _region_nodes(nodes, keyword="", parent_id="", level=0):
    """在服务端收窄行政区划树，避免 3429 节点全量灌进对话。

    parentId 与 keyword 可同时使用：先按 parentId 取直接下级作为搜索范围，
    再在该范围内按地区名或编码筛 keyword。
    """
    def limit(items, lv, depth=1):
        out = []
        for n in items:
            if not isinstance(n, dict):
                out.append(n)
                continue
            if lv and depth >= lv:
                out.append({k: v for k, v in n.items() if k != "child"})
            else:
                x = dict(n)
                if "child" in n:
                    x["child"] = limit(n["child"] or [], lv, depth + 1)
                out.append(x)
        return out

    kw = str(keyword or "").strip().lower()

    def match(n):
        return bool(kw) and (kw in str(n.get("name") or "").lower()
                             or kw in str(n.get("id") or "").lower())

    def pick(items, seen):
        """递归取命中节点（按名称或编码），按 id 去重，保留原子树。"""
        hits = []
        for n in items:
            if not isinstance(n, dict):
                continue
            if match(n) and str(n.get("id")) not in seen:
                seen.add(str(n.get("id")))
                hits.append(n)
            if n.get("child"):
                hits.extend(pick(n["child"], seen))
        return hits

    root = nodes
    if parent_id:
        def find(items):
            for n in items:
                if str(n.get("id")) == str(parent_id):
                    return n
                if n.get("child"):
                    hit = find(n["child"])
                    if hit:
                        return hit
            return None
        node = find(nodes)
        if not node:
            return []
        root = node.get("child") or []
    if kw:
        return limit(pick(root, set()), level)
    return limit(root, level)


COMPANY_HIT_LIMIT = 20  # 任何关键词最多返回 20 家，防止 8 万字符落盘

def _company_hits(rows, keyword):
    """公司检索：简称/全称/编码/拼音首字母。

    三条规则（按优先级）：
    1. 子串命中优先——只要有任意记录子串命中，就只返回这些，绝不叠加兜底；
    2. 兜底仅在 0 子串命中时启用，要求输入字符共现比例 ≥ 0.6（避免凑字噪音）；
    3. 无条件截断到 COMPANY_HIT_LIMIT 家，截断时给出提示。
    返回 (命中记录列表, 提示字符串)。
    """
    kw = str(keyword or "").strip().lower()
    if not kw:
        return list(rows), ""
    fields = ("comName", "comFullName", "comId", "firstPinyin")
    rank_of = {"comName": 0, "comFullName": 1, "comId": 2, "firstPinyin": 3}

    # 单字母输入只按拼音首字母精确匹配：否则 "T" 会把 PaTica / DTHealth
    # 这类英文名按子串命中排在太平洋/太平前面，与「拼音首字母」语义不符。
    if len(kw) == 1 and kw.isalpha():
        hits = [c for c in rows if str(c.get("firstPinyin") or "").strip().lower() == kw]
        note = ""
        if len(hits) > COMPANY_HIT_LIMIT:
            note = "按拼音首字母匹配 %d 家，仅显示前 %d 家；请补充关键词缩小范围。" % (
                len(hits), COMPANY_HIT_LIMIT)
            hits = hits[:COMPANY_HIT_LIMIT]
        return hits, note

    def parts(c):
        return [str(c.get(k) or "") for k in fields]

    # 1) 子串命中；简称命中排最前，其次全称、编码、拼音。
    subs = []
    for idx, c in enumerate(rows):
        best_rank, best_cover = None, 0.0
        for i, p in enumerate(parts(c)):
            if kw in p.lower():
                rank = rank_of[fields[i]]
                cover = len(kw) / max(len(p), 1)  # 关键词占字段比例，越大越贴切
                if best_rank is None or rank < best_rank or (rank == best_rank and cover > best_cover):
                    best_rank, best_cover = rank, cover
        if best_rank is not None:
            subs.append((best_rank, best_cover, idx, c))
    if subs:
        # 简称命中永远排最前；同为全称命中时，优先简称与关键词重合多的，
        # 其次关键词在全称里出现越靠后（前缀越具体，如「中国太平洋财产保险」
        # 比「XX财产保险」更可能就是用户口语里说的那家），避免「财产」这类
        # 泛词把太平洋财险挤出前 20。
        def sub_key(x):
            rank, cover, idx, c = x
            if rank != 1:
                return (rank, -cover, idx)
            name = str(c.get("comName") or "").lower()
            full = str(c.get("comFullName") or "").lower()
            hit_chars = sum(1 for ch in set(kw) if ch in name)
            pos = full.find(kw)
            return (rank, -hit_chars, -pos, -cover, idx)
        subs.sort(key=sub_key)
        hits = [c for _, _, _, c in subs]
        note = ""
        if len(hits) > COMPANY_HIT_LIMIT:
            note = "精确匹配 %d 家，仅显示前 %d 家；请补充关键词缩小范围。" % (len(hits), COMPANY_HIT_LIMIT)
            hits = hits[:COMPANY_HIT_LIMIT]
        return hits, note

    # 2) 兜底：纯字母数字（编码/全拼）不凑字，避免 COM000073 拆成 C/O/M 全表命中。
    ascii_only = not any("\u4e00" <= ch <= "\u9fff" for ch in kw)
    if ascii_only:
        return [], "未找到匹配的公司；拼音仅支持单个首字母（如 T），不支持全拼（如 taiping），编码需精确匹配。"

    chars = {ch for ch in kw if not ch.isspace()}
    if not chars:
        return [], ""

    def longest_run(text, q):
        best = 0
        for i in range(len(q)):
            for j in range(len(text)):
                n = 0
                while i + n < len(q) and j + n < len(text) and q[i + n] == text[j + n]:
                    n += 1
                best = max(best, n)
        return best

    fuzzy = []
    for idx, c in enumerate(rows):
        ps = parts(c)
        blob = " ".join(ps).lower()
        hit = sum(1 for ch in chars if ch in blob)
        if hit / len(chars) < 0.6:
            continue
        # 连续命中长度做二级排序；简称命中数做三级排序：
        # 「中国人保」兜底时人保财险（简称含人保）应排在国寿财险前面。
        run = max((longest_run(p.lower(), kw) for p in ps), default=0)
        short_hit = sum(1 for ch in chars if ch in ps[0].lower())
        fuzzy.append((hit, run, short_hit, idx, c))
    if not fuzzy:
        return [], ""
    fuzzy.sort(key=lambda x: (-x[0], -x[1], -x[2], x[3]))
    hits = [c for _, _, _, _, c in fuzzy]
    note = "未精确匹配，以下为相近结果，请核对。"
    if len(hits) > COMPANY_HIT_LIMIT:
        hits = hits[:COMPANY_HIT_LIMIT]
        note += " 仅显示前 %d 家。" % COMPANY_HIT_LIMIT
    return hits, note

# raw_request 只读白名单：只放已经逆向并验证为查询类的接口路径。
# 想加新接口先在这里登记，避免 AI 误调 add/save/update/delete 等写接口。
READ_PATHS = {p.lower() for p in list({
    v[1] for v in ROUTES.values()
}) + [
    "/policy/host/pageFilter", "/policy/host/pageForView",
    "/noauth/upl/menu/homepage", "/noauth/upl/menu/product/search/recommend",
    "/noauth/net/product/detail", "/noauth/net/product/data",
    "/noauth/net/product/data/by/type",     "/noauth/net/product/data/info",
    "/noauth/gai/product/detail", "/noauth/gai/product/data",
    "/noauth/short/product/detail", "/noauth/short/product/data",
    "/noauth/short/product/data/by/type",
    "/noauth/medical/product/detail", "/noauth/medical/product/data",
    "/noauth/service/product/detail",
    "/crm/customer/label/page", "/crm/customer/pool/count",
    "/crm/starMap/getCustomerStatistics", "/crm/starMap/getInitialList",
    "/crm/starMap/chance/info/get", "/crm/family/pool/index/count",
    "/crm/family/pool/agent/info", "/agent/getAgentAuth",
    "/visitor/bind/checkBindMiniProgram", "/visitor/bind/getStatistics",
    "/api/company/getCompanyByType", "/api/report/getHostRiskCalFlag",
    "/api/report/getReportConfig", "/api/report/advice/getAdvice",
    "/v2/getReportModuleConfig", "/api/report/style/getList",
    "/noauth/region/list", "/noauth/nationality/list",
    "/noauth/studio/service/product/list", "/noauth/studio/service/product/detail/get",
    "/noauth/studio/main/get", "/noauth/studio/getCompany",
]}

def _assert_readonly(path):
    """底层的只读闸门：路径必须在白名单里，且不含写动词。"""
    import urllib.parse
    clean = urllib.parse.unquote(str(path or "")).strip().lower()
    if clean not in READ_PATHS:
        return {"error": "只读模式：该路径未登记为查询接口，拒绝调用。如需新增请先验证并加入白名单。"}
    if any(w in clean for w in _WRITE_WORDS) or clean in _BLOCKED_PATHS:
        return {"error": "只读模式：写操作接口已禁用。"}
    return None

def http_request(base, path, method, params, noauth=False):
    cred = _cred()
    if not noauth and not cred["token"]:
        return {"error": NO_CRED_ERROR}
    url = BASES[base] + (path if path.startswith("/") else "/" + path)
    headers = {"Content-Type": "application/json;charset=UTF-8",
               "tenantId": cred["tenantId"] if not noauth else DEFAULT_TENANT_ID,
               "User-Agent": "okhttp/4.9.3"}
    if not noauth:
        headers.update({"token": cred["token"], "userId": cred["userId"]})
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

# ---------- 浏览器登录对接（prepare_login 自己拉起 Edge 窗口，Agent 不要另开浏览器） ----------
STATUS_UNREACHABLE = "本地登录代理未运行，请先调用 prepare_login 拉起 Edge 登录窗口"
NO_CRED_ERROR = "未设置 KUAIBAO_TOKEN，也未检测到本地登录凭据。请先调用 prepare_login 拉起 Edge 登录窗口并完成登录，期间留在对话里持续等待，不要结束对话。"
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
            "message": "已自动拉起 Edge 登录窗口，请在弹出的 Edge 窗口里完成登录（不要用内置浏览器再打开 login_url）。登录后留在当前对话里持续等待，用 get_login_status 或 wait_for_login 确认结果；切勿结束对话，否则 Edge 窗口会被关闭导致登录失败。最后用 apply_login 验证。",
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
    result = call_tool("list_customers", {"pageNum": 1, "pageSize": 1}, _raw=True)
    if isinstance(result, dict) and "error" in result:
        return {"ok": False, "error": _scrub_text(str(result["error"]))[:500]}
    total = None
    if isinstance(result, dict):
        for container in (result, result.get("datas"), result.get("data")):
            if isinstance(container, dict) and "total" in container:
                total = container["total"]
                break
    return {"ok": True, "total": total, "userid_masked": _mask(cred.get("userId"))}

def _decode(result, overrides=None):
    """把内部英文键与数字码转成中文（失败时静默回退，不影响主流程）。"""
    try:
        import fields
        return fields.decode_tree(result, overrides)
    except Exception:
        return result


def _clear_credentials():
    """删除本地凭据文件并清空进程内缓存（环境变量里的 token 也一起清，避免假报成功）。"""
    global _CRED_CACHE, _CRED_CACHE_KEY
    try:
        os.remove(TOKEN_FILE)
        removed = True
    except OSError:
        removed = False
    for k in ("KUAIBAO_TOKEN", "KUAIBAO_USERID"):
        os.environ.pop(k, None)
    _CRED_CACHE, _CRED_CACHE_KEY = None, None
    return removed


def call_tool(name, arguments, _raw=False):
    """调用工具。_raw=True 仅内部使用（apply_login 读 total），跳过中文化。"""
    arguments = arguments or {}
    if name == "raw_request":
        base = str(arguments.get("base", "")).strip()
        path = str(arguments.get("path", "")).strip()
        method = str(arguments.get("method", "POST") or "POST").upper()
        if base not in BASES:
            return {"error": "base 必须是 pm/uoc/pv/ucs/mpls 之一"}
        if not path:
            return {"error": "缺少 path"}
        if method not in ("GET", "POST"):
            return {"error": "method 只支持 GET 或 POST"}
        guard = _assert_readonly(path)
        if guard:
            return guard
        result = http_request(base, path, method, arguments.get("params") or {})
        return result if _raw else _decode(result)
    if name == "reset_login":
        removed = _clear_credentials()
        return {"ok": True, "credential_removed": removed,
                "message": "本地凭据已清除（%s），请调用 prepare_login 重新登录。" %
                           ("已删除 token 文件" if removed else "无 token 文件或已删除")}
    if name == "prepare_login":
        if arguments.get("force"):
            _clear_credentials()
        return _prepare_login(arguments.get("port", 8765))
    if name == "get_login_status":
        return _status_result(_as_int(arguments.get("port", 8765), 8765))
    if name == "wait_for_login":
        return _wait_for_login(arguments.get("timeout", 120), arguments.get("port", 8765))
    if name == "apply_login":
        return _apply_login(arguments.get("port", 8765))
    if name == "get_product_categories":
        result = http_request("mpls", "/noauth/upl/menu/homepage", "POST",
                              {"tenantId": DEFAULT_TENANT_ID}, noauth=True)
        return result if _raw else _decode(result)
    if name == "search_products":
        menu_id = str(arguments.get("menuId") or "249").strip()
        menu_type = str(arguments.get("menuType") or "all").strip()
        keyword = str(arguments.get("keyword") or "").strip()
        body = {"pageNum": _as_int(arguments.get("pageNum"), 1),
                "pageSize": str(_as_int(arguments.get("pageSize"), 20)),
                "param": {"menuId": menu_id, "menuType": menu_type, "wechatAuth": "true"},
                "tenantId": DEFAULT_TENANT_ID}
        result = http_request("mpls", "/noauth/upl/menu/product/search/recommend", "POST",
                              body, noauth=True)
        if keyword and isinstance(result, dict):
            datas = result.get("datas")
            if isinstance(datas, dict) and isinstance(datas.get("list"), list):
                kw = keyword.lower()
                def _hit(item):
                    if not isinstance(item, dict):
                        return False
                    text = " ".join(str(item.get(k) or "") for k in
                                    ("productName", "shortProductName", "companyName",
                                     "marketLabels", "conditionLabels")).lower()
                    return kw in text
                datas["list"] = [x for x in datas["list"] if _hit(x)]
                datas["total"] = len(datas["list"])
        if _raw:
            return result
        try:
            import fields
            ov = dict(fields.PRODUCT_OVERRIDES)
        except Exception:
            ov = None
        return _decode(result, ov)
    if name == "get_product_detail":
        pid = str(arguments.get("productId") or "").strip()
        if not pid:
            return {"error": "缺少 productId"}
        # PRO 开头是计划书编号，真正的产品ID藏在详情链接里，先解析。
        if pid.upper().startswith("PRO"):
            resolved = ""
            for menu_id, menu_type in (("250", "plan"), ("249", "all")):
                sr = http_request("mpls", "/noauth/upl/menu/product/search/recommend", "POST",
                                  {"pageNum": 1, "pageSize": 500,
                                   "param": {"menuId": menu_id, "menuType": menu_type,
                                             "wechatAuth": "true"},
                                   "tenantId": DEFAULT_TENANT_ID}, noauth=True)
                items = ((sr.get("datas") or {}).get("list") or []) if isinstance(sr, dict) else []
                for x in items:
                    if str(x.get("planProductId") or x.get("productId") or "") == pid:
                        m = re.search(r"productId=([A-Za-z0-9]+)", str(x.get("productDetailLink") or ""))
                        if m:
                            resolved = m.group(1)
                            break
                if resolved:
                    break
            if resolved:
                pid = resolved
        prefix = pid.upper()
        if prefix.startswith("NETPRO"):
            channels = ("net",)
        elif prefix.startswith("SHORT"):
            channels = ("short",)
        elif prefix.startswith("MEDPRO"):
            channels = ("medical",)
        else:
            channels = ("net", "gai", "short", "medical", "service")
        body = {"productId": pid, "tenantId": DEFAULT_TENANT_ID}
        result = None
        for channel in channels:
            r = http_request("mpls", "/noauth/%s/product/detail" % channel, "POST", body, noauth=True)
            if isinstance(r, dict) and str(r.get("resp_code")) in ("0", "200") and r.get("datas"):
                result = r
                break
        if result is None:
            return {"error": "未找到该产品的详情（已尝试产品库对应接口）", "productId": pid}
        if _raw:
            return result
        try:
            import fields
            ov = dict(fields.PRODUCT_OVERRIDES)
        except Exception:
            ov = None
        return _decode(result, ov)
    if name == "get_product_data":
        pid = str(arguments.get("productId") or "").strip()
        if not pid:
            return {"error": "缺少 productId"}
        body = {"productId": pid, "tenantId": DEFAULT_TENANT_ID}
        channel = "short" if pid.upper().startswith("SHORT") else "net"
        result = http_request("mpls", "/noauth/%s/product/data/by/type" % channel, "POST", body, noauth=True)
        if not isinstance(result, dict) or str(result.get("resp_code")) not in ("0", "200"):
            result = http_request("mpls", "/noauth/%s/product/data" % channel, "POST", body, noauth=True)
        return result if _raw else _decode(result)
    if name in ("get_region_list", "get_nationality_list"):
        path = "/noauth/region/list" if name == "get_region_list" else "/noauth/nationality/list"
        result = http_request("ucs", path, "POST", {"tenantId": DEFAULT_TENANT_ID}, noauth=True)
        if name == "get_region_list" and not _raw and isinstance(result, dict) and isinstance(result.get("datas"), list):
            kw = str(arguments.get("keyword") or "").strip()
            pid = str(arguments.get("parentId") or "").strip()
            lv = _as_int(arguments.get("level"), 0)
            result = dict(result, datas=_region_nodes(result["datas"], kw, pid, lv))
        return result if _raw else _decode(result)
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
        # 本接口是统一订单口径：orderType/orderStatus/orderSource/policyStatus 用 uoc 字典；
        # inputSource 实测 10=平台自动、6=手动导入、5=手动录入，另见 8/0，9 暂无字典按未确认输出。
        try:
            import fields
            ov = dict(fields.UOC_OVERRIDES)
            ov["inputSource"] = fields.HOST_INPUT_SOURCE
        except Exception:
            ov = None
        return result if _raw else _decode(result, ov)
    if name not in ROUTES:
        return {"error": "未知工具: %s" % name}
    base, path = ROUTES[name]
    result = http_request(base, path, "POST", _body(name, arguments))
    if name == "get_company_list" and not _raw and isinstance(result, dict) and isinstance(result.get("datas"), list):
        kw = str(arguments.get("keyword") or "").strip()
        if kw:
            hits, note = _company_hits(result["datas"], kw)
            result = dict(result, datas=hits)
            if note:
                result["检索提示"] = note
    if name in MASK_TOOLS:
        import sensitive
        result = sensitive.scrub_policy(result)
    ov = None
    if name in ("get_family_policies", "get_family_policies_masked", "get_family_insured"):
        try:
            import fields
            ov = dict(fields.UOC_OVERRIDES)
            ov["inputSource"] = fields.HOST_INPUT_SOURCE
        except Exception:
            ov = None
    if isinstance(result, dict) and "resp_code" in result:
        code = str(result.get("resp_code"))
        if code not in ("0", "200"):
            return {"error": "业务错误 %s: %s" % (code, result.get("resp_msg", "")),
                    "raw": result if _raw else _decode(result, ov)}
    return result if _raw else _decode(result, ov)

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
