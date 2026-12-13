# Stira-Muse

[English](README.md) | **日本語**

Stira（StiraCore / Stira-Strands）の機構を、Muse（Meta のパーソナルエージェント基盤）の部品で再表現したカスタマイズ版。

KIRO 版（[Stira-KIRO](https://github.com/Resolver-TNG/Stira-KIRO)）と同じ「プラットフォーム版」の作り方をしている。元の Python コードを持ってくるのではなく、**機構の核だけを取り出し、対象プラットフォームの仕組み（ファイルベースの記憶、ツール、cron、Space）で組み直す**。

![記憶Bookボードの本棚表示（サンプルイメージ）](docs/images/sample-bookshelf.png)

## 入っているもの

### 感情状態と刺激分類（`tools/affect/`）

- `affect.py` — StiraCore の NeuralState（6次元＋刺激行列＋非対称減衰＋bcScore）をファイルベースで適応したもの。状態は JSON、履歴は JSONL ログ
- `stimulus.py` — Stira の刺激分類（`stimulus_detector` / `stimulus_classifier` の rule_only モード）の適応。2経路ある：
  - **heuristic**：Stira のルールの忠実移植（優先順位は ブレーカ > ツール結果 > メッセージ信号）。弱いテキスト信号専用
  - **policy**：帰属ポリシーの政策定数を、エージェントが意味的に検証したイベントにだけ適用する。テキスト推測で発火させない
- 分類結果には必ず固定のルール名が付き、会話文の抜粋はログに残らない。信号がなければ理由コードつきで棄権する
- 設計の詳細は `docs/affect-design.md`

### 章ベース記憶（`tools/memory-chapters/`、`docs/chapters-format.md`）

Stira-KIRO の章／現在地／3層制御の適応。

- エピソードを「状況 → 判断 → 結果 → 学び ＋ 葉（原子的な事実）」の**章**に蒸留し、テーマごとの **Book** に Markdown で蓄える
- 各 Book の先頭には**現在地**（最終更新／今どこ／判断の流れ／直近の学び／最新の葉）を置く。モデルを呼ばない規則生成で、章の追加たびに決定的に作り直される
- 読み順は3層：**芯**（人格と核の記憶）→ **現在地** → **章**（必要なときだけ開く）。物語が芯より上に立つことはない
- `examples/chapters/` に形式のサンプルがある

## 図解

記憶の3層構造：

![記憶の3層構造](docs/images/logic-memory-layers.png)

刺激分類の流れ：

![刺激分類の流れ](docs/images/logic-stimulus-flow.png)

感情状態の仕組み：

![感情状態の仕組み](docs/images/logic-affect-state.png)

## 設計原則

- **機構の移植であって、コードの移植ではない**：プラットフォームごとに部品が違うので、核の考え方だけを持ち込む
- **観測のみから始める**：感情状態は Phase 0 として観測専用にし、行動・想起・権限へは影響させない。効かせる段階は人間の GO を挟む
- **帰属ポリシー**：刺激は検証済みイベントだけから作る。自分の応答文や雰囲気で感情を作らない
- **Text > Brain**：記憶の正本は Markdown ファイル。派生した要約が正本を上書きしない

## 状態

個人環境（Muse 上のエージェント SOP）で運用中のものを、公開用に切り出したドラフト。パスや運用名など、環境依存の記述が残っている箇所がある。

## ライセンス

Apache-2.0。設計の出典である StiraCore も Apache-2.0（詳細は `NOTICE`）。
