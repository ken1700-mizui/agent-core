# WP2-09 Sandbox のツールと Tool Selection：実装の準備の仕様（提案）

> 文書の状態：**DRAFT**（提案。オーナーの承認なし、独立の審査なし）　作成：2026-12-01　根拠：W19
>
> **この文書は実装の許可ではない。** WP2-09 は SG-1 の合格と、信頼しないコードの実行の開始のオーナーの承認の**後**にだけ始める（`PHASE_2_IMPLEMENTATION_PLAN.md` の WP2-09 と 2.5 節）。この仕様の作成のあいだ、Sandbox の命令は実装も実行もしていない。

## 1. 正本の要件（変えない）

| 出典 | 要件 |
|---|---|
| 計画の WP2-09 | `sandboxed_command`（マニフェスト、実行物の固定、`effect_class`、時間の上限）、検索（`rg` に当たるもの）、範囲を指定した読み込み、編集のツール、規則による選択（RunGrant の中だけ）。ネットワークのあるツールと MCP は範囲の外 |
| 計画の WP2-09 | 受入：選択の結果が権限を持たない（E の 7.2）。すべての実行が Permit と Sandbox を通る。安全：ホストでの実行の経路がない。ロールバック：Sandbox の自己診断の失敗のときにツールが拒否されない場合 |
| E の 7.2 | 登録 → 検索（RunGrant の tools の中）→ 候補の選択（規則、必要なら Model Call）→ スキーマの検証 → PDP → 実行（Runtime と PEP）→ 出力の検証（スキーマと大きさ）→ ハンドル化。**選択の結果は提案で、実行の権限を持たない** |
| 評価の契約 4.1 | Baseline B は `rg` に当たる検索、範囲の読み込み、編集のツールを持つ。構成の間で「できることの範囲」は同じ |
| C1 4.2 | `ToolPin` = `tool_id@version@manifest_hash` と実行物の `artifact_hash` |

## 2. 既存の部品（読んだもの、再利用）

| 部品 | 場所 | 使い方 |
|---|---|---|
| `ToolManifest`（`kind`、`effect_class`、`external_guarantee`、`required_permissions`、`resources`、`destinations`、`timeout_ms`、`max_output_bytes`、`cost_estimate`、`approval_conditions`、`sandbox_profile`、`manifest_hash`） | `src/agent_core/types/tools.py` | ツールの宣言（新しい型を作らない） |
| `ToolRegistry`（`register`：オーナーの `TrustedToolCatalog` と `manifest_hash`・`artifact_hash` の一致、`propose`：入力のスキーマの検証と `ToolProposal`、`validate_output`：出力のスキーマと `max_output_bytes`） | `src/agent_core/tool/registry.py` | 登録と提案と出力の検証 |
| `ToolProposal`（`requires_approval` は PDP への手がかりで決定ではない、`effective_external_guarantee = NONE`） | `types/tools.py` | 提案の形 |
| `RunGrant.tools: tuple[ToolPin, ...]`、`max_cost_per_action`、`expires_at_ms`、`access_epoch_at_grant` | `src/agent_core/types/safety.py` | ツールの許可の範囲 |
| `Permit`（`action_hash`、`reservation_id`、`consumer`、`access_epoch`、`owner_epoch`、`revocation_gen`、`expires_at_ms`、MAC は P1 の消費のトランザクションだけで確かめる）、`Receipt`（一度だけ） | `types/safety.py` | 実行の権限 |
| `SyntheticExecutionGate`（claim・start・finish、`DispatchAuthorization`、未送信の報告、`OUTCOME_UNKNOWN`） | `src/agent_core/runtime/execution_gate.py` | PEP |
| `run_sandbox_operation`（`sandbox_run` の内容を承認された入力から読む、P2 の prepare・start・status・stop・collect・reap、確定の規則、`wall_ms`、`PRE_ACCEPTANCE_REFUSALS`） | `src/agent_core/runtime/sandbox_execution.py` | Sandbox の経路（変えずに使う） |
| `SandboxPort` | `src/agent_core/ports/sandbox.py` | P1 から P2（P1 は Docker の API を持たない） |
| `check_outputs`、`require_input_matches` | `src/agent_core/runtime/sandbox_io.py` | 出力の検証 |

## 3. 既存のコードとの食い違い（解決はオーナーの判断。ここでは決めない）

