# W33-E：Phase 3A の準備の提案（依存の順の作業の包み）

> 文書の状態：**DRAFT**（提案。承認なし、独立の審査なし）　作成：2026-12-03　根拠：オーナーの指示「Agent Core — W33」の W33-E
>
> **この文書は何も許可しない。** 実装、試作、環境の作成、API の呼び出し、鍵の扱い、ロードマップと Gate の変更のどれも許さない。Phase 3A は Phase 2 の完了（WP2-15 の Gate とオーナーの承認）の後に始まる。今の Phase 2 は 9/15 で、完了していない。
>
> この文書の作成のあいだ、**ネットワークに接続していない。API を呼んでいない。認証情報を扱っていない。実の費用は $0**。Phase 3A のコードは書いていない。提供者の仕様は推測して書かない（外部の確認＝EXT として残す）。

## 1. 読んだもの（選んで読んだ。全部ではない）

| 文書・コード | 版 | 使ったところ |
|---|---|---|
| `docs/design/phase-3/PHASE_3A_PREPARATION_SPEC.md`（W22、DRAFT） | 設計の参照 `39d929f`（このブランチにはない） | 2章の要件の追跡（3A-01〜16、TG、SG、OA）、3章の既存の部品、4〜8章の L1・承認・支出・不明・Egress、10章の失敗の行列、13章の試験、14章の未決、15章の食い違い、16章のファイルの境界 |
| `docs/design/phase-2/FORWARD_IMPLEMENTATION_PREPARATION.md`（W23、DRAFT） | `39d929f`（このブランチにはない） | 2.7 の Phase 3A の前提と実装の順序、3章の再利用の表 |
| `docs/design/phase-0/ROADMAP.md` | `39d929f`（このブランチの HEAD にもある） | 3A の行（$0）、機能の表（Model Adapter（Anthropic）は 3A で L1、構成のハッシュの固定は 3A の Technical Gate、Cost Engine は独立の台帳）、0.2 の 3A の要件 |
| `docs/decisions/OWNER_DECISIONS.md` | `39d929f` | D2：最初の実モデル評価は Anthropic Claude API（実施は 3B の接続の試験と 3C の性能の比較） |
| `docs/adr/0003-own-model-port.md` | `39d929f` | 状態は PROPOSED（独自の `ModelPort`） |
| `src/agent_core/` の接続口（下の 3 章） | このブランチの HEAD と `39d929f` の両方にあることを確かめた | 再利用の候補 |

E（設計 E）の本文は、W22 の仕様が引く章の番号を通してだけ使った。E 31 章の L1〜L4 の区分と「最初の実モデルの評価は Anthropic の Claude API」（E 31.1、D2）は W22 と D2 の記録で確かめた。

## 2. 実際の 3A の要件と、示された候補の包みの対応

正本の 3A の要件は W22 の2章（確定）にある。W33 の指示が示した8つの候補の包みは、**承認された作業の単位ではない**。下の表は、候補をどの要件に結び付けられるかを示す。

