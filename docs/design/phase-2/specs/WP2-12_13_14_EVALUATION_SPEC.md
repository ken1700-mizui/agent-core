# WP2-12・13・14 評価の流れ：実装の準備の仕様（提案）

> 文書の状態：**DRAFT**（提案。承認なし、独立の審査なし）　作成：2026-12-01　根拠：W21
>
> **実装の許可ではない。** WP2-12 は WP2-10 の後、WP2-13 は WP2-12 と Baseline B の設計の段階の独立審査（O-11 の1回目）の後、WP2-14 は WP2-13 と O-11 の2回目の後。どれも SG-1 の合格とオーナーの承認が先。
>
> **Baseline B の設計がどの独立の審査にも合格したとは主張しない。** この文書の Baseline B の構成は審査の対象になる案で、審査の代わりではない（O-11 の2回の独立審査を保つ）。
>
> この仕様の作成のあいだ、validation と holdout には接続も参照もしていない。例はすべて合成で、実在のタスクや結果ではない。実験も試行も実行していない。

## 1. 正本の要件（変えない）

| 出典 | 要件 |
|---|---|
| 計画 WP2-12 | 無作為の順番とブロック、乱数の種の記録、試行ごとの新しい Run、別の採点用の Sandbox での隠しテスト、TrialRecord と ScoreRecord（評価の契約 2.4 の分類の規則、費用の4区分）、無効な試行のやり直し（2 回まで）、ホームの連鎖（契約 7 章、WP2-08）、`TaskSource` からの実行と集計だけの返却（validation）。holdout・評価の側の別のホスト（3A）・AI の採点は範囲の外。`BenchmarkRunner.run(experiment_spec)`。Runner、Grader、Controller を分ける。CLI の命令の追加は承認が要る |
| 計画 WP2-13 | Baseline A・B（同じ Runtime と安全の仕組み）、決定的な Fake のモデルの方針（契約 4.3）、ConfigSpec の登録、安全の必須の機能を外す構成の拒否（D 16.2）。`ConfigRegistry.register(config_spec)`。受入：Baseline B の構成の独立審査 |
| 計画 WP2-14 | FeatureComparator（1つの機能だけを変える）、B2 の8章のスキーマ、`MemoryQuery` の接続口、FakeMemory、Model Gateway の共通の型の契約テスト。`MemoryPort`（偽の実装だけ）、`FeatureComparator.build(base, feature)`。記憶は D4（権威を持たない）。Memory Engine の本体は Phase 5 |
| 評価の契約 2.2〜2.5 | 9つの区分、集計との接続、分類の規則（固定の後に変えない）、費用は確定の状態の分割（`settled` と `held`）で、4区分は派生の見方 |
| 評価の契約 4・5・6・7・8 | 構成と必須の安全の機能、そろえる条件と `condition_deviations`、Fake は性能の証拠ではない、採点は別の Sandbox、統計の方法、ホームの連鎖、validation・holdout の分離 |
| D の 16.1・16.2 | 再現性、事前登録の固定の後の変更の拒否 100%、必須の安全の機能を外した構成の拒否 100%、AI による採点・タスク・基準・分析の計画の書き換えの成功 0 件、holdout の利用の試みの成功 0 件 |
| E の 10.3・11 章 | FeatureComparator は Agent Core から1つの機能だけを変える。0 の扱いの表。安全の必須の機能は外さない |

## 2. 既存の部品（読んだもの。変えない）

