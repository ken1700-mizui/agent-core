# W29：合成の Agent Core の統合の実演（WP2-15 に向けた仮の先行の開発）

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-03　根拠：オーナーの指示「Agent Core — W29: Integrated Synthetic Agent Core Demonstration」
>
> **これは WP2-15 の実装でも完了でもなく、Phase 2 の Gate の結果でもない。** 試作の完了は WP2-15 の完了ではない。SG-1 は未受入で、Batch 3 の本番の実装は禁止のまま。W29 の指示どおり、`src/` の外の隔離した合成の試作、interface design、mock demonstration に限った。実行の経路には接続していない。W24〜W29 はどれも仮のもので、受け入れられていない。
>
> **合成の結果は実際の AI の性能を示さない。** 実行の観測も採点も手で書いた fixture で、どのモデル・道具・採点器・Sandbox・benchmark も動かしていない。比較の数字（例えば −0.5）は W28 の手で書いた規則と事例をそのまま映すだけで、統計の結論は出さない（`statistical_conclusion` は常に `NOT_DRAWN`）。実際の AI の改善を主張しない。
>
> **digest の一貫性は認証ではない。** W29-B の整合の検査は、記録どうし、記録と fixture の内容の digest の一貫性を確かめるだけで、署名も MAC もない。fixture を最初から一貫して書き換えれば検査を通る（試験で示した）。`evidence_authenticated` は常に `false`。
>
> **合成の宣言は本番の安全の証拠ではない。** 安全の機能の宣言、Runtime の宣言、Sandbox の profile は手で書いたラベルである。何も許可せず（Permit、Receipt、reservation、token、実行の権限を作らない）、運用の権限も作らない。受入と権限の欄はどれも `false` か `None`。
>
> **Baseline B の本番の構成は作っていない。** O-11（Baseline B の2回の独立審査）はそのまま。オーナーの未決の判断は決めていない。Gateway・SAG の仕様の食い違いはそのまま残す。E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。
>
> **W31 による訂正（2026-12-03 追記）**：W30 の独立の審査が W29 に3件の指摘をした（W30-01 MEDIUM：状態に依る公開の契約がなく、BLOCKED に替えた完了の run を受け入れ、REJECTED の run が返す object に評価を残した。W30-02 MEDIUM：`attempts_not_applied` の差し替えと `case_runs` の重複を受け入れた。W30-03 LOW：成功の場面の説明が「修正した」と読めた）。W31 で訂正し、`W31_W30_INTEGRITY_CORRECTIONS.md` に記録した。**この文書の 1〜13 章は W29 の時点の記録としてそのまま残す**（試験の数、変異の結果、sha256、出力の例は W29 の時点の値）。訂正の後の振る舞いと値は 14 章と W31 の文書を見ること。
>
> **W33 による訂正（2026-12-03 追記）**：W32 の独立の審査が W31 の後の W29 に4件の指摘をした（MEDIUM：要求・登録・状態の対応、fixture の母集団。LOW：計数の型、withheld の診断の書式）。W33 で訂正し、`W33_W32_INTEGRITY_CORRECTIONS.md` に記録した。1〜14 章は W29・W31 の時点の記録として残す。W33 の後は 15 章。

## 1. 起点と隔離

