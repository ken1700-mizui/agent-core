# D25：E-5 の再実行の前の最終の確認

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-28　承認：D25
> **GitHub Actions は実行していない。** E-5 の実行は別の承認。E-5 の成功は SG-1 の合格ではない。SG-1 の合格、Phase 2 の正式な完了は宣言しない。

## 1. 結果

| 項目 | 結果 | コミット |
|---|---|---|
| 開始の確認 | HEAD `9dc6291`、main `d0b8635`、Phase 1 `cfb31bf` がリモートと一致 | — |
| D25 の記録、機能の選別の方針、成果物の公開の前の検査、判定の条件の補足 | D1〜D24 は変えずに追記 | `ab55444` |
| 文書（計画、STATUS、この文書）と品質の検査の結果 | — | （このコミット） |

試験は **2979 件**（2970 ＋ 9）。既存の試験は削除・無効化していない。e5 の固定の一覧（39 件）の名前は変えていない。`test_e5_supervised_docker.py` の2件の確かめる内容を強めた（独立の停止の停止の確認の時刻、異常終了の後の停止の原因の記録）。

## 2. 成果物の保存の最終の修正

| 要件（D25） | 実装 | 試験（`test_e5_d25_artifacts.py`） |
|---|---|---|
| 検査の終わっていない成果物を公開しない | 試験と証拠は `e5-raw` に書き、upload しない。upload は検査済みの `e5-publish` だけ、staging の成功の後だけ | workflow の定義の試験 |
| 秘密情報を検出した成果物を upload しない | `tools/secret_scan.py` の規則と、DS と P2 の鍵の file の内容。見つかれば何も公開しない（所見はファイルと規則の名前だけ） | 秘密に似た文字列、鍵の内容 |
| 検査の処理の失敗でも公開しない | 例外、raw がない、読めない、などはすべて0でない終了で、`e5-publish` を残さない | raw がない時 |
| 検査済みの診断情報だけを保存 | 許可した種類の通常のファイル、UTF-8 で NUL なし、5 MiB まで。link、特殊なファイル、走査できないファイルは全体を拒否。許可しない種類は写さず名指す | 2進、link、許可しない種類 |
| 取れなかった項目を明示 | `collect_evidence.sh` の `collection-status.tsv`、`manifest.json` の `missing` | 足りない証拠 |
| 失敗を成功として扱わない | `--check-complete`：manifest がない、または足りない証拠があればジョブを失敗にする | 同上 |

実際の秘密は試験に使っていない（秘密に似た文字列は実行の時に組み立て、鍵は一時の偽の file）。

## 3. E-5 の判定の条件

- 39 件の固定の一覧（`tools/e5/expected_e5_tests.txt`）は変えない。
- **独立の停止**（`test_supervised_docker_the_supervisor_stops_it_alone_p1_and_p2_gone`）：
  - 停止の要求：KILL_REQUESTED の `kill_at_ms` が、登録から「期限 3000 ＋ 猶予 1000 ＋ 余裕 1000 ＝ 5000 ms」以上、＋3 tick（3000 ms）以内。
  - **停止の確認**：KILLED の `closed_at_ms` が、要求から `confirm_ms`（2000 ms）以内。KILL_UNCONFIRMED は失敗。
  - コンテナの実行の時間が、コンテナの中の時間切れ（期限 ＋ 5 秒）より短い。終了の code 137。
  - 結果は `independent_stop.json` の `deadline_check` に、各値と各条件の真偽で記録する。
- **Supervisor の異常終了の後の停止の原因**（`test_supervised_docker_a_supervisor_crash_never_leaves_it_unsupervised`）：`supervisor_crash.json` の `stopped_by` に、`restarted supervisor`、`systemd (KillMode=control-group ...)`、`in-container timeout`、`unconfirmed`（証拠が足りない。推測しない）のどれかを記録する。合否は「期限を越えて動かない」と「DS が OK か UNCONFIRMED_STOP で戻る」のまま。

## 4. 機能の選別の方針

