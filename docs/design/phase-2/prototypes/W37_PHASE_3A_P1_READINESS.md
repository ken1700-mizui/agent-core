# W37-G：Phase 3A の P1（使用量と費用の記録）の準備の確認（DRAFT、文書だけ）

> **状態：DRAFT。** 文書だけ。P1 の実装、試作、接続口、型、試験のどれも作っていない。Phase 3A を始めたとも、承認されたとも言わない。どのオーナーの判断も、外部の確認も決めていない。$0。
>
> 読んだもの（参照 `39d929f7906b9afecfac653718cd5003ff2886f4`、読むだけ）：E の 3.4、4.1〜4.2、30.2〜30.3、34、35.2、38、39、41。W22（`docs/design/phase-3/PHASE_3A_PREPARATION_SPEC.md`）の 5〜7 章、14・15 章。W33 の提案の 6.1（P1）・6.2（P2）。P0 の合成の表（`tests/prototypes/phase3a_p0/w35_p0_scenarios.json`、W37 で訂正）。既存の型 `src/agent_core/types/cost.py`・`ledger.py`（変えていない）。
>
> 区分：**確定**＝E または W22 が確定とするもの。**案**＝W22・W33 の案（承認が要る）。**オーナー**・**EXT**＝未決の判断・外部の確認。**欠け**＝どの文書も書いていないもの。

## 1. この文書の役割

W33 の提案の依存の順で、P1（Spend Ledger、条件付きの追記、予約の段階）は P0 の次にある。この文書は、P1 の試作を（承認の後に）始める前に、**何が決まっていて、何が決まっていないか**を項目ごとに並べる。P1 を始めてよいとは言わない。始めるには少なくとも 8 章の承認が要る。

## 2. 予約の識別と Attempt への結び付け

| 項目 | 内容 | 区分 |
|---|---|---|
| ID の確保 | `CONTENT_FIXED` で `reservation_id` を確保し、`attempt_id` に UNIQUE で結ぶ（`ID_ALLOCATED`、hold 0、実行の権限なし） | 確定（E 38.1） |
| 有効化 | `ID_ALLOCATED` → `RESERVED` の1回だけ。額 ≤ `cost_cap`、`attempt_id` の一致を確かめる | 確定（E 38.1） |
| 二重の予約 | 同じ ID の2回目の `RESERVED` は拒否 | 確定（E 38.3、P0-06） |
| 古い ID | 承認されない `ID_ALLOCATED` は期限の後に `VOID`。`VOID` は再使用しない | 確定（E 38.3、P0-07）。期限の長さは**欠け**（GAP-ID-EXPIRY） |
| 有効化の失敗 | Attempt は `ABORTED_BEFORE_DISPATCH`。その後の予約の扱い・ID の生涯・Run の続き方は書かれていない | 確定と**欠け**（P0-05 の4つの問い、GAP-FAILED-ACTIVATION-DISPOSITION） |
| 承認との対応 | ActionDescriptor は `reservation_id`・`attempt_id`・`cost_cap` を含み、承認は `action_hash` に結ぶ。どれかが変われば新しい Attempt・新しい ID・新しい承認 | 確定（E 38.1、38.3） |

**P1 の前に要るもの**：ID の期限の長さ、有効化に失敗した ID の後の状態（オーナー）。

## 3. 条件付きの追記

- `ALLOCATE` は `expected_head_seq` による条件付きの追記（比較して交換）。読んだ時点の内容で「月の使用額 ＋ `amount_max` ≤ 月額の上限」と「封筒の残り ≥ `amount_max`」を確かめる（確定、E 34.3）。
- 書き手は P1 だけ。条件付きの追記ができない保存先は独立の台帳に使わない（確定）。**そういう外部の台帳が実在するかは EXT**（EXTERNAL-LEDGER）。
- 3A の試験はプロセスの中の偽の台帳だけ（W22 6.6）。**プロセスの中の台帳は耐久性や原子性の証拠にならない**（W33 6.1）。
- 合成の期待値：P0-19（ALLOCATE の条件の衝突）。

## 4. 冪等性