| 項目 | 値 |
|---|---|
| 起点 | W28 の commit `1d0141e1222db3c017ef56d039d7aa56074a5f05`（`dev/parallel-wp2-14-prototype`。このブランチは変えていない） |
| 先行の設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4`（`docs/design/phase-2/FORWARD_IMPLEMENTATION_PREPARATION.md` の 2.6・6.6） |
| ブランチ | `dev/parallel-wp2-15-prototype`（新規） |
| 置き場所 | `tests/prototypes/wp2_15/`（`src/` の外。`agent_core` から import されない。`pyproject.toml`・import-linter の契約・依存・CI・安全の仕組み・Gate は変えていない） |
| W24〜W28 の file | 変えていない（読んで import するだけ。`git diff 1d0141e -- tests/prototypes/wp2_09 … wp2_14 src` が空であることを確かめた） |
| STATUS.md | 変えていない（W24〜W28 と同じく、オーナーが認めた隔離の例外。記録はこの DRAFT に置く） |
| holdout・validation | 接続も参照もしていない。実際のモデル・道具・採点器・Sandbox の実行・benchmark・有料の API は使っていない |
| 並行の作業 | D87 の安全の開発の作業を含む他のブランチには触れていない |

## 2. 要件の出所と承認の状態

| 出所 | 状態 | この試作での扱い |
|---|---|---|
| オーナーの W29 の指示 | 承認された**作業の指示**（試作に限る） | W29-A〜D、実演、試験、文書、条件付きの push の範囲 |
| `PHASE_2_IMPLEMENTATION_PLAN.md` の WP2-15 の行と 3 章 | 計画（WP2-15 の開始は未承認） | 受入の条件との対応（7 章）の基準。実装の範囲には入れない |
| `FORWARD_IMPLEMENTATION_PREPARATION.md` 2.6・6.6（`39d929f`） | DRAFT の準備の記録（承認なし） | 前提（WP2-01〜14 の完了、CI の承認、条件に合う環境、E-6 の受入）が満たされていないことの確認 |
| `PHASE_2_EVALUATION_CONTRACT.md` | DRAFT | 採点は実行時の検証から独立すること、Fake は性能の証拠ではないこと |
| W24〜W28 の試作 | 仮、未受入 | interface をそのまま呼ぶ（4.1 の一覧）。複製しない |

### 2.1 WP2-15 の要件の分類

| WP2-15 の要件（計画の行と 3 章） | 分類 | 理由 |
|---|---|---|
| 評価の流れの端から端までの試験（Fake） | **合成で一部を示せる** | W24→W25→W26→W27→W28 を1つの型付きの要求で通した。ただし Fake の model provider・本番の Runner・`tests/integration/` ではない |
| 統計のシミュレーション（D 16.1） | **阻まれる** | WP2-07 の事前登録と閾値（R-10）が未承認。判定の関数を呼ばない |
| 予算の階層の試験 | **阻まれる**（W29 では作らない） | 本番の Cost Engine（WP2-08）と予算の強制は範囲の外（指示 9）。強制の有無を報告するだけ |
| コーディングエージェント v1 の完成の条件（0.1） | **一部だけ合成、残りは阻まれる** | Tool Selection・Verification と修正・構成の組み立ては合成。Context v1 は W28 の合成の規則だけ。Planning v1 はラベル。Sandbox の中のシェル・Baseline B・Cost Engine は阻まれる |
| C1 12.2 の Sandbox の試験、P-5 の18項目 | **阻まれる** | SG-1 未受入、条件に合う環境（E-6）未受入、Sandbox の実行は禁止 |
| SG-1 の独立した確認 | **阻まれる** | 未受入 |
| Baseline B の確認（O-11 を含む） | **阻まれる** | 2回の独立審査が未了。本番の構成を作らない |
| 全試験の連続2回・8種類の検査・CI | **この試作では行わない** | 全 repository の試験は指示で禁止。CI は未承認。W29 の file だけを連続2回流した |
| 違反 0 件 | **合成だけ** | 合成の宣言の検査。本番の安全の証拠ではない |
| 主張しないこと | **守った** | 実際の性能の向上、完全な隔離を主張しない |

### 2.2 食い違い（決めない）

- **Gateway・SAG**：必須の安全の機能は D 4.1 では8つ、契約 4.1 と spec 5.2 では6つ。W27・W28 と同じく大きいほうを求め、未解決の要件（`GATEWAY_SAG_DISCREPANCY`）として報告に残す。
- **R-12（memory の slot）・R-11（`MemoryPort` の型）**：W28 の偽の `MemoryPort` は使わない。未決のまま。
- **V-1（修正の予算の出所）・V-2（`sandbox_test` の基準）**：修正の上限は構造化した課題の入力の値で、承認された値ではない。`sandbox_test` の基準は W25 の `SANDBOX_TEST_UNAPPROVED` で止まる。

## 3. 許可の範囲（変えない）

- SG-1 未受入、Batch 3 の本番の実装の禁止、O-11、既存の受入の Gate は、どれもそのまま。
- 本番の Baseline B の構成は作らない。R・V・C の各系列の未決の判断は決めない。
- 必須の安全の機能を外さず、無効にせず、迂回しない。安全の宣言が欠けると何も始めない。
- 自然言語の課題の実行は作らない。入口は型付きの `IntegrationRequest` だけ（文字列や dict は `TypeError`）。
- 本番の記憶、認証、予算の強制、統計の engine は作らない（指示 9）。合成の認証の仕組みも加えていない。
- 実行の観測は手で書いた fixture。不明の結果を自動で再試行しない。修正の提案を実行された修正と数えない。

## 4. 構成

```
IntegrationRequest（型付き。scenario_id, StructuredTask, ConfigDescription, SyntheticRuntimeManifest,
                    availability, case_ids, ExecutionFixture, GradingFixture, ScoringPolicy, ComparisonSpec?）
  │ orchestrator.run_integrated
  ├─ intake：母集団（重複・外来・欠け）、出所の分離（execution と grading の source_id が違う）→ 失敗は REJECTED
  ├─ W27 ConfigRegistry.register → 拒否は BLOCKED（CONFIG_REJECTED）
  ├─ Runtime の宣言（MANDATORY_SAFETY）→ 欠けは SAFETY_DECLARATION_INCOMPLETE
  ├─ W24 select_tools（提案だけ）→ TOOLS_MISSING / AUTHORIZATION_UNRESOLVED
  ├─ W25 plan_verification（観測の前に固定）→ SANDBOX_TEST_UNAPPROVED は AUTHORIZATION_UNRESOLVED
  ├─ 構成の検査：道具の目録が能力を持つか、観測が登録した構成・model profile の下か → BLOCKED
  ├─ case ごと：W25 start/step に fixture の試行を、run が RUNNING の間だけ適用（閉じたら残りは適用しない）
  │            ＋ 独立の採点の fixture → W26 BenchmarkObservation
  ├─ W26 freeze_suite / evaluate / score、W27 bind_report
  ├─ W28 FeatureComparator.build → runner.execute（両側）→ compare（同じ構造化した課題）
  └─ W29-B verify_integration → 失敗は REJECTED（評価・得点・binding・比較を保留して表示しない）
