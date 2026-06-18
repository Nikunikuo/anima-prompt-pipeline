"""LoRA profile helpers and CLI.

Profiles let users keep fixed character traits next to each LoRA and prepend
the right trait depth before the normal Anima prompt pipeline runs.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
from dataclasses import dataclass
from typing import Any

import config


DEFAULT_PROFILE_ROOT = "lora_profiles"
DEFAULT_MODES = {
    "face": ["identity"],
    "body": ["identity", "body"],
    "full": ["identity", "body", "outfit"],
}
DEFAULT_FRAGMENTS = ["identity", "body", "outfit", "style", "negative_guard"]
EXTRACT_OUTPUT = "extracted_profile.json"
MAX_WINDOWS_ARG_CHARS = 30000


@dataclass
class ProfileContext:
    profile_dir: Path
    profile: dict[str, Any]
    mode: str
    prompt: str
    fixed_profile: str
    tags: list[str]


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _repo_path(path: str | Path | None) -> Path:
    if not path:
        return project_root()
    p = Path(path).expanduser()
    return p if p.is_absolute() else project_root() / p


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON: {path}\n{exc}") from exc
    if not isinstance(data, dict):
        raise SystemExit(f"Profile JSON must be an object: {path}")
    return data


def resolve_profile_dir(profile: str | Path, profile_root: str | Path = DEFAULT_PROFILE_ROOT) -> Path:
    candidate = Path(profile).expanduser()
    if candidate.is_absolute() or candidate.exists() or str(candidate).endswith(("\\", "/")):
        path = candidate
    else:
        path = _repo_path(profile_root) / candidate
    if not path.is_absolute():
        path = project_root() / path
    return path.resolve()


def load_profile(profile_dir: Path) -> dict[str, Any]:
    path = profile_dir / "profile.json"
    if not path.exists():
        raise SystemExit(
            f"Missing profile.json: {path}\n"
            "Create one with: uv run python anima_pipeline/lora_profiles.py init <name>"
        )
    profile = _read_json(path)
    profile.setdefault("name", profile_dir.name)
    profile.setdefault("default_mode", "full")
    profile.setdefault("modes", DEFAULT_MODES)
    return profile


def _split_tags(value: Any) -> list[str]:
    if isinstance(value, str):
        items = value.split(",")
    elif isinstance(value, list):
        items = value
    else:
        items = []
    return [str(item).strip() for item in items if str(item).strip()]


def _fragment_path(profile_dir: Path, profile: dict[str, Any], name: str) -> Path:
    fragments = profile.get("fragments", {})
    if isinstance(fragments, dict):
        value = fragments.get(name, f"{name}.txt")
    else:
        value = f"{name}.txt"
    path = Path(str(value))
    return path if path.is_absolute() else profile_dir / path


def _read_fragment(profile_dir: Path, profile: dict[str, Any], name: str) -> str:
    path = _fragment_path(profile_dir, profile, name)
    if not path.exists():
        raise SystemExit(f"Missing profile fragment: {path}")
    return path.read_text(encoding="utf-8").strip()


def choose_mode_and_prompt(
    profile: dict[str, Any],
    args: list[str],
    explicit_mode: str | None = None,
) -> tuple[str, str]:
    modes = profile.get("modes", {})
    if not isinstance(modes, dict) or not modes:
        raise SystemExit("Profile has no modes.")
    mode_names = {str(key).lower(): str(key) for key in modes}
    default_mode = str(profile.get("default_mode", "full")).lower()

    if explicit_mode:
        mode = explicit_mode.lower()
        prompt_parts = args
    elif args and args[0].lower() in mode_names:
        mode = args[0].lower()
        prompt_parts = args[1:]
    else:
        mode = default_mode
        prompt_parts = args

    if mode not in mode_names:
        raise SystemExit(
            f"Unknown profile mode: {mode}\n"
            f"Available modes: {', '.join(sorted(mode_names))}"
        )

    prompt = " ".join(prompt_parts).strip() or str(profile.get("default_prompt", "")).strip()
    if not prompt:
        raise SystemExit("Prompt is empty. Pass a prompt or set default_prompt in profile.json.")
    return mode_names[mode], prompt


def build_profile_text(profile_dir: Path, profile: dict[str, Any], mode: str) -> str:
    fragments = profile.get("modes", {}).get(mode)
    if not isinstance(fragments, list) or not fragments:
        raise SystemExit(f"Profile mode has no fragments: {mode}")

    lines: list[str] = []
    for name in fragments:
        text = _read_fragment(profile_dir, profile, str(name))
        if text:
            lines.append(f"[{name}]\n{text}")
    return "\n\n".join(lines).strip()


def build_profile_context(
    profile: str | Path,
    prompt_args: list[str] | str | None = None,
    *,
    mode: str | None = None,
    profile_root: str | Path = DEFAULT_PROFILE_ROOT,
) -> ProfileContext:
    if isinstance(prompt_args, str):
        args = [prompt_args] if prompt_args else []
    else:
        args = list(prompt_args or [])

    profile_dir = resolve_profile_dir(profile, profile_root)
    profile_data = load_profile(profile_dir)
    selected_mode, user_prompt = choose_mode_and_prompt(profile_data, args, explicit_mode=mode)
    fixed_text = build_profile_text(profile_dir, profile_data, selected_mode)

    fixed_profile = (
        f"Profile name: {profile_data.get('name', profile_dir.name)}\n"
        f"Profile mode: {selected_mode}\n"
        f"{fixed_text}"
    )
    return ProfileContext(
        profile_dir=profile_dir,
        profile=profile_data,
        mode=selected_mode,
        prompt=user_prompt,
        fixed_profile=fixed_profile,
        tags=_split_tags(profile_data.get("tags", "")),
    )


def _profile_value(profile: dict[str, Any], key: str) -> str | None:
    value = profile.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def run_profile(profile_name: str, action: str, prompt_args: list[str], profile_root: str) -> int:
    from run import cmd_run

    ctx = build_profile_context(profile_name, prompt_args, profile_root=profile_root)
    profile = ctx.profile

    if action == "generate":
        lora_path = _profile_value(profile, "lora_path")
        if lora_path and not Path(lora_path).expanduser().exists():
            raise SystemExit(f"Missing LoRA file: {lora_path}")

    cmd_run(
        ctx.prompt,
        extra_tags=ctx.tags,
        fixed_profile=ctx.fixed_profile,
        generate_image=action == "generate",
        comfy_workflow=_profile_value(profile, "workflow") if action == "generate" else None,
        comfy_positive_node=_profile_value(profile, "positive_node") if action == "generate" else None,
        comfy_negative_node=_profile_value(profile, "negative_node") if action == "generate" else None,
    )
    return 0


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _default_profile(profile_dir: Path) -> dict[str, Any]:
    return {
        "name": profile_dir.name,
        "tags": "",
        "default_mode": "full",
        "default_prompt": "",
        "modes": DEFAULT_MODES,
        "fragments": {name: f"{name}.txt" for name in DEFAULT_FRAGMENTS},
    }


def init_profile(ns: argparse.Namespace) -> int:
    profile_dir = resolve_profile_dir(ns.profile, ns.profile_root)
    profile_dir.mkdir(parents=True, exist_ok=True)

    profile_path = profile_dir / "profile.json"
    if profile_path.exists() and not ns.force:
        raise SystemExit(f"Already exists: {profile_path}\nUse --force to overwrite.")

    profile = {
        "name": ns.name or profile_dir.name,
        "tags": ns.tags or "",
        "default_mode": "full",
        "default_prompt": ns.default_prompt or "",
        "lora_path": ns.lora_path or "",
        "workflow": ns.workflow or "",
        "positive_node": ns.positive_node or "",
        "negative_node": ns.negative_node or "",
        "modes": DEFAULT_MODES,
        "fragments": {name: f"{name}.txt" for name in DEFAULT_FRAGMENTS},
    }
    _write_text(profile_path, json.dumps(profile, ensure_ascii=False, indent=2) + "\n")

    placeholders = {
        "identity": "Describe fixed face, hair, eyes, expression, and identity tags here.",
        "body": "Describe fixed body shape, height, silhouette, and skin traits here.",
        "outfit": "Describe the default outfit here. Leave this out of face/body modes when clothing should vary.",
        "style": "Describe fixed art style traits here if this LoRA requires them.",
        "negative_guard": "Describe traits to avoid here, such as wrong hair length, wrong eye color, or wrong body type.",
    }
    for name, text in placeholders.items():
        path = profile_dir / f"{name}.txt"
        if ns.force or not path.exists():
            _write_text(path, text + "\n")

    if ns.bats:
        write_bats(profile_dir)

    print(f"created profile: {profile_dir}")
    return 0


def _bat_text(action: str) -> str:
    return (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "cd /d \"%~dp0\\..\\..\"\r\n"
        f"uv run python anima_pipeline\\lora_profiles.py {action} \"%~dp0.\" %*\r\n"
    )


def write_bats(profile_dir: Path) -> None:
    for action in ("prompt", "generate", "extract", "apply-extracted"):
        (profile_dir / f"{action}.bat").write_text(_bat_text(action), encoding="utf-8", newline="")


def make_bats(ns: argparse.Namespace) -> int:
    profile_dir = resolve_profile_dir(ns.profile, ns.profile_root)
    if not (profile_dir / "profile.json").exists():
        raise SystemExit(f"Missing profile.json: {profile_dir / 'profile.json'}")
    write_bats(profile_dir)
    print(f"wrote Windows launchers: {profile_dir}")
    return 0


def _loads_json_obj(text: str) -> dict[str, Any]:
    text = (text or "").strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    if text.startswith("```"):
        stripped = text.strip("`")
        first_newline = stripped.find("\n")
        if first_newline != -1:
            stripped = stripped[first_newline + 1:]
        try:
            data = json.loads(stripped.strip())
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

    candidates: list[dict[str, Any]] = []
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start != -1:
                try:
                    data = json.loads(text[start:i + 1])
                    if isinstance(data, dict):
                        candidates.append(data)
                except json.JSONDecodeError:
                    pass
                start = -1
    if not candidates:
        raise SystemExit("Grok did not return a JSON object.")
    return candidates[-1]


def _image_to_content_block(path: Path, max_image_bytes: int, max_side: int) -> dict[str, str]:
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise SystemExit(
            "Pillow is required for image extraction. Install dependencies with `uv sync`."
        ) from exc

    with Image.open(path) as image:
        image = ImageOps.exif_transpose(image)
        if image.mode in {"RGBA", "LA"}:
            background = Image.new("RGB", image.size, (255, 255, 255))
            alpha = image.getchannel("A") if image.mode == "RGBA" else image.getchannel(1)
            background.paste(image.convert("RGBA"), mask=alpha)
            image = background
        else:
            image = image.convert("RGB")

        side = max_side
        quality = 82
        encoded = b""
        while side >= 256:
            candidate = image.copy()
            candidate.thumbnail((side, side))
            quality = 82
            while quality >= 45:
                import io

                buf = io.BytesIO()
                candidate.save(buf, format="JPEG", quality=quality, optimize=True)
                encoded = buf.getvalue()
                if len(encoded) <= max_image_bytes:
                    data = base64.b64encode(encoded).decode("ascii")
                    return {"type": "image", "data": data, "mimeType": "image/jpeg"}
                quality -= 8
            side = int(side * 0.75)

    raise SystemExit(
        f"Could not compress image under {max_image_bytes} bytes for Grok CLI. "
        "Try a smaller crop or raise --max-image-bytes on non-Windows shells."
    )


def _grok_command() -> str:
    command = getattr(config, "GROK_COMMAND", os.getenv("ANIMA_GROK_COMMAND", "grok"))
    if Path(command).exists():
        return str(Path(command))
    resolved = shutil.which(command)
    if resolved:
        return resolved
    raise SystemExit(
        f"Grok Build CLI was not found: {command}\n"
        "Run `grok login` after installing it, or set ANIMA_GROK_COMMAND."
    )


def _grok_cwd() -> str | None:
    cwd = str(getattr(config, "GROK_CWD", "") or "").strip()
    if not cwd:
        return None
    path = Path(cwd)
    if not path.is_absolute():
        path = project_root() / path
    path.mkdir(parents=True, exist_ok=True)
    return str(path)


def _extract_prompt(profile: dict[str, Any]) -> str:
    return (
        "Analyze the attached reference image for a LoRA character profile.\n"
        "Return ONLY a JSON object. Do not include markdown.\n"
        "Write the trait descriptions in Japanese so the user can review them.\n"
        "Do not invent hidden lore or a name that is not visible in the profile.\n"
        "Classify traits by how strongly they should be fixed in prompts.\n\n"
        "Schema:\n"
        "{\n"
        '  "identity": "face, hair, eyes, expression, distinctive marks",\n'
        '  "body": "height impression, body shape, skin, silhouette",\n'
        '  "outfit": "default clothing only",\n'
        '  "style": "art style, line, shading, rendering",\n'
        '  "negative_guard": "traits to avoid",\n'
        '  "suggested_tags": ["comma-safe Anima or booru-style tags"],\n'
        '  "default_prompt": "short Japanese default prompt"\n'
        "}\n\n"
        f"Existing profile name: {profile.get('name', '')}\n"
        f"Existing trigger/tags: {profile.get('tags', '')}\n"
    )


def call_grok_extract(profile: dict[str, Any], image_path: Path, ns: argparse.Namespace) -> dict[str, Any]:
    if not image_path.exists():
        raise SystemExit(f"Image not found: {image_path}")

    blocks = [
        {"type": "text", "text": _extract_prompt(profile)},
        _image_to_content_block(image_path, ns.max_image_bytes, ns.max_side),
    ]
    payload = json.dumps(blocks, ensure_ascii=False, separators=(",", ":"))
    if os.name == "nt" and len(payload) > MAX_WINDOWS_ARG_CHARS:
        raise SystemExit(
            f"Prompt JSON is too large for Windows command line ({len(payload)} chars). "
            "Use a smaller image crop or lower --max-image-bytes."
        )

    args = [
        _grok_command(),
        "--no-auto-update",
        "--no-alt-screen",
        "--no-plan",
        "--no-subagents",
        "--disable-web-search",
        "--verbatim",
        "--output-format",
        "plain",
        "--system-prompt-override",
        "You analyze one reference image and return only the requested JSON object.",
        "--prompt-json",
        payload,
    ]
    cwd = _grok_cwd()
    if cwd:
        args.extend(["--cwd", cwd])

    proc = subprocess.run(
        args,
        cwd=project_root(),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=ns.timeout,
        env=os.environ.copy(),
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise SystemExit(f"Grok extract failed:\n{detail or f'exit code {proc.returncode}'}")
    return _loads_json_obj(proc.stdout)


def _apply_extraction(profile_dir: Path, profile: dict[str, Any], extracted: dict[str, Any]) -> None:
    for name in DEFAULT_FRAGMENTS:
        value = extracted.get(name)
        if isinstance(value, str) and value.strip():
            _write_text(profile_dir / f"{name}.txt", value.strip() + "\n")

    if not profile.get("default_prompt") and isinstance(extracted.get("default_prompt"), str):
        profile["default_prompt"] = extracted["default_prompt"].strip()
    if not profile.get("modes"):
        profile["modes"] = DEFAULT_MODES
    if not profile.get("fragments"):
        profile["fragments"] = {name: f"{name}.txt" for name in DEFAULT_FRAGMENTS}

    suggested = extracted.get("suggested_tags")
    if not profile.get("tags") and isinstance(suggested, list):
        profile["tags"] = ",".join(str(item).strip() for item in suggested if str(item).strip())

    _write_text(profile_dir / "profile.json", json.dumps(profile, ensure_ascii=False, indent=2) + "\n")


def extract_profile(ns: argparse.Namespace) -> int:
    profile_dir = resolve_profile_dir(ns.profile, ns.profile_root)
    profile_dir.mkdir(parents=True, exist_ok=True)
    profile_path = profile_dir / "profile.json"
    if profile_path.exists():
        profile = load_profile(profile_dir)
    else:
        profile = _default_profile(profile_dir)

    extracted = call_grok_extract(profile, Path(ns.image).expanduser().resolve(), ns)
    _write_text(profile_dir / EXTRACT_OUTPUT, json.dumps(extracted, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote extraction review file: {profile_dir / EXTRACT_OUTPUT}")

    if ns.apply:
        _apply_extraction(profile_dir, profile, extracted)
        write_bats(profile_dir)
        print(f"applied extraction to profile: {profile_dir}")
    else:
        print("review it, then rerun with --apply to write identity/body/outfit/style files.")
    return 0


def apply_extracted(ns: argparse.Namespace) -> int:
    profile_dir = resolve_profile_dir(ns.profile, ns.profile_root)
    extract_path = Path(ns.file).expanduser() if ns.file else profile_dir / EXTRACT_OUTPUT
    if not extract_path.is_absolute():
        extract_path = project_root() / extract_path
    if not extract_path.exists():
        raise SystemExit(f"Missing extracted profile JSON: {extract_path}")

    profile_path = profile_dir / "profile.json"
    profile = load_profile(profile_dir) if profile_path.exists() else _default_profile(profile_dir)
    extracted = _read_json(extract_path)
    _apply_extraction(profile_dir, profile, extracted)
    write_bats(profile_dir)
    print(f"applied extracted profile: {extract_path}")
    return 0


def print_profile(ns: argparse.Namespace) -> int:
    ctx = build_profile_context(ns.profile, ns.prompt, mode=ns.mode, profile_root=ns.profile_root)
    print(f"User prompt:\n{ctx.prompt}\n")
    print("Fixed profile:")
    print(ctx.fixed_profile)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Manage LoRA prompt profiles.")
    sub = parser.add_subparsers(dest="command", required=True)

    for command in ("prompt", "generate"):
        p = sub.add_parser(command, help=f"run the Anima pipeline with a LoRA profile ({command})")
        p.add_argument("profile", help="profile name under lora_profiles, or profile directory path")
        p.add_argument("prompt", nargs="*", help="optional mode followed by prompt text")
        p.add_argument("--profile-root", default=DEFAULT_PROFILE_ROOT)
        p.set_defaults(func=lambda ns, action=command: run_profile(ns.profile, action, ns.prompt, ns.profile_root))

    p = sub.add_parser("compose", help="print the composed prompt without calling Grok")
    p.add_argument("profile")
    p.add_argument("prompt", nargs="*")
    p.add_argument("--mode", default=None)
    p.add_argument("--profile-root", default=DEFAULT_PROFILE_ROOT)
    p.set_defaults(func=print_profile)

    p = sub.add_parser("init", help="create a profile directory")
    p.add_argument("profile")
    p.add_argument("--profile-root", default=DEFAULT_PROFILE_ROOT)
    p.add_argument("--name", default="")
    p.add_argument("--tags", default="")
    p.add_argument("--default-prompt", default="")
    p.add_argument("--lora-path", default="")
    p.add_argument("--workflow", default="")
    p.add_argument("--positive-node", default="")
    p.add_argument("--negative-node", default="")
    p.add_argument("--bats", action="store_true", help="also write prompt/generate/extract .bat launchers")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=init_profile)

    p = sub.add_parser("make-bats", help="write Windows prompt/generate/extract .bat launchers")
    p.add_argument("profile")
    p.add_argument("--profile-root", default=DEFAULT_PROFILE_ROOT)
    p.set_defaults(func=make_bats)

    p = sub.add_parser("extract", help="ask Grok to draft profile traits from a reference image")
    p.add_argument("profile", help="profile name under lora_profiles, or profile directory path")
    p.add_argument("image", help="reference image path")
    p.add_argument("--profile-root", default=DEFAULT_PROFILE_ROOT)
    p.add_argument("--apply", action="store_true", help="write extracted traits into the profile after saving the JSON")
    p.add_argument("--max-image-bytes", type=int, default=20000)
    p.add_argument("--max-side", type=int, default=768)
    p.add_argument("--timeout", type=int, default=getattr(config, "CHAT_TIMEOUT", 120))
    p.set_defaults(func=extract_profile)

    p = sub.add_parser("apply-extracted", help="apply a reviewed extracted_profile.json without calling Grok")
    p.add_argument("profile", help="profile name under lora_profiles, or profile directory path")
    p.add_argument("--profile-root", default=DEFAULT_PROFILE_ROOT)
    p.add_argument("--file", default="", help="extracted profile JSON path (default: profile/extracted_profile.json)")
    p.set_defaults(func=apply_extracted)

    return parser


def main() -> None:
    parser = build_parser()
    ns = parser.parse_args()
    raise SystemExit(ns.func(ns))


if __name__ == "__main__":
    main()
