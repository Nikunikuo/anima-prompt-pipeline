"""チャットモデル用のチャット + 翻訳クライアント。

既定では Grok Build CLI を `grok -p` でヘッドレス実行する。
`ANIMA_CHAT_PROVIDER=llama_cpp` にすると、従来どおりローカル llama-server の
OpenAI 互換 /v1/chat/completions エンドポイントを使う。
"""
from __future__ import annotations
import os
import shutil
import subprocess
import tempfile
from typing import Any

import requests

import config


class ChatConfigurationError(RuntimeError):
    """チャットモデルの設定が足りないときの短いエラー。"""


class ChatClient:
    _GROK_CLI_PROVIDERS = {"grok_cli", "grok", "grok_build", "cli"}
    _XAI_API_PROVIDERS = {"xai", "xai_api", "xai_responses"}

    def __init__(self, base_url: str = config.CHAT_URL,
                 timeout: int = config.CHAT_TIMEOUT):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.provider = getattr(config, "CHAT_PROVIDER", "grok_cli").strip().lower()
        self.model = getattr(config, "CHAT_MODEL", "").strip()
        self.api_key_env = getattr(config, "CHAT_API_KEY_ENV", "XAI_API_KEY")
        self.api_key = os.getenv(self.api_key_env, "").strip()
        self.store_responses = getattr(config, "CHAT_STORE_RESPONSES", False)
        self.grok_command = getattr(config, "GROK_COMMAND", "grok")
        self.grok_cwd = getattr(config, "GROK_CWD", "/tmp")

    def _url(self, path: str) -> str:
        path = path.lstrip("/")
        if self.base.endswith("/v1"):
            return f"{self.base}/{path}"
        return f"{self.base}/v1/{path}"

    def chat(self, messages: list[dict], response_format: dict | None = None,
             grammar: str | None = None,
             temperature: float = config.GEN_TEMPERATURE,
             max_tokens: int = config.GEN_MAX_TOKENS,
             top_p: float = 0.95, top_k: int = 64) -> str:
        if self.provider in self._GROK_CLI_PROVIDERS:
            return self._grok_cli_chat(messages=messages)
        if self.provider in self._XAI_API_PROVIDERS:
            return self._xai_responses_chat(
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                top_p=top_p,
            )
        return self._chat_completions(
            messages=messages,
            response_format=response_format,
            grammar=grammar,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=top_p,
            top_k=top_k,
        )

    def _grok_cli_chat(self, messages: list[dict]) -> str:
        command = shutil.which(self.grok_command)
        if command is None:
            raise ChatConfigurationError(
                f"Grok Build CLI が見つかりません: {self.grok_command}\n"
                "https://x.ai/cli の手順でインストールするか、"
                "ANIMA_GROK_COMMAND に実行ファイル名を指定してください。"
            )

        prompt = _messages_to_prompt(messages)
        tmp_name = ""
        try:
            if self.grok_cwd:
                os.makedirs(self.grok_cwd, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", suffix=".txt", delete=False
            ) as f:
                f.write(prompt)
                tmp_name = f.name

            args = [
                command,
                "--no-auto-update",
                "--no-alt-screen",
                "--no-plan",
                "--no-subagents",
                "--disable-web-search",
                "--verbatim",
                "--output-format", "plain",
                "--system-prompt-override",
                "You are a text-only transformation engine. Do not inspect "
                "files, run commands, browse the web, modify files, or explain "
                "your process. Return only the requested final text.",
                "--prompt-file", tmp_name,
            ]
            if self.model:
                args.extend(["--model", self.model])
            if self.grok_cwd:
                args.extend(["--cwd", self.grok_cwd])

            proc = subprocess.run(
                args,
                text=True,
                capture_output=True,
                timeout=self.timeout,
                env=os.environ.copy(),
            )
        except subprocess.TimeoutExpired as e:
            raise ChatConfigurationError(
                f"Grok Build CLI がタイムアウトしました({self.timeout}s)。"
            ) from e
        finally:
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()
            if len(detail) > 1000:
                detail = detail[:1000] + "..."
            raise ChatConfigurationError(
                "Grok Build CLI がエラーを返しました。\n"
                f"{detail or f'exit code {proc.returncode}'}"
            )

        out = proc.stdout.strip()
        if not out:
            detail = proc.stderr.strip()
            raise ChatConfigurationError(
                "Grok Build CLI の出力が空でした。"
                + (f"\n{detail}" if detail else "")
            )
        return out

    def _chat_completions(self, messages: list[dict],
                          response_format: dict | None,
                          grammar: str | None,
                          temperature: float,
                          max_tokens: int,
                          top_p: float,
                          top_k: int) -> str:
        payload: dict = {
            "messages": messages,
            "temperature": temperature,
            "top_p": top_p,
            "top_k": top_k,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if self.model:
            payload["model"] = self.model
        if response_format is not None:
            payload["response_format"] = response_format
        if grammar is not None:
            payload["grammar"] = grammar          # llama-server の拡張
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        r = requests.post(self._url("chat/completions"), headers=headers,
                          json=payload, timeout=self.timeout)
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        # 新しめの llama.cpp は、出力を reasoning_content 側に入れて content を
        # 空にすることがある(gemma4 テンプレート互換時など)。空なら拾い直す。
        content = (msg.get("content") or "").strip()
        if not content:
            content = (msg.get("reasoning_content") or "").strip()
        return content

    def _xai_responses_chat(self, messages: list[dict],
                            temperature: float,
                            max_tokens: int,
                            top_p: float) -> str:
        if not self.api_key:
            raise ChatConfigurationError(
                f"{self.api_key_env} が未設定です。"
                "xAI Console で API key を作り、"
                f"export {self.api_key_env}=\"xai-...\" を設定してください。"
            )
        if not self.model:
            raise ChatConfigurationError(
                "CHAT_MODEL が空です。Grok Build を使う場合は "
                "ANIMA_CHAT_MODEL=grok-build-0.1 を指定してください。"
            )

        payload: dict[str, Any] = {
            "model": self.model,
            "input": messages,
            "temperature": temperature,
            "top_p": top_p,
            "max_output_tokens": max_tokens,
            "store": bool(self.store_responses),
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        r = requests.post(self._url("responses"), headers=headers,
                          json=payload, timeout=self.timeout)
        r.raise_for_status()
        return _extract_response_text(r.json()).strip()

    def translate_ja_en(self, ja_text: str, temperature: float = 0.1) -> str:
        messages = [
            {"role": "system", "content":
                "You are a translator. Translate the user's Japanese image "
                "description into natural English. Output ONLY the English "
                "translation: no notes, no quotes, no explanation."},
            {"role": "user", "content": ja_text},
        ]
        return self.chat(messages, temperature=temperature, max_tokens=300).strip()


def _extract_response_text(data: dict[str, Any]) -> str:
    """xAI/OpenAI Responses API の応答から本文だけを取り出す。"""
    text = data.get("output_text")
    if isinstance(text, str) and text:
        return text

    chunks: list[str] = []
    for item in data.get("output", []) or []:
        if not isinstance(item, dict):
            continue
        content = item.get("content", [])
        if isinstance(content, str):
            chunks.append(content)
            continue
        if not isinstance(content, list):
            continue
        for part in content:
            if isinstance(part, str):
                chunks.append(part)
            elif isinstance(part, dict):
                for key in ("text", "content", "value"):
                    value = part.get(key)
                    if isinstance(value, str):
                        chunks.append(value)
                        break
    if chunks:
        return "".join(chunks)

    # 互換 API が chat.completions 形で返した場合の保険。
    choices = data.get("choices", [])
    if choices:
        msg = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
        if isinstance(msg, dict):
            return (msg.get("content") or msg.get("reasoning_content") or "")
    return ""


def _messages_to_prompt(messages: list[dict]) -> str:
    """Convert chat messages into one explicit task for Grok Build headless mode."""
    system_parts: list[str] = []
    examples: list[tuple[str, str]] = []
    pending_user: str | None = None
    final_user = ""

    for msg in messages:
        role = str(msg.get("role", "user")).strip().lower()
        content = str(msg.get("content", "")).strip()
        if not content:
            continue
        if role == "system":
            system_parts.append(content)
        elif role == "user":
            if pending_user is not None:
                final_user = pending_user
            pending_user = content
        elif role == "assistant" and pending_user is not None:
            examples.append((pending_user, content))
            pending_user = None

    if pending_user is not None:
        final_user = pending_user

    parts = [
        "You are completing a text transformation task.",
        "Follow the system instructions exactly.",
        "Use the examples only as examples; do not answer the examples.",
        "Respond to the final user request only.",
        "Return only the final answer text. Do not add labels, markdown fences, notes, or explanations.",
    ]
    if system_parts:
        parts.append("SYSTEM INSTRUCTIONS:\n" + "\n\n".join(system_parts))
    if examples:
        formatted = []
        for user, assistant in examples:
            formatted.append(f"USER EXAMPLE:\n{user}\n\nASSISTANT EXAMPLE:\n{assistant}")
        parts.append("EXAMPLES:\n" + "\n\n---\n\n".join(formatted))
    if final_user:
        parts.append("FINAL USER REQUEST:\n" + final_user)
    parts.append("FINAL ANSWER ONLY:")
    return "\n\n".join(parts)
