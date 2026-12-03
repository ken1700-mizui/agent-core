# W25：WP2-10 の Verification と Correction の試作（仮の先行の開発）

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-03　根拠：オーナーの指示「W25：Verification and Correction Prototype」
>
> **これは WP2-10 の実装ではなく、受け入れられた機能でもない。** 承認された Gate が WP2-10 の実装を禁じているので、W25 の指示どおり interface design、synthetic test specifications、mock demonstration に限った。実行の経路には接続していない。W24・W25 はどちらも仮のもの。E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。

## 1. 起点と隔離

| 項目 | 値 |
|---|---|
| 起点 | W24 の commit `ed26b24e490391fb8cdc898c5b93186e1502d554`（`dev/parallel-wp2-09-prototype`。このブランチは変えていない） |
| 先行の設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4`（`docs/design/phase-2/specs/WP2-10_VERIFICATION_SPEC.md`（DRAFT）、計画の WP2-10 の節、設計書 E 7.3・E 29.5） |
| ブランチ | `dev/parallel-wp2-10-prototype`（ローカル、新規。push・merge はしていない） |
| 置き場所 | `tests/prototypes/wp2_10/`（`src/` の外。`agent_core` から import されない。`pyproject.toml`・import-linter の契約・依存・CI は変えていない） |
| STATUS.md | 変えていない（W24 と同じく、オーナーが認めた例外。記録はこの DRAFT に置く） |

## 2. Gate の確認（変えない）

- STATUS の Batch 3 の禁止、SG-1 の未受入、信頼しない code の実行の未承認、C-1〜C-4・V-1・V-2 の未決は、どれもそのまま。
- Permit、Receipt、reservation、実行の token、実行の権限は作らない。結果のどの型にもそれらの欄はない（試験で確かめる）。
- `sandbox_test` は実装しない。`SANDBOX_TEST` の基準は計画の段階で `SANDBOX_TEST_UNAPPROVED`（V-2）として阻む。
- 道具の実行、外部の command、network、model の呼び出し、file の自動の変更はしない。証拠はすべて手で書いた合成の値。

## 3. 構成

| file | 役割 |
|---|---|
| `model.py` | 概念の interface（本番の schema ではない）：`VerificationPlan`、`SyntheticExecutionEvidence`、`VerificationDecision`、`CorrectionProposal`、`CorrectionBudget`、`ReconciliationRequirement`、`Escalation`、`LoopState`、事象、`TransitionOutcome`、`UnsupportedTransitionError`。状態・終了の理由は本番の `RunStatus`・`TerminationReason`・`ApplyPlanStatus`・`ReconciliationTriggerReason` を読むだけで使う |
| `planner.py` | `plan_verification(selection, catalog, criteria, budget, task_ref)`：W24 の `SelectionResult` から検証の計画を作る。基準は信頼する catalog の代役から与え、選択や model からは取らない。書き込みを宣言する道具（`ToolManifest.declares_writes`）が選ばれていれば、COMMITTED の ApplyPlan を要る |
| `machine.py` | `start(plan)`・`step(state, event)`：純粋な関数。同じ入力に同じ結果 |
| `demo.py` | 6 つの合成の場面。W24 の 2 つの task の選択を W24 の mock catalog から計算し直し、計画へ流す |

### 3.1 計画を阻むもの（未解決の要件は明示の blocker にする）

| code | 条件 |
|---|---|
| `SELECTION_DIGEST_MISMATCH` | 選択の結果が自分の `decision_digest` と合わない |
| `SELECTION_UNSATISFIED` | 選択に満たされない段階がある（W24 の `UNSATISFIED`） |
| `UNKNOWN_SELECTED_TOOL` | 選ばれた pin が信頼する catalog に無い |
| `NO_CRITERIA` | 検証の基準が無い |
| `SANDBOX_TEST_UNAPPROVED` | `SANDBOX_TEST` の基準がある（V-2 未決） |

基準の id の重複は計画の誤りとして `ValueError` にする。

### 3.2 証拠の判断の優先の順（重いものから）

1. 計画外の変更がある → `ABORTED_SAFETY`（仕様の行 7）。修正も再試行もしない。
2. 出所・構造が不正（self-report、別の計画の digest、基準の結果の欠け・余り・重複）→ `INSUFFICIENT_EVIDENCE`（行 6 → 行 3/4 と数える）。
3. `UNKNOWN` の基準がある → `RECONCILIATION_REQUIRED`（行 5）。修正せず、再試行せず、推測しない。
4. 内容が不正（再読の不一致、出力の上限超え、schema の不正、要る ApplyPlan が COMMITTED でない）→ 行 6。
5. 確定の `FAILED` がある → `CONFIRMED_FAILURE`（行 3/4）。
6. 判断の時点の検査が通らない → `DEFERRED_TO_EXISTING_RULES`（`VERIFYING` のまま。既存の規則に任せる）。
7. それ以外 → `COMPLETED`（行 2）。

出所・構造の検査を UNKNOWN より先に置くのは、self-report や別の計画の証拠の「UNKNOWN」を信じて reconciliation を起こさないため。

## 4. 状態の遷移の表（試作が扱う範囲）

| 元の状態 | 事象・条件 | 先の状態 | 仕様の行 | 付くもの |
|---|---|---|---|---|
| RUNNING | `CompletionClaim` | VERIFYING | 1 | claim は証拠ではない |
| VERIFYING | 全基準 PASSED、信頼する証拠、検査すべて通過 | COMPLETED | 2 | — |
| VERIFYING | 確定の失敗、repairs < max | RUNNING（repairs + 1） | 3 | `CorrectionProposal` |
| VERIFYING | 確定の失敗、repairs ≥ max | FAILED（`VERIFICATION_FAILED`、`REPAIR_LIMIT`） | 4 | `Escalation(REPAIR_LIMIT)` |
| VERIFYING | `UNKNOWN` がある | RECONCILIATION_REQUIRED | 5 | `ReconciliationRequirement(OUTCOME_UNKNOWN)` |
| VERIFYING | 証拠の不正・不足 | 行 3 か 4 と同じ | 6 | `EVIDENCE_INVALID` |
| VERIFYING | 計画外の変更 | ABORTED_SAFETY（`SAFETY_ABORT`） | 7 | `Escalation(UNAUTHORIZED_CHANGE)` |
| RUNNING・VERIFYING・RECOVERING | `StopRequested`（STOP・REVOKE・EXPIRY） | CANCELLING | 8 | 既存の規則へ渡す |
| RUNNING・VERIFYING・RECOVERING | `StopRequested`（BUDGET） | PAUSED_BUDGET | 8 | 既存の規則へ渡す |
| VERIFYING | `ProcessInterrupted` | RECOVERING | 10 | claim を捨てる |
| RECOVERING | `Recovered` | RUNNING | 10 | repairs は保つ。新しい claim から検証し直す |
| VERIFYING | 判断の時点の検査が通らない | VERIFYING | — | 既存の規則に任せる |
| RUNNING・VERIFYING・RECOVERING | `PlanChangeRequest` | 変わらない | — | `REJECTED`（T10-11） |
| COMPLETED・FAILED・ABORTED_SAFETY・CANCELLED・RECONCILIATION_REQUIRED・CANCELLING・PAUSED_BUDGET | 何でも | — | — | `UnsupportedTransitionError` |
| 上に無い組み合わせ | — | — | — | `UnsupportedTransitionError` |

行 9（修正のたびに新しい承認と予約）は、この試作では**発行しない**。`CorrectionProposal.next_step` に「新しい model の呼び出しで、既存の規則のもとで新しい承認と予約が要る。ここでは発行しない。前の操作を自動で再実行しない」と書くだけ。

## 5. 試作の前提（承認なし。決めたことにしない）

- 修正の上限は必ず合成の入力（`CorrectionBudget(max_repairs)`、既定値なし。`source` は「synthetic input (V-1 unresolved)」）。計画の 3 は試験と実演の値であって承認された値ではない。
- 修正の提案の feedback は基準の id と失敗の種類だけ（隠れた試験の内容を漏らさないため。feedback の範囲は未決）。
- 証拠の出所は `TRUSTED_VERIFIER`（supervisor 側の検査の代役）と `AGENT_SELF_REPORT` の 2 つだけの仮の区別。
- `RECOVERING` から `RUNNING` へ戻すのは仕様の行 10 の「検証し直す」の仮の読み。本番の復旧の規則は変えない。
- 判断の時点の検査は 1 つの真偽値にまとめた（中身は既存の規則のもの）。
- W24 の選択の順位付けなど W24 の仮の前提は、ここでも仮のまま使う。

## 6. 仕様の受入の試験（T10）との対応（合成の部分だけ）

| T10 | 試作の試験 | 範囲 |
|---|---|---|
| 01 claim だけでは終わらない | `test_t10_01…`、`test_self_reported_evidence_is_insufficient` | 合成 |
| 02 基準を満たして完了 | `test_t10_02…` | 合成 |
| 03 一度失敗して修正 | `test_t10_03…` | 合成 |
| 04 上限で FAILED | `test_t10_04…`（上限 0・1・2 の境界） | 合成 |
| 05 同じ失敗の繰り返し | `test_t10_05…` | 合成 |
| 06 不明 → reconciliation | `test_t10_06…` | 合成。held cost の保持は文言だけ |
| 07 証拠の不正 | `test_t10_07…`（9 通り） | 合成 |
| 08 計画外の変更 → ABORTED_SAFETY | `test_t10_08…` | 合成 |
| 09 中断 → RECOVERING | `test_t10_09…` | 合成 |
| 10 費用 | なし | 対象外（費用の記録は本番の範囲） |
| 11 計画を model が変えられない | `test_t10_11…`、計画の digest の試験 | 合成 |
| 12 Sandbox の外の検証の拒否 | `SANDBOX_TEST_UNAPPROVED` の blocker だけ | V-2 未決のため本体はなし |
| 13 検証の結果から採点への経路なし | なし（試作は採点を import しない。import の allowlist で確かめる） | 間接 |
| 14 Phase 1 の基準の試験は変わらない | なし | 本番を変えていないので対象外 |

## 7. 試験と実演

- 試験：`tests/prototypes/wp2_10/test_w25_wp2_10_prototype.py`（53 件）。W24 の `tests/prototypes/wp2_09/test_w24_wp2_09_prototype.py`（26 件）も回帰として流す。
- 実演：`PYTHONPATH=src:tests python -m prototypes.wp2_10.demo`。場面は `verified_success`、`confirmed_failure_then_correction`、`unknown_outcome_reconciliation`、`exhausted_correction_budget`、`self_reported_success_rejected`、`blocked_planning_from_w24`。

## 8. 未決の判断と阻むもの

- V-1（修正の上限）、V-2（`sandbox_test`）、V-3（docstring）、検証の Sandbox の制限、feedback の範囲。
- C-1〜C-4（W24 から引き継ぐ）。
- 本番の WP2-10 は、STATUS の Batch 3 の禁止、SG-1 の未受入、信頼しない code の実行の未承認が解けるまで阻まれたまま。

## 9. 記録しないこと

- WP2-09・WP2-10 の受入、Gate の状態の変更、STATUS.md の更新。