| 記録 | 冪等の鍵 | 区分 |
|---|---|---|
| `ALLOCATE` | `alloc_id`（`run_plan_id` と1対1） | 確定（E 34.1） |
| `CHARGE` | `charge_id`（同じものは1回だけ当てはめる） | 確定（E 34.1、P0-17） |
| `RELEASE` | `release_id`（1つの `alloc_id` に最終の解放は1回） | 確定（E 34.1、P0-18） |
| 応答が失われた書き込み | `LEDGER_READ` で読み直す。記録があれば続ける。無ければ**同じ** `idempotency_key` で書き直す。読み直せなければ Run を始めない | 確定（E 34.5、41。P0-20〜22） |

- 新しい鍵での書き直しは禁止（P0 の `NEW_IDEMPOTENCY_KEY`）。
- **提供者の側の冪等性**（同じ要求を2回送った時に2回課金されるか）は EXT（A-P4）。だから Model Call は自動で再試行しない（7 章）。

## 5. 同時の残高の計算

- 月の使用額 ＝ Σ `actual_confirmed` ＋ Σ `pending_unknown` ＋ Σ（解放していない `ALLOCATE` の残り）（確定、E 34.2）。
- 解放できるのは `amount_max − actual_confirmed − pending_unknown − 解放の累計` の範囲だけ。`actual_confirmed` と `pending_unknown` は解放では消えない（確定）。
- 同時の割り当ては条件付きの追記で直列にする（3 章）。同じ `alloc_id` から2つ目の Run は始めない（`run_plan_id` と `run_id` の一意、E 30.2）。
- 環境の移し替えは `ENVELOPE_CLOSE` → 未確定を数え続ける → `ENVELOPE_OPEN`（E 34.4）。
- 整数：最小単位の 64 ビット、積は 128 ビットの中間、溢れたら `FATAL` で予約を失敗させる（確定、E 4.3）。
- 合成の期待値：P0-17・P0-18 の手計算（E 34.2、試験が独立に再計算）。
- **欠け**：同時に動く複数の Attempt の保留の合計をどの範囲（Run・Task・実験・月）で先に止めるかの順は E 4.4 の階層に従うが、その試験の期待値は P0 に無い。

## 6. 費用の分からない保留

| 場面 | 台帳 | hold | 区分 |
|---|---|---|---|
| `OUTCOME_UNKNOWN` | `UNKNOWN` | 上限の見積もり | 確定（E 4.1。P0-10〜13） |
| `FAILED_DEFINITE` で、BillingScheme が「課金されうる」 | `UNKNOWN` | 上限 | 確定の**条件付きの規則**（E 4.1）。条件は**未決**（P0-32 は合成の条件） |
| `FAILED_DEFINITE` で、BillingScheme が「課金されない」 | `RELEASED` | 0 | 同上（P0-31 は合成の条件） |
| BillingScheme が決まっていない `FAILED_DEFINITE` | 決めない | 決めない。**解放しない** | W37 の訂正（P0-09。W36-04） |
| `COMPLETED` で最終の使用量 | `USAGE_REPORTED` | 4.2 の3つの条件を満たした時だけ残りを解放 | 確定（E 4.2）。条件1は BillingScheme（EXT）。P0-16 |
| 月をまたいだ呼び出し | 両方の月に数える | 上限 | 確定（E 39.3、P0-25） |
| 部分的な Journal の復元 | 照合まで全額を使い切ったもの | 全額 | 確定（E 34.6、P0-23） |

- **不明を成功にも 0 にもしない**（W33 の共通の約束）。`pending_unknown` は照合の `CHARGE` でだけ減る。
- W37 で分けた5つの軸：送信の結果（Port）、Attempt の状態、課金の可能性、予約の状態、保留の額。P1 の型はこの5つを1つの値にまとめてはならない（まとめると W36-04 の誤りがまた起きる）。

## 7. 不明の結果の後に自動の再試行をしない

- Model Call は課金があるので**自動で再試行しない**（確定、E 30.3）。再試行はどれも新しい Attempt（新しい認可・予約・RunPlanBinding の中、W22 5.2）。
- `READ_ONLY` という分類だけでは再試行しない。自動の再試行は、外部の課金と副作用の無い宣言、オーナーが登録した `verified_retry_safe`、新しい予約の3つが揃う時だけ（E 30.3）。
- Permit・Receipt・DispatchAuthorization の再使用は禁止（P0 の `REUSE_PERMIT_OR_RECEIPT`）。
- **欠け**：未解決の `OUTCOME_UNKNOWN` の後に、いつ新しい Attempt を許すか（GAP-NEW-ATTEMPT-AFTER-UNKNOWN）。P0 では照合だけを許す次の操作にした。