| 候補の包み | 結び付く 3A の要件 | 判定 |
|---|---|---|
| モデルの Adapter の接続口 | 3A-01（L1 だけ）、3A-10（Egress Gateway、封、送信の関門、Lease）、T3A-12・14 | 要件に直接ある |
| 模擬のモデルの提供者 | 3A-01（偽の通信の経路での試験）、T3A-12・14、失敗の行列 F-01〜22 | 要件に直接ある（FakeTransport と合成の codec） |
| モデルの振り分け（routing） | **どの要件にもない**。`src` と設計の文書にも振り分けの機能や名前はない | **承認されていない候補**。3A には入れないことを提案する（6.8） |
| Context の組み立て | ROADMAP の機能の表で 3A の欄は「—」。要件は 3A-03（要求の保護）と、封をした要求の `context_hash`・`rendering_hash` との結び付けだけ | 要件の一部だけ（結び付け）。Context の機能の追加は 3A の範囲ではない |
| 使用量と費用の記録 | 3A-04（Spend Ledger）、3A-14（ExactApproval と予約）、3A-15（月の境）、3A-16（管理用の通信）、T3A-01〜04 | 要件に直接ある |
| 承認と取り消し | 3A-05（SpendApproval と RunPlanBinding）、3A-06（古い権限・予算・承認の復活の防止）、T3A-10 | 要件に直接ある |
| 模擬の実行の生涯（lifecycle） | 3A-07（結果が分からない操作）、3A-08（復元の試験）、W22 の 4.2 の Attempt の状態、T3A-01・05 | 要件に直接ある |
| 評価との統合 | 3A-09（評価の対象の構成のハッシュの固定）、3A-13（評価の側の環境）、TG | 要件に直接ある。ただし Phase 2 の完了（WP2-15）に依る |

この表の外の 3A の要件：3A-02（SAG）、3A-11（Process Supervisor とファイアウォール）、3A-12（OS のレベルの隔離）。これらは上の候補のどれにも収まらない。6.9 に残りとして記す（この文書は設計しない）。

## 3. 再利用できる既存の部品（変えない）

| 部品 | 場所（`src/agent_core/`） | 使える包み |
|---|---|---|
| `ModelPort.complete`、3区分の結果（`NOT_SENT`・`FAILED_DEFINITE`・`UNKNOWN`）、Port の中で再試行しない | `ports/model.py`、`types/model_errors.py` | Adapter の接続口、実行の生涯 |
| `ModelRequest`（`request_hash`、`context_hash`、`rendering_hash`）、`Usage`（`UsageStatus` と `CostStatus` を分ける。未知を 0 にしない）、`ProviderKind`（今は `FAKE` だけ、実の提供者はオーナーの承認が要る） | `types/model.py` | Adapter、費用、Context の結び付け |
| `FakeModelProvider`・`FakeFaultKind`、`replay_model` | `adapters/fake_model.py`、`adapters/replay_model.py` | 模擬の提供者（障害の種類の土台） |
| `ReservationState`、`PriceTable`、`ModelCallEstimate`、`ReservationView`、`LedgerEntryView`、費用の規則 | `types/cost.py`、`cost/rules.py` | 使用量と費用（XTU の型。独立の台帳ではない） |
| `ExactApproval`、`OwnerApprovalChannel`、`check_approval`、台帳の MAC | `safety/approval.py` | 承認と取り消し |
| `PermitBody`・`Permit`・`Receipt`・`DispatchAuthorization`（`revocation_gen`）、`StopScope`・`RevokeAccess`・`RevokeApproval` | `types/safety.py`、`types/ledger.py` | 承認と取り消し、送信の関門 |
| `admit_synthetic`（合成のデータだけの SAG）、PDP | `safety/sag.py`、`safety/pdp.py` | 3A-02 の土台（6.9） |
| `execution_gate`、`state_machine`、`recovery`、`experiment_budget`、`agent_loop` | `runtime/` | 実行の生涯、復元の試験 |
| Context の組み立て（`assemble_context_inputs`、`bind_model_descriptor`）、`context/` の engine・圧縮・推定 | `runtime/context_assembly.py`、`context/` | Context の結び付け |
| 評価の型と検証器、事前登録済みの統計の engine | `types/evaluation.py`、`stats/engine.py` | 評価との統合（統計の結論は出さない） |

W24〜W29 の試作（`tests/prototypes/`）は**仮のもの**で受け入れられていない。形の参考として使える点だけを挙げる：W27 の構成の登録（構成の識別）と W29 の公表の契約（検査に落ちた結果から派生物を出さない）、W25・W29 の修正の予算の会計（自動の再試行をしない、適用と不適用を独立に数える）。これらを 3A の部品として取り込むことは提案しない。