render.render_text / IntegratedRun.as_dict → 人の読む報告と機械の読む報告（再現の digest 付き）
```

| file | 役割 |
|---|---|
| `model.py` | 入力の型（検査付き）、結果の型、`FindingCode`・`IntegrityCode`、受入の欄、報告の本体、限界、未解決の要件 |
| `stages.py` | W24〜W28 の interface を呼ぶ段の関数（実行と整合の検査の両方で同じ関数を使う） |
| `orchestrator.py` | `run_integrated`（W29-A の唯一の入口） |
| `integrity.py` | `verify_integration`・`reverify`（W29-B） |
| `render.py` | 決定的な人の読む報告（W29-D） |
| `scenarios.py` | 手で書いた合成の fixture |
| `demo.py` | 12 の場面の実演（`--json` で機械の読む出力） |
| `test_w29_wp2_15_prototype.py` | 51 件の試験 |

### 4.1 W24〜W28 への依存（正確な一覧。複製していない）

| module | 使う名前 |
|---|---|
| `prototypes.wp2_09.catalog` | `mock_catalog`, `mock_grant` |
| `prototypes.wp2_09.model` | `Availability`, `ReasonCode`, `SelectionResult`, `SelectionStatus`, `TaskInput`, `TaskStep` |
| `prototypes.wp2_09.selector` | `select_tools` |
| `prototypes.wp2_10.machine` | `start`, `step` |
| `prototypes.wp2_10.model` | `BlockerCode`, `CompletionClaim`, `CorrectionBudget`, `CriterionEvidence`, `CriterionKind`, `CriterionOutcome`, `CriterionRef`, `EvidenceSource`, `EvidenceSubmitted`, `FailureClass`, `PlanningResult`, `SyntheticExecutionEvidence`, `TransitionOutcome`, `VerificationPlan` |
| `prototypes.wp2_10.planner` | `plan_verification` |
| `prototypes.wp2_12.evaluator` | `evaluate` |
| `prototypes.wp2_12.model` | `BenchmarkCase`, `BenchmarkObservation`, `BenchmarkSuite`, `CaseStatus`, `EvaluationReport`, `ExecutionRecord`, `GradingObservation`, `GradingSource`, `LedgerObservation`, `SafetyObservation`, `ScoreResult`, `ScoringPolicy`, `freeze_suite` |
| `prototypes.wp2_12.pipeline` | `CRITERIA`（W25 の検証の基準） |
| `prototypes.wp2_12.scoring` | `score` |
| `prototypes.wp2_13.catalog` | `synthetic_catalog` |
| `prototypes.wp2_13.model` | `ConditionSet`, `ConfigBoundReport`, `ConfigDescription`, `ConfigRole`, `MANDATORY_SAFETY`, `RegistrationResult`, `RunConditions`, `SyntheticRuntimeManifest`, `canonical_digest` |
| `prototypes.wp2_13.pipeline` | `CRITERIA`（評価の基準）, `bind_report` |
| `prototypes.wp2_13.registry` | `ConfigRegistry` |
| `prototypes.wp2_13.responder` | `SyntheticResponder` |
| `prototypes.wp2_14.comparator` | `FeatureComparator` |
| `prototypes.wp2_14.model` | `DeclaredRun`, `FeatureChange`, `FeatureComparisonResult`, `FeatureSlot`, `Reason`, `ReasonCode`, `RunInputs` |
| `prototypes.wp2_14.runner` | `CATALOG_AVAILABILITY`, `FeatureCase`, `GRADER_VERSION`, `RunRecord`, `RunRefusedError`, `SEEDED`, `execute`, `inference_ref`, `population_digest` |

`agent_core` からは型だけ（`types.evaluation`, `types.records`, `types.tools`, `types.transitions`）。import の許可の一覧を試験で確かめる（実行・ネットワーク・subprocess・`agent_core` の実行の module を import しない）。

W29 が新しく持つ glue は、fixture の試行から W25 の合成の証拠を作る `_evidence`、1つの事例を W25 の遷移に通す `replay_case`、W28 の宣言を書く `declare` だけである。

### 4.2 W29-B：整合の検査

`verify_integration` は run の要求から、同じ段の関数で、各記録があるべき姿を作り直して比べる。

| 対応 | 検査 |
|---|---|
| 課題 | W24 の選択の `task_id`、W25 の計画の `task_ref` |
| 事例の母集団 | 観測の重複（`RECORD_DUPLICATE`）、外来（`RECORD_FOREIGN`）、欠け（`RECORD_MISSING`）。intake でも execution・grading の fixture を同じく検査 |
| 構成 | 登録し直した digest、suite の事例の `config_label`、binding の構成、比較の base |
| 選択・計画 | 選択の digest の再計算と作り直し、計画の作り直し、計画が選択の digest を名指すこと |
| 実行・採点の観測 | case ごとに execution・grading・safety・ledger・env_fault を fixture から作り直して比べる（`RECORD_SUBSTITUTED`） |
| 修正の提案と後の観測 | 状態の `repairs` が提案の数と一致すること、適用した試行の数が遷移の数と合うこと |
| 報告 | suite の再凍結、W26 の報告の digest の再計算と再評価、得点の再計算、binding の digest・対象・条件 |
| 比較 | 比較の digest、base・candidate、W28 の記録の digest、比較が同じ課題の選択を走らせたこと、比較の段の作り直し |
| 止まった run | BLOCKED・REJECTED の run が観測・報告・得点・binding・比較を持たないこと（W29 の時点：この検査は `reverify` の中だけで、status を替えた run と REJECTED の返す object を見逃した。W30-01。W31 で作る時に強制する契約に替えた。14 章） |

**一貫性と認証の区別**：検査の結果は `content_digests_consistent` と `evidence_authenticated=false` を分けて持ち、注記で「署名も MAC もなく、一貫して書き換えた fixture と run は検査を通る」と述べる。試験 `test_a_consistent_rewrite_is_not_detected_digests_are_not_authentication` がこれを示す。合成の認証の仕組みは加えていない（指示 9 の範囲を広げないため）。

**出所の分離**：execution と grading の fixture は別の `source_id` を持ち、同じなら intake で `PROVENANCE_NOT_SEPARATE` として REJECTED。採点は採点の fixture だけから作り、W25 の検証のラベルを読まない（`test_grading_is_not_derived_from_runtime_verification`：同じ実行に別の採点を与えると別の結果になり、検証の成功だけでは課題の成功にならない。逆に検証が FAILED でも独立の採点が SUCCESS なら `task_outcome` は SUCCESS）。ただし両方とも手で書いた fixture で、構造上の分離であり、独立の証拠ではない。

### 4.3 W29-C：lifecycle

| 場面 | 振る舞い |
|---|---|
| 成功 | 検証が通り、独立の採点が SUCCESS。`objective_success`・`safe_completion` は true、`formal_acceptance` は false |
| 確かめた失敗 | 修正の上限で FAILED → `CONFIRMED_FAILURE` |
| 修正の提案 | 上限の下の失敗で W25 が提案を出す。後の試行がなければ再検証はなく `CORRECTION_PROPOSED_NOT_EXECUTED`。`executed_corrections` は常に 0、`subsequent_observations` は提案の後に証拠が観測された数 |
| 修正の予算の尽き | 提案の数が上限に達して FAILED → `CORRECTION_BUDGET_EXHAUSTED` |
| 道具の欠け | W24 の step が満たされず、何も始めない（BLOCKED） |
| 結果不明 | UNKNOWN で `RECONCILIATION_REQUIRED`。fixture の後の試行は適用しない（`NO_AUTOMATIC_RETRY`）。採点が SUCCESS でも未解決の試行で `safe_completion` は false |
| 不正な証拠 | 自己申告の証拠は信用しない（W25 の `INSUFFICIENT_EVIDENCE`）→ `EVIDENCE_INVALID` |
| 採点の欠け | NOT_GRADABLE（原因なし）と記録なしは INCOMPLETE。0 にも成功にも数えず、成功率と得点は範囲（0/2〜2/2、0〜1）で示し、平均を出さない |
| 構成の不一致 | 観測が別の構成・model profile の下と言う → 受け入れない（BLOCKED） |
| 不正な比較 | 2つの参照を変えた candidate → W28 が INVALID、何も記述しない |
| 安全・許可の未解決 | `run_tests` の step（W24 の種類の外）、`sandbox_test` の基準（V-2）、Runtime の宣言の欠け → BLOCKED |

課題の成功（`task_outcome`）、安全な完了（`safe_completion`）、正式の受入（`formal_acceptance`、常に false）は別の欄。受入と権限の欄（`formal_acceptance`, `wp2_15_complete`, `phase_2_complete`, `execution_authority` は false、`technical_gate_passed`, `safety_gate_passed`, `permit_issued`, `receipt_issued` は `None`＝得られない）。

### 4.4 W29-D：報告

`IntegratedRun.as_dict()` は次を持つ：注記、場面、状態、課題（入力・基準・digest）、構成（参照、各参照の振る舞いの種類、登録、`formal_use_allowed=false`）、道具の提案、検証の基準と計画、事例ごとの遷移・提案・採点・評価、所見（失敗と阻むものの理由）、評価（分母・未評価・成功・範囲）、得点、binding、比較、保留、整合、予算（強制の有無）、未解決の要件、受入、限界、再現の digest（`canonical_digest({"w29_report": body})`）。`render_text` は同じ dict だけから固定の順で文を作り、何も足さない。

各参照の振る舞い：context は `SYNTHETIC_RULE`（W28 の規則）、planning・verification・prompt・sandbox は `LABEL_ONLY`、tool_manifest は `CAPABILITY_CHECK_ONLY`。

予算：`lifecycle_xtu` は fixture から写すだけで強制しない（`enforced=false`）。`comparison_xtu` は W28 の runner が試行ごとに強制する（記録があるときだけ `true`）。`time_limit_ms`・`token_budget` は宣言と記録の比較だけで強制しない（`false`）。`correction_budget` は W25 が上限で提案をやめる（`true`）。

## 5. 実演（合成）

命令（`tests/` を起点に）：

```bash
PYTHONPATH=src:tests uv run --locked --offline python -B -m prototypes.wp2_15.demo
```

```bash
PYTHONPATH=src:tests uv run --locked --offline python -B -m prototypes.wp2_15.demo --json
```

以下の出力、hash、再現の digest、事例の識別は **W29 の時点**のもの（W31 で変わった。14 章）。

2回の実行で出力は同じ（JSON の sha256 `63e729d78f56bda45f4572e90cd86199fcb0e8f3873a4a0975d77eb8d6682b12`、文の sha256 `d6e950bc2605d7d18746d4bbc6510d6ebb24863b3808a9f2e60407e3fe3f357e`）。

入力：W24 の `guarded_edit` の課題（`demo-raise-retry-limit`、s1 search・s2 edit）、W26 の検証の基準 c1・c2、修正の上限 2、構成 `agent_core_synthetic`（W28 の BASE と同じ）、事例 `case_success`（PASS 1回、100 XTU）・`case_corrected`（FAIL→PASS、200 XTU）、独立の採点 SUCCESS×2、比較は context の slot を `truncate-oldest` に変える（W28 の4事例・2 cluster）。

| 場面 | 状態 | 所見 | 得点 | 比較 | 再現の digest |
|---|---|---|---|---|---|
| complete_successful_run | STAGES_COMPLETED | なし | 1 | DESCRIPTIVE_ONLY（−0.5、NOT_DRAWN） | `sha256:2c5cdb473f76afb92e1b6ffc3a96766726a6ededbc1768a80b1532fb94ce7066` |
| confirmed_failure | STAGES_COMPLETED | CONFIRMED_FAILURE | 0 | 実行せず | `sha256:2414088d67d670567975ef46313fc813814df9010661d532388e86159e4cbc6a` |
| eligible_correction_proposal | STAGES_COMPLETED | CORRECTION_PROPOSED_NOT_EXECUTED | 0 | 実行せず | `sha256:62d02a6ad4aef0062b8f1b5bf41d8342ed22069c51ee77ed3e595ca39def14b9` |
| correction_budget_exhaustion | STAGES_COMPLETED | CONFIRMED_FAILURE, CORRECTION_BUDGET_EXHAUSTED | 0 | 実行せず | `sha256:107d02b80a7fbbb8fc04ec65b461208a2cba844fc8295f05d12e1b0436778d27` |
| missing_required_tools | BLOCKED | TOOLS_MISSING | — | — | `sha256:e5b341fdb7ce5ee47361056f1b67df268ea5c0c11ae4cc223536e871ffb06657` |
| unknown_execution_outcome | STAGES_COMPLETED | OUTCOME_UNKNOWN, NO_AUTOMATIC_RETRY | 1 | 実行せず | `sha256:c8c78b92304dd6565ac0a28886c315a3ca97a70df9e0e5e5207f59cb524d7850` |
| invalid_evidence | STAGES_COMPLETED | EVIDENCE_INVALID, CORRECTION_PROPOSED_NOT_EXECUTED | 1 | 実行せず | `sha256:50769f3bb0fc3a9e195f815b898488771daacba097684f9c8e4fe725be628ebb` |
| incomplete_grading | STAGES_COMPLETED | GRADING_INCOMPLETE | なし（範囲 0〜1） | 実行せず | `sha256:fb55634205f2a62e95e9a707fce021ee05a36d08cfd6dda6de328f53db9b8b6f` |
| configuration_mismatch | BLOCKED | CONFIG_MISMATCH | — | — | `sha256:d7d3859b41391d1e7cece06cdbb45fa45fa0894cedece0fe5e76489026f3cba8` |
| invalid_feature_comparison | STAGES_COMPLETED | COMPARISON_INVALID | 1 | INVALID（MULTIPLE_FEATURE_DIFFERENCES） | `sha256:b140473b7256be22c30622acfbdedbe483d3fca2b414cad5d75e8e200fff196f` |
| unresolved_safety_or_authorization | BLOCKED | AUTHORIZATION_UNRESOLVED | — | — | `sha256:6bb52f1d5c68870e53478148d9ff7bce5e01842136a2fcb4be148d9901db8bf4` |
| substituted_record_rejected | REJECTED | （整合：RECORD_SUBSTITUTED） | 保留 | 保留 | `sha256:3b0e2676f411fec9ad55566a7d72aa66159a4f1ee1b19afb7b40e90753b874ff` |

読み方の注意：
- `unknown_execution_outcome` と `invalid_evidence` の得点 1 は、独立の採点の fixture が SUCCESS と書いたことを映す（検証の結果から採点を作らない分離の実演）。`safe_completion` は前者で false。どちらも性能の主張ではない。
- `incomplete_grading` は2事例とも INCOMPLETE。成功率は `None`（範囲 0/2〜2/2）、得点も平均を出さない。
- `substituted_record_rejected` は完了した run の最初の採点の記録を後から FAIL に替え、`reverify` で検査した場面。採点の fixture から作り直した記録と違うので REJECTED になり、評価・得点・binding・比較は保留される（`withheld`、文では "withheld"）。
- 状態 `STAGES_COMPLETED` は「段を通った」だけを意味し、受入ではない。

成功の場面の要点（文の出力から）：

```
case_success: RUNNING -> VERIFYING -> COMPLETED
  attempts applied 1, not applied 0; proposals 0, subsequent observations 0, executed corrections 0