| # | 食い違い | 影響 | 必要な判断 |
|---|---|---|---|
| C-1 | `ToolRegistry._check_phase` は `ToolKind.BUILTIN` だけを許し、マニフェストの `sandbox_profile` を拒否する（「Phase 1」の制限）。一方、計画は `sandboxed_command` を求め、`ToolKind.SANDBOXED_COMMAND` は型にある | WP2-09 は製品の登録簿の制限を変える必要がある | Phase 2 の段階の許可（例：`SANDBOXED_COMMAND` と `sandbox_profile` を Phase 2 の構成だけで許す）の設計の承認 |
| C-2 | 既存の `sandbox_run` は `BUILTIN` で `READ_ONLY`、Sandbox の profile の hash を**入力の欄**で受け取る | `sandboxed_command` を新しい kind にするか、`sandbox_run` を包む builtin にするかで、`ToolPin` と Permit の結び付きが変わる | どちらにするか（下の 4.1 で二案を示す） |
| C-3 | `ToolPermission` は `FILE_READ`・`FILE_WRITE` だけ | Sandbox の実行の権限の名前がない | 新しい権限（例：`SANDBOX_EXEC`）を加えるか、`sandbox_profile` の有無で区別するか |
| C-4 | `LoopLimits.max_tool_calls` はあるが、ツールごとの時間と出力の上限の承認された値はない（マニフェストの `timeout_ms` ≤ 600,000、`max_output_bytes` ≤ スキーマの上限） | 運用の上限 | 承認された上限の値（オーナー） |

## 4. 提案する契約

### 4.1 マニフェスト（二案。選ぶのはオーナー）

- **案 A（新しい kind）**：`kind = SANDBOXED_COMMAND`、`sandbox_profile = <承認された profile の digest>`、`effect_class ∈ {READ_ONLY, IDEMPOTENT}`（Sandbox の中だけ、作業ツリーへの反映は別の承認されたファイル操作。既存の `sandbox_run` の注記と同じ）、`destinations = ()`、`required_permissions` に Sandbox の実行の権限（C-3）。登録簿の Phase の検査を Phase 2 の構成でだけ広げる（C-1）。
- **案 B（既存の包み）**：検索・範囲の読み込み・編集の各ツールは `BUILTIN` のマニフェストで、実行は既存の `sandbox_run` の経路で行う（入力の欄に profile の hash）。登録簿の変更は要らない。ツールごとの能力の宣言はマニフェストの `input_schema` と `resources` で表す。

どちらでも守る：`manifest_hash` と `artifact_hash` の一致（オーナーの `TrustedToolCatalog`）、`destinations = ()`、ネットワークなし、MCP なし。

### 4.2 能力の宣言（マニフェストの中）

| ツール（案） | effect_class | resources | 入力（例） | 出力の上限 |
|---|---|---|---|---|
| `search`（`rg` に当たる） | READ_ONLY | 作業ツリーの `**` を READ | パターン、パスの範囲、最大の件数 | `max_output_bytes`、件数の上限 |
| `read_range` | READ_ONLY | 指定のパスを READ | パス、開始行、行数 | 同上 |
| `edit` | IDEMPOTENT（期待の状態つきの書き込み） | 指定のパスを WRITE | パス、`EXPECTED_STATE`、`CONTENT` | 結果の要約だけ |
| `sandboxed_command` | READ_ONLY（Sandbox の中だけ） | なし（入力の束は承認されたもの） | 承認された program の参照、`deadline_ms`、`grace_ms` | 収集の上限（`sandbox_io`） |

`edit` はファイルの書き込みで、既存の WP-08 の経路（`WriteChange`、ApplyPlan、実行券）を通る。Sandbox の中での変更が作業ツリーに入るのは、別の承認されたファイル操作だけ。

### 4.3 ToolSelector（提案だけ）

```
ToolSelector.select(task: TaskSpec, grant: RunGrant, state: SelectionState) -> tuple[ToolCandidate, ...]
ToolCandidate = { pin: ToolPin, reason_code: str, arguments_template: str | None }
```

- 入力：タスク（`TaskSpec` の目標の参照と完了の条件）、RunGrant（`tools` の pin の集合）、選択の状態（直前の結果の分類など。規則の入力として決定的）。
- 出力：RunGrant の `tools` の中の pin だけ。権限、Permit、予約を含まない（型に入れない）。
- 規則による選択（決定的）。Model Call による選択は、それ自体が Model Call の Attempt（認可と予約を通す）。
- 候補を実行に移すのは Runtime：`ToolRegistry.propose`（入力の検証）→ PDP → Permit → 予約 → 消費（Receipt）→ PEP（`execution_gate`）→ Sandbox（`run_sandbox_operation`）→ `validate_output`。

### 4.4 RunGrant と Permit

- RunGrant の `tools` に無い pin は、選択の段で除かれ、提案（`propose`）でも PDP でも拒否（多重の防御）。
- 期限の切れた RunGrant（`expires_at_ms`）、古い `access_epoch`、取り消し（`revocation_gen`）のある Permit は、消費のトランザクションで拒否（既存）。
- Permit は一つの `action_hash` に結び付く：ツールの pin、正規化した入力、Sandbox の profile、時間と出力の上限が action に入る（既存の `ActionDescriptor` の版の範囲で表せるかは実装の時に確かめる。表せなければ版を上げる提案が要る＝オーナーの判断）。

### 4.5 時間と出力の上限

