# W35-E：Phase 3A の P0 の準備（合成の場面と独立に導いた期待値）

> 文書の状態：**DRAFT**（開発者の記録。承認なし、独立の審査なし）　作成：2026-12-04　根拠：オーナーの指示「Agent Core — W35」の W35-E（隔離した P0 の準備だけ）
>
> **正式な Phase 3A の開始ではない。** この指示が許したのは隔離した P0 の準備だけ。Phase 3A は Phase 2 の完了（WP2-15 の Gate とオーナーの承認）の後に始まる。今の Phase 2 は 9/15 で、完了していない。
>
> この作業のあいだ、**モデルを実行していない。Runtime、Spend Ledger、Approval Manager、Transport、Adapter を実装していない。製品の source を変えていない。ネットワークにもソケットにも接続していない。認証情報を扱っていない。API を呼んでいない。実の費用は $0**。基盤も作っていない。最初に予定する実の提供者は Anthropic Claude API のまま（OWNER_DECISIONS の D2）。Model Router は 3A の範囲の外のまま。**オーナーの未決の判断はどれも決めていない**。提供者の振る舞いと承認された金額の閾値は作らない。

## 1. 置いたもの

| file | 中身 |
|---|---|
| `tests/prototypes/phase3a_p0/w35_p0_scenarios.json` | 30 の合成の場面と期待値の表（データだけ）。W37 で 32 に（10 章） |
| `tests/prototypes/phase3a_p0/test_w35_phase3a_p0_expected_values.py` | 表の構造の整合の検査だけ（実装を実行しない。実装はない） |

- **独立に取り除ける**：この directory を消せば P0 はなくなる。W24〜W29 のどの module もこの directory を import しない（試験 `test_p0_is_data_and_is_imported_by_nothing_in_w24_to_w29` が確かめる）。
- 検査の file が import する製品の名は、値を比べるための5つの enum（`AttemptState`、`ReservationState`、`UsageStatus`、`CostStatus`、`ModelCallOutcome`）だけ。関数は呼ばない。network・process の module は import しない（試験が import の一覧を固定）。

## 2. 読んだもの（参照 `39d929f7906b9afecfac653718cd5003ff2886f4`）

| 文書・code | 使ったところ |
|---|---|
| `docs/design/phase-3/PHASE_3A_PREPARATION_SPEC.md`（W22） | 2 章 3A-01〜16、4.2・4.3、5〜7 章、10 章 F-01〜22、11 章、13 章 T3A-01〜14、14 章（未決）、15 章 P-1〜P-5 |
| `docs/design/phase-0/E_INTEGRATION.md`（E） | 3.1、3.4、4.1、4.2、30.3、34、35.2、38、39、41、E.Z 不変の条件 |
| `docs/design/phase-2/FORWARD_IMPLEMENTATION_PREPARATION.md` | 2.7（3A の順序と前提）、5（未決のまとめ） |
| `docs/design/phase-0/ROADMAP.md`、`docs/decisions/OWNER_DECISIONS.md` | 3A の位置付け、D1（$0）、D2（Anthropic Claude API が最初） |
| `W33_PHASE_3A_PREPARATION_PROPOSAL.md` | 6.0 P0 の範囲（失敗の場面ごとの合成の入力と独立の期待値の表だけ） |
| `src/agent_core/types/{records,cost,model,model_errors}.py`、`adapters/fake_model.py`（読むだけ） | 状態と結果の語彙、型の契約（NOT_SENT は使用量 FINAL と既知の 0 の費用、FAILED_DEFINITE は費用 UNKNOWN） |

## 3. 区分（どの期待値にも付ける）

| 区分 | 意味 | 表の略 |
|---|---|---|
| `APPROVED` | 正本（ROADMAP・E）の要件。W22 が「確定」と記すもの | 確 |
| `EXISTING_TYPE` | `src/agent_core` の既存の型の振る舞い（読むだけ）。3A の承認ではない | 型 |
| `PROPOSED` | W22・W33 の「案」。承認が要る | 案 |
| `SYNTHETIC` | この fixture だけの合成の期待値 | 合 |
| `UNDECIDED` | オーナーの判断・外部の確認・埋まっていない欠け（GAP）に依る。値は `UNDECIDED` | 未決 |
| `NOT_APPLICABLE` | その場面にその欄がない | — |

金額はすべて合成の XTU（予約 100、`cost_cap` 120、上限の見積もり 100 など）。承認された金額の閾値ではない。時刻は記号（`T`、境 `B`）。

