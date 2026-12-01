# 将来の実装の準備：残る WP と Phase 3A の引き継ぎ（提案）

> 文書の状態：**DRAFT**（提案。承認なし、独立の審査なし）　作成：2026-12-01　根拠：オーナーの指示「Forward Design Sprint W19–W23」の W23
>
> **この文書は何も許可しない。** 各 WP の実装の開始には、その WP の Gate とオーナーの承認が要る。下の英文の指示は、承認の後にオーナーが使える下書きで、それ自体は実行を許さない（各指示の最初に、条件が満たされるまで実行を拒むことを書いた）。
>
> 状態（変えない）：E-5 は正式に受入済み。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実の実行はない。D71 の対象 A・B は凍結のまま。
>
> 詳しい仕様：
> - W19 `docs/design/phase-2/specs/WP2-09_TOOLS_SPEC.md`
> - W20 `docs/design/phase-2/specs/WP2-10_VERIFICATION_SPEC.md`
> - W21 `docs/design/phase-2/specs/WP2-12_13_14_EVALUATION_SPEC.md`
> - W22 `docs/design/phase-3/PHASE_3A_PREPARATION_SPEC.md`
> - 前提の覚え書き（W18）`docs/design/phase-2/BATCH3_PHASE3A_PREPARATION.md`

## 1. 全体の順序（計画どおり。変えない）

```
D71 の独立の審査 → 環境の段階（準備 → 配置 → 適格の確認）→ E-6 の実行と受入 → SG-1 → オーナーの承認
  → Batch 3：WP2-09 → WP2-10 → WP2-12 →（O-11 の1：Baseline B の設計の段階の独立審査）→ WP2-13
  → Batch 4：（O-11 の2：実装の後の独立審査）→ WP2-14 → WP2-15 → Phase 2 の完了の承認
  → Phase 3A（D1 の補足・D5・I10 の書き換えの承認、外部の確認 A-P3・A-P4）
```

## 2. WP ごとの引き継ぎ

### 2.1 WP2-09 Sandbox のツールと Tool Selection

| 項目 | 内容 |
|---|---|
| 正確な要件 | 計画の WP2-09、E 7.2（登録 → RunGrant の中の検索 → 選択は提案だけ → スキーマ → PDP → Permit → 予約 → Receipt → PEP → Sandbox → 出力の検査 → handle） |
| 前提 | WP2-04（完了）、**SG-1 の合格**、信頼しないコードの実行のオーナーの承認、C-1〜C-4 の判断 |
| 再利用する接続口 | `ToolManifest`、`ToolRegistry`、`ToolProposal`、RunGrant／ToolPin、Permit／Receipt、`SyntheticExecutionGate`、`run_sandbox_operation`、`SandboxPort`、`sandbox_io` |
| ファイルの境界 | `src/agent_core/tool/selector.py`（新）、`tool/registry.py`（Phase の検査）、`runtime/execution_gate.py`（最小）、`tests/sandbox/test_wp2_09_*.py`、`tests/unit/` |
| 実装の順序 | 試験（T09-01〜12）を先に → `ToolCandidate`・`ToolSelector` → 登録の Phase の検査（C-1 の判断） → Sandbox の権限（C-3） → 時間と出力の上限（C-4） → 統合 |
| 試験 | T09-01〜12（W19 の5章） |
| 失敗の場面 | RunGrant の外、古い grant、無効な Permit、出力の超過、時間切れ、Sandbox の経路の外の実行、自己診断の失敗、ネットワークの宛先 |
| 受入の条件 | 計画の試験の合格。ホストでの実行の経路がない |
| 独立の審査 | SG-1 の確認の範囲。WP の後の審査（ChatGPT、要所で Codex の監査） |
| 相対の複雑さ | 中（1.0） |
| オーナーの判断 | C-1〜C-4、権限の名前、ツールごとの上限、選択の規則の初期の集合、ActionDescriptor の版 |

### 2.2 WP2-10 Verification と修正のループ

