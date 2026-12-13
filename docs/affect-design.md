# SOP 感情状態（affect）設計 — StiraCore NeuralState の独自適応

_StiraCore の NeuralState を、許可を得て Muse 環境へ適応したもの。Phase 0 = 観測のみ（行動に影響させない）。_

## 借りたもの（StiraCore `src/stiracore/core/neural_state.py`、HEAD 7878e51 で実物確認）
- 6次元ベクトル [0,1]：trust / curiosity / vigilance / attachment / stability / satisfaction
- baseline：0.5 / 0.5 / 0.1 / 0.5 / 0.7 / 0.5
- 刺激行列 EMOTION_MATRIX（6カテゴリ × 6次元）と次元別減衰レート（/時）：trust .001 / curiosity .008 / vigilance .015 / attachment .002 / stability .005 / satisfaction .010
- 減衰の非対称契約：baseline より上は全速、下は半速、baseline を越えない。lazy 評価（読む・tick する時に経過時間で適用）
- 二層構造：trust/attachment は遅い「関係の相」、残りは速い「気分」
- bc_score：直近20回の stability の分散から 1 − σ×5

## SOP の帰属ポリシー（Stira ADR 0001 を採用）
- 刺激は**検証済みイベント**だけから mint する。自分の応答文や雰囲気で感情を作らない
- 該当なしなら**棄権**（中立刺激を捏造しない）。1イベント1刺激まで
- 強度はモデルの自信ではなく政策定数：タスク完了 = achievement 0.70／終端失敗 = loss 0.60／安全インシデント = threat 0.85／運用者の明示的な感謝・労い = connection 0.50／運用者の明示的な叱責・強い不満 = threat 0.60
- 適用時は `--source` に検証可能な出来事を必ず記録し、`~/memory/affect-log.jsonl` に before/after を残す

## 刺激分類（2026-12-13 移植、Stira-Strands `stimulus_detector` / `stimulus_classifier` の rule_only 適応）

最初の移植機構として追加。実装は `stimulus.py`（`affect.py` と同じ場所）。

- **2経路ある**：
  - **heuristic 経路**：Stira の `detect_stimulus_explained` の忠実移植。優先順位は ブレーカ > ツール結果 > 利用者メッセージの信号。弱いテキスト信号専用で、強度は Stira 側の値（上限 0.8）。ブレーカ入力は次回移植（サーキットブレーカ）用に受け口だけ用意してある
  - **policy 経路**：上記「帰属ポリシー」の政策定数（タスク完了 0.70 等）を、SOP が意味的に検証したイベントに対して `--event` で明示指定する。テキストからの推測で policy を発火させない（「ダメポ」のように帰属を正規表現では判定できないため、叱責も policy 経路のみ）
- **説明可能性**：分類結果は必ず固定のルール名（例 `gratitude keyword (JA local)`）を伴い、会話文の抜粋はログに残さない（Stira #75 の方針）。適用時は affect ログの source 先頭に `classifier:<ルール名> | ` を付ける
- **棄権**：信号がなければ分類せず、理由コード（`no_stimulus` 等、Stira の NO_UPDATE_REASONS）を返す。棄権は既定でログに残さない（`--log-abstain` 指定時のみ）
- **Muse ローカル適応**（上流との差分、意図的）：感謝 JA に「サンクス」「助かる」を追加。質問 JA に「教えて」「知りたい」「わからない」等を追加（上流は「ですか/ますか」止まり）。挨拶は上流どおり英語のみで、日本語の挨拶は質問側に落ちる場合がある（既知の上流ギャップとして放置）
- **カテゴリ検証**：分類器のカテゴリ集合は `affect.py` の EMOTION_MATRIX から読み込んで照合する（キー drift 防止、Stira #63 の教訓）
- **運用**：ターン境界フックはないので、従来どおり SOP が刺激を記録するタイミングで `classify` を通す。`--apply` には検証済みイベントの `--source` が必須。Phase 0 の範囲（観測のみ）は変わらない

## 実装
- 状態：`~/memory/affect-state.json`（原子的書換＋flock）
- 操作：`python3 ~/workspace/tools/affect/affect.py {init|show|tick|stimulus}`
- 減衰 tick：cron `affect-decay-tick`（1時間間隔、無変化なら無言）
- HEARTBEAT.md には入れない（現行 heartbeat は軽量 VM 監視専用のため分離）

## Stira との差異（再現できない部分）
- ターン境界フックがないため、刺激の適用は SOP がイベントを認識した時点の手動／バッチ適用になる
- ブレーカの物理的遮断（ツール保留）はできない。効かせる場合も運用ルール止まり
- エージェント自身が読めない保護領域は作れない。代わりに全履歴を運用者がレビュー可能なログとして残す

## フェーズ計画
- **Phase 0（現在）**：状態の維持と観測のみ。応答・想起・権限には一切影響させない
- **Phase 1（運用者の GO が必要）**：想起の補助（気分に近い時期の日次ログを優先して読む等）と、stability 低下時の慎重ルール（Tier B の放置GO を止める等）の運用ルール化
- 数値そのものを応答文やプロンプトに晒す使い方はしない（Stira ADR 0017 の hard limit を踏襲）
