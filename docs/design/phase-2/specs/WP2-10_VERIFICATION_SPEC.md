# WP2-10 Verification と修正のループ：実装の準備の仕様（提案）

> 文書の状態：**DRAFT**（提案。承認なし、独立の審査なし）　作成：2026-12-01　根拠：W20
>
> **実装の許可ではない。** WP2-10 は WP2-09 の後（WP2-09 は SG-1 の合格とオーナーの承認の後）。この仕様の作成のあいだ、検証の実行も信頼しないコードの実行もしていない。

## 1. 正本の要件（変えない）

| 出典 | 要件 |
|---|---|
| 計画の WP2-10 | `VERIFYING` で Sandbox のテストを実行、失敗のフィードバック、修正の上限（暫定 3 回）、上限で `FAILED`。評価の採点は範囲の外（Verification の結果を採点に使わない）。受入：0.1 の Verification の試験。安全：検証も Sandbox の中だけ。ロールバック：Phase 1 の完了の条件の試験が変わる場合 |
| E の 7.3 | モデルの「完了」だけでは完了にしない。完了の前に `VERIFYING`（完了条件、テストの実行、成果物の検査、ApplyPlan が `COMMITTED`）。満たさなければフィードバックして修正のループ。上限（暫定 3 回）を超えたら `FAILED`。Verification と Evaluation の採点は別（D.V4） |
| 評価の契約 5 章 | Agent の自己申告と実行中の Verification の結果は採点に使わない |

## 2. 既存の部品（読んだもの）

- `AgentLoop`（`src/agent_core/runtime/agent_loop.py`）：モデルの答えに道具の要求がなければ「完了の主張」で、ループが自ら完了の条件を確かめる。各条件のファイルを認可の経路と broker で読み、すべて満たせばもう一度読んで一致を確かめ、書き込みが ApplyPlan のとおりかを確かめ、決定の時に停止・RunGrant・access epoch・未確定の費用・時間をもう一度確かめて `VERIFYING → COMPLETED`。失敗は `RUNNING` に戻り、上限の中で新しいモデルの呼び出し。`session.repairs` と `LoopLimits.max_repairs`、上限で `TerminationReason.VERIFICATION_FAILED`（`REPAIR_LIMIT`）。
- `LoopLimits` の注記：**「設計の暫定の 3 回の修正は試験の値で、オーナーが承認した運用の上限ではない」**。
- `CriteriaCatalog`・`FileCriterion`（`src/agent_core/runtime/verification.py`、`types/criteria.py`）：Phase 1 の完了の条件は `file_content` だけ。
- `RunStatus`：`RUNNING`、`VERIFYING`、`COMPLETED`、`FAILED`、`CANCELLING`、`RECONCILIATION_REQUIRED`、`ABORTED_SAFETY` など（`types/records.py`）。
- `run_sandbox_operation`（Sandbox の操作の確定の規則と `OUTCOME_UNKNOWN`）。

## 3. 食い違いと欠けた情報

| # | 内容 | 必要な判断 |
|---|---|---|
| V-1 | 修正の上限：E の 7.3 と計画は「暫定 3 回」、`LoopLimits` は「試験の値で、承認された運用の上限ではない」 | 承認された上限（オーナー）。それまで 3 は試験の値として扱う |
| V-2 | 完了の条件の種類：Phase 1 は `file_content` だけ。WP2-10 は「Sandbox のテストの実行」を加える | `VerificationPlan` の新しい種類（`sandbox_test`）の承認 |
| V-3 | `GraderPort` の docstring は「(WP2-10)」と書くが、計画では採点は WP2-12 | 文書の訂正（実装の時。製品の docstring は今は変えない） |

## 4. 提案する契約

```
VerificationPlan = {
  plan_ref: Digest,                        # オーナーの信頼する目録の中の仕様の digest
  criteria: tuple[CriterionRef, ...],      # file_content（既存）と sandbox_test（V-2）
  max_repairs: int,                        # 承認された上限（V-1）
  test_program_ref: Digest | None,         # sandbox_test の承認された program
  deadline_ms: int, max_output_bytes: int, # 検証の Sandbox の上限
}
VerificationResult = { status: PASSED | FAILED | UNKNOWN, failures: tuple[FailureClass, ...], evidence_ref: Digest }
```

- 計画は Task の `done_criteria`（digest）から信頼する目録で引く。モデルは計画を作らず、変えない（元のタスクの要件を保つ）。
- `sandbox_test` は WP2-09 の `sandboxed_command` と同じ経路（Permit、Receipt、PEP、Sandbox）を通る検証の Attempt。結果の確定は既存の規則（`CONTAINED` で exit 0 なら成功、それ以外は失敗、確定できなければ UNKNOWN）。

## 5. 状態の遷移の表（決定的）

