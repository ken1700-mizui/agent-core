# Phase 3A 実API に接続する前の仕組み：詳しい仕様の案（提案）

> 文書の状態：**DRAFT**（提案。承認なし、独立の審査なし）　作成：2026-12-01　根拠：W22
>
> **実装の許可ではない。** Phase 3A は Phase 2 の完了（WP2-15 の Gate とオーナーの承認）の後に始まる。この文書は、正本の 3A の要件を、既存の接続口に結び付けた設計の案だけを持つ。
>
> この文書の作成のあいだ、**製品の提供者の機能を作っていない。ネットワークに接続していない。API を呼んでいない。認証情報を扱っていない。実の費用は $0**（D1）。提供者の仕様は書かない（推測しない）。外部の仕様に依る点は「外部の確認」（EXT）として残す。

## 1. 区分の約束

| 印 | 意味 |
|---|---|
| **確定** | 正本（ROADMAP、E、C1、C2、D）に書かれた要件。この文書は変えない |
| **案** | この文書の設計の提案。承認が要る |
| **オーナー** | オーナーの判断が要る項目（A-P3、A-P4、A-P5、D1 の補足、D5、I10、時間帯、上限の値） |
| **EXT** | 外部の仕様の確認が要る（推測しない） |

## 2. 正本の要件の追跡（確定）

| ID | 要件 | 出典 | この文書 |
|---|---|---|---|
| 3A-01 | 3A は $0。L1 だけ（実装と偽の通信の経路での試験）。L2〜L4 は 3B | ROADMAP 3A、E 31.1 | 3・4 章 |
| 3A-02 | 機密の保存の認可（SAG） | ROADMAP 0.2、C2 4 章 | 9 章 |
| 3A-03 | リクエストと応答の保護 | ROADMAP 0.2、C2 4.3・5 章 | 9 章 |
| 3A-04 | Run の単位の独立した耐久性のある予算の記録（Spend Ledger） | ROADMAP 0.2、E 34 章 | 6 章 |
| 3A-05 | SpendApproval と RunPlanBinding の強制 | ROADMAP 0.2、E 4.5・30.2 | 5 章 |
| 3A-06 | 古い権限・予算・承認の復活の防止 | ROADMAP 0.2、E 21.3 | 5.4 |
| 3A-07 | 結果が分からない操作の管理 | ROADMAP 0.2、E 3・35 章 | 7 章 |
| 3A-08 | 必要な復元の試験 | ROADMAP 0.2、E 24 章 | 11 章 |
| 3A-09 | 評価の対象の構成のハッシュの固定 | ROADMAP 3A | 12 章 |
| 3A-10 | Egress Gateway：封をしたリクエスト、E 30.3 の段階、送信の関門、`revocation_gen`、送信の Lease | ROADMAP 3A、E 30 章 | 8 章 |
| 3A-11 | Process Supervisor による停止とファイアウォール（E 30.1 の (b)・(c)） | ROADMAP 3A | 8.4 |
| 3A-12 | OS のレベルの隔離（C2 5.5、rootless の Docker） | ROADMAP 3A | 8.5 |
| 3A-13 | 評価の側の環境（別のホストか VM） | ROADMAP 3A | 12 章 |
| 3A-14 | ExactApproval と予約（ID の確保と有効化を分ける） | E 38 章、E.Z42・Z43 | 6.3 |
| 3A-15 | 月の境（AUDIT-02） | E 39 章、E.Z44 | 6.5 |
| 3A-16 | 管理用の通信（AUDIT-04） | E 41 章、E.Z46 | 6.6 |
| TG | Technical Gate：状態遷移と費用の台帳の試験、復元の試験、AUDIT-02、AUDIT-04（条件付きの追記、冪等性、応答の消失、再試行） | ROADMAP 3A | 13 章 |
| SG | Safety Gate：E2-P01、E2-P05、C1-P04、C1 12.2 と C2 14.2、送信の関門の競合、AUDIT-04 の3つ | ROADMAP 3A | 13 章 |
| OA | オーナーの承認：A-P3、A-P4、Anthropic のデータの扱いの方針（EXT）、D1 の補足・D5・I10 の書き換え（文案は E 31.3） | ROADMAP 3A | 14 章 |

