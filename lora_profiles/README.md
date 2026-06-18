# LoRA profiles

`lora_profiles/` stores per-LoRA prompt profiles. A profile can prepend fixed
character traits before the normal Grok -> Anima prompt pipeline runs, so users
can switch how much of the character is fixed with a small mode name.

Typical Windows flow:

```powershell
uv run python anima_pipeline/lora_profiles.py init Sui4s --tags "midori4s" --bats
.\lora_profiles\Sui4s\extract.bat "D:\refs\sui.png"
.\lora_profiles\Sui4s\apply-extracted.bat
.\lora_profiles\Sui4s\prompt.bat face "翠が黒いワンピースで立っている"
.\lora_profiles\Sui4s\generate.bat full "翠が白背景で立っている"
```

The generated launchers are deliberately small:

- `prompt.bat`: compose the selected profile mode and print an Anima prompt.
- `generate.bat`: compose the selected profile mode and send it to ComfyUI.
- `extract.bat`: ask Grok Build to draft profile traits from a reference image.
- `apply-extracted.bat`: apply the reviewed `extracted_profile.json` without calling Grok again.

Modes are configured in each profile's `profile.json`:

- `face`: identity traits such as face, hair, eyes, and expression.
- `body`: `face` plus body shape, height impression, skin, and silhouette.
- `full`: `body` plus the default outfit.

`extract` writes `extracted_profile.json` first. Review it, then run
`apply-extracted` to update `identity.txt`, `body.txt`, `outfit.txt`,
`style.txt`, and `negative_guard.txt` without spending another Grok call. Use
`extract --apply` only when you want a one-shot draft. Review the result: the
extractor is a convenience pass, not a source of truth.

The same profile can be used without Windows launchers:

```bash
uv run python anima_pipeline/lora_profiles.py prompt Sui4s face "standing in rain"
uv run python anima_pipeline/run.py --profile Sui4s --profile-mode body "wearing a black dress"
```