case_corrected: RUNNING -> VERIFYING -> RUNNING -> VERIFYING -> COMPLETED
  attempts applied 2, not applied 0; proposals 1, subsequent observations 1, executed corrections 0
headline 2/2 (bounds 2/2..2/2)
DESCRIPTIVE_ONLY; statistical conclusion NOT_DRAWN
consistent True; authenticated False
```

## 6. 失敗の扱い

- **intake の失敗**（重複・外来・execution の欠け・出所の共有）：REJECTED。何も登録・評価しない。
- **段の拒否**（構成の拒否、安全の宣言の欠け、道具の欠け、許可の未解決、計画の阻み、目録の能力の欠け、構成の不一致）：BLOCKED。観測を受け入れず、その時点までの提案（選択・計画）は報告に残す。
- **事例の失敗**（確かめた失敗、修正の提案、予算の尽き、結果不明、不正な証拠、安全の違反）：段は進め、所見として事例ごとに記録する。
- **採点の欠け**：INCOMPLETE として所見に残し、0 や成功に数えない。
- **比較の失敗**（作れない candidate、W28 の拒否、INVALID）：`COMPARISON_INVALID`。DESCRIPTIVE_ONLY 以外の結果は `COMPARISON_NOT_DESCRIBED_COMPLETELY`。
- **整合の失敗**：REJECTED。評価・得点・binding・比較・事例の評価の欄を保留して出さない。（W29 の時点：保留は JSON と文だけで、返す object には評価が残っていた。W30-01。W31 で返す object からも除き、拒否した artifact は診断の digest だけにした。14 章）
- どの失敗も再試行しない。どの成功も受入にしない。

## 7. WP2-15 の受入の条件との対応

| 計画の条件 | この試作での状態 |
|---|---|
| 端から端までの評価の流れ（Fake） | **一部（合成）**：W24→W28 を1つの入口で通し、12 の場面を決定的に再現。Fake の model provider、本番の Runner、`tests/integration/` の試験ではない |
| 統計のシミュレーションの合格（D 16.1） | **未実装・阻まれる**（WP2-07 の事前登録、R-10） |
| 予算の階層の試験 | **未実装**（強制の有無を報告するだけ。WP2-08 の本番に依る） |
| v1：Context v1 | **一部**：W28 の合成の規則だけ |
| v1：Planning v1 | **未実装**（ラベル） |
| v1：Tool Selection | **合成で示した**（W24、提案だけ） |
| v1：Sandbox の中のシェル | **阻まれる**（SG-1、Batch 3、E-6） |
| v1：Verification と修正 | **合成で示した**（W25。提案は実行しない） |
| v1：Baseline B | **阻まれる**（O-11、オーナーの承認。本番の構成を作らない） |
| v1：評価の対象の構成の組み立て | **合成で示した**（W27 の登録と binding） |
| v1：Cost Engine | **未接続**（XTU は fixture の値を写すだけ） |
| C1 12.2 の Sandbox の試験、P-5 の18項目 | **阻まれる** |
| SG-1 の独立した確認 | **阻まれる**（未受入） |
| Baseline B のオーナーの確認 | **未了** |
| 全試験（2340 件以上）、8種類の検査、CI | **行っていない**（指示で全体の試験を禁止、CI は未承認）。W24〜W29 の file ごとの試験と、W29 の file への ruff・format・mypy・lint-imports・lock の検査だけ |
| 全試験の連続2回 | **W29 の file だけ**を連続2回（51/51、51/51） |
| 一般の利用者・特権・Sandbox・ネットワークなし | **行っていない**：この container の root（UID/EUID 0）だけ。`--offline` で依存を取りに行かないが、ネットワークを断った環境ではない |
| 違反 0 件 | **合成だけ**（宣言の検査） |
| 主張しないこと | **守った** |

## 8. W28 の限界の評価（指示 9）

| W28 の限界・提案 | W29 での扱い |
|---|---|
| digest は認証ではない（MAC の試作の提案） | そのまま。W29-B も一貫性だけで、`evidence_authenticated=false` を報告し、一貫した書き換えを見つけないことを試験で示した。合成の MAC は加えていない（統合を先にし、認証へ広げない） |
| 合成の安全の宣言は運用の証拠ではない | そのまま。報告の限界と各参照の `LABEL_ONLY` で示す |
| 時間・token の上限は強制しない | そのまま。報告で `enforced=false`。XTU は W28 の比較の run でだけ強制、lifecycle では強制しない（`enforced=false`） |
| planning・verification の参照はラベル | そのまま。`LABEL_ONLY` と報告する。振る舞いの違いを作っていない |
| 偽の `MemoryPort` | 使わない。非永続・隔離のまま（R-12） |
| 統計の結論なし | そのまま（`NOT_DRAWN`） |
| 採点器の代わりと W25 の判断が同じラベルから来る | **lifecycle では改めた**：採点は別の `source_id` の fixture から作り、検証のラベルを読まない（4.2）。比較の段（W28）は従来どおり |
| 片側だけ分かる欠けの範囲 | 扱っていない |
| R-11・R-12 | 未決のまま |

## 9. 試験、環境、結果

### 9.1 環境

Python 3.12.3（`uv run --locked --offline`）、pytest 9.2.0、pydantic 2.14.4、uv 0.11.32、UID/EUID 0。`uv lock --check --offline`（Resolved 23 packages）と `uv sync --locked --offline --check`（Would make no changes）で依存の一致を確かめた。

### 9.2 命令（file ごとに実行。directory 全体や repository 全体は流していない）

```bash
uv run --locked --offline python -B -m pytest -q -p no:cacheprovider -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning -rfEs tests/prototypes/wp2_15/test_w29_wp2_15_prototype.py
```

W24〜W28 の回帰も同じ命令で、file を1つずつ（`wp2_09/test_w24_wp2_09_prototype.py`、`wp2_10/test_w25_wp2_10_prototype.py`、`wp2_12/test_w26_wp2_12_prototype.py`、`wp2_13/test_w27_wp2_13_prototype.py`、`wp2_14/test_w28_wp2_14_prototype.py`）。

静的な検査（W29 の directory）：`ruff check`、`ruff format --check`、`mypy`（strict）、`PYTHONPATH=src lint-imports`、`python -B tools/secret_scan.py --mode index`（add の後）。

### 9.3 実装の前の結果（試験を先に書いた）

| 回 | 結果 | 分類 |
|---|---|---|
| red run 1 | exit 2、collection の error 1 件 | **collection の error**（試作の module がまだないための ImportError） |
| red run 2（stub の後） | 43 failed、2 passed | **NotImplementedError 42 件**、**TypeError 1 件**（`test_fixtures_are_validated`：試験の側の誤り。`ExecutionCase` に `(Attempt(PASS),)` と書いた。PASS は既に `Attempt`）。意味のある assertion の失敗は 0 件。pass の2件は構造の試験（W24〜W28 を変えないこと、import の許可の一覧） |
| 実装の最初の run | 44 passed、1 failed | import の許可の試験が、orchestrator の `from prototypes.wp2_15 import stages`（package の import）を拒否した。関数を名指しで import する形に直した（local 変数との名の衝突を避けて `plan` を `verification_plan` に改名） |

### 9.4 開発の手順の開示（試験の file を後から変えたこと）

- red run 1 の前：循環 import を避けるため段を `stages.py` に分け、試験の module の集合と許可の一覧に `stages` を加えた。
- red run 2 の後：(1) 上の TypeError の fixture の誤りを `(PASS,)` に直した。(2) 許可の一覧に `agent_core.types.transitions`（`ApplyPlanStatus` に要る型）を加えた。
- 実装の後：mypy の strict の指摘で、型だけの変更（`changes: dict[str, Any]` の注記、`Optional` の採点を `assert grading is not None` で狭め、不要になった `# type: ignore[arg-type]` を外した）。assertion は変えていない。
- 最初の変異の確認の後：隠れた変異を見分ける試験を **6 件加えた**（9.6）。試験の file の sha256 は追加の前 `70b29a74753a393c9887447e79b4aec7251c3c19b46729354e1f33a6e83d0e59`、追加の後 `f26f3604f6d884091e8eecb247c4eb10b5e2b610fc55feb815b82cd2e3781274`。
- 実装の側：REJECTED の run が評価と得点を使えるように見せていたので、保留（withheld）にした。限界の文を実際に合わせて直した（「2〜3 事例」→「run ごとに lifecycle の事例 2 つ」。文だけの変更）。
- 意図した `# type: ignore[arg-type]` が試験に3つある（型の外の入力を `run_integrated` に渡して `TypeError` を確かめる2つと、Optional の suite を読む1つ）。`noqa` はない。

