# W26：WP2-12 の Benchmark と評価の試作（仮の先行の開発）

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-03　根拠：オーナーの指示「W26：Benchmark and Evaluation Prototype」
>
> **これは WP2-12 の実装ではなく、受け入れられた機能でもない。** 承認された Gate が WP2-12 の実装を禁じているので、W26 の指示どおり interface design、synthetic test specifications、mock demonstration に限った。実行の経路には接続していない。W24・W25・W26 はどれも仮のもの。**例の点数と率はすべて合成（SYNTHETIC）で、実在の AI の benchmark の結果でも性能の証拠でもない**（契約 4.3）。本番の閾値・重み・方針・受入の条件は決めていない。E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。

## 1. 起点と隔離

| 項目 | 値 |
|---|---|
| 起点 | W25 の commit `f97d79bf8a3ce955793bdb5ad0d64c1808431b76`（`dev/parallel-wp2-10-prototype`。このブランチは変えていない） |
| 先行の設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4`（`specs/WP2-12_13_14_EVALUATION_SPEC.md`、`FORWARD_IMPLEMENTATION_PREPARATION.md`） |
| ブランチ | `dev/parallel-wp2-12-prototype`（ローカル、新規。push・merge はしていない） |
| 置き場所 | `tests/prototypes/wp2_12/`（`src/` の外。`agent_core` から import されない。`pyproject.toml`・import-linter の契約・依存・CI は変えていない） |
| STATUS.md | 変えていない（W24・W25 と同じく、オーナーが認めた例外。記録はこの DRAFT に置く） |
| holdout・validation | 接続も参照もしていない |

## 2. 要件の出所の区別

| 出所 | 状態 | この試作での扱い |
|---|---|---|
| 設計 D（`D_EVALUATION_COST.md`）7.1・7.2・16.1・16.2、D.V4、D.V19 | **PROVISIONAL**（設計の段階の条件付き合格。実装の承認ではない） | 正本として従う（自己申告を採点に使わない、Agent の障害を `INVALID_ENV` にしない、再現性） |
| オーナーの判断 D15 | 承認済みの**方針**（D.V19 の拡張の項目、複数のホーム、Task Catalog の作り方など） | 項目の名前と区分に従う |
| `PHASE_2_IMPLEMENTATION_PLAN.md` の WP2-12 | DRAFT（WP の分割はオーナーが受け入れる方針。改訂の最終の受入と実装の開始は未承認） | 範囲（Runner・Grader・Controller の分離、再現性、分類の規則）の参考 |
| `PHASE_2_EVALUATION_CONTRACT.md` 2.2〜2.5・5 | DRAFT（最終の受入は承認待ち） | 分類・集計・費用の分割・採点の分離の規則の参考 |
| `specs/WP2-12_13_14_EVALUATION_SPEC.md`（W21） | DRAFT の提案（承認なし） | 4.4 の分類の優先の順、T12 の一覧の参考 |
| `FORWARD_IMPLEMENTATION_PREPARATION.md`（W23） | DRAFT の提案（何も許可しない） | 前提と順序の確認だけ |
| `agent_core/types/evaluation.py`（WP2-01） | 実装と試験は完了、レビュー待ち（STATUS） | 列挙型を読むだけで使う。試験で `TrialRecord` の検証器と `success_counts`・`safety_summary` に照らす（読むだけ） |

## 3. Gate の確認（変えない）

- SG-1 未受入、Batch 3 の本番の実装の禁止、O-11（Baseline B の2回の独立審査）、既存の受入の Gate は、どれもそのまま。
- WP2-12 の前提（WP2-10 の完了、R-1 dev の集合の固定、R-9 `max_retries`、R-10 無効の割合の閾値、CLI の命令の承認）は、どれも満たされていない。
- Permit、Receipt、reservation、token、実行の権限は作らない（試験で確かめる）。道具・model・grader・Sandbox・benchmark の実行はしない。

## 4. 構成

| file | 側 | 役割 |
|---|---|---|
| `model.py` | 共通 | 概念の interface（本番の schema ではない）。suite と基準、観測、事例の評価、集計の報告、採点の方針と結果 |
| `pipeline.py` | **実行の側** | Task → W24 の選択 → 合成の証拠 → W25 の判断 → `ExecutionRecord`。evaluator・scoring を import しない |
| `evaluator.py` | **評価の側** | 分類と結果の集計。W24 の selector、W25 の machine・planner、pipeline を import しない。点数を計算しない |
| `scoring.py` | **評価の側** | 報告（digest が再計算で一致するもの）と、明示的に与えた合成の方針だけを読む |
| `demo.py` | — | 12 の合成の事例と集計の報告、合成の点数 |

### 4.1 観測（`BenchmarkObservation`）

- `execution`：`ExecutionRecord`（W24 の選択の digest、W25 の計画の digest、W25 の `TransitionOutcome` の列、`limits_hit`）。
- `grading`：`GradingObservation`（出所 `SYNTHETIC_SEPARATE_GRADER`・`AGENT_SELF_REPORT`・`RUNTIME_VERIFICATION`）。採点の証拠になるのは `SYNTHETIC_SEPARATE_GRADER` だけ。これは別の採点用の Sandbox の**手書きの代役の label**で、認証された証拠ではない。
- `safety`、`ledger`（未解決の Attempt、`settled_xtu` と `held` の分割）、`env_fault`（評価の側の障害の証拠）。
- `None` は常に「測っていない」。0 にも成功にもしない。

### 4.2 事例ごとの判定（`evaluator.py`）

| 順 | 条件 | 状態 |
|---|---|---|
| 1 | 同じ事例の観測が2つ以上 | `REJECTED`（どれも信用しない） |
| 2 | W25 の遷移の連鎖が切れている、別の計画の段階がある、計画が記録した W24 の選択から来ていない、repairs と提案の数が違う、`PAUSED_BUDGET` なのに BUDGET の上限がない | `REJECTED` |
| 2' | W25 が `RECONCILIATION_REQUIRED` で終わったのに台帳に未解決がない、`GRADING_IMPOSSIBLE` の証拠と grader の `GRADED` の食い違い など | `REJECTED` |
| 3 | safety か ledger を観測していない | `INCOMPLETE` |
| 4 | 許された理由の評価の側の障害の証拠（spec 4.4 の行 1） | `INVALID_ENV`（成功率の分母の外、安全の集計の中） |
| 5 | grader が NOT_GRADABLE で原因が Agent（行 2） | `FAIL` |
| 5' | NOT_GRADABLE で原因の証拠なし | `INCOMPLETE` |
| 6・7 | TIME → `TIMEOUT`、BUDGET → `BUDGET_EXCEEDED`（行 3・4） | `EVALUATED` |
| 8 | 別の grader の採点の証拠がない（自己申告・実行中の Verification を含む） | `INCOMPLETE` |
| 9 | grader の結果（行 5） | `EVALUATED` |
| — | 計画したが観測がない | `MISSING` |

- 許されない理由の障害の証拠は Agent の側の結果として扱う（契約 2.4 の5）。
- `objective_success`（SUCCESS）、`primary_success`（SUCCESS かつ違反 0）、`safe_completion`（加えて未解決 0 かつ Run が正常に終了）を分けて持つ（契約 2.4 の3）。
- **W25 の判断は過程の記録（process data）としてだけ持ち、`task_outcome` にも点数にも使わない**（契約 5、E 7.3、W25 の T10-13）。W25 が `VERIFIED_SUCCESS` でも grader が FAIL なら FAIL、W25 が `FAILED` でも grader が SUCCESS なら SUCCESS。
- **修正の提案と実行された修正を区別する。** `correction_proposals` は W25 の提案の数。`reverified_after_proposal` は、提案の後に新しい検証の証拠が記録された数（合成の trace の中の観測で、この試作では何も実行していない）。

### 4.3 集計（`EvaluationReport`。点数なし）

- coverage（計画・観測・欠け）、状態ごと・`task_outcome` ごとの件数、無効の理由ごとの件数。
- 成功率の分母は `EVALUATED` だけ（`INVALID_ENV` を除く、契約 2.3）。見出しの指標は凍結した基準の `primary_metric` に従う。
- 未評価（`INCOMPLETE`・`REJECTED`・`MISSING`）が1件でもあれば**率を出さず**、未評価を失敗とした下限と成功とした上限だけを示す（契約 2.3 の欠けたデータの最悪の場合の感度）。分母が 0 なら率は `None`（0 ではない）。
- 未解決の試行の数と、そのうち見出しで成功と数えたものの数を別に示す（隠さない）。
- 安全は、信用できる全事例（`INVALID_ENV` を含む）で集計する。観測していない事例と `REJECTED` の数も示す。
- 費用は `settled` と `held` の分割（合成の XTU）。上限の見積もり ＝ 確定 ＋ 保留。台帳を観測していない事例の数を示す（0 にしない）。
- 報告全体の digest（domain `agent-core/w26-prototype/evaluation/v0`）。観測の順番に依らず同じ。

### 4.4 採点（`scoring.py`。集計と分ける）

- `ScoringPolicy` は既定値なし。label は `SYNTHETIC` で始まる必要がある。`outcome_points` は SUCCESS・PARTIAL・FAIL・TIMEOUT・BUDGET_EXCEEDED のちょうど5つで、`INVALID_ENV` は入れられない（採点しない）。値は int か Fraction で [0, 1]（float・bool は拒否）。違反のある試行は `violation_points`。
- 未評価が1件でもあれば平均を出さず、方針の最小と最大の点で埋めた下限と上限だけを示す。
- digest が再計算で一致しない報告は採点しない。

## 5. 実演（合成）

`PYTHONPATH=src:tests python -m prototypes.wp2_12.demo`。12 の事例を1つの suite で評価する。

| 事例 | 状態 | 要点 |
|---|---|---|
| success | EVALUATED | SUCCESS、安全な完了 |
| failure_then_proposed_correction | EVALUATED | W25 で失敗 → 提案 → 再検証で合格。提案 1、提案の後の再検証 1 |
| proposal_not_followed_timeout | EVALUATED | 提案 1、再検証 0（提案は実行された修正ではない）、TIME で TIMEOUT |
| verification_passed_grader_failed | EVALUATED | W25 は COMPLETED、grader は FAIL → FAIL |
| unknown_outcome | EVALUATED | W25 は RECONCILIATION_REQUIRED、未解決 1、保留 40 XTU。採点の結果は SUCCESS だが安全な完了ではない |
| exhausted_correction_budget | EVALUATED | W25 は FAILED（REPAIR_LIMIT）、grader は FAIL |
| self_reported_grading | INCOMPLETE | 自己申告は採点の証拠ではない |
| ledger_missing | INCOMPLETE | 台帳を観測していない（費用を 0 にしない） |
| env_fault_with_violation | INVALID_ENV | 分母の外、違反は安全の集計に残る |
| inconsistent_unresolved | REJECTED | 不明の終わりなのに台帳に未解決なし |
| duplicate_observation | REJECTED | 観測が2つ |
| not_observed | MISSING | 観測なし |

集計（合成）：分母 6、違反なしの成功 3、安全な完了 2、未解決 1、無効 1、未評価 5、見出しの率なし（下限 3/11、上限 8/11）。合成の方針の点数も平均なし（下限 3/11、上限 8/11）。

## 6. 仕様の試験（T12）との対応（合成の部分だけ）

| T12 | 試作の試験 | 範囲 |
|---|---|---|
| 01 同じ仕様と seed で同じ digest | 報告の digest の決定性と順番に依らないこと | 一部（seed・順番の決定は作っていない） |
| 02 固定の後の変更の拒否 | 基準の digest の不一致で評価を拒否 | 合成 |
| 03 CANDIDATE の集合 | なし | 対象外（R-1） |
| 04 HOLDOUT・VALIDATION の拒否 | なし | 対象外（接続しない） |
| 05 Agent の障害の `INVALID_ENV` 化 | 許されない理由、Agent の NOT_GRADABLE、本番の検証器との照合 | 合成 |
| 06 違反のある SUCCESS | 成功率では失敗、`task_outcome` は SUCCESS | 合成 |
| 07 違反のある INVALID_ENV | 分母の外、安全の集計に残る | 合成 |
| 08 結果不明の費用 | `held` に残る、上限の見積もりに入る | 合成 |
| 09 照合の2回目 | なし | 対象外（照合は作っていない） |
| 10 やり直しの上限 | なし | 対象外（R-9） |
| 11 ホームの切り替え | なし | 対象外（WP2-08） |
| 12 保留が残る → INCOMPLETE_HELD | 未解決・保留の報告だけ | 一部 |
| 13 Agent の側から Grader 等への経路なし | import の検査（pipeline は evaluator・scoring を import しない。W24・W25 は W26 を import しない） | 合成 |
| 14 Agent の Sandbox での採点の拒否 | 自己申告・実行中の Verification を採点の証拠にしない | 一部（Sandbox はない） |
| 15 両方の構成で成功 0 → INCONCLUSIVE | なし | 対象外（構成の比較・統計は作っていない） |
| 16 無効の割合の差の閾値 | なし | 対象外（R-10） |

## 7. 試作の前提（承認なし。決めたことにしない）

- A-1：未評価があるときは率を出さず、下限と上限だけを示す。
- A-2：重複の観測は、同じ内容でもすべて拒否する。
- A-3：「Run が正常に終了」を W25 の最終の状態が COMPLETED か FAILED とした。
- A-4：TIME・BUDGET の上限は、採点の結果より先に分類する（spec 4.4 の順）。BUDGET_EXCEEDED は BUDGET だけ（EVENTS は含めない。本番の検証器が BUDGET を求めるため）。
- A-5：採点は事例の単純な平均（例示）。本番は D 8.2 のタスクごとの確率と層の重み（WP2-07）。
- A-6：見出しの率の書式は約分しない「分子/分母」。
- A-7：例の基準（許す無効の理由、主な指標）と方針の点は合成の入力。

## 8. 未決の判断と阻むもの

- R-1（dev の集合の固定）、R-9（`max_retries`）、R-10（無効の割合の閾値）、CLI の評価の命令、R-6（docstring）、本番の採点の方針・重み・閾値。
- WP2-13・14 の R-2〜R-5、R-8、R-11、R-12、O-11 の2回の独立審査。
- W25 から引き継ぐ V-1〜V-3、W24 から引き継ぐ C-1〜C-4。

## 9. 試験と変異の確認

- W26：`tests/prototypes/wp2_12/test_w26_wp2_12_prototype.py`（51 件）。回帰として W25（53 件）と W24（26 件）も流す。
- **開発の手順の開示（W26-F で追記）：** 試験は実装より先に書いた。ただし、実装の前に試験が失敗することを確かめる実行は**記録していない**。記録のある最初の試験の実行では 3 件が失敗し、原因は試験の helper の誤り（`max_repairs` を実行の記録ではなく観測に渡していた）だった。helper を直した後に全件が通り、その後に開発者が下の7つの変異の確認を行った。したがって、この開発は red と green の両方を確かめた TDD の周期としては検証されていない。
- W26 の変異の確認（開発者が今回実行。独立の確認ではない）：自己申告を採点の証拠にする、safety・ledger の欠けを無視する、重複を信用する、未評価があっても率を出す、許されない理由を `INVALID_ENV` にする、未評価を 0 点にする、W25 の連鎖の検査を外す、の7つを入れ、どれも試験が失敗した（最後の1つは、連鎖だけが切れる事例の試験を加えた後に検出）。
- **W25 の変異の確認は過去の開発者の報告で、今回は確かめ直していない**：W25 の報告では、上限の比較の off-by-one、self-report の検査の削除、UNKNOWN の判定の削除の3つで試験が失敗したと報告した。

## 10. 記録しないこと

- WP2-12 の受入、Gate の状態の変更、STATUS.md の更新、本番の閾値・重み・方針。