## 4. 共通の約束（すべての包み）

- **$0**：ソケットを開かない。名前解決をしない。鍵を作らず読まない。`FakeTransport`（プロセスの中）と合成の codec だけを使う（W22 の 4.1）。
- **最初の実の提供者は Anthropic Claude API**（D2、E 31.1、ROADMAP の「Model Adapter（Anthropic）」）。3A では L1 だけで、Anthropic の要求と応答の書式（`ProviderCodec`）は **EXT** のまま書かない。試験の合成の codec は実の提供者の書式を真似しない。L2（接続の試験）は 3B。
- **自動の再試行をしない**。再試行は Runtime の新しい Attempt（新しい認可、予約、RunPlanBinding の中）。
- **結果が分からないものを成功や 0 にしない**（`UNKNOWN` は保留のまま。`Usage` と `CostStatus` を分ける）。
- 試作を作るときは（承認の後）、W24〜W29 と同じく `tests/prototypes/` の下に分けて置き、`src` を変えない案を第一にする。製品の実装は W22 の 16 章の境界（`ports/egress.py`、`egress/`、`adapters/fake_transport.py`、`spend/`、`adapters/live_provider_l1.py`、`tests/phase3a/`）で、別の承認。
- 既定のビルドに L1 の Adapter を入れない。ソケットを開く Transport を作らない（T3A-14）。

## 5. 依存の順（提案）

```
P0 試験の土台（失敗の行列の合成の fixture）
 ├─> P1 使用量と費用の記録（Spend Ledger、条件付きの追記、予約の段階）
 │     └─> P2 承認と取り消し（SpendApproval、RunPlanBinding、送信の関門の承認の確かめ、revocation_gen）
 │           └─> P3 Adapter の接続口（Egress の接続口、SealedRequest、送信の関門）
 │                 ├─> P4 模擬の提供者（FakeTransport、合成の codec）
 │                 │     └─> P5 模擬の実行の生涯（L1 の Adapter、Attempt の状態、不明、復元）
 │                 │           └─> P5b 費用の閉じ（管理用の通信、月の境）
 │                 └─> P6 Context の結び付け（P3 と並べられる）
 └────────────────────────────────> P7 評価との統合（Phase 2 の完了の後。構成のハッシュの固定、評価の側の環境）
 （P8 モデルの振り分け：3A に入れない）
```

FORWARD の 2.7 の順（試験 → Spend Ledger → 予約 → RunPlanBinding → 関門と封 → FakeTransport → L1 → 管理用の通信 → 月の境 → 復元 → VM の中の SG の試験）と同じ順である。違いは、Context の結び付け（P6）を独立の小さな包みとして分け、振り分け（P8）を外したことだけ。

## 6. 包みごとの提案

各項：再利用／分けた試作の範囲／接続口（案）／合成の試験／未決／製品の前の妨げ／必要な承認。

### 6.0 P0 試験の土台

- 再利用：W22 の 10 章の失敗の行列 F-01〜22、13 章の T3A-01〜14、`FakeFaultKind`。
- 試作の範囲：失敗の場面ごとの合成の入力と、**独立に導いた期待値**の表だけ（W29〜W33 の独立の期待値の作り方と同じ）。実装のコードは持たない。
- 接続口：なし（データと期待値だけ）。
- 合成の試験：期待値の表の自己の整合（状態の列が W22 の 4.2 の遷移に従う、費用の状態が 4.3 の表に従う）。
- 未決：P-2（`REQUEST_SENT_POSSIBLY` を Port の区分にしない）と P-3（提供者の拒否の課金）の扱いの承認。
- 妨げ：期待値は共通の誤りを避けるため、実装と別に作る必要がある（作り手が同じなら独立の証明にならない）。
- 承認：3A の開始の承認（Phase 2 の完了の後）。

### 6.1 P1 使用量と費用の記録