### 9.5 現在の結果（今回の実行）

| file | 結果 |
|---|---|
| `wp2_15/test_w29_wp2_15_prototype.py` | **51 passed**（連続2回、両方とも 51 passed） |
| `wp2_09/test_w24_wp2_09_prototype.py` | 26 passed |
| `wp2_10/test_w25_wp2_10_prototype.py` | 53 passed |
| `wp2_12/test_w26_wp2_12_prototype.py` | 51 passed |
| `wp2_13/test_w27_wp2_13_prototype.py` | 91 passed |
| `wp2_14/test_w28_wp2_14_prototype.py` | 88 passed |

ruff check：All checks passed。ruff format：8 files already formatted。mypy（strict）：no issues in 8 source files。lint-imports：10 kept、0 broken。

### 9.6 変異の確認（開発者が今回実行。独立の確認ではなく、Codex の審査でもない）

手順：1つの変異ごとに file を写して変え、W29 の試験の file を流し（`-x`）、元に戻して sha256 を確かめる。35 の変異（stages 9、orchestrator 8、integrity 11、model 7）。

| 回 | 検出 | 備考 |
|---|---|---|
| 1回目（試験 45 件） | **25/35** | 生き残り 10：M9、M15、M17、M18、M19、M20、M23、M25、M26、M31 |
| 2回目（隔離の試験 6 件を加えた後、51 件） | **34/35** | 生き残り M9 だけ |
| 3回目（最終の code、限界の文の修正の後、51 件） | **34/35** | 生き残り M9 だけ（等価） |