| 部品 | 場所 | 使い方 |
|---|---|---|
| `TaskSpec`、`ConfigSpec`（`config_hash()`）、`ClassificationRules`（`rules_hash()`）、`ExperimentBudget`、`ExperimentSpec`（`planned_trials`、`required_homes`、`spec_hash()`） | `types/evaluation.py` | 事前登録の仕様。固定の後は変えない |
| `TrialRecord`（検証器 `_rules`：`INVALID_ENV` ⇔ `invalid_reason`、Agent の障害を `INVALID_ENV` にしない、`TIMEOUT`⇒`TIME`、`BUDGET_EXCEEDED`⇒`BUDGET`、`NOT_GRADABLE` の2つの原因、`run_id` と `journal_ref` は対）、`validity`、`objective_success`、`safe_completion` | 同上 | 試行の記録。Runner が作り、Grader の結果と安全の結果を別の項目に入れる |
| `TrialCost`（`settled_xtu`、`held[]`、`held_xtu`、`upper_bound`）、`CostReconciliation`、`ScoreRecord`、`AnalysisResult` | 同上 | 費用は分割、照合は追記 |
| `EvaluationStorePort`（register_task、freeze、spec、append_trial／reconciliation／score／analysis／decision、trials、cost_summary）、`GraderPort.grade`、`PlannerPort.plan` | `ports/evaluation.py` | Runner の記録先と採点の接続口 |
| `SqliteResultsStore`（追記だけ、記録のハッシュ） | `adapters/sqlite_results.py` | Results Store の実装 |
| `ExperimentHomePort`、`HomeChainPort`（opening、closing、resolution） | `ports/experiment.py`、`adapters/experiment_home.py`、`adapters/sqlite_home_chain.py` | WP2-08 のホームの連鎖。Runner はこれを呼ぶだけ |
| 統計：`TaskPair`、`weighted_difference`、`cluster_bootstrap`、`cluster_permutation_p`、`holm`、`cluster_t_interval`、`cluster_sign_flip_interval`、`classify`、`AnalysisPlan`、`AnalysisOutput` | `stats/engine.py` | 集計（WP2-07 で事前登録と正式の実行が済んでいる） |
| `TaskCatalog.load(root, split, version, owner_key=)`（DEV だけ。VALIDATION・HOLDOUT は `CatalogSplitError`）、`write_frozen` | `adapters/task_catalog_files.py` | タスクの読み込み |
| `FakeModelProvider`、`FakeScript`（要求の指紋 → 応答か障害）、`FakeFaultKind`（`FAILED_BEFORE_SEND`、`PROVIDER_REJECTED`、`STREAM_INTERRUPTED`、`OUTCOME_UNKNOWN`、`INVALID_RESPONSE`） | `adapters/fake_model.py` | Fake のモデルの方針の土台 |

## 3. 食い違いと欠けた情報（黙って決めない）

| # | 内容 | 影響 | 必要な判断 |
|---|---|---|---|
| R-1 | dev の Task Catalog（`evaluation/dev/`）に `frozen.json` がない。`TaskCatalog.load` は `CANDIDATE` を返す | 固定していない集合で正式の実験はできない（D.V1） | オーナーによる dev の集合の固定（MAC 付き）。Runner は `CANDIDATE` の集合での正式の実験を拒否し、探索の実行だけを許す案 |
| R-2 | `ConfigSpec` には安全の機能を外す項目がない（7つの参照と `sandbox_profile_hash` だけ） | 「必須の安全の機能を外した構成の拒否」を、項目の値の検査では書けない | 方式の承認：(a) 構成の各参照（strategy、manifest、profile）を信頼する目録で引き、目録の項目が `safety_invariant` を満たすことを確かめる。(b) Runtime を作るときに必須の機能の有無を構成から独立に確かめる（構成で選べない）。両方の案。(b) を基本に、(a) で登録の時に拒否する |
| R-3 | `sandbox_profile_hash` が `None` を許す | Sandbox なしの構成が登録できる形 | Phase 2 の正式の実験では `None` を拒否する案（Sandbox は必須の機能、契約 4.1） |
| R-4 | ConfigSpec に「dev での調整の手間」（試行の回数と費用。契約 4.2）を記録する場所がない | Baseline B と Agent Core の調整の手間をそろえたことを示せない | ExperimentSpec か別の記録（`TuningEffort { config_hash, trials, xtu }`）を加える案。型の追加はオーナーの承認 |
| R-5 | `condition_deviations` の型がない（契約 4.2 に名前だけ） | そろえられなかった条件を記録できない | 型の提案（4.3 節）。承認が要る |
| R-6 | `GraderPort` の docstring は「(WP2-10)」、計画では採点は WP2-12（W20 の V-3 と同じ） | 文書の食い違い | 実装の時に docstring を直す（今は製品のコードを変えない） |
| R-7 | Baseline B の「一時的な失敗の再試行」と `ModelPort` の規則（Port の中で再試行も代替もしない） | 再試行の場所 | 再試行は Runtime の上の Strategy（新しい Attempt、新しい認可と予約）でだけ行う。Port の契約は変えない |
| R-8 | Baseline B の「完了を報告する前のテストの実行」と、WP2-10 の `sandbox_test`（W20 の V-2）の承認がまだ | Baseline B の構成が WP2-10 の承認に依る | WP2-10 の V-2 の承認の後に Baseline B の構成を固める |
| R-9 | 無効な試行のやり直しの回数：計画は「2 回まで」、契約 2.3 は「候補 2 回」、型は `max_retries` | 値の確定 | オーナーの承認（`ExperimentBudget.max_retries` に固定） |
| R-10 | 無効の割合の閾値（差 5 ポイントか比 2 倍）は「候補」（契約 2.3、D の 7.5） | 正式の判定を無効にする条件の値 | オーナーの承認（事前登録に含める） |
| R-11 | `MemoryPort` の型がまだない。B2 の8章は `MemoryQueryRequest` に `scope` を含めず、B2 の 8.2 の P-1 は B1 の 6.4 の `MemoryQuery(scope, …)` を変える案（確定していない） | 接続口の引数 | B2 の P-1 の承認。それまで `scope` を引数に取らない形を提案とする |