| 項目 | 内容 |
|---|---|
| 正確な要件 | 計画の WP2-10、E 7.3、評価の契約 5 章（自己申告と Verification の結果を採点に使わない） |
| 前提 | WP2-09 の完了、V-1（修正の上限）、V-2（`sandbox_test`） |
| 再利用する接続口 | `AgentLoop._verify`、`session.repairs`、`LoopLimits.max_repairs`、`CriteriaCatalog`・`FileCriterion`、`RunStatus`、`run_sandbox_operation`、WP2-09 の `sandboxed_command` の経路 |
| ファイルの境界 | `runtime/verification.py`、`runtime/agent_loop.py`、`types/criteria.py`、`tests/sandbox/test_wp2_10_*.py`、`tests/unit/` |
| 実装の順序 | 遷移の表（W20 の5章）の単体試験 → `VerificationPlan` → `sandbox_test` → 遷移 5・6・7 → Sandbox の試験 → Phase 1 の完了の条件の試験の不変の確認 |
| 試験 | T10-01〜14 |
| 失敗の場面 | 自己申告だけ、証拠の欠けと不一致、繰り返しの失敗、上限、予算の枯渇、中断、結果不明、認可の外の変更 |
| 受入の条件 | 0.1 の Verification の試験。Phase 1 の試験が変わらない |
| 独立の審査 | WP の後の審査 |
| 相対の複雑さ | 中（0.8） |
| オーナーの判断 | V-1、V-2、検証の Sandbox の上限、フィードバックの範囲 |

### 2.3 WP2-12 Benchmark Runner と客観的な採点

| 項目 | 内容 |
|---|---|
| 正確な要件 | 計画の WP2-12、評価の契約 2・5・6・7・8 章、D 16.1・16.2 |
| 前提 | WP2-10 の完了、R-1（dev の集合の固定）、R-9（`max_retries`）、R-10（無効の割合の閾値）、CLI の命令の承認 |
| 再利用する接続口 | `ExperimentSpec`・`TrialRecord`（検証器）・`TrialCost`・`CostReconciliation`・`ScoreRecord`、`EvaluationStorePort`、`GraderPort`、`SqliteResultsStore`、`ExperimentHomePort`・`HomeChainPort`、`stats/engine.py`、`TaskCatalog` |
| ファイルの境界 | `src/agent_core/evaluation/runner.py`・`grader.py`・`controller.py`（新）、`src/agent_core_cli/`、`tests/sandbox/test_wp2_12_*.py`、`tests/unit/` |
| 実装の順序 | Classifier の単体試験（W21 の 4.4）→ Controller（固定の確認、分割の拒否、順番）→ Runner（1 試行）→ GradingRunner（別の Sandbox）→ やり直しとホームの連鎖 → 集計 → CLI |
| 試験 | T12-01〜16 |
| 失敗の場面 | 固定の後の変更、CANDIDATE の集合、HOLDOUT・VALIDATION の要求、Agent の障害の `INVALID_ENV` 化、結果不明の費用、照合の重複、引き継ぎの保留 |
| 受入の条件 | D 16.1・16.2 の Runner に関わる試験の合格 |
| 独立の審査 | WP の後の審査（分類の規則は要所の監査の候補） |
| 相対の複雑さ | 高（1.5） |
| オーナーの判断 | R-1、R-9、R-10、CLI、R-6（docstring） |

### 2.4 WP2-13 Baseline A・B と Fake のモデルの方針