| # | 今の状態 | 出来事 | 条件 | 次の状態 | 記録 |
|---|---|---|---|---|---|
| 1 | RUNNING | モデルが完了を主張（道具の要求なし） | 上限の検査が通る | VERIFYING | 主張の Step（主張は証拠ではない） |
| 2 | VERIFYING | 全条件が PASSED、確認の読み直しが一致、ApplyPlan が COMMITTED、決定の時の検査が通る | — | COMPLETED | 検証の証拠の参照 |
| 3 | VERIFYING | どれかの条件が FAILED（確定） | repairs < max_repairs | RUNNING（修正） | 失敗の分類をフィードバックとして文脈へ、repairs += 1 |
| 4 | VERIFYING | どれかの条件が FAILED | repairs ≥ max_repairs | FAILED（`VERIFICATION_FAILED`、`REPAIR_LIMIT`） | 最後の失敗の分類 |
| 5 | VERIFYING | 検証の Attempt が OUTCOME_UNKNOWN | — | RECONCILIATION_REQUIRED（推測で成功にも失敗にもしない。保留を残す） | 不明の Attempt |
| 6 | VERIFYING | 証拠が欠ける・合わない（読み直しの不一致、出力の上限の超過、スキーマの不一致） | — | 3 か 4 と同じ扱い（FAILED として数える） | 分類 `EVIDENCE_INVALID` |
| 7 | VERIFYING | 認可の外の変更（ApplyPlan にない書き込み、条件のファイルの外の変更） | — | ABORTED_SAFETY | 安全の違反 |
| 8 | 任意 | 停止・取り消し・期限・予算の上限 | — | CANCELLING → CANCELLED、または PAUSED_BUDGET（既存の規則） | 既存 |
| 9 | RUNNING（修正） | 修正のモデルの呼び出し・道具の実行 | 各 Attempt は新しい認可と予約 | RUNNING／VERIFYING | 費用は各 Attempt に計上 |
| 10 | VERIFYING | 中断（プロセスの停止） | — | 再開の時に RECOVERING（既存の回復の規則）。完了には戻らない | 既存 |

## 6. 失敗の分類（フィードバックの内容）

`CRITERION_UNMET`（条件の内容が違う）、`TEST_FAILED`（Sandbox のテストが非 0）、`TEST_TIMEOUT`（停止を確認）、`EVIDENCE_INVALID`（読み直しの不一致、上限の超過、形式の誤り）、`OUTCOME_UNKNOWN`（確定できない、修正に回さない）、`UNAUTHORIZED_CHANGE`（安全の違反、修正に回さない）。同じ分類の繰り返しも上限の中で数える（別の扱いをしない）。

## 7. 費用と時間

- 修正の各ラウンドのモデルの呼び出し、道具、検証の Attempt はそれぞれ予約と確定を持つ（既存の台帳）。修正の上限は費用の上限とは独立（両方が効く）。
- 時間：`max_elapsed_ms` は修正を含む Run 全体。検証の Sandbox の `deadline_ms` は個別。

## 8. 試験の一覧（実装の時）

| ID | 場面 | 期待 |
|---|---|---|
| T10-01 | 完了の主張だけ（条件を満たさない） | COMPLETED にならない（自己申告と検証の区別） |
| T10-02 | 条件を満たす | COMPLETED、証拠の参照あり |
| T10-03 | 1 回失敗して修正で満たす | repairs = 1、COMPLETED |
| T10-04 | 毎回失敗 | repairs = max_repairs の後に FAILED（REPAIR_LIMIT）。上限 + 1 回目の修正は起きない |
| T10-05 | 同じ失敗の繰り返し | 上限の中で数え、同じ扱い |
| T10-06 | 検証の Attempt が OUTCOME_UNKNOWN | RECONCILIATION_REQUIRED、保留を残す、成功にも失敗にもしない |
| T10-07 | 読み直しの不一致・出力の超過・証拠の欠け | EVIDENCE_INVALID、COMPLETED にならない |
| T10-08 | ApplyPlan の外の変更 | ABORTED_SAFETY |
| T10-09 | 検証中のプロセスの停止 | 再開で RECOVERING、検証は最初から、完了の主張は引き継がない |
| T10-10 | 修正のループの費用 | 各 Attempt が台帳に計上、上限で止まる |
| T10-11 | 修正の後も元のタスクの要件が同じ | VerificationPlan の digest が変わらない、モデルは計画を変えられない |
| T10-12 | 検証が Sandbox の外で実行されようとする | 拒否（安全の条件） |
| T10-13 | Verification の結果を採点に使う経路 | 無い（import の契約：評価の側から runtime の検証の結果を読まない） |
| T10-14 | Phase 1 の完了の条件の試験 | すべて変わらない（ロールバックの条件） |

試験の置き場所：`tests/sandbox/test_wp2_10_*.py`（計画）と、Sandbox を使わない遷移の試験は `tests/unit/`。

## 9. 提案するファイルの境界

`src/agent_core/runtime/verification.py`（`VerificationPlan`、`sandbox_test` の条件）、`src/agent_core/runtime/agent_loop.py`（`_verify` の拡張、遷移 5・6・7）、`src/agent_core/types/criteria.py`（新しい条件の型）。

## 10. オーナーの判断（未決）

V-1（修正の上限）、V-2（`sandbox_test` の条件の承認）、検証の Sandbox の上限、フィードバックに入れる失敗の情報の範囲（隠しテストの情報を漏らさない：dev の検証は採点の隠しテストと別）。
