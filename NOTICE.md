# NOTICE — ライセンスとクレジット

このリポジトリは「日本語プロンプト → Anima 用プロンプト」への変換ツールです。
モデルの重みやタグデータは含まれません。利用にあたって以下を尊重してください。

## Anima モデル(対象モデル)

- 生成モデル **Anima** は **CircleStone Labs の非商用ライセンス**で配布されています。
  モデル自体の商用利用(有料生成サービス・モデル販売など)は許可されていません。
  出力物の扱いを含む正確な条件は、配布元のライセンスを確認してください。
  - モデル / ライセンス: https://huggingface.co/circlestone-labs/Anima
- Anima は NVIDIA **Cosmos-Predict2-2B-Text2Image** の派生モデルであり、該当する範囲で
  NVIDIA Open Model License の対象になり得ます。詳細は配布元の記載に従ってください。

## タグデータ(辞書の元データ)

- 辞書の元になるタグ数データは **Hugging Face の John Steward(HDiffusion)** さんの
  公開データに由来します。
  - Danbooru tag counts: https://huggingface.co/datasets/HDiffusion/historical-danbooru-tag-counts
  - Gelbooru tags: https://huggingface.co/datasets/HDiffusion/gelbooru-tags
- 本リポジトリはこのデータ(CSV)も、そこから生成した辞書も **同梱していません**。
  各自で上記から取得し、ローカルでビルドしてください。データセットのライセンス・利用条件は
  配布元の記載に従ってください。
- 自動ダウンロード機能を追加する場合も、それは利用者の環境で配布元から取得するための補助であり、
  本リポジトリが CSV や生成済み辞書を再配布するものではありません。ただし、取得元の規約・
  ライセンス・レート制限を迂回する目的で使わないでください。
- 2026-06-17 時点で、Hugging Face API 上では `historical-danbooru-tag-counts` に
  `apache-2.0` のライセンスメタデータがあります。一方で `gelbooru-tags` には明示的な
  ライセンスメタデータを確認できませんでした。明示条件が無いデータは、生成済み辞書を含めて
  リポジトリに載せない運用にしてください。

## プロンプトの知見

- `anima_pipeline/prompts/anima_rules.txt` の**タグの並び順(構成)**は、**Crody**(Team-C)さんが
  CivitAI で公開しているプロンプト解説に基づいています。「品質/レーティング → 人数・相互作用 →
  キャラごとに上から下へ(容姿・服)→ ポーズ → カメラ・背景 → ライティング/効果 → ネガティブ」
  という段組みの考え方は Crody さんの知見であり、本ツールはこの構成を **Anima 向けに言い換え・
  調整**して使っています。
  - 記事: Crody's Illustrious / NoobAI Image Generation Tips — https://civitai.com/articles/19107
  - 作者: https://civitai.com/user/Crody
- このほか、タグに無い対象を既知の特徴へ分解する/データセット・ポーズの制約/トークン長の目安/
  クオリティタグの傾向などは、**dskjal.com** の Anima 検証記事をはじめとするコミュニティの公開知見、
  および Anima の公式モデルカード(CircleStone Labs)に基づいています。
- いずれも原文の引用ではなく、知見を要約・再記述したものです。著者・検証者の皆さんに感謝します。

## このリポジトリのコード

- パイプラインの**コードは MIT ライセンス**で配布します(リポジトリ直下の `LICENSE` を参照)。
  MIT が対象とするのはこのリポジトリのコード(およびルール/お手本)のみで、Anima モデルや
  タグデータには適用されません(上記のとおり別ライセンス)。公開前に `LICENSE` の著作権者名を
  自分の名前またはハンドルに置き換えてください。

## 運用上の注意

- 既定のチャット用モデルは **Grok Build CLI** です。ローカルモデルに戻す場合も、
  無検閲(abliterated/heretic)系ではなく公式の instruct 系モデルを推奨します。
- アーティスト名指定は、本文中に明示された名前のみを拾う方式で、`USE_ARTIST_DICT = False`
  で無効化できます。生成物の権利・肖像・各種規約の遵守は利用者の責任です。