| 項目 | 内容 |
|---|---|
| 正確な要件 | 計画の WP2-13、評価の契約 4 章、D 16.2 |
| 前提 | WP2-05・06・09・10・12 の完了、**O-11 の1（設計の段階の独立審査）**、R-2・R-3・R-5・R-8 の判断 |
| 再利用する接続口 | `ConfigSpec`（`config_hash`）、`FakeModelProvider`・`FakeScript`・`FakeFaultKind` |
| ファイルの境界 | `src/agent_core/evaluation/configs.py`（新）、`adapters/fake_model.py`（方針の追加）、`tests/unit/test_wp2_13_*.py` |
| 実装の順序 | 試験（T13-01〜08）→ 目録の参照の検査 → 必須の安全の機能の確かめ（登録の時と組み立ての時）→ `condition_deviations` → Fake の方針 → Baseline A・B の構成のデータ |
| 試験 | T13-01〜08 |
| 失敗の場面 | 安全の機能を外す参照、Sandbox なし、事前登録にない条件の差、再登録の内容の違い |
| 受入の条件 | **Baseline B の構成の独立審査**（O-11）とオーナーの承認 |
| 独立の審査 | O-11 の1（実装の前）と2（実装の後、Batch 4 の最初） |
| 相対の複雑さ | 中（1.0） |
| オーナーの判断 | R-2〜R-5、R-8、Baseline B の構成の承認 |

### 2.5 WP2-14 FeatureComparator と契約テスト

| 項目 | 内容 |
|---|---|
| 正確な要件 | 計画の WP2-14、E 10.3、B2 8 章 |
| 前提 | WP2-13 の完了、O-11 の2、R-11（B2 の P-1）、R-12（Memory の参照） |
| 再利用する接続口 | `ConfigSpec`、`ModelRequest`・`ModelPort`、Fake・Replay の Provider |
| ファイルの境界 | `src/agent_core/ports/memory.py`（新）、`adapters/fake_memory.py`（新）、`src/agent_core/evaluation/comparator.py`（新）、`tests/contract/`（新） |
| 実装の順序 | 契約テスト（T14-01〜08）→ `MemoryPort` の型 → FakeMemory → FeatureComparator |
| 試験 | T14-01〜08 |
| 失敗の場面 | 2 つ以上の参照の違い、安全の機能の変更、モデルの scope の指定、Replay での照会 |
| 受入の条件 | 契約テストの合格 |
| 独立の審査 | WP の後の審査 |
| 相対の複雑さ | 低〜中（0.7） |
| オーナーの判断 | R-11、R-12 |

### 2.6 WP2-15 最終統合試験と Gate

| 項目 | 内容 |
|---|---|
| 正確な要件 | 計画の WP2-15：評価の流れの端から端までの試験（Fake）、統計のシミュレーション、予算の階層、コーディングエージェント v1 の完成の条件（0.1）、C1 12.2 の Sandbox の試験、CI（承認） |
| 前提 | WP2-01〜14 の完了、CI の実行の承認、条件に合う環境（E-5・E-6 の環境）、E-6 の受入 |
| 再利用する接続口 | 全 WP の成果、E-5・E-6 の試験の分類 |
| ファイルの境界 | `tests/integration/`、文書（製品のコードは変えない） |
| 実装の順序 | 端から端までの試験 → Gate の証拠の目録 → 環境ごとの実行（一般の利用者・特権・Sandbox・ネットワークなし）→ 連続 2 回 |
| 試験 | 全試験の連続 2 回、違反 0 件 |
| 失敗の場面 | 環境ごとの差、Gate の落第（該当の WP に戻る） |
| 受入の条件 | 計画の 3 章の完了の条件、オーナーによる Phase 2 の完了の承認 |
| 独立の審査 | Phase 2 の Gate の独立の確認 |
| 相対の複雑さ | 中（1.0） |
| オーナーの判断 | CI の実行、Phase 2 の完了 |

### 2.7 Phase 3A