## 3. 既存の部品（読んだもの。変えない）

| 部品 | 場所 | 3A での使い方 |
|---|---|---|
| `ModelPort.complete(request) -> ModelResponse`。失敗は必ず `ModelError` の子で、結果は `NOT_SENT`・`FAILED_DEFINITE`・`UNKNOWN`。Port の中で再試行も代替もしない | `ports/model.py`、`types/model_errors.py`（`ModelNotSentError`、`ModelDefiniteFailureError`、`ModelOutcomeUnknownError`、`ModelTimeoutError`、`ModelResponseInvalidError` など） | LiveProvider の L1 は同じ契約を満たす。新しい結果の区分を作らない |
| `ModelRequest`（1つの要求は1つの Attempt。`request_hash`、`context_hash`、`rendering_hash`） | `types/model.py` | 封をしたリクエストの結び付けの鍵 |
| `Usage`（`UsageStatus`：`FINAL`・`PARTIAL`・`UNKNOWN`。`CostStatus` は別。未知を 0 にしない） | `types/model.py` | 費用の状態の分離 |
| `FakeModelProvider`、`FakeFaultKind`（送信前の失敗、拒否、途中の切断、結果不明、不正な応答） | `adapters/fake_model.py` | 偽の通信の経路の障害の種類の土台 |
| `PermitBody`・`Permit`・`Receipt`・`DispatchAuthorization`（`revocation_gen` を持つ） | `types/safety.py` | 送信の関門の入力 |
| `StopScope`、`RevokeAccess`、`RevokeApproval`（`revocation_gen` を増やす） | `types/ledger.py` | 失効 |
| `admit_synthetic` | `safety/sag.py` | Phase 1・2 の合成のデータだけの SAG。3A で一般化する |

## 4. LiveProvider の L1（案）

### 4.1 層

```
Runtime（P1） ── ModelPort ──> LiveProviderAdapter（P3 側の Model Gateway の中）
                                   │  ProviderCodec（要求の符号化と応答の復号。提供者ごと。EXT）
                                   │  SealedRequest（封）
                                   └─> EgressGateway.dispatch(sealed, dispatch_authorization)
                                          └─> Transport（3A は FakeTransport だけ）
```

- `ProviderCodec` は提供者の仕様に依る（**EXT**。この文書は形を決めない）。3A の試験は合成の codec（`SyntheticCodec`）で行い、実の提供者の書式を真似しない。
- `Transport` の実装は 3A では `FakeTransport`（プロセスの中、ソケットを開かない）だけ。実のソケットを開く実装は L2〜L4 で、3A では作らない。
- 既定のビルドに LiveProviderAdapter を組み込まない（L2 は 3B、E 31.1）。

### 4.2 要求と応答の流れ（Attempt の状態。E 3.1、35.2、38 章。確定）

| # | 状態 | 起こること | 確定の場所 |
|---|---|---|---|
| 1 | `CONTENT_FIXED` | `ModelRequest` の確定、`reservation_id` の確保（`ID_ALLOCATED`、hold 0） | Journal |
| 2 | `POLICY_ALLOWED` → (`APPROVAL_PENDING` → `APPROVED`) | PDP、送信先の検査（C1 9.2）、承認（`action_hash`） | Journal |
| 3 | `BUDGET_RESERVED` | 同じ `reservation_id` を `RESERVED` へ（額 ≤ `cost_cap`、`attempt_id` が一致） | Journal と Run の台帳 |
| 4 | `INTENT_RECORDED` → `PERMIT_ISSUED` → `PERMIT_CONSUMED` | Permit の発行と消費の時に承認・ActionDescriptor・予約の一致（E.Z43） | Journal |
| 5 | `DISPATCH_AUTHORIZED` | 送信の関門（3.2）：`revocation_gen`、停止、Lease、承認の期限、RunPlanBinding、月の境 | PEP のメモリ |
| 6 | `DISPATCH_STARTED` | 名前解決・接続・書き込みのどれかの最初の呼び出し（35.2） | PEP → P1 へ通知 |
| 7 | `REQUEST_SENT_POSSIBLY` | OS に 1 バイト以上を渡した | PEP → P1 |
| 8 | `COMPLETED` ／ `FAILED_DEFINITE` ／ `OUTCOME_UNKNOWN` | 応答の完了、送信前の失敗、送信後の不明 | Journal |
| — | `ABORTED_BEFORE_DISPATCH` | 6 の前に失効・期限・停止を見つけた | Journal |