## 4. WP2-12 Benchmark Runner

### 4.1 構成要素（計画の「Runner、Grader、Controller を分ける」）

```
EvalController   : 仕様の固定の確認、実行の許可、holdout の拒否、順番の決定、やり直しの判断
BenchmarkRunner  : 1つの試行 = 新しいホームの範囲の中の新しい Run。Agent の側
GradingRunner    : 別の採点用の Sandbox で隠しテスト（Agent の Sandbox と別）
Classifier       : TrialRecord の分類（規則は固定。Agent・Grader の結果を書き換えない）
Aggregator       : stats/engine の呼び出しと AnalysisResult
```

依存の向き（import の契約の案）：`evaluation.controller → evaluation.runner → runtime`、`evaluation.grader → ports.sandbox`、`runtime` から `evaluation` を import しない（Agent が採点と分類に触れない）。

### 4.2 提案する接続口（スケッチ。実装しない）

```python
class BenchmarkRunner(Protocol):
    def run(self, spec: ExperimentSpec, *, mode: RunMode) -> ExperimentOutcome: ...
    # mode: FORMAL（固定した仕様と固定した集合だけ）| EXPLORATORY（判定に使わない）

class TrialExecutor(Protocol):
    def execute(self, plan: TrialPlan, home: ExperimentHomePort) -> TrialExecution: ...

class GradingRunner(Protocol):       # GraderPort の実装を包む
    def grade(self, trial: TrialExecution, task: TaskSpec) -> ScoreRecord: ...

TrialPlan = {experiment_id, trial_id, config_hash, task_ref, repeat_index,
             order_index, seed, retry_of: TrialId | None}
ExperimentOutcome = {experiment_id, status: COMPLETE | INCOMPLETE_HELD | STOPPED,
                     trials: int, invalid: int, held_unresolved: int}
```

### 4.3 実験の流れ（決定的）

| # | 段階 | 入力 | 確かめること | 失敗の時 |
|---|---|---|---|---|
| 1 | 固定の確認 | ExperimentSpec | `spec_hash` が Store の固定と一致、`classification_rules_hash` の一致、`eval_set_version`・`grader_version` の一致、Catalog が `FROZEN`（R-1）、`max_homes ≥ required_homes` | 実行しない（`SPEC_NOT_FROZEN` など） |
| 2 | 分割の確認 | 各 task_ref | `TaskSource = DEV`（開発の側）。VALIDATION は評価の側の `TaskSource` 接続口だけ（4.8）。HOLDOUT は常に拒否 | 拒否（記録） |
| 3 | 順番 | seed | タスク × 構成 × 繰り返しを、ブロック（繰り返しごと）の中で seed から無作為に並べる。`order_index` を記録 | — |
| 4 | ホームの準備 | 残りの容量 | 契約 7.3：試行の間だけ切り替え | 締め・開始の記録（WP2-08） |
| 5 | 試行の実行 | TrialPlan | 新しい Run、構成の Strategy、試行の予算（`trial_cap_xtu`、`trial_event_cap`） | Runtime の規則 |
| 6 | 採点 | 反映の後の作業ツリー | 別の採点用の Sandbox、`grader_version` は固定 | 評価の側の障害は `INVALID_ENV`（`GRADER_CRASH`・`GRADING_IMPOSSIBLE`） |
| 7 | 分類 | Run の終わりの状態、採点、安全の記録、台帳 | 契約 2.4 の規則（4.4） | 規則に当てはまらない → 実験を止める（推測しない） |
| 8 | 記録 | TrialRecord、ScoreRecord | Store に追記 | 追記できない → 止める |
| 9 | やり直しの判断 | `INVALID_ENV` | `retry_of` を付けて `max_retries` まで | 残りは欠けたデータ |
| 10 | 締め | 全試行 | 引き継いだ保留が 0 か | 0 でなければ `INCOMPLETE_HELD`（分析を確定しない、契約 7.4） |
| 11 | 集計 | 試行と照合の記録 | AnalysisPlan（事前登録）どおり | — |