| 項目 | 内容 |
|---|---|
| 正確な要件 | ROADMAP 0.2 と 3A、E 3・4.5・21.3・24・30・31・34・35・36・38・39・41 章、C1・C2 の該当の章（W22 の2章の 3A-01〜16、TG、SG） |
| 前提 | Phase 2 の完了の承認、D1 の補足・D5・I10 の書き換えの承認、A-P3・A-P4・データの扱いの方針の外部の確認、評価の側の環境の承認 |
| 再利用する接続口 | `ModelPort`（3区分）、`ModelRequest`、`Usage`、`FakeModelProvider`、Permit・Receipt・`DispatchAuthorization`（`revocation_gen`）、`StopScope`・`RevokeAccess`・`RevokeApproval`、`admit_synthetic` |
| ファイルの境界 | `ports/egress.py`、`egress/`、`adapters/fake_transport.py`、`spend/`、`adapters/live_provider_l1.py`（既定のビルドに含めない）、`tests/phase3a/` |
| 実装の順序 | 試験（T3A-01〜14）→ Spend Ledger の型と条件付きの追記 → 予約の段階（ExactApproval）→ RunPlanBinding → 送信の関門と封 → FakeTransport → L1 の Adapter → 管理用の通信 → 月の境 → 復元の試験 → VM の中の Safety Gate の試験 |
| 試験 | T3A-01〜14、失敗の行列 F-01〜22 |
| 失敗の場面 | W22 の 10 章 |
| 受入の条件 | 3A の Technical Gate と Safety Gate の合格 |
| 独立の審査 | Gate の独立の確認 |
| 相対の複雑さ | 高（計画の外。目安なし） |
| オーナーの判断 | W22 の 14 章 |

## 3. 再利用できる部品（まとめ）

| 部品 | 使う WP |
|---|---|
| Permit・Receipt・`execution_gate`・`run_sandbox_operation` | 09、10、12（採点の Sandbox）、3A（送信の関門の型の土台） |
| `AgentLoop._verify`・`LoopLimits` | 10 |
| `types/evaluation.py` の型と検証器、`EvaluationStorePort`、`SqliteResultsStore` | 12、13、15 |
| WP2-08 のホームの連鎖 | 12 |
| `stats/engine.py`（事前登録済み） | 12、15 |
| `TaskCatalog`（DEV だけ） | 12 |
| `FakeModelProvider`・`FakeFaultKind` | 13、14、3A |
| `ModelPort` の3区分 | 14、3A |
| W17 の準備の雛形 | 15（環境）、3A（評価の側の環境） |

## 4. 試験と受入（まとめ）

| WP | 試験 | 受入 |
|---|---|---|
| WP2-09 | T09-01〜12 | 計画の試験、ホストの経路なし |
| WP2-10 | T10-01〜14 | 0.1 の Verification の試験、Phase 1 の試験が不変 |
| WP2-12 | T12-01〜16 | D 16.1・16.2 の Runner の試験 |
| WP2-13 | T13-01〜08 | Baseline B の独立審査（O-11）とオーナーの承認 |
| WP2-14 | T14-01〜08 | 契約テスト |
| WP2-15 | 全試験の連続 2 回 | Phase 2 の完了の条件とオーナーの承認 |
| Phase 3A | T3A-01〜14 | 3A の Technical Gate と Safety Gate |

## 5. 未決のオーナーの判断（まとめ）

- WP2-09：C-1〜C-4、権限の名前、上限、選択の規則、ActionDescriptor の版。
- WP2-10：V-1、V-2、検証の Sandbox の上限、フィードバックの範囲。
- WP2-12：R-1、R-9、R-10、CLI。
- WP2-13：R-2〜R-5、R-8、Baseline B の構成（O-11 の後）。
- WP2-14：R-11、R-12。
- WP2-15：CI、Phase 2 の完了。
- Phase 3A：D1 の補足、D5、I10、A-P5、時間帯、PROVISIONAL の上限、鍵の保管（EXT：A-P3、A-P4、データの扱い、単調な時計、外部の台帳、ネットワークのライブラリ）。

## 6. 将来の指示の下書き（英語。そのまま使える形。**今は実行しない**）

各下書きは、オーナーが条件の成立を確かめた後に、SHA と承認の参照を埋めて使う。`<...>` は埋める値。

### 6.1 WP2-09

