"""DeepSeek（OpenAI 兼容）客户端：实时 / 录制 / 回放 / 关闭 四种模式。

- live：实时调用模型。
- record：实时调用并把回复存进 demo/cassettes/（同一请求已录过就直接用录好的，保证演示逐字不变）。
- replay：只读 demo/cassettes/，**不联网**。现场演示用这个，断网也能跑。
- off：不调用模型，只显示团队 Agent 的模板回答（与团队约定的 MOCK_MODE=1 相同）。

本项目里模型只做一件可选的事：给团队 Agent 已经算好的结果写一段说明（见 agent/explain.py）。
拦不拦、几分、什么等级都由团队代码决定，与模型无关。

录制文件按“请求内容”的哈希命名：同样的提示词 + 同样的报告摘要，才会命中同一份录制（与模型名无关，
队友把模型名写成 deepseek-chat 也能回放）。没命中、没密钥或网络不通时抛 ModelUnavailable，界面改显示团队模板。
密钥只从环境变量 / 本机 .env 读取，不写进录制文件、日志和决策链。

环境变量同时认团队起步包的写法：LLM_API_KEY、LLM_BASE_URL、LLM_MODEL、MOCK_MODE。
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"
DEFAULT_MODE = "replay"
DEFAULT_CASSETTES = ROOT / "demo" / "cassettes"
MODES = ("live", "record", "replay", "off")
MODE_NAMES = {"live": "实时调用", "record": "实时调用并录制", "replay": "回放录制（不联网）", "off": "关闭模型（只用团队模板）"}


class ModelUnavailable(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def load_dotenv(path: Path | str = ROOT / ".env") -> None:
    """读取本机 .env（不覆盖已有环境变量）。只认 KEY=VALUE 行。"""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str) -> str:
    return (os.environ.get(name) or "").strip() or default


class LLMClient:
    def __init__(self, mode: str | None = None, cassette_dir: Path | str | None = None, timeout: int = 25):
        self.base_url = _env("PREMAP_MODEL_BASE_URL", _env("LLM_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        self.model = _env("PREMAP_MODEL_NAME", _env("LLM_MODEL", DEFAULT_MODEL))
        self._api_key = _env("PREMAP_MODEL_API_KEY", _env("LLM_API_KEY", ""))
        self.thinking = _env("PREMAP_MODEL_THINKING", "disabled")
        mock = _env("MOCK_MODE", "")
        default_mode = {"1": "off", "0": "live"}.get(mock, DEFAULT_MODE)
        mode = (mode or _env("PREMAP_MODEL_MODE", default_mode)).lower()
        self.mode = mode if mode in MODES else DEFAULT_MODE
        self.cassette_dir = Path(cassette_dir or _env("PREMAP_CASSETTE_DIR", str(DEFAULT_CASSETTES)))
        self.timeout = timeout
        self.used: set[str] = set()     # 本次用到的录制编号（清理过时录制用）

    # ---------------------------------------------------------------- 状态（界面展示用，不含密钥）
    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    @property
    def key_configured(self) -> bool:
        return bool(self._api_key)

    def cassette_count(self) -> int:
        return len(list(self.cassette_dir.glob("*.json"))) if self.cassette_dir.exists() else 0

    def status(self) -> dict:
        return {"mode": self.mode, "mode_name": MODE_NAMES[self.mode], "model": self.model,
                "key_configured": self.key_configured, "cassettes": self.cassette_count()}

    # ---------------------------------------------------------------- 录制键
    @staticmethod
    def cassette_key(payload: dict) -> str:
        stable = {"tools": sorted(t["function"]["name"] for t in payload.get("tools") or []),
                  "messages": [{"role": m.get("role"), "content": m.get("content") or ""} for m in payload["messages"]]}
        return hashlib.sha256(json.dumps(stable, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()

    def _payload(self, messages: list[dict], tools: list[dict] | None, temperature: float, max_tokens: int) -> dict:
        payload = {"model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        if self.thinking == "disabled":
            payload["thinking"] = {"type": "disabled"}
        return payload

    # ---------------------------------------------------------------- 调用
    def chat(self, messages: list[dict], tools: list[dict] | None = None, temperature: float = 0,
             max_tokens: int = 600) -> dict:
        """返回 {"content", "tool_calls":[{"id","name","arguments"}], "model", "usage", "ms", "source", "key"}。
        source：live（实时）/ cassette（来自录制）。"""
        if self.mode == "off":
            raise ModelUnavailable("model_off", "模型已关闭")
        payload = self._payload(messages, tools, temperature, max_tokens)
        key = self.cassette_key(payload)
        self.used.add(key)
        path = self.cassette_dir / f"{key}.json"
        if self.mode in ("replay", "record") and path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            result = dict(saved["response"])
            result.update({"ms": 0, "source": "cassette", "key": key[:12]})
            return result
        if self.mode == "replay":
            raise ModelUnavailable("cassette_miss", "回放模式下没有这句话的录制")
        if not self._api_key:
            raise ModelUnavailable("no_key", "没有配置模型密钥（PREMAP_MODEL_API_KEY）")
        started = time.monotonic()
        data, last_error = None, None
        for attempt in range(2):  # 超时或 5xx 自动重试一次
            try:
                data = self._post(payload)
                break
            except ModelUnavailable as error:
                last_error = error
                if error.code not in ("timeout", "unavailable") or attempt == 1:
                    raise
                time.sleep(0.5)
        if data is None:
            raise last_error  # type: ignore[misc]
        result = self._parse(data)
        result["ms"] = int((time.monotonic() - started) * 1000)
        if self.mode == "record":
            self.cassette_dir.mkdir(parents=True, exist_ok=True)
            record = {"key": key, "recorded_at": datetime.now().isoformat(timespec="seconds"),
                      "request": {"model": payload["model"], "tools": sorted(t["function"]["name"] for t in tools or []),
                                  "messages": [{"role": m["role"], "content": m.get("content") or ""} for m in messages]},
                      "response": result}
            path.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        result.update({"source": "live", "key": key[:12]})
        return result

    def _post(self, payload: dict) -> dict:
        request = urllib.request.Request(self.base_url + "/chat/completions",
                                         data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                         headers={"Content-Type": "application/json",
                                                  "Authorization": "Bearer " + self._api_key}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read(2_000_000)
        except urllib.error.HTTPError as error:
            if error.code == 429:
                raise ModelUnavailable("rate_limited", "模型服务繁忙")
            if error.code >= 500:
                raise ModelUnavailable("unavailable", "模型服务暂时不可用")
            raise ModelUnavailable("rejected", f"模型服务拒绝了请求（HTTP {error.code}）")
        except (socket.timeout, TimeoutError):
            raise ModelUnavailable("timeout", "模型响应超时")
        except urllib.error.URLError as error:
            if isinstance(getattr(error, "reason", None), (socket.timeout, TimeoutError)):
                raise ModelUnavailable("timeout", "模型响应超时")
            raise ModelUnavailable("unavailable", "连不上模型服务（可能断网）")
        try:
            return json.loads(body.decode("utf-8"))
        except ValueError:
            raise ModelUnavailable("bad_response", "模型返回了无法解析的内容")

    def _parse(self, data: dict) -> dict:
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise ModelUnavailable("bad_response", "模型返回格式异常")
        calls = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            if function.get("name"):
                calls.append({"id": call.get("id") or f"call_{len(calls)}", "name": function["name"],
                              "arguments": function.get("arguments") or "{}"})
        usage = data.get("usage") or {}
        return {"content": message.get("content") or "", "tool_calls": calls, "model": data.get("model", self.model),
                "usage": {"prompt": usage.get("prompt_tokens", 0), "completion": usage.get("completion_tokens", 0)}}
