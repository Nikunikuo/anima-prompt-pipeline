###謝辞
このスクリプトを構築するにあたっては、Crodyさん(https://civitai.com/user/Crody)
の知見をほぼそのまま参考にさせて頂いています。

# anima-prompt-pipeline

日本語で書いたプロンプトを、**Grok Build CLI** で英語に翻訳し、
**Danbooru/Gelbooru 由来の辞書**と **Anima 用のルール**を使って、画像生成モデル
**[Anima](https://huggingface.co/circlestone-labs/Anima)** が理解しやすいプロンプトへ
整形するツールです。誰でもテキストだけで Anima を扱えるようにすることを目的にしています。

次の流れで動きます。

1. **翻訳** — 日本語のプロンプトを Grok Build で英語にする
2. **生成** — Grok Build が Anima 用ルール(`prompts/anima_rules.txt`)の順序で、Anima のタグ列(+任意の自然文)を書く
3. **スナップ補正** — 出てきたタグを、完璧な辞書で実在タグへ寄せる(別名→正規形、綴りの僅かなズレは近い実在タグへ)

加えて、プロンプト本文に書かれた**キャラ名・作品名・アーティスト名を別辞書から完全一致で拾い**、
キャラブロックの頭へ差し込む機能があります(任意・既定で有効。アーティストには `@` を付与)。
ネガティブプロンプトも併せて出力します。

> 画像生成そのものは ComfyUI 側で行います。このツールは「Anima 用に整えた
> プロンプト文字列」を出力し、設定すれば ComfyUI API に直接送って画像を保存できます。

---

## 必要なもの(前提)

このリポジトリは「Anima 専用の層(ルール・辞書ビルダー・パイプライン)」だけを提供します。
以下は各自で用意してください(インストール手順は各公式に従ってください)。

- **Grok Build CLI**:https://x.ai/cli からインストールし、`grok login` でログインしておきます
  (Grok Build の利用権限が必要です)。
  ブラウザログインできない環境では `.env` の `XAI_API_KEY` でも認証できます。
- **ComfyUI**(画像生成):https://github.com/comfyanonymous/ComfyUI
- **Anima 本体 + テキストエンコーダ + VAE**:https://huggingface.co/circlestone-labs/Anima
  （`anima-base-v1.0.safetensors` / `qwen_3_06b_base.safetensors` / `qwen_image_vae.safetensors`）
- **uv** と **Python 3.10+**。依存は `pyproject.toml` から `uv` が自動で用意します。

> モデルの重みはこのリポジトリに含めていません。各配布元から取得してください。

---

## タグ CSV について(同梱していません)

辞書の元データ(タグ CSV)は **同梱していません**。データの出所を尊重するため、
Hugging Face の **John Steward(HDiffusion)** さんから各自取得してください。

- Danbooru tag counts: https://huggingface.co/datasets/HDiffusion/historical-danbooru-tag-counts
- Gelbooru tags: https://huggingface.co/datasets/HDiffusion/gelbooru-tags

必要なのは Danbooru のタグ数データと Gelbooru のタグデータです。詳しい置き場所と
ファイル名・スキーマは [`anima_pipeline/data/raw/README.md`](anima_pipeline/data/raw/README.md)
を見てください。**ビルド済みの辞書も同梱していません**(各自でローカル生成します)。

---

## セットアップ

> 作業は **展開したリポジトリのルート**(`anima_pipeline/` がある階層)で、かつ
> **ホーム配下**で行ってください(`/home` 直下や system ディレクトリは避ける)。
> zip は**ダウンロードした場所**(多くは `~/Downloads`)を指定して展開します。例:
> `unzip ~/Downloads/anima-prompt-pipeline.zip -d ~ && cd ~/anima-prompt-pipeline`
> その後の `uv run ...` は、この**リポジトリのルートの中**で実行します。

```bash
# 1) 依存を同期する
uv sync

# 2) タグ CSV を data/raw/ に置く(HDiffusion から取得。上記参照)

# 3) 辞書を作る(一般=本体辞書、アーティスト/キャラ=別辞書。後者2つは任意)
uv run python build_anima_dictionary.py \
  --danbooru anima_pipeline/data/raw/danbooru.csv \
  --gelbooru anima_pipeline/data/raw/gelbooru.csv \
  --keep-categories 0 --min-count 10 --out-dir anima_pipeline/data/dict
uv run python build_anima_dictionary.py \
  --danbooru anima_pipeline/data/raw/danbooru.csv \
  --gelbooru anima_pipeline/data/raw/gelbooru.csv \
  --keep-categories 1 --min-count 50 --out-dir anima_pipeline/data/dict_artist
uv run python build_anima_dictionary.py \
  --danbooru anima_pipeline/data/raw/danbooru.csv \
  --gelbooru anima_pipeline/data/raw/gelbooru.csv \
  --keep-categories 3,4 --min-count 100 --out-dir anima_pipeline/data/dict_char
```

> Python コマンドは `uv run ...` で実行します。`source venv/bin/activate` は不要です。

> 一般辞書はスナップ補正(別名→正規形・綴り寄せ)に、アーティスト/キャラ辞書は本文中の名前の
> 完全一致検出に使います。アーティスト/キャラ辞書は任意で、無ければその検出が無効になるだけです。
> 詳しくは `anima_pipeline/README.md`。

### Grok Build CLI の設定

`llama-server` の起動は不要です。Grok Build CLI をインストールして、ログインします。

```bash
curl -fsSL https://x.ai/cli/install.sh | bash
grok login
```

ブラウザログインできない環境では、リポジトリルートに `.env` を作り、API key を書きます。

```bash
cp .env.example .env
```

```dotenv
XAI_API_KEY=xai-...
```

既定では `grok --prompt-file ... --output-format plain` をヘッドレス実行します。CLI の実行名が
違う場合は、`.env` に次を追記します。

```dotenv
ANIMA_GROK_COMMAND=grok
```

ローカルの Gemma / llama.cpp に戻したい場合は、従来どおり `llama-server` を起動した上で、
`.env` に次を書きます。

```dotenv
ANIMA_CHAT_PROVIDER=llama_cpp
ANIMA_CHAT_URL=http://127.0.0.1:8080
ANIMA_CHAT_MODEL=
```

---

## つまずきやすい点(特に Linux / 日本語環境)

セットアップでよく引っかかる点です。先に目を通しておくと安全です。

- **`uv` が無い**:https://docs.astral.sh/uv/ の手順でインストールしてください。
  以後は `uv run ...` を使うので、venv の有効化は不要です。
- **zip はダウンロードした場所から展開する**:`unzip` はカレントディレクトリを見るので、保存先を
  指定します。場所が分からなければ `find ~ -iname '*anima*'` で探せます。
- **日本語環境のフォルダ名**:ダウンロードフォルダは英語の `~/Downloads` ではなく **`~/ダウンロード`**
  になっていることがあります(`~/ドキュメント` なども同様)。パスはこの実際の名前で指定します。
- **`Grok Build CLI が見つかりません` と出る**:`grok --help` が動くか確認してください。
  コマンド名や場所が違う場合は `.env` に `ANIMA_GROK_COMMAND=/path/to/grok` を書きます。
- **ログインや認証のエラーが出る**:`grok login` を済ませるか、ヘッドレス環境では
  `.env` に `XAI_API_KEY=xai-...` を書いてください。

---

## 使い方

```bash
uv run python anima_pipeline/run.py "茶髪の少女が教室の窓辺に立っている"
uv run python anima_pipeline/run.py "kantoku風の絵柄で、教室の窓辺に立つ少女"      # 本文中のアーティスト名を自動で @付与
uv run python anima_pipeline/run.py --tags "@kantoku" "公園のベンチに座る二人の少女"  # アーティストを手動指定
uv run python anima_pipeline/run.py --tags "fern" "本を読む少女"                     # 一般辞書にないキャラ名などを手動指定
```

出力は「英訳 → Anima プロンプト → ネガティブプロンプト」の順に表示されます。Anima プロンプトと
ネガティブプロンプトを、ComfyUI の Anima ワークフローにそれぞれ貼って生成できます。

### LoRA profile prompts

LoRAごとに固定したい外見特徴がある場合は、`lora_profiles/` にプロファイルを作れます。
`face` / `body` / `full` のような深度を切り替えて、Grokへ渡す前のプロンプトに固定特徴を
自動で挿入します。

```bash
uv run python anima_pipeline/lora_profiles.py init my_lora --tags "my_trigger" --bats
uv run python anima_pipeline/lora_profiles.py prompt my_lora face "黒いワンピースで立っている"
uv run python anima_pipeline/run.py --profile my_lora --profile-mode full "白背景で立っている"
```

Windowsでは `--bats` で `prompt.bat` / `generate.bat` / `extract.bat` /
`apply-extracted.bat` を作れます。

```powershell
.\lora_profiles\my_lora\prompt.bat face "黒いワンピースで立っている"
.\lora_profiles\my_lora\generate.bat full "白背景で立っている"
```

参照画像から特徴のたたき台を作る場合は、認証済みの Grok Build CLI を使って抽出できます。
抽出結果は必ずレビューしてください。

```powershell
.\lora_profiles\my_lora\extract.bat "D:\refs\character.png"
.\lora_profiles\my_lora\apply-extracted.bat
```

詳しくは [`lora_profiles/README.md`](lora_profiles/README.md) を見てください。

ComfyUI API へ直接送る場合は、ComfyUI 側でワークフローを `File -> Export Workflow (API)` から
書き出し、positive / negative のテキスト入力ノード ID を指定します。画像取得は ComfyUI の
履歴に出る画像を `/view` から取得するため、通常の `SaveImage` ノードを含めてください。

```bash
uv run python anima_pipeline/run.py --generate \
  --comfy-workflow workflows/anima_api.json \
  --comfy-positive-node 6 \
  --comfy-negative-node 7 \
  "茶髪の少女が教室の窓辺に立っている"
```

Comfy Cloud(`https://cloud.comfy.org`)を使う場合は provider と API key を指定します。

```bash
uv run python anima_pipeline/run.py --generate \
  --comfy-provider cloud \
  --comfy-workflow workflows/anima_api.json \
  --comfy-positive-node 6 \
  --comfy-negative-node 7 \
  "茶髪の少女が教室の窓辺に立っている"
```

毎回指定したくない場合は `.env` に書けます。CLI 引数を指定した場合は `.env` より優先されます。

```dotenv
ANIMA_COMFY_PROVIDER=cloud
ANIMA_COMFY_URL=https://cloud.comfy.org
ANIMA_COMFY_API_KEY_ENV=COMFY_CLOUD_API_KEY
COMFY_CLOUD_API_KEY=...
ANIMA_COMFY_WORKFLOW=workflows/anima_api.json
ANIMA_COMFY_POSITIVE_NODE_ID=6
ANIMA_COMFY_NEGATIVE_NODE_ID=7
ANIMA_COMFY_OUTPUT_DIR=outputs/comfy
ANIMA_COMFY_TIMEOUT=600
ANIMA_COMFY_REQUEST_TIMEOUT=30
ANIMA_COMFY_POLL_INTERVAL=1.0
```

---

## 最初に編集する項目

- `anima_pipeline/config.py`:`CHAT_PROVIDER` / `ANIMA_GROK_COMMAND` / `CHAT_URL`、スナップのしきい値
  (`SNAP_MAX_WORDS` / `SNAP_FUZZY_CUTOFF`)、`USE_ARTIST_DICT`、ComfyUI 連携
  (`COMFY_URL` / `COMFY_WORKFLOW` / `COMFY_POSITIVE_NODE_ID` など)の挙動。

---

## ライセンスとクレジット

[`NOTICE.md`](NOTICE.md) を必ず読んでください。要点:

- **Anima** は CircleStone Labs の **非商用ライセンス**です(モデル自体の商用利用は不可)。
- タグデータは **HDiffusion(John Steward)** さんの公開データに由来します(同梱せず、各自取得)。
  自動ダウンロード機能を追加しても、本リポジトリでは CSV と生成済み辞書を再配布しません。
- `anima_pipeline/prompts/anima_rules.txt` の**タグの並び順(構成)**は、CivitAI の **Crody**(Team-C)さんの
  プロンプト解説に基づいています(Anima 向けに言い換え・調整)。記事 https://civitai.com/articles/19107 /
  作者 https://civitai.com/user/Crody 。そのほかの知見は **dskjal.com** などコミュニティの検証と
  Anima 公式モデルカードに基づきます。詳細と謝辞は [`NOTICE.md`](NOTICE.md)。
- このリポジトリの**コードは MIT ライセンス**です([`LICENSE`](LICENSE) を参照)。MIT が対象とするのは
  このリポジトリのコード(およびルール/お手本)のみで、**Anima モデルやタグデータには適用されません**
  (それぞれ別ライセンス。`NOTICE.md` 参照)。

---

## もっと詳しく

- パイプラインの仕組み・全コマンド:[`anima_pipeline/README.md`](anima_pipeline/README.md)
- ルールとお手本の編集ガイド:[`anima_pipeline/prompts/README.md`](anima_pipeline/prompts/README.md)