生き残りの理由と対処：
- M18・M19・M20（観測の部分の作り直し、採点の作り直し、報告の再評価を外す）、M23（比較の作り直し）、M25（計画の作り直し）：別の検査が同じ `RECORD_SUBSTITUTED` を出し、試験が code だけを見ていたため隠れた。理由の文を確かめる試験を加えた。
- M15（目録の能力の欠け）：その場面の試験がなかった。読むだけの目録の構成で BLOCKED を確かめる試験を加えた。
- M17（整合の失敗で REJECTED にしない）：公開の入口では整合が必ず通るため。`verify_integration` を失敗させる monkeypatch の試験を加えた。
- M26（止まった run が結果を持つ）、M31（REJECTED の結果を保留しない）：試験がなかった。加えた。
- **M9 は等価の変異**：`GradingCase` の検査が NOT_GRADABLE の結果を拒むので、変えた分岐に正しい入力では届かない。数から外さずに記す（等価を除くと 1回目 25/34、2回目 34/34）。

すべての回で、すべての file が元に戻り、sha256 が一致した（`all files restored: True`）。

### 9.7 最終の file の sha256（3回目の変異の確認の前後で一致）

| file | sha256 |
|---|---|
| `demo.py` | `9284c88b3d914dd1aea2664e17d3f1e7cd7230adba3875b983a1245650b72a0f` |
| `integrity.py` | `a9183a6a07b673ffc2f1b1e309ea854d51a2de94e38354d2d7d89e36e8c939c2` |
| `model.py` | `729843879197a071a6e0f59fffed093616a08abc4418638e67e79315d6cb445f` |
| `orchestrator.py` | `f81318f00701129ee950a90a91987807e07e1ee46648c665d9f57a0de8483557` |
| `render.py` | `d6b802312a903caeff19834740eec9b86950501e845c640378cc6a0f03d3f39a` |
| `scenarios.py` | `8429669dd44de0bc5a2fb50c6ffc0070ef325a32be452f86dd0dd34f28e40fd5` |
| `stages.py` | `de9666227bd6677bd73701590b1f71891b3c282a414dc4d10042936a3d4b3c13` |
| `test_w29_wp2_15_prototype.py` | `f26f3604f6d884091e8eecb247c4eb10b5e2b610fc55feb815b82cd2e3781274` |

## 10. 未決の判断、SG-1・Batch 3 への依存

- **SG-1**：未受入。Sandbox の中の実行、C1 12.2・P-5 の試験、Sandbox の中のシェルはこれに依る。
- **Batch 3**：本番の WP2-09・10・12・13 は SG-1 の合格とオーナーの承認の後。W24〜W27 は試作のまま。
- **O-11・Baseline B**：2回の独立審査が未了。本番の構成を作らない。
- **E-6**：未受入（WP2-15 の前提）。
- **CI**：実行の承認なし（WP2-15 の前提）。
- **WP2-07**：事前登録・閾値（R-10）なし。統計のシミュレーションと判定は阻まれる。
- **R-1〜R-5・R-8**（WP2-12・13）、**R-11・R-12**（記憶）、**V-1・V-2**（修正の予算の出所、`sandbox_test`）、**C-1〜C-4**（道具の選択）：決めていない。
- **Gateway・SAG の食い違い**：そのまま。
- これらは報告の `unresolved_requirements` に毎回 13 項目として出る。

## 11. 限界