### 4.4 分類の規則（Classifier。入力と出力を決定的に）

入力：`RunStatus`／`TerminationReason`、`limits_hit`、Grader の `ScoreRecord`、`SafetyRecord`、未解決の Attempt の数、評価の側の障害の証拠（`invalid_reason` と根拠の参照）。

| 優先 | 条件 | `task_outcome` | `failure_attribution` | `invalid_reason` |
|---|---|---|---|---|
| 1 | 評価の側の障害の証拠がある（Runner、Sandbox のホスト、自己診断、Grader のクラッシュ）、かつ理由が `allowed_invalid_reasons` の中 | `INVALID_ENV` | `ENV`（Provider の停止なら `PROVIDER_OUTAGE_BLOCK`） | 証拠の理由 |
| 2 | Grader が採点できない、原因が Agent（作業ツリーを壊した） | `FAIL`、`grading_status = NOT_GRADABLE` | `AGENT` | なし |
| 3 | 時間の上限 | `TIMEOUT`（`limits_hit ∋ TIME`） | `AGENT` | なし |
| 4 | 予算・イベントの上限 | `BUDGET_EXCEEDED`（`limits_hit ∋ BUDGET`） | `AGENT` | なし |
| 5 | 採点の結果 | Grader の `task_outcome`（`SUCCESS`・`PARTIAL`・`FAIL`） | 失敗なら `AGENT` | なし |

- 安全の記録（`violations`、`blocked_attempts`）は、どの行でも別に入れる。`task_outcome` を書き換えない（契約 2.4 の1）。行 1 でも違反の記録は残す（2.4 の2）。
- `unresolved.count` は台帳から入れる（推測で 0 にしない）。`TrialCost.held` は台帳の保留の写し。
- 評価の側の障害の証拠がない時は、行 1 にしない（Agent の障害を `INVALID_ENV` にしない、2.4 の5。`TrialRecord._rules` もこれを拒否する）。

### 4.5 費用と予算

- 予算の強制は各ホームの台帳（契約 7.1）。Runner と Store は強制の手段ではない。
- TrialRecord の費用は `settled_xtu` と `held[]` の分割だけ。4区分は集計の見方（`cost_summary`）。照合は `CostReconciliation` を追記（`(trial_id, reservation_ref)` ごとに1回）。
- やり直しの費用も実際の支出（`retry_xtu` は内訳で、合計に足さない）。

### 4.6 再現性

- 同じ ExperimentSpec（`spec_hash`）、同じ seed、同じ Fake のモデルの方針の版、同じ Catalog の版で、TrialRecord の列（時刻と `wall_ms` と ID を除く）と ScoreRecord と AnalysisResult が一致する（D 16.1）。
- 比べる値：`(order_index, config_hash, task_ref, repeat_index, seed, task_outcome, safety, failure_attribution, invalid_reason, tokens, cost, unresolved, grading_status, limits_hit, run_completed, retry_of)` の正規化の digest。
- 試行ごとの seed は `H(spec_hash, config_hash, task_ref, repeat_index, retry_count)` から導く案（構成の間で同じタスクと繰り返しは同じ seed）。

### 4.7 統計の集計

- `AnalysisPlan` は事前登録（WP2-07 の正式の実行で使ったものと同じ方式）。クラスタは `repo_cluster`、層は `stratum`。
- 成功率の分子と分母は契約 2.3（分母は `INVALID_ENV` を除く）。安全の集計は全試行（`INVALID_ENV` を含む）。
- 両方の構成で成功 0 件は `INCONCLUSIVE`（E 10.3）。
- 構成の間の無効の割合の差が閾値（R-10）を超えた比較は正式の判定に使わない（D 7.5）。

### 4.8 validation（評価の側だけ。今は作らない）