## 4. 場面の一覧（期待値）

各場面は、要件の参照、前提、入力の fixture、Attempt の経路、期待の Attempt の状態・Port の結果・予約の状態・hold・usage・cost・Run への影響、許す次の操作、自動で禁じるもの、未決の判断を持つ（JSON が正本。この表はその写し）。

| ID | 場面 | F | T3A | Attempt | Port | 予約 | hold | usage | cost | Run | 許す次の操作 | 自動で禁じるもの | 未決 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P0-01 **（W39 で訂正：11 章）** | Approval revoked: revocation_gen advanced before the dispatch gate | F-01 | T3A-01・T3A-10 | ABORTED_BEFORE_DISPATCH（確） | NOT_SENT（案） | RELEASED（確） | 0（確） | FINAL（型） | FINAL（型） | CONTINUES（確） | NEW_ATTEMPT_WITH_NEW_AUTHORIZATION | AUTOMATIC_RETRY、REUSE_PERMIT_OR_RECEIPT | P-2 |
| P0-02 **（W39 で訂正：11 章）** | Emergency stop (StopScope) found inside the dispatch gate | F-02 | T3A-01・T3A-10 | ABORTED_BEFORE_DISPATCH（確） | NOT_SENT（案） | RELEASED（確） | 0（確） | FINAL（型） | FINAL（型） | CONTINUES（確） | NEW_ATTEMPT_WITH_NEW_AUTHORIZATION | AUTOMATIC_RETRY、REUSE_PERMIT_OR_RECEIPT | P-2 |
| P0-03 **（W39 で訂正：11 章）** | Approval expiry earlier than now + call_timeout + margin | F-03 | T3A-01 | ABORTED_BEFORE_DISPATCH（確） | NOT_SENT（案） | RELEASED（確） | 0（確） | FINAL（型） | FINAL（型） | CONTINUES（確） | NEW_ATTEMPT_WITH_NEW_AUTHORIZATION | AUTOMATIC_RETRY、REUSE_PERMIT_OR_RECEIPT | P-2、D5、GAP-APPROVAL-MARGIN |
| P0-04 | RunPlanBinding names another run_id / is VOID / another environment | F-04 | T3A-01 | — | — | — | — | — | — | RUN_NOT_STARTED（確） | FIX_BINDING_BY_OWNER_PROCESS | START_RUN、ALLOCATE | — |
| P0-05 | Reservation activation fails (amount above cost_cap) | — | T3A-02 | ABORTED_BEFORE_DISPATCH（確） | NOT_SENT（案） | ID_ALLOCATED（確） | 0（確） | FINAL（型） | FINAL（型） | **未決** | NEW_ATTEMPT_WITH_NEW_AUTHORIZATION | SECOND_RESERVE、AUTOMATIC_RETRY | GAP-FAILED-ACTIVATION-DISPOSITION |
| P0-06 | Second RESERVED on the same reservation_id | F-22 | T3A-02 | BUDGET_RESERVED（確） | — | RESERVED（確） | 100（合） | — | — | REFUSED_OPERATION（確） | CONTINUE_EXISTING_ATTEMPT | SECOND_RESERVE | — |
| P0-07 | Reuse of a VOID reservation_id | F-22 | T3A-02 | — | — | VOID（確） | 0（案） | — | — | REFUSED_OPERATION（確） | ALLOCATE_NEW_RESERVATION_ID | REUSE_RESERVATION_ID | GAP-ID-EXPIRY |
| P0-08 **（W39 で訂正：11 章）** | Sealed request digest differs from the bytes to send | F-10 | T3A-10 | ABORTED_BEFORE_DISPATCH（確） | NOT_SENT（案） | RELEASED（確） | 0（確） | FINAL（型） | FINAL（型） | CONTINUES（案） | NEW_ATTEMPT_WITH_NEW_AUTHORIZATION | AUTOMATIC_RETRY、REUSE_PERMIT_OR_RECEIPT | P-2、P-5 |
| P0-09 **（W37 で訂正：予約と hold は未決。10 章。W39 で訂正：11 章）** | Name resolution / connect failure before any byte is passed (definitely not sent) | F-05 | T3A-01 | FAILED_DEFINITE（確） | **未決** | RELEASED（確） | 0（確） | FINAL（型） | **未決** | CONTINUES（確） | NEW_ATTEMPT_WITH_NEW_AUTHORIZATION | AUTOMATIC_RETRY、REUSE_PERMIT_OR_RECEIPT | P-2 |
| P0-10 | Revocation received during sending, after REQUEST_SENT_POSSIBLY | — | T3A-10 | OUTCOME_UNKNOWN（確） | UNKNOWN（案） | UNKNOWN（確） | 100（確） | UNKNOWN（案） | UNKNOWN（確） | RECONCILIATION_REQUIRED（確） | RECONCILE | AUTOMATIC_RETRY、RELEASE_HOLD、MARK_SUCCESS、MARK_FAILURE | A-P4、GAP-NEW-ATTEMPT-AFTER-UNKNOWN |
| P0-11 | Disconnect after at least one byte was sent | F-06 | T3A-01 | OUTCOME_UNKNOWN（確） | UNKNOWN（案） | UNKNOWN（確） | 100（確） | UNKNOWN（案） | UNKNOWN（確） | RECONCILIATION_REQUIRED（確） | RECONCILE | AUTOMATIC_RETRY、RELEASE_HOLD、MARK_SUCCESS、MARK_FAILURE | A-P4、GAP-NEW-ATTEMPT-AFTER-UNKNOWN |
| P0-12 | Streaming interrupted after input tokens are known | F-07 | T3A-01 | OUTCOME_UNKNOWN（確） | UNKNOWN（案） | UNKNOWN（確） | 100（確） | PARTIAL（確） | UNKNOWN（確） | RECONCILIATION_REQUIRED（確） | RECONCILE | AUTOMATIC_RETRY、RELEASE_HOLD、MARK_SUCCESS、MARK_FAILURE | A-P4、GAP-NEW-ATTEMPT-AFTER-UNKNOWN |
| P0-13 | PEP stops before the DISPATCH_STARTED notice | F-09 | T3A-01 | OUTCOME_UNKNOWN（確） | UNKNOWN（案） | UNKNOWN（確） | 100（確） | UNKNOWN（案） | UNKNOWN（確） | RECONCILIATION_REQUIRED（確） | RECONCILE | AUTOMATIC_RETRY、RELEASE_HOLD、MARK_SUCCESS、MARK_FAILURE | A-P4、GAP-NEW-ATTEMPT-AFTER-UNKNOWN |
| P0-14 | Response received with an invalid shape | F-08 | T3A-01・T3A-12 | **未決** | UNKNOWN（型） | UNKNOWN（案） | 100（案） | UNKNOWN（案） | UNKNOWN（型） | RECONCILIATION_REQUIRED（案） | RECONCILE | AUTOMATIC_RETRY、RELEASE_HOLD、MARK_SUCCESS | P-2、A-P4 |
| P0-15 | Explicit provider refusal, certainly unprocessed | — | T3A-12 | **未決** | FAILED_DEFINITE（案） | UNKNOWN（案） | 100（案） | FINAL（型） | UNKNOWN（型） | **未決** | RECONCILE | AUTOMATIC_RETRY、RELEASE_HOLD | A-P4、P-3、P-2 |
| P0-16 **（W39 で訂正：11 章）** | Successful synthetic completion | — | T3A-01 | COMPLETED（確） | RESPONSE（案） | USAGE_REPORTED（確） | **未決** | FINAL（合） | UNKNOWN（案） | CONTINUES（合） | RECONCILE | RELEASE_HOLD | A-P4、A-P5 |
| P0-17 **（W39 で訂正：11 章）** | Duplicate CHARGE with the same charge_id | — | T3A-04 | — | — | — | — | — | UNKNOWN（確） | CONTINUES（確） | RECONCILE | APPLY_TWICE | — |
| P0-18 **（W39 で訂正：11 章）** | Duplicate RELEASE and release beyond the unused remainder | — | T3A-04 | — | — | — | — | — | UNKNOWN（確） | REFUSED_OPERATION（確） | RECONCILE | APPLY_TWICE、RELEASE_BEYOND_REMAINDER | — |
| P0-19 | Conditional append conflict on ALLOCATE | F-13 | T3A-04 | — | — | — | — | — | — | RUN_NOT_STARTED（確） | REREAD_LEDGER | START_RUN、ALLOCATE | — |
| P0-20 **（W39 で訂正：11 章）** | Ledger response lost; reread finds the record | F-14 | T3A-04・T3A-11 | — | — | — | — | — | — | CONTINUES（確） | CONTINUE_EXISTING_ATTEMPT | START_RUN_UNCONFIRMED、NEW_IDEMPOTENCY_KEY | EXTERNAL-LEDGER |
| P0-21 **（W39 で訂正：11 章）** | Ledger response lost; reread finds no record | F-14 | T3A-04・T3A-11 | — | — | — | — | — | — | CONTINUES（確） | REWRITE_SAME_IDEMPOTENCY_KEY | START_RUN_UNCONFIRMED、NEW_IDEMPOTENCY_KEY | EXTERNAL-LEDGER |
| P0-22 | Ledger response lost; reread impossible | F-14 | T3A-04・T3A-11 | — | — | — | — | — | — | RUN_NOT_STARTED（確） | — | START_RUN_UNCONFIRMED、NEW_IDEMPOTENCY_KEY | EXTERNAL-LEDGER |
| P0-23 | Recovery finds an ALLOCATE with a partial Journal and an unresolved cost | F-17 | T3A-05 | — | — | — | 100（確） | — | UNKNOWN（確） | RECOVERING（確） | RECONCILE | RELEASE_HOLD、REUSE_PERMIT_OR_RECEIPT、REUSE_RUN_PLAN、AUTOMATIC_RETRY | EXTERNAL-LEDGER、A-P5 |
| P0-24 | Month boundary condition not met | F-11 | T3A-03 | — | — | — | — | — | — | PAUSED_BUDGET（確） | CONTINUE_IN_NEW_RUN_NEXT_MONTH | START_CALL | BUDGET-TZ、ADMIN-LIMITS-AND-MONTH-MARGIN |
| P0-25 | A call crosses the month boundary | F-12 | T3A-03 | **未決** | **未決** | **未決** | 100（確） | **未決** | UNKNOWN（確） | RECONCILIATION_REQUIRED（案） | RECONCILE | AUTOMATIC_RETRY、RELEASE_HOLD | BUDGET-TZ、A-P4 |
| P0-26 | Continuing into the next month | — | T3A-03 | — | — | — | — | — | — | RUN_NOT_STARTED（確） | CONTINUE_IN_NEW_RUN_NEXT_MONTH | RESET_TASK_CAP、CONTINUE_SAME_RUN | BUDGET-TZ |
| P0-27 | ALLOCATE requested while stopped | — | T3A-11 | — | — | — | — | — | — | REFUSED_OPERATION（確） | LEDGER_READ、SAFE_SIDE_RECORD | ALLOCATE | — |
| P0-28 | Administrative traffic over its limit | F-16 | T3A-11 | — | — | — | — | — | — | REFUSED_OPERATION（確） | — | EXCEED_ADMIN_LIMIT | ADMIN-LIMITS-AND-MONTH-MARGIN |
| P0-29 | Administrative message from an Agent or Tool path | F-15 | T3A-11 | — | — | — | — | — | — | REFUSED_OPERATION（確） | — | ADMIN_FROM_AGENT | — |
| P0-30 | Send Lease expiry alone | F-18 | T3A-06 | — | — | — | — | — | — | REFUSED_OPERATION（確） | — | MARK_REVOCATION_ENFORCED、START_CALL | — |