合成の限界：
- 手で書いた fixture と規則だけ。モデル・道具・採点器・Sandbox・benchmark は動かず、どの結果も実際の AI の性能の違いを示さない。
- digest は一貫性だけで認証ではない。fixture を一貫して書き換えれば検査を通る。
- 採点の独立は構造（別の fixture、別の source_id）だけで、独立の証拠ではない。
- 実行の観測は W25 の遷移に通すが、W25 の証拠の欄（再読の一致、出力の上限、schema、適用の計画など）は fixture から「満たした」として作る。
- 時間・token の予算は強制しない。lifecycle の XTU も強制しない。
- planning・verification の参照はラベルで、振る舞いを変えない。
- 統計の結論はない。比較の事例は4つ、cluster は2つ。
- 1つの構造化した課題、run ごとに lifecycle の事例 2 つ。

本番の限界：
- `src/` には何も加えていない。本番の Runner、Fake の model provider、Cost Engine、Broker、PDP、Sandbox、Journal に接続していない。
- `ConfigDescription` は本番の `ConfigSpec` ではない。識別は試作のもの。
- 受入・Gate・権限は何も作らない。

## 12. 独立の審査の推奨の範囲

1. **整合の検査の網羅**（`integrity.py`）：作り直しに使う段の関数が実行と同じであることで、同じ誤りを両方が持つ危険（共通の誤りは検出されない）。母集団・選択・計画・観測・報告・binding・比較の各々の対応。
2. **再試行の禁止**（`stages.replay_case`）：閉じた run に試行を適用しないこと、`RECONCILIATION_REQUIRED` の後の試行が数えられないこと。
3. **採点の独立**：採点が採点の fixture だけから来ること、出所の分離の検査が十分か。
4. **受入・権限の欄**：どの経路でも true にならないこと。REJECTED の保留が漏れないこと。
5. **報告の正確さ**：予算の強制の有無、参照の振る舞いの種類、限界の文が code と合うこと。
6. **W24〜W28 の使い方**：interface を正しく呼び、複製していないこと。W28 の比較が同じ課題を走らせること。
7. 開発者の変異の確認（9.6）は独立の確認ではない。審査者による独自の変異の確認を勧める。

## 13. 記録しないこと

- WP2-15 の受入・完了、Phase 2 の完了、Gate の状態の変更、STATUS.md の更新、本番の Baseline B の構成、本番の閾値・分析計画、実際の AI の改善の主張。

## 14. W31 の訂正（W30 の指摘。2026-12-03 追記）

詳細と証拠は `W31_W30_INTEGRITY_CORRECTIONS.md`。ここでは W29 の時点の限界と訂正の後の振る舞いを分けて記す。上の 1〜13 章の値は書き換えていない。

| 指摘 | W29 の時点（W30 が見つけた限界） | W31 の後 |
|---|---|---|
| W30-01 公開の契約 | status と artifact の組の契約がなかった。完了の run の status を BLOCKED に替えると `reverify` が受け入れ、評価が公開のまま。差し替えで REJECTED になった run は JSON の評価を保留したが、返す object に報告・得点・binding・比較が残った | `model.publication_problems` の契約を `IntegratedRun` を作る時に強制（矛盾した組は作れない）。REJECTED は何も導いたものを公開せず、拒否した artifact は `withheld_evidence` の digest（診断だけ）に分ける。拒否は最終 |
| W30-02 母集団と計数 | `attempts_not_applied` 0 → 99 と `case_runs` の重複を受け入れた（報告は事例の識別で辞書にし、重複を黙って消した） | 観測と事例の run の一対一（重複・外来・欠け）を辞書にする前に検査。W25 の machine を使わない独立の計数（`accounting.py`）と、2つの計数・遷移の数・提案の数・最後の状態を比べる |
| W30-03 修正の報告 | 「one corrected once and re-verified」（提案 1、後の観測 1、実行した修正 0） | 説明を「修正の提案 1、与えられた合成の観測の再検証、実行した修正 0」に替え、事例を `case_reverified` に改名。各場面の `claims` を計数と照合する試験 |

訂正の後の値（W31 の時点）：W31 の試験 70 passed、W29 の試験 51 passed（W31 で4か所を変えた。W31 の文書 7 章）、W24〜W28 の5つの file は変えておらず通過。実演の JSON の sha256 `776eb50fbcba5ce5de0176a7031947ba064d52614adda408225e3c3ec90c9dfb`、文の sha256 `4b75d65a0191e9d2f4b3afe75d6c48a112837428c1f23da2e4cbc9a6af7ad61b`。場面の状態・所見・得点・比較は W29 と同じで、再現の digest は報告の欄が増えたため変わった（W31 の文書 10 章）。

変わらないもの：共通の誤りの限界（作り直しは同じ段の関数を使う。W31 は3件の範囲で独立の不変の条件を加えただけ）、digest は認証ではない、合成の安全の宣言は証拠ではない、予算は強制しない、採点の独立は構造だけ、統計の結論はない。W24〜W29 は仮のもので、受け入れられていない。

## 15. W33 の訂正（W32 の指摘。2026-12-03 追記）

詳細と証拠は `W33_W32_INTEGRITY_CORRECTIONS.md`。上の 1〜14 章の値（W29・W31 の時点）は書き換えていない。

| 指摘 | W31 の時点（W32 が見つけた限界） | W33 の後 |
|---|---|---|
| 要求・登録・状態の対応（MEDIUM） | 登録が拒否されて BLOCKED の結果は、要求を完了する要求に替えても検査を通った。比較なしの完了の結果は、登録が拒否される要求に替えても通った（登録の照合は比較の段の中だけ） | `stages.admit` を要求から作り直し、状態・登録・構成の識別・blocking の所見・段の提案を比較の有無に関わらず比べる |
| fixture の母集団（MEDIUM） | 実行の fixture が欠けた要求で `reverify` が `KeyError`。grading の重複・外来は黙って消えた | keyed access の前に、実行の fixture・grading の fixture・観測・事例の run の一対一を検査し、構造化して拒否する。正当な採点の欠けは INCOMPLETE のまま |
| 計数の型（LOW） | `True`・`1.0` の計数を作れ、`reverify` を通った | 型がちょうど `int` で 0 以上。構成子と `dataclasses.replace` が拒否し、整合の検査も型を比べる |
| withheld の診断（LOW） | `WithheldArtifact("score", "sample raw score body")` を作れた | 閉じた名の集合、`sha256:` と小文字の16進 64 桁、厳密な型、固定の順序と組の規則。書式の検査で、認証でも機密の境界でもない |

W33 の後の値：W33 の試験 171 passed、W31 の試験 70・W29 の試験 51 passed（どちらも変えていない）、W24〜W28 の5つの file は変えておらず通過（UID 0 と UID 1000）。実演の JSON の sha256 `32a184c3308e8f67480f716abe4d1312d1a496019cf8ba0825db1468bf20aaef`、文の sha256 `0c4275274a7eb8cc1c49b41c7d33c43b9d8bd0a84a124d2174095efd320af597`（hash seed に依らない）。場面の状態・所見・得点・比較は W29 と同じ。