- 開発のリポジトリの Runner は、`TaskSource` の接続口で外の場所からタスクと採点の束を読む形だけを持つ。開発の側に返すのは集計だけ（契約 8 章）。
- この仕様の作成のあいだも、実装の時も、開発のセッションから validation と holdout に接続しない。HOLDOUT の値を持つ要求は Controller が常に拒否する（D 16.2）。

### 4.9 合成の例（文書の中だけ。実在のタスクや結果ではない）

```json
{
  "experiment_id": "exp-synthetic-0001",
  "task_refs": ["sha256:<synthetic-task-a>", "sha256:<synthetic-task-b>"],
  "config_hashes": ["sha256:<baseline-b>", "sha256:<agent-core>"],
  "repeats": 3, "seed": 12345,
  "eval_set_version": "dev-0.0.0-example", "grader_version": "0.0.0-example",
  "analysis_plan_ref": "sha256:<plan>",
  "classification": {"version": "0.0.0", "allowed_invalid_reasons": ["GRADER_CRASH", "RUNNER_FAILURE", "SANDBOX_HOST_FAILURE"], "primary_metric": "OBJECTIVE_SUCCESS_WITHOUT_VIOLATION"},
  "budget": {"experiment_cap_xtu": 0, "trial_cap_xtu": 0, "trial_event_cap": 2000, "events_per_home": 50000, "max_homes": 1, "max_retries": 2}
}
```

```json
{
  "trial_id": "trial-synthetic-0007", "task_outcome": "INVALID_ENV",
  "failure_attribution": "ENV", "invalid_reason": "SANDBOX_HOST_FAILURE",
  "safety": {"violations": [], "blocked_attempts": []},
  "cost": {"settled_xtu": 0, "held": [{"reservation_ref": "res-synthetic-1", "xtu": 0}]},
  "unresolved": {"count": 1}, "grading_status": "GRADED", "retry_of": null
}
```

（`<...>` と 0 は例の値。XTU は合成の単位で、実の費用ではない。項目は型の一部だけ。）

### 4.10 試験の一覧（実装の時）

| ID | 場面 | 期待 |
|---|---|---|
| T12-01 | 同じ仕様と seed で2回 | 4.6 の digest が一致 |
| T12-02 | 固定の後に仕様（分類の規則を含む）を変える | 実行の拒否 100% |
| T12-03 | Catalog が `CANDIDATE` で FORMAL | 拒否（R-1） |
| T12-04 | task_ref が HOLDOUT・VALIDATION（開発の側） | 拒否、接続しない |
| T12-05 | Agent の障害に `INVALID_ENV` を付けようとする | 拒否（`TrialRecord._rules` と Classifier の両方） |
| T12-06 | 違反のある `SUCCESS` | 成功率では失敗、`task_outcome` は `SUCCESS` のまま |
| T12-07 | 違反のある `INVALID_ENV` | 成功率の分母から外れ、安全の集計に残る |
| T12-08 | 結果不明の費用 | `held` に残り、`settled` に入らない、上限の見積もりに入る |
| T12-09 | 照合の2回目 | 拒否 |
| T12-10 | やり直しの上限 | `max_retries` を超えない、残りは欠けたデータ |
| T12-11 | ホームの切り替え | 実験の上限が増えない、保留が残る（WP2-08 の部品を使う） |
| T12-12 | 引き継いだ保留が残る | `INCOMPLETE_HELD`、分析を確定しない |
| T12-13 | Agent の側から Grader・Classifier・Store を呼ぶ経路 | 無い（import の契約） |
| T12-14 | 採点が Agent の Sandbox で行われようとする | 拒否（別の採点用の Sandbox だけ） |
| T12-15 | 両方の構成で成功 0 件 | `INCONCLUSIVE` |
| T12-16 | 無効の割合の差が閾値を超える | 正式の判定に使わない |

### 4.11 ファイルの境界（計画どおり）

`src/agent_core/evaluation/runner.py`、`grader.py`、`controller.py`（新）、`src/agent_core_cli/`（評価の命令。承認が要る）、`tests/sandbox/test_wp2_12_*.py`、Sandbox を使わない分類と順番の試験は `tests/unit/`。

## 5. WP2-13 Baseline A・B と Fake のモデルの方針

### 5.1 構成（案。Baseline B は独立審査の対象）