- 再利用：`types/cost.py`（`ReservationState`、`PriceTable`、`ModelCallEstimate`、`ReservationView`）、`cost/rules.py`、`experiment_budget`。
- 試作の範囲：プロセスの中の追記だけの台帳（条件付きの追記＝`seq` の一致、冪等性の鍵）、予約の段階（`ID_ALLOCATED` → `RESERVED` → 解放／保留／確定、E 38 章）。金額は合成の単位。
- 接続口（案）：`SpendLedgerPort.append(expected_seq, entry) -> Appended | Conflict`、`reserve(reservation_id, attempt_id, amount, cost_cap)`、`release`／`hold_unknown`／`settle`。
- 合成の試験：T3A-01（状態と台帳の対応）、T3A-02（ExactApproval と予約、F-22）、競合する追記、重複の追記、`UNKNOWN` の保留が 0 にならないこと。
- 未決：A-P5（照合の許容誤差、3B）、予算の時間帯（E 39.1）、PROVISIONAL の上限の値。
- 妨げ：条件付きの追記のできる外部の台帳（EXT、E 34.3）。プロセスの中の台帳は耐久性の証拠にならない。
- 承認：3A の開始の承認。D5（Run ごとの承認と月額の上限）の書き換えの承認。

### 6.2 P2 承認と取り消し

- 再利用：`ExactApproval`、`check_approval`、`OwnerApprovalChannel`、`Permit`・`Receipt`・`DispatchAuthorization`（`revocation_gen`）、`StopScope`・`RevokeAccess`・`RevokeApproval`、`recovery`。
- 試作の範囲：SpendApproval（W22 の 5.1 の形）と RunPlanBinding（5.2、`AVAILABLE|BOUND|CONSUMED|VOID`）の型、送信の関門の5つの確かめ（5.3）、復元の後の epoch の単調な前進（5.4）。
- 接続口（案）：`authorize_dispatch(permit, binding, approval, stop_scopes, now) -> DispatchAuthorization | AbortedBeforeDispatch`（純粋な関数）。
- 合成の試験：T3A-10（失効と送信の開始の順序、F-01・02・10）、期限の切れた承認、別の環境・サイトの拒否、1つの計画から2つの Run の拒否、復元の前の Permit の拒否。
- 未決：D5、承認の期限の余裕（`margin`）の値、単調な時計（EXT、`CLOCK_BOOTTIME`）。
- 妨げ：本物の承認の経路の認証と鍵の保管（3B の L3、オーナー）。合成の試作の承認は認証ではない。
- 承認：3A の開始の承認と D5。

### 6.3 P3 モデルの Adapter の接続口

- 再利用：`ModelPort`（3区分）、`ModelRequest` の hash、`types/model_errors.py`、ADR-0003（PROPOSED）。
- 試作の範囲：`EgressGateway.dispatch(sealed, authorization)` と `Transport` の接続口、`SealedRequest`（W22 の 8.1 の案）、送信の関門と Lease（8.2）。`ProviderCodec` は接続口の形だけで、実の提供者の codec は作らない。
- 接続口（案）：`ProviderCodec.encode(request) -> bytes`／`decode(bytes) -> ModelResponse`（EXT に依る部分は空けておく）、`Transport.send(sealed) -> TransportEvent` の列。
- 合成の試験：T3A-12（L1 が `ModelPort` の契約を満たす）、T3A-14（既定のビルドに L1 がない、ソケットを開く Transport がない：import の境界の検査）、封の hash が `request_hash` と結び付くこと。
- 未決：P-5（`SealedRequest` の項目は正本にない）、ADR-0003 の承認、`ProviderKind` に実の提供者を加える判断（オーナー）。
- 妨げ：Anthropic の書式と課金の振る舞い（EXT、A-P3・A-P4）、データの扱いの方針（EXT）、ネットワークのライブラリの振る舞い（EXT、E 35.5）。
- 承認：3A の開始の承認、I10 の書き換え（L1 を 3A で許す）。