区分：（確）APPROVED、（型）EXISTING_TYPE、（案）PROPOSED、（合）SYNTHETIC。**未決**は UNDECIDED。— は NOT_APPLICABLE。

### 4.1 帳簿の合成の計算（E 34.2）

`月の使用額 = Σ actual_confirmed + Σ pending_unknown + Σ 解放していない残り`、残り `= amount_max − actual − pending − released`。

| 場面 | amount_max | actual | pending | released | 残り | 月の使用額 |
|---|---|---|---|---|---|---|
| P0-17（同じ charge_id の2回目は当てはめない） | 100 | 30 | 10 | 0 | 60 | 100 |
| P0-18 前 | 100 | 30 | 10 | 0 | 60 | 100 |
| P0-18 後（r-1 の 60 を1回だけ。r-2 の 1 は残り 0 を超えるので拒否） | 100 | 30 | 10 | 60 | 0 | 40 |
| P0-23（復元の後、照合まで全額を使い切ったものとして数える：E 34.6） | 100 | 0 | 10 | 0 | 90 | 100 |

## 5. 見つけた食い違いと欠け（決めていない）

| # | 内容 | 扱い |
|---|---|---|
| OBS-1 | 送る前の接続の失敗の Port の結果：W22 4.3（案）は `ModelDefiniteFailureError`（FAILED_DEFINITE）。既存の `ModelNotSentError` の説明（「接続が拒否された」）と `FakeFaultKind.FAILED_BEFORE_SEND` は NOT_SENT。費用の状態も分かれる（NOT_SENT は既知の 0、FAILED_DEFINITE は UNKNOWN） | P0-09 の Port と cost を **未決**（P-2 の承認に依る）。Attempt の状態 FAILED_DEFINITE（E 35.2）と予約の解放（W22 7 の確定）は決まっている（**W37 で訂正：予約の解放は E 4.1 で BillingScheme に依る条件付き。10 章**） |
| OBS-2 | 提供者の明示の拒否の Attempt の状態：E 35.2 では REQUEST_SENT_POSSIBLY の後の失敗は OUTCOME_UNKNOWN、E 4.1 は FAILED_DEFINITE を BillingScheme で分ける | P0-15 の Attempt の状態を **未決**（P-3、A-P4）。予約の保留は W22 4.3 の案 |
| OBS-3 | 受け取った応答の形が不正な時の Attempt の状態を E 3.1 は分類しない | P0-14 を **未決**（候補は W22 4.3 の OUTCOME_UNKNOWN） |
| GAP-APPROVAL-MARGIN | W22 5.3 の承認の期限の検査の margin に値の案がない | P0-03 は margin に依らない入力にした |
| GAP-FAILED-ACTIVATION-DISPOSITION | 予約の有効化に失敗した後の Run と ID の扱いを E 38 は書かない | P0-05 の Run を **未決** |
| GAP-ID-EXPIRY | 承認されない `ID_ALLOCATED` の期限の長さが E 38.3 にない | P0-07 の入力に未決として置いた |
| GAP-NEW-ATTEMPT-AFTER-UNKNOWN | 未解決の OUTCOME_UNKNOWN の後に新しい Attempt をいつ許すか書かれていない | 不明の場面は照合だけを許す次の操作とした（自動の再試行は E 30.3 で禁止） |

