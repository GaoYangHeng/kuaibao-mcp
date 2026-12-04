#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""敏感字段脱敏工具。明文只在内存中，绝不打印/返回。"""
import re

def mask(v, keep=3):
    """身份证/手机号脱敏：保留首尾各 keep 位，中间全掩码。"""
    s = "" if v is None else str(v)
    if not s:
        return "(空)"
    if len(s) <= keep * 2:
        return "*" * len(s)
    return s[:keep] + "*" * (len(s) - keep * 2) + s[-keep:]

PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
IDCARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")

def _mask_phone(m): return mask(m.group(0), 3)
def _mask_id(m): return mask(m.group(0), 3)

def scrub(obj):
    """递归把 dict/list/str 里的完整手机号和身份证号替换成掩码。"""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [scrub(v) for v in obj]
    if isinstance(obj, str):
        s = IDCARD.sub(_mask_id, obj)
        return PHONE.sub(_mask_phone, s)
    return obj

NAME_FIELDS = {"insurer", "insured", "customerName", "nickName", "userName", "realName", "name"}
ID_FIELDS = {"insurerCardNo", "insuredCardNo", "certificatesNum", "idCard", "cardNo"}
PHONE_FIELDS = {"insurerPhone", "insuredPhone", "phoneNumber", "phone", "mobile"}

# 对账用内部单号，不是个人敏感信息，脱敏后会无法与保险公司核对。
KEEP_FIELDS = {"printNo", "policyNo", "orderId", "打印号", "保单号", "订单号"}

_SEP = re.compile(r"([,，;；])")
def _mask_each(value, fn):
    """逗号拼接的多人字段逐项脱敏，避免合并成一整串星号。"""
    parts = _SEP.split(value)
    return "".join(p if _SEP.fullmatch(p) else fn(p) for p in parts)

def scrub_policy(obj):
    """保单明细定向脱敏：姓名/证件号/手机号。明文不出进程。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in KEEP_FIELDS:
                out[k] = v
            elif k in NAME_FIELDS and isinstance(v, str) and v:
                out[k] = _mask_each(v, lambda s: s[0] + "*" * (len(s) - 1) if len(s) > 1 else "*")
            elif k in ID_FIELDS and isinstance(v, str) and v:
                out[k] = _mask_each(v, lambda s: mask(s, 3))
            elif k in PHONE_FIELDS and isinstance(v, str) and v:
                out[k] = _mask_each(v, lambda s: mask(s, 3))
            else:
                out[k] = scrub_policy(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [scrub_policy(v) for v in obj]
    return scrub(obj)  # 兜底：文本里残留的完整号码也盖掉

def find_sensitive(obj, path=""):
    """只返回命中字段的路径与长度，不返回明文。"""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in KEEP_FIELDS:  # 打印号/保单号末 11 位常误命中手机号正则
                continue
            out += find_sensitive(v, path + "." + k)
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj[:20]):
            out += find_sensitive(v, path + "[%d]" % i)
    elif isinstance(obj, str):
        n_id = len(IDCARD.findall(obj)); n_ph = len(PHONE.findall(obj))
        if n_id or n_ph:
            out.append({"path": path, "idcard_count": n_id, "phone_count": n_ph, "len": len(obj)})
    return out