### 6.4 P4 模擬のモデルの提供者

- 再利用：`FakeModelProvider`・`FakeFaultKind`（送信前の失敗、拒否、途中の切断、結果不明、不正な応答）、`replay_model`。
- 試作の範囲：プロセスの中の `FakeTransport`（W22 の状態 6・7 の出来事を台本どおりに出す）と、実の書式を真似しない合成の codec。
- 接続口（案）：`FakeTransport(script: tuple[TransportEvent, ...])`。台本の外の呼び出しは失敗にする。
- 合成の試験：F-01〜09 の各障害が 4.3 の表の Port の結果と費用の状態になること、T3A-13（偽の鍵が記録や例外に漏れない）。
- 未決：なし（合成だけ）。ただし台本が実の提供者に似ているとは主張しない。
- 妨げ：模擬は実の提供者の振る舞いの証拠ではない（3B の L2 で初めて確かめる）。
- 承認：3A の開始の承認。

### 6.5 P5 模擬の実行の生涯（と P5b 費用の閉じ）

- 再利用：`runtime/state_machine.py`、`recovery.py`、`execution_gate.py`、P1〜P4。
- 試作の範囲：W22 の 4.2 の Attempt の状態（`CONTENT_FIXED` から `COMPLETED`／`FAILED_DEFINITE`／`OUTCOME_UNKNOWN`／`ABORTED_BEFORE_DISPATCH`）を FakeTransport の上で通す L1。P5b は管理用の通信（6.6、AUDIT-04）と月の境（6.5、AUDIT-02）。
- 接続口（案）：`LiveProviderAdapterL1(codec, gateway, ledger) : ModelPort`（既定のビルドの外）。
- 合成の試験：T3A-01（全経路）、T3A-03（月の境、F-11・12）、T3A-04（条件付きの追記、冪等性、応答の消失、再試行、F-13・14）、T3A-05（復元、F-17）、不明の後に自動で送り直さないこと。
- 未決：P-1（E 3.1 の本文の注記）、P-3、管理用の通信の上限と月の境の余裕（PROVISIONAL）、予算の時間帯。
- 妨げ：耐久性のある Journal と外部の台帳（EXT）。プロセスの中の模擬は、停電やプロセスの死の後の振る舞いの証拠にならない。
- 承認：3A の開始の承認、上の PROVISIONAL の値の承認。

### 6.6 P6 Context の結び付け

- 再利用：`assemble_context_inputs`、`bind_model_descriptor`、`context/` の engine・推定、`ModelRequest` の `context_hash`・`rendering_hash`。
- 試作の範囲：組み立てた Context の hash が `SealedRequest` と予約の見積もりに結び付き、封の後の変更が拒まれることだけ。Context の機能（圧縮、取り直しなど）は増やさない（ROADMAP の 3A の欄は「—」）。
- 接続口（案）：`seal(request, context_result) -> SealedRequest`（P3 の接続口の一部）。
- 合成の試験：封の後の Context の差し替えの拒否、見積もりと `rendering_hash` の一致、ProtectedFact が封の中で変わらないこと。
- 未決：3A-03 の要求と応答の保護の詳細（C2 4.3・5 章、W22 の 9 章は案）。
- 妨げ：実の提供者の token の数え方（EXT）。推定は合成の規則のまま。
- 承認：3A の開始の承認。

### 6.7 P7 評価との統合

