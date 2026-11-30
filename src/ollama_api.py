# -*- coding: utf-8 -*-
"""
OllamaClient —— AI 模块（v4.1 契约对齐版）
模型：qwen2.5:7b-instruct    接口：/api/chat（流式 + 自动重试）
extract_fields 输出：{"fields": {...}, "diseases": {...}, "unrecognized": [...]}
"""
import json
import re
import time
import urllib.request
from dataclasses import dataclass
from typing import Optional, Callable, Any, List, Tuple


@dataclass
class AIResponse:
    success: bool
    data: Optional[Any] = None
    error_message: str = ""
    tokens_used: int = 0
    duration_seconds: float = 0.0


class OllamaClient:
    def __init__(self, base_url="http://localhost:11434",
                 model_name="qwen2.5:7b-instruct",
                 timeout=300, max_retries=2):
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.timeout = timeout
        self.max_retries = max_retries

    # ---------- 连接探测 ----------
    def test_connection(self) -> Tuple[bool, str]:
        url = f"{self.base_url}/api/tags"
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status != 200:
                    return False, f"服务响应异常，状态码: {resp.status}"
                data = json.loads(resp.read().decode("utf-8"))
                names = [m.get("name", "") for m in data.get("models", [])]
                if any("qwen2.5" in n.lower() for n in names):
                    return True, "Ollama服务正常，qwen2.5:7b-instruct 已就绪"
                return False, ("Ollama服务正常，但未找到 qwen2.5:7b-instruct，"
                               "请先执行 ollama pull qwen2.5:7b-instruct")
        except Exception as e:
            return False, f"无法连接Ollama服务，请确认服务已启动: {e}"

    # ---------- 工具 ----------
    @staticmethod
    def _clean_json_string(raw: str) -> str:
        try:
            json.loads(raw)
            return raw
        except json.JSONDecodeError:
            pass
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        return m.group(0) if m else raw

    # ---------- 流式请求（/api/chat + 自动重试） ----------
    def _stream_request(self, request_body: dict, on_progress: Optional[Callable] = None,
                        stage_message: str = "AI正在思考...") -> str:
        url = f"{self.base_url}/api/chat"
        body = json.dumps(request_body).encode("utf-8")
        last_error = None
        for attempt in range(self.max_retries + 1):
            full = ""
            try:
                req = urllib.request.Request(url, data=body, method="POST")
                req.add_header("Content-Type", "application/json")
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    chunks = 0
                    for line in resp:
                        if not line:
                            continue
                        obj = json.loads(line.decode("utf-8"))
                        content = obj.get("message", {}).get("content", "")
                        full += content
                        chunks += 1
                        if on_progress and chunks % 5 == 0:
                            on_progress(min(30 + chunks // 10, 80), stage_message)
                        if obj.get("done", False):
                            break
                return full
            except Exception as e:
                last_error = e
                if attempt < self.max_retries:
                    if on_progress:
                        on_progress(30, f"网络波动，第 {attempt + 1}/{self.max_retries} 次重试...")
                    time.sleep(2 ** attempt)  # 1s, 2s, 4s ...
                    continue
        raise last_error

    # ---------- 字段提取（v4.1 契约） ----------
    def _build_extract_prompt(self, fields_hint=None) -> str:
        if fields_hint:
            lines = []
            for f in fields_hint:
                key = f.get("field_key", "")
                label = f.get("label_cn", "")
                opts = f.get("options") or {}
                multi = f.get("multi", False)
                if opts:
                    pairs = ", ".join(f"{k}={v}" for k, v in opts.items())
                    lines.append(f'  "{key}"（{label}，值只能是：{pairs}）')
                else:
                    lines.append(f'  "{key}"（{label}，{"返回数组" if multi else "返回单值"}）')
            block = "\n".join(lines)
            mode = "严格按下面字段清单提取，key 用英文 field_key，枚举值用给定的 key："
        else:
            block = ""
            mode = "文档里出现什么就提取什么，用英文或拼音作 key："

        return f"""你是医疗档案信息提取助手。只输出一个合法 JSON 对象，不要 Markdown 标记，不要解释文字。
{mode}
{block}

输出结构（三个顶层 key 缺一不可）：
{{
  "fields": {{ "<field_key>": "<值或数组>" }},
  "diseases": {{ "<病症key>": "阴性/阳性/通过" }},
  "unrecognized": ["文档里有但字段清单没有的内容"]
}}

规则：
1. 枚举字段的值必须是上面给定的 key（如 wst_0、icd_R05），禁止输出中文标签。
2. 多选题返回数组，单选题返回单值；没有的信息填空字符串或空数组，绝不编造。
3. 无法归入任何字段的内容放进 unrecognized。"""

    def extract_fields(self, document_text: str, on_progress: Optional[Callable] = None,
                       fields_hint: Optional[list] = None) -> AIResponse:
        t0 = time.time()
        if on_progress:
            on_progress(10, "正在组装提取指令...")
        body = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": self._build_extract_prompt(fields_hint)},
                {"role": "user", "content": document_text},
            ],
            "stream": True,
            "options": {"temperature": 0.1, "num_predict": 2048},
        }
        try:
            if on_progress:
                on_progress(20, "发送文档给AI分析...")
            raw = self._stream_request(body, on_progress, "AI正在识别字段...")
            if on_progress:
                on_progress(90, "正在清洗和解析数据...")
            parsed = json.loads(self._clean_json_string(raw))
            valid = {f.get("field_key") for f in (fields_hint or [])}
            fields = parsed.get("fields", {})
            if valid:
                fields = {k: v for k, v in fields.items() if k in valid}
            data = {
                "fields": fields,
                "diseases": parsed.get("diseases", {}),
                "unrecognized": parsed.get("unrecognized", []),
            }
            if on_progress:
                on_progress(100, "字段提取完成")
            return AIResponse(True, data=data, duration_seconds=time.time() - t0)
        except json.JSONDecodeError:
            return AIResponse(False, error_message="AI返回格式异常，不是合法JSON",
                              duration_seconds=time.time() - t0)
        except Exception as e:
            return AIResponse(False, error_message=str(e), duration_seconds=time.time() - t0)

    # ---------- 纠错 ----------
    def correct_errors(self, corrupted_text: str, reference_texts: List[str],
                       on_progress: Optional[Callable] = None) -> AIResponse:
        t0 = time.time()
        refs = "\n---\n".join(reference_texts) if reference_texts else "无参考文本"
        system_prompt = (
            "你是DNA解码医疗文本纠错专家。只输出一个合法JSON对象，不要Markdown标记。"
            '结构：{"corrected_text":"修复后的完整文本",'
            '"corrections":[{"position":12,"original":"错字","corrected":"对字","reason":"原因"}],'
            '"confidence":0.95}'
            "原则：优先参考已知正确文本；不确定字符保留原文并标注；"
            "损坏严重无法修复时 confidence<0.5 并保留原文。"
        )
        body = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"【损坏文本】\n{corrupted_text}\n\n【参考文本】\n{refs}"},
            ],
            "stream": True,
            "options": {"temperature": 0.1, "num_predict": 2048},
        }
        try:
            if on_progress:
                on_progress(20, "发送数据给AI进行纠错对比...")
            raw = self._stream_request(body, on_progress, "AI正在进行纠错推理...")
            if on_progress:
                on_progress(90, "正在清洗和解析数据...")
            data = json.loads(self._clean_json_string(raw))
            if on_progress:
                on_progress(100, "纠错完成")
            return AIResponse(True, data=data, duration_seconds=time.time() - t0)
        except Exception as e:
            return AIResponse(False, error_message=str(e), duration_seconds=time.time() - t0)

    # ---------- 通用对话 ----------
    def chat(self, prompt: str, system_prompt: Optional[str] = None,
             temperature: float = 0.7) -> AIResponse:
        t0 = time.time()
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        body = {
            "model": self.model_name,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        }
        url = f"{self.base_url}/api/chat"
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST")
            req.add_header("Content-Type", "application/json")
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
            text = obj.get("message", {}).get("content", "")
            return AIResponse(True, data=text, duration_seconds=time.time() - t0)
        except Exception as e:
            return AIResponse(False, error_message=str(e), duration_seconds=time.time() - t0)