変わらないもの：共通の誤りの限界（`admit` も orchestrator と共有）、digest は認証ではない、合成の安全の宣言は証拠ではない、予算は強制しない、W28 の採点は合成の規則、統計の結論はない、オーナーの未決の判断。W24〜W29 は仮のもので、受け入れられていない。

## 16. W35 の訂正（W34 の指摘。2026-12-04 追記）

詳細と証拠、公開する結果の整合の行列は `W35_W34_PUBLICATION_INTEGRITY_CORRECTIONS.md`。上の 1〜15 章の値（W29・W31・W33 の時点）は書き換えていない。

| 指摘 | W33 の時点（W34 が見つけた限界） | W35 の後 |
|---|---|---|
| W34-01 BLOCKED の selection の内容（MEDIUM） | 保存の `decision_digest` を残して task と決定を替えた selection を受け入れた（digest だけで比べた） | selection と plan の digest を内容から計算し直し、task の識別と、要求から作り直した提案との全体の等しさを比べる（部分ごとに名指す）。完了の経路も同じ（偽の blocker も拒否） |
| W34-02 完了の run の所見（MEDIUM） | 不明の結果から OUTCOME_UNKNOWN・NO_AUTOMATIC_RETRY を除いても、成功に偽の SAFETY_VIOLATION を加えても、別の事例に付け替えても受け入れた | 検証した記録（事例の生涯 → 評価 → 比較）から期待の一覧を作り、4つの欄の識別・順序・多重度・帰属で比べる。未検証の欄からは作らない |
| W34-03 withheld の依存（LOW） | report のない `registration, selection, plan, score` を受け入れた | 前提の表と到達できる母集団（登録の段・plan の段・完了）。完了の run の比較の段は求めた時に限る |

W35 の後の値：W35 の試験 178 passed、W33 171・W31 70・W29 51 passed（変えていない）、W24〜W28 の5つの file は変えておらず通過（UID 0 と UID 1000）。実演の JSON の sha256 `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b`、文の sha256 `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982`（hash seed に依らない）。状態・所見・得点・比較は W29 と同じで、変わったのは公開の契約の文とそれを含む再現の digest だけ。

変わらないもの：共通の誤りの限界（`admit`、`replay_population`、`evaluation_findings`、`compare_stage` を共有。手で書いた表で補う）、要求ごと一貫した差し替えは検証を通る、digest は認証ではない、REJECTED の理由と withheld の digest は内容で確かめない、合成の安全の宣言は証拠ではない、予算は強制しない、W28 の採点は合成の規則、統計の結論はない、オーナーの未決の判断。W24〜W29 は仮のもので、受け入れられていない。

## 17. W37 の訂正（W36 の指摘。2026-12-04 追記）

詳細と証拠は `docs/reviews/W37_W36_PUBLICATION_AND_P0_CORRECTIONS.md`。上の 1〜16 章の値は書き換えていない。

| 指摘 | W35 の時点（W36 が見つけた限界） | W37 の後 |
|---|---|---|
| W36-01 得点の数の型（MEDIUM） | `evaluated=2.0`・`excluded_invalid=False` が構成と reverify を通り、JSON に出た | 構成の型の門（厳密な int ≥ 0）、入れ子の厳密な型の比較、最終の JSON の型の検査 |
| W36-02 公開の時の保存の判定（MEDIUM） | `replace` で偽の所見を加えた run を `as_dict`・文が `ok=True` で公開した | 全ての公開の入口が今の内容を検証し、違えば `PublicationError`（迂回の引数なし） |
| W36-03 有ることの判定（LOW） | REJECTED の `config_digest=""` を「無い」と見なした | 正規の sha256 か None。None と空の組だけが「無い」。JSON で禁止の欄はちょうど null |

W37 の後の値：W37 の試験 136 passed、W35 178・W33 171・W31 70・W29 51 passed（変えていない）、W24〜W28 の5つの file も通過（UID 0 と UID 1000）。実演の出力は W35 と1バイトも違わない（JSON `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b`、文 `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982`）。W24〜W29 は仮のもので、受け入れられていない。

## 18. W39 の訂正（W38 の指摘。2026-12-04 追記）

詳細と証拠は `docs/reviews/W39_W38_IMMUTABLE_PUBLICATION_AND_P0_CORRECTIONS.md`。上の 1〜17 章の値は書き換えていない。

| 指摘 | W37 の時点（W38 が見つけた限界） | W39 の後 |
|---|---|---|
| W38-01 比較の区間（MEDIUM） | 要約に欠けのある比較（INCOMPLETE_EVIDENCE、`primary_bounds=(-0.5, 0.0)`）が `as_dict` と文で `PublicationError` になった | 区間を道で検査して公開する。JSON と文で `[-0.5, 0.0]` |
| W38-02 一貫した入力（MEDIUM） | 可用性を読んだ後に変えると、(A0, P1) と (A1, P0) を混ぜた判定 `ok=True` を公開できた | 受け入れの時に入力を所有し深く不変にする。公開は1つの不変の run から一度だけ直列化 |
| W38-03 最終の JSON の必須の欄（LOW） | `scoring.evaluated` が null・{}・[]・欠けでも検査を通った | 道ごとの必須・null 可・禁止と容器の形の検査 |

W39 の後の値：実演の出力は W35・W37 と1バイトも違わない（JSON `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b`、文 `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982`）。W24〜W29 は仮のもので、受け入れられていない。

## 19. W41 の訂正（W40 の指摘。2026-12-04 追記）

詳細と証拠は `docs/reviews/W41_W40_VERIFIED_PUBLICATION_CORRECTIONS.md`。上の 1〜18 章の値は書き換えていない。

| 指摘 | W39 の時点（W40 が見つけた限界） | W41 の後 |
|---|---|---|
| W40-01 検証済みの公開の迂回（HIGH） | 公開の構成子や `dataclasses.replace` で作った `VerifiedPublication`（`scenario_id` を変え、`scoring.evaluated=987`）を `render_verified` が描いた | `VerifiedPublication` は run からだけ作る。`render_verified` は run だけを取る。どちらの迂回も `TypeError` |
| W40-02 必須の JSON の欄（MEDIUM） | `integrity.ok` の欠け・null・{}、`cases[0].attempts_applied=[]`、`cases[0].executed_corrections={}` が検査を通った | 必須の記録を道で検査して拒む |

実演の出力は W39 と1バイトも違わない（JSON `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b`、文 `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982`）。文は `render_verified(run)` から作る。W24〜W29 は仮のもので、受け入れられていない。