- 再利用：WP2-13 の ConfigRegistry の記録（構成の識別）、`types/evaluation.py`、`stats/engine.py`（事前登録済み）、W17 の準備の雛形（評価の側の環境）。
- 試作の範囲：構成のハッシュを固定する手順の書き出しと、固定した値を変えると評価の記録が拒まれることの合成の試験。評価の側の環境（別のホストか VM、3A-13）は作らない。
- 接続口（案）：`freeze_evaluated_config(registry, config_id) -> config_hash`（記録だけ）。
- 合成の試験：固定の後の構成の変更の検出。T3A-06〜08（E2-P01、E2-P05、C1-P04）は**評価の側の VM の中**でだけ行う（W22 の 13 章）ので、ここでは作らない。
- 未決：評価の側の環境の承認、Phase 2 の Gate の結果、統計の結論の扱い（今は `NOT_DRAWN`。3A でも結論を出さない）。
- 妨げ：**Phase 2 の完了**（WP2-15 の Gate とオーナーの承認）。W24〜W29 は仮のもので、WP2-15 の統合はまだ受け入れられていない。SG-1 は未合格、E-6 は未受入。
- 承認：Phase 2 の完了の承認、評価の側の環境の承認、3A の Technical Gate。

### 6.8 P8 モデルの振り分け（提案：3A に入れない）

- 振り分けは正本の 3A の要件にない。`src` と設計の文書にも振り分けの機能・名前はない。3A は L1 だけで、最初の実の提供者は Anthropic Claude API の1つである（D2）。
- 3A で振り分けを作ると、提供者や model の選択が実行の時に変わり、SpendApproval の `model_ids`、RunPlanBinding、構成のハッシュの固定（3A-09）と衝突しうる。
- 提案：作らない。必要になったときは、オーナーの要件の追加（ロードマップの変更）として別に判断する。この文書はロードマップを変えない。

### 6.9 候補の外の 3A の要件（この文書は設計しない）

| 要件 | 状態 |
|---|---|
| 3A-02 SAG（`live_smoke` の SAG の規則の型、P-4） | `admit_synthetic` は合成だけ。型の設計は 3A |
| 3A-11 Process Supervisor とファイアウォール | OS の手段は EXT |
| 3A-12 OS のレベルの隔離（rootless の Docker） | C1-P04。T3A-08 は評価の側の VM の中 |
| 鍵の保管（8.3） | 方式はオーナー（3B の L3） |

## 7. 費用と範囲の確かめ

| 項目 | この提案の中 |
|---|---|
| 実の API の呼び出し | なし（どの包みも FakeTransport と合成の codec だけ） |
| 有料の利用 | $0（3A は $0：ROADMAP の 3A の行、3A-01） |
| 実の鍵・認証情報 | なし（偽の鍵の漏れの試験だけ、T3A-13） |
| Phase 3A のコード | 書いていない |
| ロードマップと Gate | 変えていない。どの Gate も合格としていない |
| 最初の実の提供者 | Anthropic Claude API のまま（D2、E 31.1） |

## 8. オーナーの判断と外部の確認（W22 の 14 章から。どれも未決）

D1 の補足の書き換え、D5、I10 の書き換え（オーナー）。A-P3（提供者の支出の上限）、A-P4（冪等性と課金）、データの扱いの方針（EXT）。A-P5（照合の許容誤差）、予算の時間帯、管理用の通信の上限と月の境の余裕、鍵の保管の方式（オーナー）。単調な時計、条件付きの追記のできる外部の台帳、ネットワークのライブラリの振る舞い（EXT）。食い違い P-1〜P-5 の承認。ADR-0003（PROPOSED）。加えて、この文書が出した判断：候補の包みを作業の単位として認めるか、振り分け（P8）を 3A から外すか、試作を `tests/prototypes/` に分けて置くか。

## 9. 限界

- この文書は設計の評価だけで、試作もしていない。接続口の案は W22 の案の言い直しで、承認されていない。
- 読んだのは選んだ部分だけ。E・C1・C2 の本文の全体は読み直していない。
- Phase 2 は 9/15 で、3A の前提（Phase 2 の完了）は満たされていない。W24〜W29 は仮のもの。E-5 は既存の範囲で受け入れ済み、E-6 は未受入、SG-1 は未合格。
- 独立の審査を受けていない。