GAP は W22 14 章の未決の一覧にない欠けで、オーナーの判断の項目を新しく作ったのではない。判断が要るかどうかもオーナーに委ねる。

## 6. 未決のオーナーの判断と外部の確認（W22 14・15 章。どれも決めていない）

| 項目 | 区分 | 関わる場面 |
|---|---|---|
| D1 の補足、D5、I10 | オーナー | P0-03（D5） |
| A-P3 | EXT | — |
| A-P4（拒否・切断の課金と冪等性） | EXT | P0-10〜16、25 |
| A-P5（照合の許容誤差） | オーナー | P0-16、23 |
| データの扱い、単調な時計、ネットワークのライブラリ | EXT | — |
| 予算の時間帯 | オーナー | P0-24〜26 |
| 管理用の通信の上限と月の境の余裕（PROVISIONAL） | オーナー | P0-24、28 |
| 鍵の保管 | オーナー | — |
| 条件付きの追記のできる外部の台帳 | EXT | P0-20〜23 |
| P-2（4.3 の対応表）、P-3（拒否の課金）、P-5（SealedRequest） | 食い違い | P0-01〜03・08・09・14・15（P-2）、P0-15（P-3）、P0-08（P-5） |

## 7. 構造の整合の検査（データだけ）

`test_w35_phase3a_p0_expected_values.py`（249 件、UID 0 と UID 1000 で通過）は次だけを確かめる。規則は E から検査の file の中に独立に書き、JSON から読まない。

