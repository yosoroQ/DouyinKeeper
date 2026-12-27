#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抖音 IM get_by_conversation 响应的最小 protobuf 解析器（读消息时间/内容/消息ID）。"""
import json


def varint(b, i):
    shift = 0
    val = 0
    while True:
        x = b[i]
        i += 1
        val |= (x & 0x7F) << shift
        if not (x & 0x80):
            return val, i
        shift += 7
        if shift > 70:
            raise ValueError("varint too long")


def parse(buf):
    """把 protobuf 二进制解析成 [(field_no, wire_type, value), ...]。"""
    out = []
    i, n = 0, len(buf)
    while i < n:
        tag, i = varint(buf, i)
        f, w = tag >> 3, tag & 7
        if w == 0:
            v, i = varint(buf, i)
            out.append((f, 0, v))
        elif w == 2:
            l, i = varint(buf, i)
            if i + l > n:
                raise ValueError("truncated")
            out.append((f, 2, buf[i:i + l]))
            i += l
        elif w == 5:
            out.append((f, 5, buf[i:i + 4]))
            i += 4
        elif w == 1:
            out.append((f, 1, buf[i:i + 8]))
            i += 8
        else:
            raise ValueError("bad wire type")
    return out


def parse_messages(body):
    """解析 get_by_conversation 响应，返回 [{'msg_id','ts','content',...}, ...]。

    - ts: 消息时间（毫秒时间戳），即界面“周一/昨天/12-20”背后的精确时间
    - content: 分享的 JSON 内容（含 itemId / content_title / 或 aweme_info）
    """
    try:
        top = parse(body)
    except Exception:
        return []
    f6 = [v for f, w, v in top if f == 6]
    if not f6:
        return []
    try:
        f301 = [v for f, w, v in parse(f6[0]) if f == 301]
    except Exception:
        return []
    if not f301:
        return []
    out = []
    for f, w, v in parse(f301[0]):
        if f != 1 or w != 2:
            continue
        try:
            fields = parse(v)
        except Exception:
            continue
        m = {}
        for ff, ww, vv in fields:
            if ff == 3 and ww == 0:
                m["msg_id"] = vv
            elif ff == 10 and ww == 0:
                m["ts"] = vv
            elif ff == 14 and ww == 2:
                m["sec_uid"] = vv.decode("utf-8", "ignore")
            elif ff == 8 and ww == 2:
                try:
                    m["content"] = json.loads(vv.decode("utf-8", "ignore"))
                except Exception:
                    pass
        out.append(m)
    return out