## 8. 解放と確定の制約

- 解放は E 34.2 の範囲だけ。同じ `release_id` は2回当てはめない（P0-18）。
- 照合：提供者の請求の情報で確定 → `CHARGE` で `pending_unknown` を `actual_confirmed` へ。説明のつかない差額は支出を止める。確定できなければ保留のまま（W22 6.4、**案**）。許容誤差は**オーナー**（A-P5、3B）。
- 実額が見積もりを超えたら `OVERRUN` を記録し、その範囲の新しい予約を止め、オーナーに知らせる。実額は上限に関わらず正しく記録する（確定、E 4.1）。
- 訂正（`CORRECTION`）と説明できない差額（`UNEXPLAINED`）は元のエントリーを指す調整のエントリー（確定、E 4.1）。既存の `AdjustmentKind` と同じ値。

## 9. 承認と取り消しとの対応（P2 との境）

- P1 は承認を作らない。P1 の予約の有効化は、承認の `action_hash` に結んだ ActionDescriptor の `reservation_id` と一致する時だけ（E 38.2）。
- Permit の発行と消費で、承認の `action_hash`、`reservation_id`、予約の状態 `RESERVED` と `attempt_id`、額 ≤ `cost_cap` をすべて確かめる（確定、E 38.2）。
- 取り消し（`revocation_gen` の前進、StopScope）は送信の関門で `ABORTED_BEFORE_DISPATCH` にし、生きた PEP が送っていないと報告すれば `RELEASED`・hold 0（確定、E 4.1。P0-01・P0-02）。PEP が報告しなければ `OUTCOME_UNKNOWN` で**解放しない**（E 3.4）。
- 復元の後は `approval_epoch` と `revocation_gen` が単調に進み、復元の前の Permit などは無効（W22 5.4、確定の方向・詳細は案）。
- 承認の期限の確かめの余裕（`margin`）は値が無い（GAP-APPROVAL-MARGIN）。D5（Run ごとの承認と月額の上限）は**オーナー**。

## 10. 残るオーナーの判断と提供者の振る舞い（どれも決めていない）

| 種類 | 項目 |
|---|---|
| オーナー | D5、予算の時間帯（BUDGET-TZ）、PROVISIONAL の管理の上限と月の境の余裕、A-P5（照合の許容誤差）、鍵の保管、承認の期限の余裕 |
| 提供者・外部（EXT） | A-P3（提供者の支出の上限）、**A-P4（冪等性と、拒否・切断・送る前の失敗の課金）**、条件付きの追記のできる外部の台帳、単調な時計、ネットワークのライブラリの振る舞い、データの扱い |
| 食い違い | P-1〜P-5（特に P-2：送る前の失敗の Port の区分。P-3：明示の拒否の課金） |
| 欠け | GAP-ID-EXPIRY、GAP-FAILED-ACTIVATION-DISPOSITION、GAP-NEW-ATTEMPT-AFTER-UNKNOWN、GAP-APPROVAL-MARGIN、**GAP-FAILED-DEFINITE-BILLING（W37）** |

## 11. P1 を始める前の前提（提案。承認されていない）

1. Phase 2 の完了（今は 9/15）と、Phase 3A の開始の正式な承認。
2. W24〜W29 の仮の独立の審査の完了（開いたまま）。
3. P0 の表（W37 の訂正の後）の独立の審査。
4. D5 の書き換えの承認。
5. P1 の型が5つの軸（6 章）を分けることの確認。
6. 3A の試験は合成の XTU とプロセスの中の偽の台帳だけで、実の通貨・実の台帳・実の API を使わないことの再確認。

## 12. しないこと

P1 の実装・試作・接続口・型・試験、`src` の変更、依存・CI・`STATUS.md`・正式の Gate の変更、実 API、有料の操作、特権・E-5・E-6 の実行、holdout、外への配備、商用のマーケットプレイスや事業の自動化の機能。Phase 3A の開始も承認も宣言しない。