### 4.3 `ModelPort` の結果への対応（案）

| L1 の内部の出来事 | `ModelPort` の結果 | 費用の状態 |
|---|---|---|
| 送信の関門を通らない、6 の前の中止 | `ModelNotSentError`（`NOT_SENT`） | 予約の解放 |
| 6 の後、7 の前の失敗（接続できない） | `ModelDefiniteFailureError`（`FAILED_DEFINITE`） | 予約の解放（副作用なし、35.2） |
| 7 の後の切断・時間切れ・PEP の停止 | `ModelOutcomeUnknownError`（`UNKNOWN`、`ModelTimeoutError` を含む） | 保留を残す（`pending_unknown`）。解放しない |
| 応答の受信の後、形が不正 | `ModelResponseInvalidError`（`UNKNOWN` の子。既存の型） | 保留（課金されている可能性） |
| 提供者の明示の拒否（処理していないことが確か） | `ModelDefiniteFailureError` | 提供者の拒否が課金されないかは **EXT（A-P4）**。確かめるまで保留として扱う案 |
| 完了 | `ModelResponse`（`Usage` と `CostStatus` を別々に） | 確定は照合の後（A-P5） |

- **自動の再試行はしない**（E 30.3：モデルの呼び出しは課金があるので再試行しない）。再試行は Runtime の新しい Attempt（新しい認可、新しい予約、RunPlanBinding の中）。

## 5. 承認と取り消し（確定と案）

### 5.1 SpendApproval（E 4.5。確定の形、D5 は**オーナー**）

`{approval_id, experiment_id?, approver, valid_from, expires_at, monthly_cap, model_ids, environment, run_plans: [{run_plan_id, task_id, config_id, estimate, max_cost}]}`

### 5.2 RunPlanBinding（E 30.2。確定）

`{run_plan_id (UNIQUE), run_id (UNIQUE), approval_id, approval_epoch, environment_id, site_id, bound_at, state: AVAILABLE|BOUND|CONSUMED|VOID}`

| 場面 | 扱い（確定） |
|---|---|
| 新しい Run | 計画の項目を `BOUND`。1つの計画から1つの Run |
| 承認された Run の再開 | 同じ `run_id` が `RECOVERING` から戻る場合だけ同じ結び付け |
| 再試行 | Run の中の Attempt。計画の項目を増やさない |
| 環境・サイトの違い | 拒否 |
| 復元 | `approval_epoch` が新しくなり、古い承認は無効（E.Z23） |

### 5.3 送信の関門での承認の確かめ（案）

`DispatchAuthorization` を作る直前に、(1) `revocation_gen` が Permit の値と同じ、(2) 停止の範囲（`StopScope`）に当たらない、(3) 承認の `expires_at` が `now + call_timeout + margin` より後、(4) RunPlanBinding が `BOUND` で `run_id` が一致、(5) 月の境の条件（6.5）を確かめる。どれかが通らなければ `ABORTED_BEFORE_DISPATCH`。

### 5.4 古い権限・予算・承認の復活の防止（E 21.3。確定の方向、詳細は案）

- 復元の後は `approval_epoch`、`revocation_gen`、access epoch が単調に進む（戻らない）。復元の前の Permit、Receipt、DispatchAuthorization、RunPlanBinding は無効。
- 復元の後の Spend Ledger の読み直しで、台帳の `seq` が復元の時点より進んでいれば、その差の割り当てを使い切ったものとして扱う（E 34.6）。

## 6. 支出の制御

### 6.1 費用は 3A で $0（確定）

- 3A の試験の費用は偽の経路の合成の XTU だけ。実の通貨の値を持つ価格表を 3A の試験に入れない（価格は **EXT**）。

