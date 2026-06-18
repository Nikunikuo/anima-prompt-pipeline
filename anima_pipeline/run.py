"""日本語 -> Anima プロンプトパイプラインの CLI エントリポイント。

  # 日本語プロンプトを変換する:
  uv run python anima_pipeline/run.py "茶髪の少女が教室の窓辺に立っている"

  # 一般辞書の外にあるキャラ / アーティストタグを注入する:
  uv run python anima_pipeline/run.py --tags "fern,@kantoku" "二人の少女が公園のベンチに座っている"

既定では Grok Build CLI(grok -p)を使う。先に `grok login` するか、ヘッドレス環境では
XAI_API_KEY を設定する。ローカル llama-server に戻す場合は ANIMA_CHAT_PROVIDER=llama_cpp
と ANIMA_CHAT_URL を指定する。
"""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import sys

import config


def _cli_path(value: str | None) -> Path | None:
    if not value:
        return None
    return Path(value).expanduser()


def cmd_run(
    ja_prompt: str,
    extra_tags: list[str],
    *,
    fixed_profile: str | None = None,
    generate_image: bool = False,
    comfy_provider: str | None = None,
    comfy_url: str | None = None,
    comfy_api_key: str | None = None,
    comfy_api_key_env: str | None = None,
    comfy_workflow: str | None = None,
    comfy_positive_node: str | None = None,
    comfy_negative_node: str | None = None,
    comfy_output_dir: str | None = None,
    comfy_timeout: float | None = None,
    comfy_request_timeout: float | None = None,
    comfy_poll_interval: float | None = None,
) -> None:
    # 一般辞書が未作成のときは、長いトレースバックではなく短い案内を出す。
    if not config.ALIAS_MAP.exists():
        print(
            f"辞書が見つかりません: {config.ALIAS_MAP}\n"
            f"先に一般タグ辞書を作ってください(README の「辞書を作る」)。リポジトリルートで:\n"
            f"  uv run python build_anima_dictionary.py "
            f"--danbooru anima_pipeline/data/raw/danbooru.csv "
            f"--gelbooru anima_pipeline/data/raw/gelbooru.csv "
            f"--keep-categories 0 --min-count 10 --out-dir anima_pipeline/data/dict",
            file=sys.stderr,
        )
        sys.exit(1)

    import requests
    from generate import ChatConfigurationError
    from pipeline import AnimaPipeline
    try:
        pipe = AnimaPipeline()
        res = pipe.run(ja_prompt, extra_tags=extra_tags, fixed_profile=fixed_profile)
    except ChatConfigurationError as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
        print(
            f"チャットモデルに接続できません({config.CHAT_PROVIDER}: {config.CHAT_URL})。\n"
            "Grok Build CLI を使う場合は `grok login` または XAI_API_KEY を確認してください。"
            "ローカル llama-server を使う場合は別ターミナルで起動してください。",
            file=sys.stderr,
        )
        sys.exit(1)
    except requests.exceptions.HTTPError as e:
        detail = ""
        if e.response is not None:
            detail = e.response.text.strip()
            if len(detail) > 1000:
                detail = detail[:1000] + "..."
        print(
            f"チャットモデル API がエラーを返しました({config.CHAT_PROVIDER}: {config.CHAT_MODEL})。\n"
            f"{detail or e}",
            file=sys.stderr,
        )
        sys.exit(1)

    if not res.get("prompt", "").strip():
        raw = (res.get("raw") or "").strip()
        if len(raw) > 1000:
            raw = raw[:1000] + "..."
        print(
            "Anima prompt が空です。チャットモデルの生成結果を JSON として解釈できませんでした。\n"
            f"raw output:\n{raw or '(empty)'}",
            file=sys.stderr,
        )
        sys.exit(1)

    print("\n--- English ---")
    print(res["english"])
    print("\n--- Anima prompt ---")
    print(res["prompt"])
    if res.get("negative"):
        print("\n--- Negative prompt ---")
        print(res["negative"])

    if generate_image:
        from comfyui import ComfyUIClient, ComfyUIError, default_url_for_provider

        provider = comfy_provider or getattr(config, "COMFY_PROVIDER", "local")
        workflow_path = _cli_path(comfy_workflow) or getattr(config, "COMFY_WORKFLOW", None)
        positive_node = (
            comfy_positive_node
            if comfy_positive_node is not None
            else getattr(config, "COMFY_POSITIVE_NODE_ID", "")
        )
        negative_node = (
            comfy_negative_node
            if comfy_negative_node is not None
            else getattr(config, "COMFY_NEGATIVE_NODE_ID", "")
        )
        output_dir = (
            _cli_path(comfy_output_dir)
            or getattr(config, "COMFY_OUTPUT_DIR", Path("outputs/comfy"))
        )
        env_url = os.getenv("ANIMA_COMFY_URL", "").strip()
        if comfy_url:
            url = comfy_url
        elif comfy_provider is not None and not env_url:
            url = default_url_for_provider(provider)
        else:
            url = getattr(config, "COMFY_URL", default_url_for_provider(provider))
        url = url.rstrip("/")
        api_key_env = (
            comfy_api_key_env
            or getattr(config, "COMFY_API_KEY_ENV", "COMFY_CLOUD_API_KEY")
        )
        api_key = comfy_api_key if comfy_api_key is not None else os.getenv(api_key_env, "")
        timeout = comfy_timeout if comfy_timeout is not None else getattr(config, "COMFY_TIMEOUT", 600.0)
        request_timeout = (
            comfy_request_timeout
            if comfy_request_timeout is not None
            else getattr(config, "COMFY_REQUEST_TIMEOUT", 30.0)
        )
        poll_interval = (
            comfy_poll_interval
            if comfy_poll_interval is not None
            else getattr(config, "COMFY_POLL_INTERVAL", 1.0)
        )

        if workflow_path is None:
            print(
                "ComfyUI workflow が未設定です。--comfy-workflow または "
                "ANIMA_COMFY_WORKFLOW を指定してください。",
                file=sys.stderr,
            )
            sys.exit(1)
        if not str(positive_node).strip():
            print(
                "ComfyUI positive prompt node が未設定です。--comfy-positive-node または "
                "ANIMA_COMFY_POSITIVE_NODE_ID を指定してください。",
                file=sys.stderr,
            )
            sys.exit(1)

        try:
            client = ComfyUIClient(
                base_url=url,
                timeout=float(timeout),
                poll_interval=float(poll_interval),
                provider=provider,
                api_key=api_key,
                request_timeout=float(request_timeout),
                log=lambda message: print(f"[ComfyUI] {message}", flush=True),
            )
            workflow = client.load_workflow(workflow_path)
            prepared = client.prepare_workflow(
                workflow=workflow,
                positive_prompt=res["prompt"],
                negative_prompt=res.get("negative", ""),
                positive_node_id=str(positive_node),
                negative_node_id=str(negative_node).strip() or None,
            )
            comfy_res = client.generate(prepared, output_dir=output_dir)
        except (ComfyUIError, requests.exceptions.RequestException) as e:
            print(f"ComfyUI 画像生成に失敗しました: {e}", file=sys.stderr)
            sys.exit(1)

        print("\n--- ComfyUI ---")
        print(f"prompt_id: {comfy_res.prompt_id}")
        if comfy_res.images:
            print("saved images:")
            for image in comfy_res.images:
                print(f"- {image.path}")
        else:
            print("completed, but no image outputs were found in ComfyUI history.")

    if res["issues"]:
        print("\n[!] validation issues: " + "; ".join(res["issues"]), file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Japanese -> Anima prompt pipeline "
                    "(translate -> generate -> dictionary snap-correction)")
    ap.add_argument("input", nargs="?", help="Japanese prompt to convert")
    ap.add_argument("--tags", default="",
                    help="comma-separated extra tags to inject (characters, "
                         "@artists) that are not in the general dictionary")
    ap.add_argument("--profile", default=None,
                    help="LoRA profile name under lora_profiles, or profile directory path")
    ap.add_argument("--profile-root", default="lora_profiles",
                    help="directory that contains LoRA profiles")
    ap.add_argument("--profile-mode", default=None,
                    help="LoRA profile mode, for example face, body, or full")
    ap.add_argument("--generate", action="store_true",
                    help="send the generated prompt to ComfyUI and download output images")
    ap.add_argument("--comfy-provider", default=None, choices=["local", "cloud"],
                    help="ComfyUI backend provider (default: ANIMA_COMFY_PROVIDER or local)")
    ap.add_argument("--comfy-url", default=None,
                    help="ComfyUI URL (local default: http://127.0.0.1:8188, cloud default: https://cloud.comfy.org)")
    ap.add_argument("--comfy-api-key", default=None,
                    help="Comfy Cloud API key; prefer COMFY_CLOUD_API_KEY/.env for normal use")
    ap.add_argument("--comfy-api-key-env", default=None,
                    help="environment variable name containing the Comfy Cloud API key")
    ap.add_argument("--comfy-workflow", default=None,
                    help="ComfyUI workflow JSON exported with File -> Export Workflow (API)")
    ap.add_argument("--comfy-positive-node", default=None,
                    help="workflow node ID whose inputs.text receives the Anima prompt")
    ap.add_argument("--comfy-negative-node", default=None,
                    help="workflow node ID whose inputs.text receives the negative prompt")
    ap.add_argument("--comfy-output-dir", default=None,
                    help="directory to save downloaded ComfyUI images")
    ap.add_argument("--comfy-timeout", type=float, default=None,
                    help="seconds to wait for the ComfyUI job to complete")
    ap.add_argument("--comfy-request-timeout", type=float, default=None,
                    help="seconds to wait for each ComfyUI HTTP request")
    ap.add_argument("--comfy-poll-interval", type=float, default=None,
                    help="seconds between ComfyUI history polling requests")
    args = ap.parse_args()

    if not args.input:
        if not args.profile:
            ap.print_help()
            return

    extra = [t.strip() for t in args.tags.split(",") if t.strip()]
    input_prompt = args.input or ""
    fixed_profile = None
    profile_ctx = None
    if args.profile:
        from lora_profiles import build_profile_context

        profile_ctx = build_profile_context(
            args.profile,
            input_prompt,
            mode=args.profile_mode,
            profile_root=args.profile_root,
        )
        input_prompt = profile_ctx.prompt
        fixed_profile = profile_ctx.fixed_profile
        extra = profile_ctx.tags + extra

    def profile_value(key: str) -> str | None:
        if not profile_ctx:
            return None
        value = profile_ctx.profile.get(key)
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    cmd_run(
        input_prompt,
        extra_tags=extra,
        fixed_profile=fixed_profile,
        generate_image=args.generate,
        comfy_provider=args.comfy_provider,
        comfy_url=args.comfy_url,
        comfy_api_key=args.comfy_api_key,
        comfy_api_key_env=args.comfy_api_key_env,
        comfy_workflow=args.comfy_workflow or profile_value("workflow"),
        comfy_positive_node=args.comfy_positive_node or profile_value("positive_node"),
        comfy_negative_node=args.comfy_negative_node or profile_value("negative_node"),
        comfy_output_dir=args.comfy_output_dir,
        comfy_timeout=args.comfy_timeout,
        comfy_request_timeout=args.comfy_request_timeout,
        comfy_poll_interval=args.comfy_poll_interval,
    )


if __name__ == "__main__":
    main()