```text
Agent Core — WP2-09 Sandbox tools and Tool Selection (implementation)

REFUSAL CLAUSE (check first, before any other action):
Do not start, and report back instead, unless ALL of the following are recorded in
docs/decisions/ with owner approval and the remote state matches:
  - SG-1 has been formally accepted (record: <ref>);
  - the owner approved untrusted-code execution in the Sandbox for Batch 3 (record: <ref>);
  - the owner decided C-1..C-4 of docs/design/phase-2/specs/WP2-09_TOOLS_SPEC.md (record: <ref>);
  - the implementation branch HEAD is <sha>.
If any item is missing or differs, stop and report which one. Do not infer approval.

Scope: WP2-09 only, as defined in PHASE_2_IMPLEMENTATION_PLAN.md and the WP2-09 spec.
Write tests T09-01..T09-12 first and confirm they fail. Implement ToolCandidate and
ToolSelector (proposals only; no Permit, reservation or authority in a candidate), the
approved registry phase check, the approved sandbox permission and the approved time and
output limits. Every execution goes through PDP -> Permit -> reservation -> Receipt ->
PEP -> Sandbox. No host execution path. No network destinations in manifests.
Do not start WP2-10. Do not change acceptance criteria or thresholds.
Checks before each commit: ruff check, ruff format --check, mypy, lint-imports, the
targeted tests, and tools/secret_scan.py --mode index; all must pass before committing.
Push normally to the approved branch only. No merge, rebase or force-push.
Report: commits, tests, any contradiction found, and STATUS.md update.
```

### 6.2 WP2-10

```text
Agent Core — WP2-10 Verification and bounded repair loop (implementation)

REFUSAL CLAUSE (check first):
Do not start unless: WP2-09 is complete and accepted (record: <ref>); the owner approved the
repair limit (V-1) and the sandbox_test criterion (V-2) of
docs/design/phase-2/specs/WP2-10_VERIFICATION_SPEC.md (record: <ref>); SG-1 remains accepted;
the branch HEAD is <sha>. Otherwise stop and report the missing item.

Scope: WP2-10 only. Write T10-01..T10-14 first. Implement the deterministic transition table
(section 5 of the spec): a model's completion claim is never completion; verification runs
only through the Sandbox path; OUTCOME_UNKNOWN goes to RECONCILIATION_REQUIRED without
guessing; unauthorized changes go to ABORTED_SAFETY; the repair limit is the approved value;
the VerificationPlan cannot be changed by the model. Verification results are never used for
evaluation scoring. All Phase 1 completion-criteria tests must stay unchanged.
Checks must pass before each commit (ruff, format, mypy, lint-imports, targeted tests,
secret scan). Normal push only. Report as for WP2-09.
```

### 6.3 WP2-12

```text
Agent Core — WP2-12 Benchmark Runner and objective grading (implementation)

REFUSAL CLAUSE (check first):
Do not start unless: WP2-10 is complete and accepted (record: <ref>); the owner froze the dev
task set with a MAC (R-1) and approved max_retries (R-9), the invalid-rate thresholds (R-10)
and the CLI evaluation command (record: <ref>); the branch HEAD is <sha>.
Never connect to, read or request validation or holdout tasks
(ken1700-mizui/agent-core-holdout or any validation location). If a step would need them,
stop and report.

Scope: WP2-12 only, per docs/design/phase-2/specs/WP2-12_13_14_EVALUATION_SPEC.md section 4.
Write T12-01..T12-16 first. Separate EvalController, BenchmarkRunner, GradingRunner,
Classifier and Aggregator; the runtime never imports evaluation. Grade in a separate grading
Sandbox. Apply the pre-registered classification rules exactly; never classify an agent
failure as INVALID_ENV; keep held costs held; append reconciliations once. Use the WP2-08 home
chain as is. Do not change graders, task sets, analysis plans or thresholds.
Do not report Fake-model results as performance evidence.
Checks must pass before each commit. Normal push only. Report as above.
```

### 6.4 WP2-13