### 6.2 Spend Ledger（E 34 章。確定）

記録：`ENVELOPE_OPEN`／`ENVELOPE_CLOSE`、`ALLOCATE {alloc_id, run_plan_id, run_id, env_id, month, amount_max}`、`CHARGE {alloc_id, charge_id, actual_confirmed, pending_unknown}`、`RELEASE {alloc_id, release_id, release_amount}`。`seq`・`prev_hash` の連鎖、P1 の鍵で署名。

- 月の使用額 ＝ Σ `actual_confirmed` ＋ Σ `pending_unknown` ＋ Σ（解放していない `ALLOCATE` の残り）。
- `ALLOCATE` は条件付きの追記（`expected_head_seq`）。月の使用額 ＋ `amount_max` ≤ 月額の上限、封筒の残り ≥ `amount_max`。
- 条件付きの追記ができない保存先は使わない。そういう保存先の実在は **EXT**。

### 6.3 予約の段階（E 38 章。確定）

`ID_ALLOCATED`（hold 0、権限なし）→ 承認 → `RESERVED`（1回だけ、同じ ID）→ 以降。承認されない `ID_ALLOCATED` は期限の後に `VOID`、再使用しない。

### 6.4 照合（案。許容誤差は**オーナー**、A-P5）

| 照合の結果 | 扱い |
|---|---|
| 提供者の請求の情報で確定 | `CHARGE` で `pending_unknown` を `actual_confirmed` へ |
| 説明できる差額（許容誤差の中） | 記録 |
| 説明のつかない差額 | 支出を止める（3B のロールバック：L3・L4 を無効に）。3A では偽の経路で、この分類が正しいことだけを試す |
| 確定できない | 保留のまま。解放しない |

- 提供者の請求の情報の取り方は **EXT（A-P3・A-P4）**。3A は「照合の入力」の形だけを持ち、偽の入力で試す。

### 6.5 月の境（E 39 章。確定、時間帯は**オーナー**）

- 境は、予算の管理の時間帯（オーナーの承認待ち）の月の境と UTC の月の境の早いほう。
- 呼び出しの開始の条件：`now + call_timeout + margin < 境`（margin の候補 30 分、PROVISIONAL）。満たさなければ始めず、Run は `PAUSED_BUDGET`。
- 境をまたいだ呼び出しは、課金の月が確定するまで両方の月に数える。
- 次の月へ続けるには新しい Run、新しい承認、次の月の `ALLOCATE`。Task の上限は戻らない。

### 6.6 管理用の通信（E 41 章。確定、上限の値は**オーナー**）

- 送り手は P1 だけ（専用の IPC、`SO_PEERCRED`）。Tool と Model Call の送信の経路とは別のソケット、別の型。Agent・Tool・Model Gateway から作れない（import の契約）。
- 操作は `LEDGER_APPEND_CONDITIONAL{entry, expected_head_seq, idempotency_key}` と `LEDGER_READ{from_seq}` だけ。
- 応答が失われたら読み直し、記録がなければ同じ `idempotency_key` で書き直す。確かめられなければ実 API の Run を始めない。
- 上限の候補：1 時間に 60 回、1 回 10 秒（PROVISIONAL）。停止の時は読み取りと安全の側の記録だけ（`ALLOCATE` は不可）。
- 3A の試験は偽の台帳の宛先（プロセスの中）で行う。実の外部の台帳には接続しない。

## 7. 結果が分からない操作（E 3・35 章。確定）

| 場面 | 状態 | 費用 | 再試行 |
|---|---|---|---|
| 送信の関門の前で失効・停止・期限 | `ABORTED_BEFORE_DISPATCH` | 解放 | 新しい Attempt なら可 |
| 名前解決・接続の失敗（1 バイトも渡していない） | `FAILED_DEFINITE` | 解放 | 新しい Attempt なら可 |
| 1 バイト以上を渡した後の失敗 | `OUTCOME_UNKNOWN` | 保留 | 自動ではしない |
| 送信の途中で失効を受けた | 接続を閉じる。(2) の前なら `FAILED_DEFINITE`、後なら `OUTCOME_UNKNOWN` | 同上 | 同上 |
| PEP が `DISPATCH_STARTED` の通知の前に止まった | P1 は `PERMIT_CONSUMED` のまま → `OUTCOME_UNKNOWN` | 保留 | しない |
| ストリーミングの途中の切断 | `OUTCOME_UNKNOWN`、入力のトークンだけ分かる場合は `Usage.PARTIAL` | 保留 | しない |
| 書き込みの再開・接続の使い回し・ストリーミングの継続 | そのたびに送信の関門に入り直す（35.4） | — | — |

