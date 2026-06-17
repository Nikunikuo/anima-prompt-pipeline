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
import sys

import config


def cmd_run(ja_prompt: str, extra_tags: list[str]) -> None:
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
        res = pipe.run(ja_prompt, extra_tags=extra_tags)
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
    args = ap.parse_args()

    if not args.input:
        ap.print_help()
        return

    extra = [t.strip() for t in args.tags.split(",") if t.strip()]
    cmd_run(args.input, extra_tags=extra)


if __name__ == "__main__":
    main()