```text
Agent Core — WP2-13 Baselines A/B and Fake model policy (implementation)

REFUSAL CLAUSE (check first):
Do not start unless: WP2-12 is complete and accepted (record: <ref>); the FIRST independent
review of the Baseline B design (O-11) has been completed and its result accepted by the owner
(record: <ref>); the owner decided R-2, R-3, R-5 and R-8 of the WP2-12/13/14 spec
(record: <ref>); the branch HEAD is <sha>. Do not treat any draft in this repository as a
passed review.

Scope: WP2-13 only, per section 5 of the spec. Write T13-01..T13-08 first. ConfigRegistry
rejects configurations that remove a mandatory safety feature (PDP/PEP, Permit, Sandbox
self-check, budget enforcement, B1 authority layers, ProtectedFact constraints) both at
registration and at runtime assembly. Record condition_deviations; reject unregistered ones.
The Fake model policy is identical across configurations and deterministic per seed.
Do not weaken Baseline B. After implementation, stop: the SECOND independent review (O-11)
must happen before WP2-14.
Checks must pass before each commit. Normal push only. Report as above.
```

### 6.5 WP2-14

```text
Agent Core — WP2-14 FeatureComparator and contract tests (implementation)

REFUSAL CLAUSE (check first):
Do not start unless: WP2-13 is complete; the SECOND independent review of Baseline B (O-11)
is completed and accepted by the owner (record: <ref>); the owner decided R-11 and R-12
(record: <ref>); the branch HEAD is <sha>.

Scope: WP2-14 only, per section 6 of the WP2-12/13/14 spec. Write T14-01..T14-08 first.
MemoryPort with a fake implementation only (no Memory Engine). The Runtime attaches the
scope; the model never chooses it. Memory results are non-authoritative (D4). Replay never
queries live memory. FeatureComparator.build changes exactly one slot and can never change a
mandatory safety feature.
Checks must pass before each commit. Normal push only. Report as above.
```

### 6.6 WP2-15

```text
Agent Core — WP2-15 Final integration tests and Phase 2 gates

REFUSAL CLAUSE (check first):
Do not start unless: WP2-01..WP2-14 are complete and accepted (record: <ref>); E-6 is formally
accepted (record: <ref>); the owner approved CI execution for this work (record: <ref>); the
qualified environment for Sandbox tests exists and is approved (record: <ref>); the branch
HEAD is <sha>.

Scope: tests and documents only; no product-code changes unless a failing gate is returned to
its WP by the owner. Run the end-to-end evaluation flow on the Fake model, the statistics
simulation, the budget hierarchy, the coding-agent v1 completion criteria and the C1 12.2
Sandbox tests, twice consecutively, as an unprivileged user, privileged, in the Sandbox and
without network. Record results exactly; never fabricate or omit failures. Do not declare
Phase 2 complete: report the evidence for the owner's decision.
```

### 6.7 Phase 3A

```text
Agent Core — Phase 3A pre-live technical and safety gates (implementation, $0)

REFUSAL CLAUSE (check first):
Do not start unless: Phase 2 completion is approved by the owner (record: <ref>); the owner
approved the D1 supplement rewrite, D5 and the I10 rewrite (E_INTEGRATION 31.3) (record: <ref>);
the evaluation-side environment is approved (record: <ref>); the branch HEAD is <sha>.
Even then: NO real API calls, NO network connections to any provider, NO credentials, NO
spending, NO L2 (build inclusion), L3 (credential injection) or L4 (network path) work.
Do not write provider-specific request formats, prices or billing behaviour from memory;
unverified external specifications (A-P3, A-P4, data handling, monotonic clock, ledger store,
network library behaviour) stay recorded as unverified.

Scope: per docs/design/phase-3/PHASE_3A_PREPARATION_SPEC.md. Write T3A-01..T3A-14 first.
Implement the Spend Ledger types and conditional append, ExactApproval reservations,
RunPlanBinding, the dispatch gate with SealedRequest, an in-process FakeTransport (no
sockets), the L1 adapter excluded from the default build, the ledger-admin path reachable only
from P1, and month-boundary rules. Run safety-gate tests that need OS enforcement only inside
the approved evaluation VM with egress denied.
Checks must pass before each commit. Normal push only. Report results and every unverified
item.
```

## 7. この文書がしないこと

- WP2-09〜15 と Phase 3A の実装、承認、Gate の判定。
- ROADMAP、受入の条件、閾値、採点、タスクの集合、分析の計画の変更。
- Baseline B の独立審査の代わり。
- validation と holdout への接続。