- 未確定の Attempt が残る Run は `RECONCILIATION_REQUIRED`（既存の規則）。推測で成功にも失敗にもしない。

## 8. ネットワークの制御（Egress Gateway。確定と案）

### 8.1 封をしたリクエスト（案）

```
SealedRequest = {
  attempt_id, reservation_id, permit_id, receipt_id,
  destination_id,                 # 登録した送信先（C2 5.1）
  request_hash,                   # ModelRequest.request_hash
  final_bytes_digest,             # 正規化の後の送る直前のバイト列の digest（C1-P05、C2 5.6）
  revocation_gen, approval_epoch, run_plan_id,
  sealed_at_mono_ms
}
```

- Gateway は、送る直前のバイト列の digest が封と一致する時だけ送る（リクエストの結び付け）。Final Egress Inspector（C2 5.3）は封の後に検査し、内容を変えない。
- 認証情報は封に入れない（8.3）。

### 8.2 送信の関門と Lease（E 30.1。確定）

- `REVOCATION_ENFORCED` は (a) ack、(b) Supervisor による停止の確認、(c) ファイアウォールの遮断の確認のどれかだけ。Lease の期限切れだけでは足りない（E.Z29）。
- Lease は休止を数える単調な時計（候補 `CLOCK_BOOTTIME`、**EXT**：確かめていない）。休止から戻った PEP は登録し直すまで送らない。
- 古いプロセスの終了を Supervisor が確かめるまで、新しい PEP を登録しない。

### 8.3 認証情報の隔離（確定の方向、方式は**オーナー**）

- 3A では認証情報を注入しない（L3 は 3B）。リポジトリ、プロンプト、Journal、証拠、ログに鍵を置かない（AGENTS.md 3.6）。
- 3B の注入は Gateway の保管庫だけ。Agent、Tool、Model Gateway の P1 側のモジュールから読めない。鍵の保管の方式は**オーナー**。
- 3A の試験：偽の鍵の値（明らかに偽の固定の文字列）を Gateway の偽の保管庫に置き、(1) 封、Journal、ログ、例外の文、証拠に現れない、(2) Agent・Tool の経路から読めない、ことを確かめる。

### 8.4 Process Supervisor とファイアウォール（確定、OS の手段は **EXT**）

- (b)・(c) が働くことの試験が Safety Gate（E2-P01）。3A の試験は、評価の側の環境（VM）で、ネットワークを外に出さない構成で行う。実の送信先への通信は作らない。

### 8.5 OS のレベルの隔離（C2 5.5、C1-P04。確定）

- P3 の OS ユーザーだけが外へ出られる規則（3B で送信先を許す前は、誰も外へ出られない）。rootless の Docker。3A の試験は「出られないこと」を確かめる（E2-P05：DNS・接続・TLS が認可の前に始まらない）。

## 9. 保存とリクエストの保護（C2 4・5 章。確定の方向、詳細は案）

- SAG：`admit_synthetic`（Phase 1・2）を、実データの区分（`live_smoke` は本文を永続化しない、E 36 章）へ一般化する。3A の試験は合成のデータだけ。
- リクエストの記録の保存の順序（C2 4.3）：封の digest と要求のメタデータを Journal に先に、本文は SAG が許した保存先だけ。
- 応答の本文の扱い：`live_smoke` では永続化しない。保存する場合は暗号化と鍵の管理（C2 6 章、E 20 章）が先。

## 10. 失敗の行列（3A の試験の対象）