`docs/design/core-extensions/FEATURE_SELECTION_POLICY.md`（APPROVED：方針だけ）。区分 A〜E、評価の基準（事業の価値 30、時間の削減 25、資産の再利用 20、実装の容易さ 15、維持の容易さ 10）、必須の条件（安全、ライセンス、既存の設計との整合）、自動では採用しない、優先する用途、当面の対象外。承認済みの設計と 21 WP は変えない。調査、区分の割り当て、追加の WP、実装はしていない。

## 5. 品質の検査

対象は `ab55444`（最後の試験と台本の変更。その後のコミットは文書だけ。8種類の検査は文書の後の HEAD でも同じ結果）。失敗は0件。

| 区分 | 結果 | 未実行（成功に数えない） |
|---|---|---|
| 8種類の検査（秘密の走査、lock、sync、ruff、format、mypy、import-linter（10 の契約）、pytest） | すべて成功。pytest 2850 passed | sandbox 56、simulation 34、e5 39 |
| A：nobody の clone、特権なし | 2844 passed | 特権の6、sandbox 56、simulation 34、e5 39 |
| B：root、特権の試験 | 6 passed | — |
| C：root、sandbox | 56 passed | — |
| D：simulation | 34 passed | — |
| E：`unshare -n`、既定 | 2850 passed | 同上 |
| F：`unshare -n`、sandbox | 56 passed | — |
| G：全体の1回目 | 2940 passed | **e5 39（E5_NOT_RUN：適合しない環境）** |
| H：全体の2回目 | 2940 passed | 同上 |
| I：Journal v3・v4 の互換 | 103 passed | — |
| J：予算と Recovery | 115 passed | — |

**未実行：** e5 の 39 件。適合する実環境で一度も実行していない試験を含む（A1 の製品の経路と独立の停止の6件など）。

## 6. E-5 の2回目の実行の承認の案

| 事項 | 内容 |
|---|---|
| workflow の完全な SHA | 最終の報告に書く（このコミットの後の HEAD。`e5_workflow_sha`） |
| 試験の対象の完全な SHA | 同じ（`e5_sha`）。`setup_host.sh`、`collect_evidence.sh`、`stage_artifacts.py`、A1 の製品の実装を含む |
| 試験 | `tools/e5/expected_e5_tests.txt` の 39 件 |
| リポジトリ | 公開（実行の直前にもう一度確かめる） |
| runner | 標準の `ubuntu-24.04` だけ。larger runner、self-hosted なし |
| 追加の課金 | なし（公開のリポジトリの標準の runner は無料。成果物は検査済みの小さな1つ、14日。実行の後に billable を記録。請求の画面はオーナー） |
| runner での設定 | D24 のとおり（`E5_E6_EXECUTION_PLAN.md` の 6.4）と、D25 の成果物の検査 |
| 判定の基準 | `E5_E6_EXECUTION_PLAN.md` の 6.3 と 7.2 |
| 失敗の時の停止 | 6.6。成果物は検査に通ったものだけを残す |
| 回数 | 1回 |

**承認の文案：**

> E-5 の2回目として、`.github/workflows/ci.yml` の `sandbox-e5` のジョブを、ブランチ `impl/phase-2-evaluation` で、`e5_sha` ＝ `e5_workflow_sha` ＝ ________（40 桁）を入力にして、手動で1回だけ実行することを承認する。同じ実行での `checks` のジョブを承認する。runner の中に限り、D24 と D25 で提出した OS の利用者と群、Docker（cgroupfs の driver）、systemd（A1 の unit）、cgroup の設定、成果物の検査を承認する。実行の直前に、SHA がリモートの HEAD と一致し、リポジトリが公開で、標準の runner に追加の課金がないことを確かめる。結果（39 件、A1、Supervisor 付きの Docker、独立の停止とその停止の確認の時刻、異常終了の後の停止の原因）は成功・失敗・未実行・未確認のまま報告し、失敗しても承認なしに再実行しない。E-5 の成功は SG-1 の合格として扱わない。
