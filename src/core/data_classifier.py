# -*- coding: utf-8 -*-
"""
数据分类（v4.1 契约版）
把 AI 返回的 {"fields": {...}, "diseases": {...}, "unrecognized": [...]}
整理成表单可直接使用的平铺字典 {field_key: 值}。

v4.1 变化：
- 主路径不再做"三层中文拍平"（物理存储/反复存储/病症记录 已废弃）
- key 直接使用英文 field_key，与数据库字段字典天然对齐
- 支持传入 fields_hint 做越界过滤和单值/数组校正
"""

# 旧版别名表：仅作历史数据兼容保留，v4.1 主路径不再使用
AI_FIELD_ALIASES = {
    "父亲电话": "父亲联系电话",
    "母亲电话": "母亲联系电话",
    "Apgar(1min)": "Apgar_1分钟",
    "Apgar(5min)": "Apgar_5分钟",
}

# 旧版三层结构顶层 key（识别旧数据用）
_LEGACY_LAYERS = ("物理存储", "反复存储", "病症记录")


def normalize_extraction(data, fields_hint=None) -> dict:
    """把 AI 的返回结果整理成 {field_key: 值} 平铺字典。

    参数:
        data: AI 返回的 dict（新契约三 key 结构，或旧三层结构兼容）
        fields_hint: 可选，UI 传入的字段清单
            [{"field_key": "...", "multi": True/False}, ...]

    返回:
        {field_key: 值} —— 单选为单值，多选(list)保留数组
    """
    if not isinstance(data, dict):
        return {}

    # ---------- 新契约主路径：fields 已经是 field_key -> 值 ----------
    fields = data.get("fields")
    if isinstance(fields, dict):
        return _apply_hint(fields, fields_hint)

    # ---------- 旧三层结构兼容（历史数据 / 旧版 AI 输出） ----------
    flat = {}
    physical = data.get("物理存储") or {}
    if isinstance(physical, dict):
        for key, value in physical.items():
            flat[AI_FIELD_ALIASES.get(key, key)] = value
    repeated = data.get("反复存储") or []
    if isinstance(repeated, list) and repeated and isinstance(repeated[0], dict):
        for key, value in repeated[0].items():
            flat.setdefault(AI_FIELD_ALIASES.get(key, key), value)
    diseases = data.get("病症记录") or {}
    if isinstance(diseases, dict):
        for key, value in diseases.items():
            flat[AI_FIELD_ALIASES.get(key, key)] = value
    for key, value in data.items():
        if key not in _LEGACY_LAYERS:
            flat.setdefault(AI_FIELD_ALIASES.get(key, key), value)
    return flat


def _apply_hint(fields: dict, fields_hint) -> dict:
    """按字段清单做越界过滤 + 单值/数组校正。无清单时原样返回。"""
    if not fields_hint:
        return dict(fields)

    hint_map = {}
    for f in fields_hint:
        if isinstance(f, dict) and f.get("field_key"):
            hint_map[f["field_key"]] = f

    result = {}
    for key, value in fields.items():
        if key not in hint_map:
            continue  # 字段清单之外的 key 直接丢弃
        hint = hint_map[key]
        multi = bool(hint.get("multi", False))
        if multi:
            # 多选：保证是 list；AI 给了单值就包一层
            if isinstance(value, list):
                result[key] = value
            elif value in ("", None):
                result[key] = []
            else:
                result[key] = [value]
        else:
            # 单选：保证是单值；AI 给了数组就取第一个
            if isinstance(value, list):
                result[key] = value[0] if value else ""
            else:
                result[key] = value
    return result


def get_unrecognized(data) -> list:
    """取出 AI 标记的'无法归入任何字段'内容，供界面提示用户补充。"""
    if isinstance(data, dict):
        u = data.get("unrecognized")
        if isinstance(u, list):
            return u
    return []


def get_diseases(data) -> dict:
    """取出病症检查结果 {病症key: 阴性/阳性/通过}。"""
    if isinstance(data, dict):
        d = data.get("diseases")
        if isinstance(d, dict):
            return d
    return {}