- 時間：マニフェストの `timeout_ms`、Sandbox の `deadline_ms`・`grace_ms`（`MAX_DEADLINE_MS`・`MAX_GRACE_MS`）、Run の `max_elapsed_ms`。最も短いものが効く。超過は Sandbox の停止（Deadline Supervisor と P2）で、停止の確認がなければ結果は不明（既存の規則）。
- 出力：`max_output_bytes` を超えた出力は `ToolOutputError`（拒否）。大きな出力はハンドル化（E の 7.2）。

### 4.6 失敗と拒否の分類

| 分類 | 起きる所 | Attempt の状態 | 費用 |
|---|---|---|---|
| `NOT_IN_GRANT` | 選択・提案・PDP | 作らない／拒否 | なし |
| `INPUT_INVALID` | `propose`（`ToolInputError`） | 作らない | なし |
| `PDP_DENIED` | PDP | 拒否の記録 | なし |
| `PERMIT_INVALID`（MAC、期限、epoch、取り消し、使用済み） | 消費のトランザクション | 送信前の中止 | 予約の解放 |
| `SANDBOX_UNAVAILABLE`（prepare の失敗） | `run_sandbox_operation` の 1 | ABORTED_BEFORE_DISPATCH | 解放 |
| `PRE_ACCEPTANCE_REFUSAL` | P2 の認証された拒否 | FAILED_DEFINITE | 確定 |
| `TIMEOUT`（停止を確認、`CONTAINED`） | Sandbox | FAILED_DEFINITE | 確定 |
| `OUTPUT_TOO_LARGE`／`OUTPUT_INVALID` | `validate_output`・`check_outputs` | FAILED_DEFINITE | 確定 |
| `OUTCOME_UNKNOWN`（P2 の喪失、停止の未確認、封じ込めの証拠なし） | Sandbox | OUTCOME_UNKNOWN | 保留のまま |
| `HOST_PATH_REFUSED`（Sandbox の外の実行の試み） | 登録・PDP・PEP | 拒否 | なし |

### 4.7 Journal と証拠

- 既存：Attempt の遷移、Permit と Receipt、Journal v4 の provenance（`AttemptProvenance`、`OutcomeProvenance`）、`wall_ms`。
- 追加の要求（提案）：選択の記録（候補の pin と理由の符号、Step の provenance の一部）、出力の `output_hash`、Sandbox の profile の hash、収集の上限の到達の有無。選択の記録は権限の根拠に使わない。

## 5. 受入の試験の仕様（実装の時。SG-1 の後）

| ID | 場面 | 期待 |
|---|---|---|
| T09-01 | RunGrant の外の pin を選択が返そうとする | 選択の出力に無い。直接 `propose` しても PDP で拒否 |
| T09-02 | 期限の切れた RunGrant（stale grant） | 消費の前に拒否、Attempt は送信前の中止、予約は解放 |
| T09-03 | Permit の MAC の改ざん、期限切れ、古い epoch、取り消し、二度目の使用 | すべて拒否、何も実行されない |
| T09-04 | 出力が `max_output_bytes` を 1 バイト超える | `OUTPUT_TOO_LARGE`、FAILED_DEFINITE。ちょうどは通る |
| T09-05 | Sandbox の deadline の超過（停止を確認） | `TIMEOUT`、FAILED_DEFINITE。停止を確認できなければ OUTCOME_UNKNOWN と保留 |
| T09-06 | Sandbox の経路の外での実行の試み（ホストの subprocess、別の profile、profile なし） | 登録・PDP・PEP で拒否。ホストの実行の経路がないことを import の契約でも確かめる |
| T09-07 | 選択の結果に権限の欄を入れようとする | 型で表せない（静的な検査）。`ToolCandidate` に Permit・予約が無い |
| T09-08 | Sandbox の自己診断が失敗 | ツールが拒否される（計画のロールバックの条件） |
| T09-09 | `edit` の期待の状態が違う | 書き込みなし、FAILED_DEFINITE（WP-08 の規則） |
| T09-10 | 入力のスキーマの外の欄 | `INPUT_INVALID`、Attempt を作らない |
| T09-11 | 同じ入力の決定的な選択 | 同じ候補の順 |
| T09-12 | ネットワークの destination を持つマニフェスト | 登録で拒否 |

試験は `tests/sandbox/test_wp2_09_*.py`（計画の変更予定のファイル）。Sandbox の中で実行する試験は、承認された条件に合う環境だけ。

## 6. 提案するファイルの境界

- `src/agent_core/tool/selector.py`（新）：`ToolSelector`、`ToolCandidate`。
- `src/agent_core/tool/registry.py`：Phase の検査（C-1 の判断に従う）。
- `src/agent_core/runtime/execution_gate.py`：Sandbox の経路の一貫性（変更は最小）。
- 新しいツールのマニフェストは owner の `TrustedToolCatalog` に登録（データ）。

## 7. オーナーの判断（未決）

C-1〜C-4、Sandbox の実行の権限の名前、ツールごとの時間と出力の承認された上限、選択の規則の初期の集合、ActionDescriptor の版を上げるかどうか。
