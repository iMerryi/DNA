# -*- coding: utf-8 -*-
"""
AI 模块自测脚本（v4.1 契约版）
用法：python src/test_run.py
前提：本机 Ollama 已启动，且已 pull qwen2.5:7b-instruct

验证内容：
  1. Ollama 服务连接
  2. extract_fields 输出符合契约 §5.2：{"fields": {...}, "diseases": {...}, "unrecognized": [...]}
  3. 传 fields_hint 后，输出的 key 不越界、枚举值用 option_key（不是中文标签）
  4. correct_errors 纠错功能
  5. chat 通用对话
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/src")

from ollama_api import OllamaClient  # noqa: E402

# 模拟 UI 从 data_store.get_form_schema() 取到的字段清单
# （联调时换成真实 16 空清单，这里用几个代表性字段先验证通路）
SAMPLE_FIELDS_HINT = [
    {"field_key": "smoking_history", "label_cn": "吸烟史", "type": "enum", "multi": False,
     "options": {"wst_0": "不吸烟", "wst_1": "已戒烟", "wst_2": "吸烟"}},
    {"field_key": "drinking_history", "label_cn": "饮酒史", "type": "enum", "multi": False,
     "options": {"wst_0": "不饮酒", "wst_1": "偶尔饮酒", "wst_2": "经常饮酒"}},
    {"field_key": "chief_complaint", "label_cn": "症状表现", "type": "enum", "multi": True,
     "options": {"icd_R05": "咳嗽", "icd_R51": "头痛", "icd_R50": "发热"}},
    {"field_key": "family_notes", "label_cn": "家族史备注", "type": "text", "multi": False},
]

SAMPLE_DOCUMENT = """患者张三，男，58岁。
吸烟约30年，目前仍每天一包。
有头痛和咳嗽症状，偶有发热。
父亲因胃癌去世，母亲健在。
今日血压140/90mmHg。"""

PASS_COUNT = 0
FAIL_COUNT = 0


def report(name: str, ok: bool, detail: str = ""):
    global PASS_COUNT, FAIL_COUNT
    mark = "✓ 通过" if ok else "✗ 失败"
    print(f"  [{mark}] {name}" + (f"  —— {detail}" if detail else ""))
    if ok:
        PASS_COUNT += 1
    else:
        FAIL_COUNT += 1


def on_progress(percent: int, message: str):
    print(f"    进度 {percent}%  {message}")


def main():
    client = OllamaClient()
    print("=" * 60)
    print("AI 模块自测（v4.1 契约版）")
    print("=" * 60)

    # ---------- 1. 连接 ----------
    print("\n【1】测试 Ollama 连接")
    ok, msg = client.test_connection()
    report("连接 Ollama 服务", ok, msg)
    if not ok:
        print("\n⚠ 服务未就绪，后续测试跳过。请先启动 Ollama 并执行:")
        print("    ollama pull qwen2.5:7b-instruct")
        _summary()
        return

    # ---------- 2. 字段提取（带 fields_hint） ----------
    print("\n【2】字段提取（带 fields_hint，验证契约 §5.2）")
    resp = client.extract_fields(SAMPLE_DOCUMENT, on_progress,
                                 fields_hint=SAMPLE_FIELDS_HINT)
    report("extract_fields 调用成功", resp.success, resp.error_message)
    if not resp.success:
        _summary()
        return
    d = resp.data
    report("输出包含三个顶层 key (fields/diseases/unrecognized)",
           isinstance(d, dict) and set(d.keys()) == {"fields", "diseases", "unrecognized"},
           f"实际: {sorted(d.keys()) if isinstance(d, dict) else type(d)}")

    valid_keys = {f["field_key"] for f in SAMPLE_FIELDS_HINT}
    fields = d.get("fields", {})
    bad_keys = [k for k in fields if k not in valid_keys]
    report("fields 的 key 全部在字段清单内（不越界）", not bad_keys,
           f"越界: {bad_keys}" if bad_keys else f"keys: {sorted(fields.keys())}")

    enum_map = {f["field_key"]: (f.get("options") or {})
                for f in SAMPLE_FIELDS_HINT if f.get("options")}
    bad_values = []
    for k, v in fields.items():
        opts = enum_map.get(k)
        if opts:
            values = v if isinstance(v, list) else [v]
            for item in values:
                if item not in opts:
                    bad_values.append(f"{k}={item}")
    report("枚举字段的值均为 option_key（不是中文标签）", not bad_values,
           f"异常值: {bad_values}" if bad_values else "")

    print(f"\n    AI 提取结果: {d}")
    print(f"    耗时: {resp.duration_seconds:.1f}s")

    # ---------- 3. 分类器消费验证 ----------
    print("\n【3】验证 data_classifier 能消费 AI 输出")
    try:
        from data_classifier import normalize_extraction
        flat = normalize_extraction(d, fields_hint=SAMPLE_FIELDS_HINT)
        report("normalize_extraction 返回平铺字典", isinstance(flat, dict))
        report("平铺结果与 fields_hint 对齐（无越界 key）",
               all(k in valid_keys for k in flat.keys()))
        single_hint = {f["field_key"]: f for f in SAMPLE_FIELDS_HINT}
        shape_ok = True
        for k, v in flat.items():
            multi = bool(single_hint[k].get("multi", False))
            if multi and not isinstance(v, list):
                shape_ok = False
            if not multi and isinstance(v, list):
                shape_ok = False
        report("单选为单值 / 多选为数组（形状正确）", shape_ok)
        print(f"    平铺结果: {flat}")
    except Exception as e:
        report("data_classifier 消费验证", False, str(e))

    # ---------- 4. 纠错 ----------
    print("\n【4】DNA 文本纠错")
    resp2 = client.correct_errors(
        "患者张三，男，5B岁。有头痛和咳嗽症状。",
        ["患者张三，男，58岁。有头痛和咳嗽症状。"],
        on_progress)
    report("correct_errors 调用成功", resp2.success, resp2.error_message)
    if resp2.success:
        corrected = resp2.data.get("corrected_text", "") if isinstance(resp2.data, dict) else ""
        report("纠错结果包含修正后文本", bool(corrected))

    # ---------- 5. 通用对话 ----------
    print("\n【5】通用对话 chat()")
    resp3 = client.chat("请用一句话回答：什么是高血压？")
    report("chat 调用成功", resp3.success, resp3.error_message)
    if resp3.success:
        print(f"    AI 回复: {resp3.data}")

    _summary()


def _summary():
    print("\n" + "=" * 60)
    print(f"自测完成：通过 {PASS_COUNT} 项，失败 {FAIL_COUNT} 项")
    if FAIL_COUNT == 0:
        print("✅ AI 模块输出符合 v4.1 契约，可接入前端联调")
    else:
        print("❌ 存在失败项，请把上面的输出截图发群里排查")
    print("=" * 60)


if __name__ == "__main__":
    main()