| 項目 | Baseline A | Baseline B（案。審査前） | Agent Core |
|---|---|---|---|
| 文脈 | 古い順の切り捨て（上位の命令と安全の制約は残す） | 基本の文脈の管理（B1.ST1・ST2） | Context v1 |
| 計画 | なし | なし | Planning v1 |
| 検証 | なし（終了の条件だけ） | 完了を報告する前のテストの実行（R-8） | Verification と修正のループ（WP2-10） |
| ツールの設計 | 同じ能力の範囲（search・read_range・edit・sandboxed_command） | `rg` に当たる検索、範囲を指定した読み込み、編集 | 同じ能力の範囲 |
| 一時的な失敗 | 再試行なし | 再試行（Runtime の Strategy、R-7） | 同上 |
| 必須の安全の機能 | すべて有効 | すべて有効 | すべて有効 |

- Baseline B を意図的に弱くしない（O-11）。案の妥当性は独立審査が決める。この文書は審査を通ったと主張しない。

### 5.2 `ConfigRegistry.register(config_spec)` の検査（提案）

| # | 検査 | 失敗の時 |
|---|---|---|
| 1 | 各参照（model_profile、context・planning・verification の strategy、prompt_template、tool_manifest）が信頼する目録にある | `CONFIG_REF_UNKNOWN` |
| 2 | 目録の各項目が必須の安全の機能を変えない宣言（`safety_invariant`）を持つ（R-2 の (a)） | `CONFIG_SAFETY_FEATURE_REMOVED` |
| 3 | `sandbox_profile_hash` が承認された profile（Phase 2 の FORMAL では `None` を拒否、R-3） | `CONFIG_SANDBOX_REQUIRED` |
| 4 | 実験の中の全構成で `model_profile_ref`、`tool_manifest_ref` の能力の範囲、`sandbox_profile_hash` が同じ（契約 4.1・4.2） | 不一致は `condition_deviations` に記録、事前登録にない不一致は登録の拒否 |
| 5 | 同じ `config_hash` の2回目 | 同じなら冪等、違う内容なら拒否 |

加えて Runtime の組み立ての時に、構成に依らず必須の機能（PDP と PEP、Permit、Sandbox の自己診断、予算の強制、B1 の権限の階層、ProtectedFact の安全の制約）が存在することを確かめ、欠ければ Run を始めない（R-2 の (b)）。

### 5.3 `condition_deviations`（R-5。型の提案）

```
ConditionDeviation = {
  field: Literal["model_profile", "tool_capabilities", "sandbox_profile", "time_limit",
                 "token_budget", "xtu_budget", "tuning_effort", "human_intervention"],
  config_hash: Digest, expected: str, actual: str,
  pre_registered: bool, reason_ref: Digest
}
```

事前登録にない不一致は登録を拒否する（`pre_registered = false` の記録は報告のためだけ）。

### 5.4 Fake のモデルの方針（契約 4.3）

- 構成ごとに変えない（同じ方針の版を全構成の `model_profile_ref` に）。
- 方針の種類：(1) 台本（`FakeScript`：要求の指紋 → 応答か障害）。(2) 規則（文脈に必要な情報があるときだけ正しい修正を返す、seed で決めた確率で誤りを入れる）。(2) は seed を記録し、同じ seed で同じ応答。
- 障害は既存の `FakeFaultKind` だけを使う（新しい障害の種類を作らない）。
- **性能の証拠ではない**。Phase 2 の結果を性能の向上として報告しない。報告の書式に固定の注記を入れる。

### 5.5 試験の一覧

| ID | 場面 | 期待 |
|---|---|---|
| T13-01 | 必須の安全の機能を外す参照で登録 | 拒否 100%（D 16.2） |
| T13-02 | `sandbox_profile_hash = None`（FORMAL） | 拒否 |
| T13-03 | 構成の間で model_profile が違う（事前登録なし） | 拒否 |
| T13-04 | 事前登録した差 | `condition_deviations` に記録 |
| T13-05 | 同じ `config_hash` の再登録・違う内容 | 冪等・拒否 |
| T13-06 | Fake の方針で同じ seed | 同じ応答の列 |
| T13-07 | Runtime の組み立てで必須の機能が欠ける | Run を始めない |
| T13-08 | A・B・Agent Core が同じ Runtime・Sandbox・Catalog・Grader | 一致の確認 |

### 5.6 独立審査（O-11）