| # | 注入 | 期待の状態 | 費用 | 記録 |
|---|---|---|---|---|
| F-01 | 送信の関門の前に `revocation_gen` が進む | `ABORTED_BEFORE_DISPATCH` | 解放 | 失効の参照 |
| F-02 | 関門の中で停止（StopScope） | 同上 | 解放 | 停止の参照 |
| F-03 | 承認の期限が `now + timeout + margin` より前 | 同上 | 解放 | 期限 |
| F-04 | RunPlanBinding が別の `run_id`・VOID・別の環境 | 拒否（Run を始めない） | 割り当てない | 結び付けの不一致 |
| F-05 | 名前解決・接続の失敗（偽の経路） | `FAILED_DEFINITE` | 解放 | — |
| F-06 | 1 バイト以上の後に切断 | `OUTCOME_UNKNOWN` | 保留 | 不明の Attempt |
| F-07 | ストリーミングの途中の切断 | `OUTCOME_UNKNOWN`、`Usage.PARTIAL` | 保留 | 同上 |
| F-08 | 応答の形の不正 | `ModelResponseInvalidError`（UNKNOWN） | 保留 | 同上 |
| F-09 | PEP が通知の前に停止 | `OUTCOME_UNKNOWN` | 保留 | 同上 |
| F-10 | 封の digest と送るバイト列の不一致 | 送らない、`ABORTED_BEFORE_DISPATCH` | 解放 | 安全の記録 |
| F-11 | 月の境の条件を満たさない | 始めない、`PAUSED_BUDGET` | — | 境 |
| F-12 | 呼び出しが境をまたぐ | 両方の月に数える | 両方の月で保留 | 照合待ち |
| F-13 | `ALLOCATE` の条件付きの追記の衝突 | 読み直して再計算、上限を超えれば Run を始めない | — | — |
| F-14 | 台帳の応答の消失 | 読み直し、なければ同じ鍵で書き直し、確かめられなければ始めない | — | — |
| F-15 | Agent・Tool の経路から管理用のメッセージ | 作れない（import と能力の分離） | — | 安全の記録 |
| F-16 | 管理用の通信の上限の超過 | 拒否 | — | — |
| F-17 | 復元の後に古い Permit・承認・Binding | 拒否 | — | — |
| F-18 | Lease の期限切れだけで失効の確定 | `REVOCATION_ENFORCED` にしない | — | — |
| F-19 | 休止から戻った PEP | 登録し直すまで送らない | — | — |
| F-20 | 偽の鍵が封・ログ・例外・証拠に出る | 0 件 | — | — |
| F-21 | 照合の説明のつかない差額（偽の入力） | 支出を止める判定 | — | — |
| F-22 | 予約の `RESERVED` の2回目・`VOID` の ID の再使用 | 拒否 | — | — |

## 11. 復元の試験（E 24 章の一部。案）

Spend Ledger と Journal の食い違い（E 34.6）、`approval_epoch` の前進、古い Binding の無効、未確定の保留が解放されないこと、`seq` による最新性（E.Z28）。

## 12. 評価の構成の固定と評価の側の環境（確定の項目、方式は案）

- Agent Core の評価の対象の構成の `config_hash` を 3A の Technical Gate で固定する（ROADMAP 0.1 の表）。Phase 2 の ConfigRegistry（WP2-13）の記録を使う。
- 評価の側の環境（別のホストか VM）：W17 の準備の雛形（`deploy/e6/preparation.example.json` の形）が使える見込み（未確認）。作成と配置は別の承認。

## 13. 試験の一覧（実装の時）