- 表が DRAFT で、承認・正式な 3A・全部の網羅を主張しない。$0、Anthropic Claude API、Model Router の範囲外、未決を決めないことを記す。
- 語彙が既存の enum と値で一致する。F-01〜22、T3A-01〜14、3A-01〜16 の一覧が W22 と同じ。場面の ID が一意で順。
- 各場面が指示の求める部分をすべて持ち、参照が一覧の中にある。
- 各期待値が区分と出所を持つ。`UNDECIDED` の値と区分は一致し、未決の判断を名指す。
- Attempt の経路が E 3.1 の順に従う（中止は DISPATCH_STARTED の前から、COMPLETED・FAILED_DEFINITE は DISPATCH_STARTED の後、OUTCOME_UNKNOWN は E 3.4 により PERMIT_CONSUMED から）。
- Attempt と予約の状態が E 4.1・38 の対応に合い、RELEASED・ID_ALLOCATED・VOID の hold は 0、UNKNOWN の hold は上限の見積もり。
- Port の結果と usage・cost が既存の型の契約に合う。不明の結果は自動の再試行と保留の解放を禁じ、cost を FINAL にしない。
- 帳簿の行が E 34.2 の計算に合い、手で計算した値（100、40 など）と一致する。
- 網羅の記述が行から導いたものと一致し、参照していない F がある。