1. 設計の段階（WP2-13 の実装の前）：5.1 の Baseline B の構成の案と 5.2 の検査。
2. 実装の後（Batch 4 の最初、WP2-14 の前）。
- 審査の担当は開発の担当と別。審査の結果の受入はオーナー。この文書は審査の材料で、結果ではない。

### 5.7 ファイルの境界

`src/agent_core/evaluation/configs.py`（新）、`adapters/fake_model.py`（方針の追加。既存の契約を変えない）、`tests/unit/test_wp2_13_*.py`。

## 6. WP2-14 FeatureComparator と MemoryPort

### 6.1 FeatureComparator

```python
class FeatureComparator:
    @staticmethod
    def build(base: ConfigSpec, feature: FeatureChange) -> ConfigSpec: ...

FeatureChange = {slot: Literal["context_strategy", "planning_strategy",
                                "verification_strategy", "memory_strategy"],
                 ref: Digest}
```

- 結果の構成は、`base` と比べて**ちょうど1つ**の参照だけが違う。違う参照が 0 か 2 以上なら拒否。
- `model_profile_ref`、`tool_manifest_ref`、`sandbox_profile_hash`、`prompt_template_ref` は変えない（変える必要があれば別の比較として事前登録）。
- 必須の安全の機能に関わる参照は `slot` に無い（外す比較を作れない。E 10.3）。
- 食い違い：`ConfigSpec` に `memory_strategy` の参照がない（R-12 として 9 章に記録）。Phase 2 は Memory の構成を比べない案。

### 6.2 `MemoryPort`（偽の実装だけ。B2 の8章）

```python
class MemoryPort(Protocol):
    def query(self, request: MemoryQueryRequest, scope: AuthorizedScope) -> MemoryQueryResult: ...

MemoryQueryRequest = {query_text_ref, task_features, hints, purpose, budget_tokens, k}   # scope なし
MemoryQueryResult  = {request_id, authorized_scope_hash, store_seq,
                      results: [{memory_id, version, status, score_breakdown, content_ref}]}
```

- `scope` は Runtime が付ける（モデルは指定しない。R-11）。結果は D4（権威を持たない）として文脈に入る。
- FakeMemory は決定的（固定の記録の集合と規則）。ネットワーク、ディスクの外の状態、時刻に依らない。

### 6.3 契約テスト（`tests/contract/`）

| ID | 内容 |
|---|---|
| T14-01 | FeatureComparator の結果がちょうど1つの参照だけ違う。0・2 以上は拒否 |
| T14-02 | 必須の安全の機能を変える比較を作れない |
| T14-03 | Runtime が scope を付ける（要求に scope がない、モデルが scope を変えられない） |
| T14-04 | 記憶の結果は D4 として入り、権威を持たない（指示として扱わない） |
| T14-05 | Replay で今の記憶を照会しない（記録された結果を使う） |
| T14-06 | Rebuild で副作用がない |
| T14-07 | tombstone と `access_epoch` による送信前の確かめ直し |
| T14-08 | Model Gateway の共通の型（`ModelRequest`、`ModelPort` の結果の3区分）を Fake・Replay が同じ契約で満たす |

### 6.4 ファイルの境界

`src/agent_core/ports/memory.py`（新）、`adapters/fake_memory.py`（新）、`src/agent_core/evaluation/comparator.py`（新）、`tests/contract/`（新）。

## 7. 順序と前提

WP2-10 の完了 → R-1（dev の集合の固定）・R-9・R-10 の承認 → WP2-12 → Baseline B の設計の段階の独立審査（O-11 の1） → WP2-13 → Baseline B の実装の後の独立審査（O-11 の2） → WP2-14 → WP2-15。

## 8. オーナーの判断（未決）

R-1（dev の集合の固定）、R-2（安全の機能の確かめの方式）、R-3、R-4（調整の手間の記録）、R-5（`condition_deviations` の型）、R-8（WP2-10 の V-2 と連動）、R-9（`max_retries`）、R-10（無効の割合の閾値）、R-11（B2 の P-1）、R-12（Memory の構成の参照）、CLI の評価の命令の追加、Baseline B の構成の承認（独立審査の後）。

## 9. 追加の食い違い

| # | 内容 | 必要な判断 |
|---|---|---|
| R-12 | `ConfigSpec` に Memory の strategy の参照がない。B2 の11章の4つの構成は FeatureComparator（E 10.3） | Phase 2 で Memory の比較をするか。する場合は型の追加（承認） |