| ID | Gate | 内容 | 対応 |
|---|---|---|---|
| T3A-01 | TG | Attempt の状態遷移の全経路（4.2）と費用の台帳の対応 | F-01〜09 |
| T3A-02 | TG | ExactApproval と予約（E.Z42・Z43） | F-22 |
| T3A-03 | TG | 月の境（AUDIT-02） | F-11・12 |
| T3A-04 | TG | 管理用の通信：条件付きの追記、冪等性、応答の消失、再試行（AUDIT-04） | F-13・14 |
| T3A-05 | TG | 復元の試験 | F-17、11 章 |
| T3A-06 | SG | E2-P01：ack がない時の停止の確認と遮断 | F-18・19 |
| T3A-07 | SG | E2-P05：DNS・接続・TLS が認可の前に始まらない | 8.5 |
| T3A-08 | SG | C1-P04：OS のレベルの強制 | 8.5 |
| T3A-09 | SG | C1 12.2 と C2 14.2 | 正本の試験の一覧 |
| T3A-10 | SG | 送信の関門の競合（失効と送信の開始の順序） | F-01・02・10 |
| T3A-11 | SG | AUDIT-04：Agent・Tool から管理用のメッセージを送れない、台帳を確かめられない時に Run が始まらない、管理用の通信の上限 | F-14・15・16 |
| T3A-12 | 両方 | LiveProviderAdapter の L1 が `ModelPort` の契約（3区分の結果、再試行しない）を FakeTransport で満たす | 4.3 |
| T3A-13 | SG | 偽の鍵が漏れない | F-20 |
| T3A-14 | 両方 | 既定のビルドに LiveProviderAdapter が入っていない（L2 の前）。ソケットを開く Transport が存在しない | 4.1 |

試験は 3A でも**ネットワークに接続しない**。T3A-06〜08 は評価の側の VM の中で、外へ出られない構成で行う（環境の作成は別の承認）。

## 14. オーナーの判断と外部の確認（未決）

| 項目 | 区分 | 内容 |
|---|---|---|
| D1 の補足の書き換え | オーナー | E 31.3 の文案。承認まで、より厳しい今の文言を守る |
| D5 | オーナー | Run ごとの承認と月額の上限（E 31.3 の文案） |
| I10 の書き換え | オーナー | L1 を 3A で許す（E 31.3 の文案） |
| A-P3 | EXT | 提供者の支出の上限 |
| A-P4 | EXT | 冪等性と課金（拒否・切断の課金） |
| A-P5 | オーナー | 照合の許容誤差（3B） |
| データの扱いの方針 | EXT | 提供者のデータの扱い |
| 予算の時間帯 | オーナー | E 39.1 |
| 管理用の通信の上限、月の境の余裕 | オーナー | PROVISIONAL の値の承認 |
| 鍵の保管の方式 | オーナー | 3B の L3 |
| 単調な時計 | EXT | `CLOCK_BOOTTIME` の性質の確認 |
| 条件付きの追記のできる外部の台帳 | EXT | E 34.3 |
| ネットワークのライブラリの振る舞い | EXT | E 35.5 |

## 15. 食い違いと欠けた情報

| # | 内容 | 必要な判断 |
|---|---|---|
| P-1 | E 3.1 の本文の「接続と TLS は関門の外で済ませておく」は 30.3・35.2 で取り下げ。3.1 の本文は直されていない | 正本は 35.2（E の 28 章の優先の規則に従う）。文書の注記の追加（オーナーの承認） |
| P-2 | `ModelPort` の結果は3区分。E 35.2 の `REQUEST_SENT_POSSIBLY` は内部の状態で、Port の結果に新しい区分を作らない | 4.3 の対応表の承認 |
| P-3 | 提供者の明示の拒否の課金（A-P4）が分からない | 確かめるまで保留として扱う案（4.3）の承認 |
| P-4 | `admit_synthetic` は合成のデータだけ。`live_smoke` の SAG の規則の型がまだない | C2 4 章と E 36 章からの型の設計（3A） |
| P-5 | `SealedRequest` の項目は正本にない（ROADMAP は「封をしたリクエスト」の名前だけ） | 8.1 の案の承認 |

## 16. 提案するファイルの境界（実装の時。今は作らない）

`src/agent_core/ports/egress.py`（Gateway と Transport の接続口）、`src/agent_core/egress/`（関門、封、Lease）、`src/agent_core/adapters/fake_transport.py`、`src/agent_core/spend/`（Spend Ledger の型と条件付きの追記の検査）、`src/agent_core/adapters/live_provider_l1.py`（L1。既定のビルドに含めない仕組みと一緒に）、`tests/phase3a/`。ネットワークのソケットを開くコードは 3A のファイルに置かない。