**データの変異の確認**（開発者が実行）：8 の変異（不明の予約を RELEASED に、自動の再試行の禁止を外す、未決の Port を決める、帳簿の値を変える、不明の cost を FINAL に、経路の順を乱す、網羅を主張する、中止の hold を 100 に）をそれぞれ JSON に入れ、検査を流し、元に戻して sha256 を確かめた。**8/8 を検出**。作る途中で、境をまたぐ呼び出し（P0-25）に自動の再試行の禁止が欠けていたのを検査が見つけ、データを直した。

## 8. 網羅しないこと

- 参照した F：F-01〜18、F-22。**参照していない F：F-19（休止から戻った PEP）、F-20（偽の鍵の漏れ）、F-21（照合の説明のつかない差額）**。
- 触れた T3A：01〜06、10〜12。**触れていない T3A：07、08、09、13、14**（07〜09 は評価の側の VM の中だけ、13・14 は実装の性質）。
- 参照することは網羅することではない。代表の合成の行だけで、要件の網羅を主張しない。

## 9. しないこと

- 実装、Runtime、Spend Ledger、Approval Manager、Transport、Adapter、ネットワーク、認証情報、API の呼び出し、有料の利用、基盤、未決の判断の決定、正式な Phase 3A の開始、ロードマップと Gate の変更。

## 10. W37 の訂正（W36-04。2026-12-04 追記）

上の 1〜9 章の値（W35 の時点）は書き換えず、訂正した行に印を付けた。詳細と証拠は `docs/reviews/W37_W36_PUBLICATION_AND_P0_CORRECTIONS.md` の 7 章。

| 項目 | W35 | W37 |
|---|---|---|
| 期待の欄 | 7（Attempt、Port、予約、hold、使用量、費用、Run） | 8（**課金の可能性**を Port の次に加えた：`NOT_BILLABLE`・`MAY_BE_BILLED`・UNDECIDED・NOT_APPLICABLE） |
| P0-09 の予約・hold | `RELEASED`・0（APPROVED） | **UNDECIDED**。E 4.1 は BillingScheme が「課金されうる」とする時は `UNKNOWN`（上限の保留）。承認された BillingScheme は無い。保留の解放を禁止に加えた。判断に A-P4 と GAP-FAILED-DEFINITE-BILLING を加えた |
| P0-31（新） | — | P0-09 を合成の BillingScheme（課金されない）の下で：`RELEASED`・0（SYNTHETIC） |
| P0-32（新） | — | P0-09 を合成の BillingScheme（課金されうる）の下で：`UNKNOWN`・100（SYNTHETIC）、費用 UNKNOWN、次は `RECONCILE` だけ、Run は UNDECIDED |
| P0-05 | 次に許すもの `NEW_ATTEMPT_WITH_NEW_AUTHORIZATION`、判断は GAP-FAILED-ACTIVATION-DISPOSITION | 4つの問い（有効化の失敗・予約の扱い・ID の生涯・別の Attempt の認可）を分けた。次に許すもの `NEW_ATTEMPT_NEW_RESERVATION_ID_NEW_APPROVAL`（E 38.3）、`REUSE_RESERVATION_ID` を禁止に、GAP-ID-EXPIRY を判断に加えた |
| 場面の数 | 30 | 32（番号は変えない） |
| 構造の検査 | 249 件 | 331 件（構造の検査だけで、実装の振る舞いの試験ではない） |
| 網羅 | F 19/22、T 9/14 | 同じ（主張しない） |

合成の BillingScheme は試験の条件であり、承認された課金の方針ではない（notice に加えた）。全ての OBS と GAP は残り、GAP-FAILED-DEFINITE-BILLING を加えた。P1 の準備は `W37_PHASE_3A_P1_READINESS.md`（DRAFT、文書だけ）。

## 11. W39 の訂正（W38-04、W38-05。2026-12-04 追記）

上の 1〜10 章の値は書き換えず、訂正した行に印を付けた。詳細と証拠は `docs/reviews/W39_W38_IMMUTABLE_PUBLICATION_AND_P0_CORRECTIONS.md` の 9 章。

**分けたもの。** Attempt の結果（`attempt_state`）、Run の状態（`run_effect`）、台帳への効果（`ledger_effect`、新）、実行の認可（`execution_authorization`、新）を別の欄にした。期待の欄は 8 から 10 になった。

- 将来の Attempt を作れること（W22 7「新しい Attempt なら可」）は、認可ではなく、Run の状態も決めない。新しい Attempt は、それ自身の承認・予約・Permit・送信の関門を通る（W22 4.2・4.3）。
- 重複した台帳の操作が効果を持たないこと（E 34.1）は台帳への効果であり、Run の状態ではない。
- 読み直して記録が見つかること（E 34.5「続けてよい」）は、Run の開始の手順のうち台帳の段階が満たされたことだけを意味する。RunPlanBinding（E 30.2）、月の境（E 39）、停止（E 3.4）の条件は残り、Attempt の認可と送信の許可は別の段階である。
- 記録がないことは、条件付きの追記の成功ではない。同じ `alloc_id` での書き直し（台帳の再試行）は、モデルへの要求の認可ではない。不明の結果の後の自動の再試行の禁止（E 30.3）は変えない。

| 行 | W35・W37 | W39 |
|---|---|---|
| P0-01・03・08・09・31 の Run | `CONTINUES`（P0-08 は案、他は確定） | **UNDECIDED**（GAP-RUN-STATE-AFTER-ATTEMPT-END）。W22 7 は Attempt の後に何が続けられるかを書くが、Run の状態は書かない |
| P0-02 の Run と次の操作 | `CONTINUES`（確定）、`NEW_ATTEMPT_WITH_NEW_AUTHORIZATION` | **UNDECIDED**。停止が続く間は関門がどの送信も拒む（E 3.4）。次は `NEW_ATTEMPT_AFTER_STOP_LIFTED` だけ、`DISPATCH_WHILE_STOPPED` を禁止に加えた |
| P0-16 の Run | `CONTINUES`（合成） | 同じ値。fixture の仮定であり、出所の節はないと明記した |
| P0-17 の Run | `CONTINUES`（確定） | **NOT_APPLICABLE**。台帳への効果 `APPLIED_ONCE`（E 34.1） |
| P0-18 の Run | `REFUSED_OPERATION`（確定） | **NOT_APPLICABLE**。台帳への効果 `APPLIED_ONCE_EXCESS_REFUSED`（E 34.2） |
| P0-20 | Run `CONTINUES`、次は `CONTINUE_EXISTING_ATTEMPT` | Run `RUN_START_MAY_PROCEED`（確定、E 34.5）、台帳 `ALLOCATE_CONFIRMED`、次は `PROCEED_TO_REMAINING_RUN_START_CHECKS` |
| P0-21 | Run `CONTINUES`、次は `REWRITE_SAME_IDEMPOTENCY_KEY` | Run `RUN_START_PENDING_LEDGER`（確定、E 34.5・W22 F-14）、台帳 `REWRITE_SAME_ALLOC_ID`、次は書き直しと読み直し |
| P0-20〜22 の禁止 | `START_RUN_UNCONFIRMED`、`NEW_IDEMPOTENCY_KEY` | 加えて `TREAT_LEDGER_RECORD_AS_AUTHORIZATION`、`AUTOMATIC_RETRY` |
| P0-19・22・23・27・29 | — | 台帳への効果を加えた（`NOT_WRITTEN`・`UNCONFIRMED`・`TREATED_AS_FULLY_USED`・`NOT_WRITTEN`・`NOT_WRITTEN`） |
| 実行の認可 | — | 32 行すべて `NONE`（確定）。どの結果も、それだけではモデルへの要求を認可しない |
| `CONTINUE_EXISTING_ATTEMPT` | P0-06・P0-20 | P0-06 だけ（経路が APPROVED と BUDGET_RESERVED を通り、認可が成り立っている）。語の説明を、Permit と関門の検査が残ることに改めた |
| 構造の検査 | 331 件 | 401 件 |

課金の区別（P0-09 は未決、P0-31 は合成で課金されない、P0-32 は合成で課金されうる）と、全ての OBS・GAP は変えない。GAP-RUN-STATE-AFTER-ATTEMPT-END を加えた。オーナーの判断は決めていない。
