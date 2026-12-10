# G09 失効の 2 段階・証人・復元の関門（E 3.3、21.3、21.4、29.1、29.3、30.1、E.Z28・E.Z29）

> 文書の状態：**DRAFT**（2026-12-08 UTC。実装の前に 2〜4 章を書き、1・5〜10 章は実装と試験の後に書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 元：G01 の計画書（`docs/reviews/G01_PHASE3A_ADVANCE_PLAN.md`）6.2 の G09 の行。設計 E 3.2〜3.4、17.2、21.1〜21.4、24、29.1、29.3、30.1、32 章（E.Z24・E.Z28・E.Z29）。
> 始めの木：`dev/pre-3a` `83ef674`（G08b の文書の commit）。始める前の先頭：A `6f86c6b`、B `e0c17b3`、main `d0b8635`【確認：`git ls-remote`】。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- G01 の計画 6.2 の G09 として、3 つの新しい部品を作った。どれも新しい file で、既存の file と `pyproject.toml` は変えていない【確認：`83ef674..2c8d9fc` は足した file だけ。5.5】。
  - 失効の 2 段階（`agent_core.safety.revocation`）：記録（`RECORDED`、世代を上げ、新しい発行を止める）と、全部の PEP の確かめの後の `ENFORCED`。Lease の期限切れだけでは `ENFORCED` にならない（E.Z29）。
  - 証人の port と Fake（`agent_core.ports.witness`、`tests/pre3a_support/witness_fakes.py`）：seq・前の hash・署名で連なる追記だけの記録。
  - 復元の関門の判定（`agent_core.runtime.restore_gate`）：証人を seq 1 から読み、連鎖・巻き戻り・分かれ・ポリシー・台帳を確かめ、月の使用の下限・新しい世代・無効にする承認を返す（E 24 の 2 つの行は 0 件で通った。5.2）。
- 赤：両 UID とも、新しい module が無いので 3 file が import で落ちた（5.1）。直した後は G09 の 3 file で 87 passed。
- 変異：56 件（V 24・H 4・R 28）が両 UID とも **56 KILLED**。SURVIVED・NOT APPLIED・ERROR は 0（5.3）。
- 回帰：86 file を両 UID で **3881 passed**、rc=0。静的な検査・守るクラス 11 SAME・A との merge の衝突なし（5.4・5.5）。
- 判断を仰ぐ点は 9 章（`close_failed` の ack、Lease の (b) を数えない、`GENERATION_FLOOR`、Store が証人より新しい時、台帳の巻き戻りを直す、`envelope_state`、範囲の形）。

## 2. 作るもの（設計）

### 2.1 置き場所と範囲

新しい file だけ（G01 6.2 の案のとおり）。既存の file と `pyproject.toml` は変えない。配線（Journal・P1 の消費のトランザクション・PEP の IPC・Supervisor・実の証人）は取り込みの時。

| file | 層 | 中身 |
|---|---|---|
| `src/agent_core/safety/revocation.py` | safety（純粋。I/O と時計なし） | 失効の 2 段階（`RECORDED` → `ENFORCED`）、確かめの証拠の照合、PEP の登録、`ENFORCED` までは新しい Permit・Receipt を出さない判定 |
| `src/agent_core/ports/witness.py` | ports（`types` と標準の library と pydantic だけ） | 証人の記録の型、記録の署名の文と hash（連鎖）、証人の port（読む・条件付きで足す）、届かない時の例外 |
| `src/agent_core/runtime/restore_gate.py` | runtime | 復元の関門の判定（R3・R6・R7・R11 と、証人に届かない・証人が正しくない時に止める） |
| `tests/pre3a_support/witness_fakes.py` | 試験 | 証人の Fake（`seq = 先頭 + 1` と署名の検査、届かない・応答の消失の注入）、試験用の HMAC の署名 |
| `tests/unit/test_g09_*.py` | 試験 | 下の 3 章 |

範囲の外（理由）：R2・R4（削除台帳と鍵の失効。削除と鍵の G がまだ無い）、R8（holdout。評価の側。開発の session は触れない）、R1（目録の署名と Merkle）、R5・R9・R10・R12（状態を変える手順で、判定ではない。R5 は「判定が通っても STOPPED のまま」と文書に書くだけ）。`envelope_state` の証人の記録も入れない（2.4 の終わり）。

### 2.2 失効の 2 段階（`agent_core.safety.revocation`）

E 3.3 と、それを改めた E 30.1・E.Z29 に従う。E 3.3 の (b)「Lease が切れ、猶予が過ぎた」は 30.1 で「Lease の期限だけでは足りない」に改められたので、**数えない**（E 28 章の「後の章が勝つ」の扱い【推測：28 章の規則の読み】）。

- `RevocationBook(revocation_gen=0)`：P1 の中の 1 つの書き手が使う（スレッドの排他は呼ぶ側。P1 の Journal のトランザクションの中）。
- 失効の原因（E 3.3）：`PERMISSION_REVOKED`・`DELETION_REQUESTED`・`APPROVAL_WITHDRAWN`・`STOPPED`・`SPEND_APPROVAL_WITHDRAWN`・`BUDGET_CAP_LOWERED`。どれも同じ仕組み（`revocation_gen` を 1 つ上げる）。
- `register_pep(role, pep_instance_id) -> int`：PEP の実体を登録し、今の `revocation_gen` を返す（PEP はこの値で動く）。
  - 同じ `pep_instance_id` は 2 度と登録しない（`PEP_INSTANCE_REUSED`。G06c の「instance id は 1 回だけ」と同じ）。
  - 同じ `role`（例 `egress`・`broker`）に、止まったと確かめていない前の実体があれば拒む（`OLD_PEP_NOT_STOPPED`。E 30.1「再起動のとき」）。
- `record(cause, scopes) -> RevocationRecord`：`revocation_gen` を 1 上げ、`RECORDED` の記録を作る。待つ PEP は、その時に登録されていて止まっていない PEP の全部。
  - `scopes` は空でない範囲の名の集まり。`"*"` は全部。`STOPPED` は `{"*"}` だけ（止めるのは全部）。違えば `BAD_SCOPE`。
  - 待つ PEP が無ければ、その場で `ENFORCED`（送れる PEP が無い）。
  - `revocation_gen` が上限（int64）なら `GENERATION_EXHAUSTED`。
- `confirm(evidence) -> ConfirmResult`：確かめの証拠を 1 つ受け取る。証拠の種類は 3 つだけ（E 30.1）：
  - `ACK`：PEP の ack（G06 の `Ack` と同じ中身：`revocation_gen`・`started_before`・`close_failed`）。
  - `PROCESS_STOPPED`：信頼する Supervisor が、PEP のプロセスを止めて終わったことを確かめた。
  - `EGRESS_BLOCKED`：Supervisor が、P3 の OS ユーザーの外への通信を拒む規則が効いていることを確かめた。
  - **Lease の期限切れという種類は作らない**（型で作れない。E.Z29）。
  - 共通の検査：登録された、止まっていない PEP であること（`UNKNOWN_PEP`）、証拠の `revocation_gen` が今の値以下であること（`FUTURE_GENERATION`）。
  - `ACK`：`started_before` と `close_failed` の attempt を照合の一覧に足す（E 3.2「ack より前に `DISPATCH_STARTED` になった操作は照合の対象」）。**`close_failed` が空でない ack は数えない**（閉じられなかった接続はまだ送りうる。【提案】9 章）。結果は `counted=False, reason="ACK_CLOSE_FAILED"`。
  - `ACK`・`EGRESS_BLOCKED`：その PEP の「確かめた世代」を `max(前の値, 証拠の世代)` にする。証拠の世代より新しい失効には効かない。
  - `PROCESS_STOPPED`：その PEP を止まったものにする。どの世代の失効でも、その PEP を待たない。`role` が空き、新しい実体を登録できる。
  - 世代 `g` の記録は、待つ PEP のすべてが「止まった」か「確かめた世代 ≥ `g`」になった時に `ENFORCED` になる。`ConfirmResult.enforced` に、この証拠で `ENFORCED` になった世代を並べる。
- `check_issue(scope) -> int`：新しい Permit・Receipt を出してよいかの判定（E 3.3「`ENFORCED` になるまで、対象の範囲に新しい Permit も Receipt も出さない」）。`RECORDED` の記録のどれかが `"*"` か `scope` を含めば `REVOCATION_NOT_ENFORCED`。よければ今の `revocation_gen`（Permit と Receipt に入れる値）を返す。`scope` に `"*"` は渡せない（`BAD_SCOPE`）。
- 拒否は `RevocationRefusedError(reason)`（`ValueError` の子）。理由の文字列だけで、入力の値を入れない。
- 照合の一覧（`to_reconcile`）は、attempt id の並び（重なりなし、来た順）。

### 2.3 証人（`agent_core.ports.witness`）

E 21.4・29.1・29.3・17.2。証人は「最新であること」だけを示し、内容を戻す手段ではない（E.Z19）。最新性は合計ではなく単調な `seq` と連鎖で確かめる（E.Z28）。

- 記録 `WitnessRecord{seq ≥ 1, prev_hash, body, signature{key_id, value}}`。`body` は種類で分かれる（pydantic の判別の union。strict・frozen・余分な field を拒む）：

| 種類 | 中身 | 書く時（取り込みの時） | 使う所 |
|---|---|---|---|
| `POLICY_VERSION` | `version_seq ≥ 1`（Policy Store の版の連鎖の位置）、`policy_version`、`policy_hash` | ポリシーの変更のたびに | R3 |
| `COST_CHECKPOINT` | `ledger_seq`、`ledger_hash`（Spend Ledger の先頭）、月ごとの `confirmed`・`held` | 一定の間隔と承認のたびに | R6 |
| `SPEND_ALLOCATION` | `allocation_id`、`run_id`、`month`、`amount_max ≥ 1` | Run を始める前（書けなければ始めない、29.1） | R6・失われた期間の Run |
| `SPEND_RELEASE` | `allocation_id`、`amount_used` | Run の照合が済んだ後 | R6 |
| `GENERATION_FLOOR` | `owner_epoch`・`access_epoch`・`revocation_gen`・`worker_gen` | P1 がどれかを上げる前（【提案】9 章） | R11 |

- 署名の文：`b"agent-core/v1/witness/record\x00"` ＋ `{v, seq, prev_hash, body}` の正規の JSON。記録の hash は sha256(文 ＋ `\x00` ＋ key_id ＋ `\x00` ＋ value)。最初の記録の `prev_hash` は 0 が 64 個（Spend Ledger と同じ形）。
- port `WitnessPort`：
  - `read(from_seq) -> tuple[WitnessRecord, ...]`：`from_seq` 以降を順に返す。
  - `append(record) -> bool`：`seq = 先頭 + 1` の時だけ足して `True`。その `seq` が既にあれば `False`（競合。読み直してから進む、29.3）。
  - 届かない、または足したかどうか分からない時は `WitnessUnreachableError`（29.3「確かめられなければ確定していないものとして扱う」）。
- 証人の側の検査（署名と `seq = 前の値 + 1`、P1 の認証情報は追記だけ）は E 29.3 の前提で、実の証人では確かめていない【推測】。Fake はこの前提どおりに振る舞う。
- 署名は `WitnessVerifier`（`verify(message, signature) -> bool`）で確かめる。P1 の鍵の実体（Spend Ledger と同じ HMAC の代わり、G01 7.2 の 3）は取り込みの時に渡す。

### 2.4 復元の関門の判定（`agent_core.runtime.restore_gate`）

`decide_restore(restored, witness, verifier) -> RestoreDecision`。読むだけで、何も書かない（証人への「復元を記録する」追記と、状態の書き換えは取り込みの時）。

入力 `RestoredState`（本文を持たない要約）：

- `witness_seq_at_backup`・`witness_hash_at_backup`：目録の `witness_refs`（E 21.1）。バックアップが見た証人の先頭。
- `policy_store`：**今の** Policy Store の先頭（`version_seq`・`policy_version`・`policy_hash`）。バックアップの中のポリシーではない（R3）。
- `ledger`：復元した Spend Ledger の先頭の `seq` と、`seq` ごとの hash を返す読み口（`RestoredLedger` の Protocol）。
- `months`：復元した台帳の月ごとの `confirmed`・`held`。
- `journal_run_ids`、`approval_ids`、`envelope_ids`、`generations`（4 つの世代）。

判定（どれか 1 つでも当たれば `blocked` に理由を足す。止めた時は、実行・費用の支出・外への送信を許さない。E 21.3 の終わり、21.4）：

1. **証人に届くか**：`read(1)` が `WitnessUnreachableError` → `WITNESS_UNREACHABLE`。他の例外は呑まずに上げる。
2. **証人の連鎖**：`seq` が 1 から抜けなく続く、`prev_hash` が前の記録の hash、署名が通る、`SPEND_RELEASE` は前にある 1 つの `SPEND_ALLOCATION` を 1 回だけ指す、`allocation_id` が重ならない、`POLICY_VERSION.version_seq` が狭義に増える、`COST_CHECKPOINT.ledger_seq` が減らない、`GENERATION_FLOOR` の各値が減らない。違えば `WITNESS_INVALID`（以下の比べ方はしない）。
3. **証人の巻き戻り**：証人の先頭の `seq` < `witness_seq_at_backup` → `WITNESS_ROLLED_BACK`。同じ `seq` の hash が違う → `WITNESS_FORKED`。
4. **R3 ポリシー**：証人の最後の `POLICY_VERSION` と今の Policy Store を比べる。無い → `POLICY_NOT_WITNESSED`。Store の `version_seq` が小さい → `POLICY_ROLLED_BACK`。同じ `version_seq` で版か hash が違う → `POLICY_FORKED`。Store が大きい（証人に書かれていない変更がある）→ `POLICY_NOT_WITNESSED`（【提案】9 章：書く順は「証人の後に Store」）。
5. **R6 費用**：証人の最後の `COST_CHECKPOINT` を使う。
   - 無い：復元した台帳が空（先頭 0）なら比べる物なし。空でなければ `NO_COST_CHECKPOINT`。
   - 復元した台帳の先頭 < `ledger_seq` → 巻き戻り（`ledger_rolled_back = True`。止めず、証人の値で直す）。
   - 先頭 ≥ `ledger_seq` で、その `seq` の hash が `ledger_hash` と違う → `LEDGER_FORKED`。
   - 月ごとの使用の下限 `usage_floor[month]` = 次の最大：復元の `confirmed + held`、証人の `confirmed + held`、証人の割り当ての合計（解放の無いものは `amount_max`、解放のあるものは `amount_used`。29.1「解放の無いものは使い切ったものとして押さえる」）。
   - 解放の無い割り当て（`unreleased_allocations`）を並べる。復元の前の hold は呼ぶ側がすべて `UNKNOWN` にする（R6。判定は一覧を返すだけ）。
   - **失われた期間の Run**：証人の割り当ての `run_id` で、復元した Journal に無いもの（`lost_runs`）。その Run の計画は使用済み、範囲を隔離（29.1）。止めはしない（オーナーが照合して隔離を解く）。
6. **R7**：復元した SpendApproval と封筒はすべて無効（`void_approvals`・`void_envelopes` に全部を入れる）。
7. **R11 世代**：証人の最後の `GENERATION_FLOOR` が無い → `NO_GENERATION_FLOOR`。あれば、4 つの世代それぞれ `max(復元の値, 証人の値) + 1` を `new_generations` にする。int64 を越えるなら `GENERATION_EXHAUSTED`。
   - 理由：復元した世代 + 1 だけでは、失われた期間に既に使った世代と同じ値になりうる（例：復元 3、失われた期間に 4・5 → 新しい 4 は古い Permit の 4 と同じ）【確認：E 21.3 の R11 は「新しくする」とだけ書く】。

`RestoreDecision`：`blocked`（理由の並び）、`open`（`blocked` が空）、`witness_head`、`usage_floor`、`ledger_rolled_back`、`unreleased_allocations`、`lost_runs`、`void_approvals`、`void_envelopes`、`new_generations`、`accepts_permit(owner_epoch, access_epoch)`（新しい世代と同じ時だけ True）、`accepts_approval(approval_id)`（無効にしたものは False）。`blocked` の時は直しの値（`usage_floor` など）を空にする（止めた時に使わせない）。

- R5：判定が通っても、停止の状態は `STOPPED` のまま。オーナーが再開するまで待つ（判定は再開しない）。
- `envelope_state` を証人に入れない理由：R7 で復元した封筒をすべて無効にするので、封筒の巻き戻りは使われない。封筒の額は割り当て（`SPEND_ALLOCATION`）で数える。【提案】9 章。

## 3. 試験の方針

- 時計を読まない。network・ファイル・privileged を使わない。証人は Fake（`tests/pre3a_support/witness_fakes.py`）。
- `tests/unit/test_g09_revocation.py`：
  - 2 段階：記録の直後は `RECORDED` で `check_issue` が拒む。待つ PEP の全部の ack で `ENFORCED`、その後は許し、新しい世代を返す。
  - **Lease の期限切れだけでは `ENFORCED` にならない**：証拠の種類 `LEASE_EXPIRED` は型で作れない。時間をどれだけ進めても（記録の後に何も確かめない）`RECORDED` のまま。
  - 一部の PEP だけの ack では `RECORDED` のまま。古い世代の ack は新しい記録に効かない。未来の世代の ack は拒む。知らない PEP の証拠は拒む。
  - `close_failed` のある ack は数えない。その後の `PROCESS_STOPPED` か `EGRESS_BLOCKED` で `ENFORCED`。照合の一覧に `started_before` と `close_failed` が入る。
  - `PROCESS_STOPPED` はどの世代でも効き、その PEP を後の記録でも待たない。同じ id の再登録を拒む。止まるまで同じ role の新しい実体を拒む。
  - 記録の後に登録した PEP は、その記録で待たない。PEP が無い時の記録はすぐ `ENFORCED`。
  - 範囲：`"*"` は全部を止める。名の範囲は、その名だけを止める。2 つの記録の片方だけ `ENFORCED` の時。`STOPPED` は `"*"` だけ。
  - G06 の `SendGate.revoke` の `Ack` を証拠に写して `ENFORCED` にする（PEP と P1 の間の形が合うこと）。
  - 上限の世代、空の範囲、型の違う入力。
- `tests/unit/test_g09_witness.py`：Fake の port の約束（`seq = 先頭 + 1`、競合で `False`、届かない、足した後の応答の消失は `WitnessUnreachableError` で、読み直すと足してある）、署名の文と hash が決まった値になる、記録の型の拒否。
- `tests/unit/test_g09_restore_gate.py`：
  - E 24 の「使用済みの予算の復活」：台帳を古い状態に戻すと、`usage_floor` が証人の値に直る（直した割合 100%、数える）。
  - E 24 の「古い承認と Permit の復活」：復元の前の SpendApproval・Permit（復元の世代と、失われた期間の世代の両方）・Receipt（G06 の `SendGate` の新しい実体と新しい世代で）が使えない（使えた件数 0、数える）。
  - 2.4 の 1〜7 の各理由が出る場合と出ない場合の境目。証人に届かない時は止める。証人の連鎖の壊れ方ごと。
  - 失われた期間の Run、解放の無い割り当て、`blocked` の時に直しの値が空。

## 4. 変異の一覧（実装の前に決めた）

V は `revocation.py`、H は `witness.py`、R は `restore_gate.py`。試験は G09 の 3 file。

| ID | 変異 | 殺す試験（予定） |
|---|---|---|
| V01 | `record` が世代を上げない | 2 段階 |
| V02 | 待つ PEP を空にする（記録はすぐ `ENFORCED`） | 2 段階 |
| V03 | `check_issue` が `RECORDED` を見ない | 2 段階 |
| V04 | `check_issue` が `"*"` を見ない | 範囲 |
| V05 | `check_issue` が名の範囲を見ない | 範囲 |
| V06 | 1 つの PEP の確かめで記録全体を `ENFORCED` にする（all → any） | 一部の ack |
| V07 | 確かめた世代を `max` でなく上書き（古い ack で下がる） | 古い世代の ack |
| V08 | 記録の世代との比べ方を `>=` から `>` にする | 2 段階 |
| V09 | 未来の世代の証拠を拒まない | 未来の世代 |
| V10 | 知らない PEP の証拠を拒まない | 知らない PEP |
| V11 | `close_failed` のある ack を数える | close_failed |
| V12 | `started_before` を照合の一覧に入れない | 照合の一覧 |
| V13 | `close_failed` を照合の一覧に入れない | 照合の一覧 |
| V14 | `PROCESS_STOPPED` が PEP を止まったものにしない（世代だけ上げる） | PROCESS_STOPPED |
| V15 | 止まった PEP を後の記録でも待つ | PROCESS_STOPPED |
| V16 | 同じ id の再登録を許す | 再登録 |
| V17 | 同じ role の前の実体を見ない | role |
| V18 | 記録の後に登録した PEP もその記録で待つ（登録の時に古い記録へ足す） | 後の登録 |
| V19 | `STOPPED` に名の範囲を許す | 範囲 |
| V20 | 空の範囲を許す | 型 |
| V21 | 上限の世代で止めない | 上限 |
| V22 | `check_issue("*")` を許す | 範囲 |
| V23 | 止まった PEP の証拠（2 度目）を受ける | 知らない PEP |
| H01 | 署名の文から `seq` を外す | 署名の文 |
| H02 | 署名の文から `prev_hash` を外す | 署名の文 |
| H03 | hash から署名の値を外す | hash |
| H04 | 記録の型が余分な field を許す | 型 |
| R01 | `WitnessUnreachableError` で止めない（空として続ける） | 届かない |
| R02 | `seq` の抜けを見ない | 連鎖 |
| R03 | `prev_hash` を見ない | 連鎖 |
| R04 | 署名を見ない | 連鎖 |
| R05 | 解放が前の割り当てを指すかを見ない | 連鎖 |
| R06 | 2 度目の解放を見ない | 連鎖 |
| R07 | `version_seq` の狭義の増加を見ない | 連鎖 |
| R08 | `ledger_seq` が減るのを見ない | 連鎖 |
| R09 | `GENERATION_FLOOR` が減るのを見ない | 連鎖 |
| R10 | 証人の巻き戻り（先頭 < バックアップの見た値）を見ない | 巻き戻り |
| R11 | 証人の分かれ（同じ seq で hash が違う）を見ない | 巻き戻り |
| R12 | ポリシーの巻き戻りを見ない | R3 |
| R13 | ポリシーの分かれを見ない | R3 |
| R14 | Store が証人より新しい時に止めない | R3 |
| R15 | 証人に `POLICY_VERSION` が無い時に止めない | R3 |
| R16 | 台帳の分かれを見ない | R6 |
| R17 | `usage_floor` で証人の値を使わない（復元の値だけ） | E 24 予算 |
| R18 | 解放の無い割り当てを `amount_max` でなく 0 で数える | R6 |
| R19 | 解放のある割り当ての `amount_used` を数えない | R6 |
| R20 | 失われた期間の Run を出さない | R6 |
| R21 | 証人に checkpoint が無く台帳が空でない時に止めない | R6 |
| R22 | 新しい世代を `復元の値 + 1` にする（証人を見ない） | E 24 Permit |
| R23 | `GENERATION_FLOOR` が無い時に止めない | R11 |
| R24 | `void_approvals` を空にする | E 24 承認 |
| R25 | `blocked` の時も直しの値を返す | 止めた時 |
| R26 | `accepts_permit` が `access_epoch` を見ない | E 24 Permit |
| R27 | `ledger_rolled_back` を立てない | R6 |

- 合わせて 54（V 23、H 4、R 27）。
- 実装の後に、書いた形に合わせて変えたもの・足したもの（spec は `mut/muts_g09.py`、合わせて 56）：
  - V18 は「後に登録した PEP もその記録で待つ」を、「記録の時の `waits_for` でなく、今動いている PEP の全部を待つ」形にした。登録の時の「確かめた世代」を 0 から始めることにしたので（6 章の 2）、この 1 行の変異で殺せる。
  - V24「1 つの文字列を範囲の集まりとして受ける」を足した（7 章の 1 の直しの分）。
  - R28「世代の上限を見ない」を足した（2.4 の 7 の `GENERATION_EXHAUSTED`）。
  - R25 は、止めた時の早い return を外す形にした。最後の return が `blocked` をそのまま入れるので、直しの値が付いた止めの判定になる。
- 加えて、前の G の変異の一覧（G02〜G08b）のうち、G09 の file を使わないものは走らせない（G09 は新しい file だけで、既存の file を変えないため）【提案】。回帰の試験（A の既定の集合と G の試験の全部）で既存への影響を見る。

## 5. 結果

### 5.1 赤（実装の前）

- 2〜4 章（変異の一覧を含む）は、G09 のコードを書く前に書いた【確認：`pre/G09_draft_before_impl.md`】。その後、試験・Fake・src を離れた作業場（`/tmp/g09-work/dev`、`dev/pre-3a` の外）で書いて試し、そのあとで赤を記録した。赤は、`83ef674` の離した checkout に試験の 3 file と Fake だけを置いて走らせた。
- 両 UID とも、3 つの試験の file が import で落ちた：`ModuleNotFoundError: No module named 'agent_core.safety.revocation'`・`'agent_core.ports.witness'`（2 file）、`3 errors`、rc=2。pytest の SigIgn `0000000001001000`。`/tmp` は前と後で 1777【確認：`red/red_uid1000.txt`・`red/red_uid0.txt`・`red/tmp_*.txt`】。
  - UID 1000 の最初の走りは、私の作業場のフォルダ（0700）の中の wrapper を読めずに止まった（試験は走っていない。`red/red_uid1000_tools_unreadable.txt`）。tools のフォルダだけ 0755 にして走らせ直した。
- 赤で使った試験の file の sha256 は `pre/red_test_files.sha256`。赤の後に試験を変えたのは 7 章の 1 だけ。

### 5.2 実装の後

- commit（`dev/pre-3a`、署名つき）：src `95f0f49`、試験 `477feb1`、この文書（この commit）。
- `tests/unit/test_g09_revocation.py`・`test_g09_witness.py`・`test_g09_restore_gate.py`：87 passed【確認】。
- E 24 の 2 つの行（Fake の証人で数えた）【確認：試験】：
  - 「使用済みの予算の復活」：台帳を 20 通りの古い状態（先頭 0〜19、合計も小さい）に戻すと、20 通りとも、月の使用の下限が証人の値（12 月 90 以上、11 月 500）に直った（100 %）。
  - 「古い承認と Permit の復活」：復元の前の SpendApproval 2 件、古い世代の Permit 92 組（復元の世代と、失われた期間の世代の両方）、古い Receipt 4 件（G06 の `SendGate` の新しい実体と新しい世代で）を試し、使えた件数 0。transport の呼び出しも 0。
- 変えたファイル：新しい src 3 file・試験の Fake 1 file・試験 3 file・この文書。既存の file と `pyproject.toml` の差分なし（5.5）。

### 5.3 変異

- 試験の commit `477feb1` の離した checkout（`/tmp/g09-work/tree`）で、UID 1000 の後に UID 0 を、1 つずつ走らせた（`&` なし、`-x` なし）。作業の写しと basetemp は UID ごとの 0700 の folder（`/tmp/g09-work/u1000/mut`・`/tmp/g09-work/root/mut`）の下だけ。runner は SIGINT と SIGHUP を既定に戻す wrapper（`sigdfl.py`）から始めた。
- `mut/muts_g09.py` の 56 件（4 章の 54 件のうち V18・R25 を書いた形に合わせ、V24・R28 を足したもの）：両 UID とも **56 KILLED**。各の変異で落ちた試験の名と数は両 UID で同じ【確認：`mut/muts_g09_uid1000.txt`・`_uid0.txt` を比べた】。
- 落ちた数が多いもの：V01（世代を上げない）18、V02（待つ PEP が無い）15、V08（`>=` → `>`）13、R25（止めた時も直しの値を返す）11、V06（all → any）9。ほかは 1〜4。1 件だけで殺したもの（V07・V09・V11・V13・V16〜V24・R01〜R03・R06〜R08・R10・R20・R21・R26）もある。
- 前の G の変異は走らせない（4 章の終わり。G09 は既存の file を変えていないので、前の変異の当たる行は同じ）。
- SigIgn：各 log の 58 行（runner・mutate.py の始めと、56 の pytest）はすべて `0000000001001000`（SIGPIPE・SIGXFSZ だけ）。runner の bash は `0000000001001004`（SIGQUIT。前の G と同じ）。`/tmp` は始める前と各変異の後で 1777【確認：`mut/run_mut_sig.txt`・各 log の `/tmp 0o1777`】。

### 5.4 回帰

- 既定の集合（68 file）＋ G02〜G08b と G09 の試験（86 file）を、`477feb1` の離した checkout で走らせた。UID 1000・UID 0 とも **3881 passed**、rc=0（G08b の 3794 ＋ G09 の 87）。pytest の SigIgn `0000000001001000`。basetemp は `/tmp/g09-work/u1000/g09` と `/tmp/g09-work/root/g09`。`/tmp` は前・UID 1000 の後・UID 0 の後とも 1777。tzdata `2026e`【確認：`reglogs/`】。

### 5.5 静的な検査・守るもの・A との merge

- 静的な検査（`2c8d9fc`）：ruff・ruff format（454 files、`tools` を含む木の全体）・mypy（454 files）・lint-imports 13 kept 0 broken・守るクラス 11 SAME【確認：`logs/static_2c8d9fc.txt`】。
- 守るもの：`83ef674..2c8d9fc` で `tests/support`・`tests/prototypes/c6_foundation`・`pyproject.toml` の差分なし。変えた既存の file も無い（足した file だけ）。A（`6f86c6b`）との merge-tree は rc=0、衝突なし【確認：同じ log】。
- push：`83ef674 → 2c8d9fc` を `ls-remote` で前と後に確かめた。CI の走りは 0 件【確認：`logs/push1_*.txt`・`logs/ci.txt`】。この文書の仕上げは、G06f と G08c の commit の後に入る。その間の commit は G09 の file を変えていない【確認：`2c8d9fc..HEAD` の差分】。

## 6. 設計から決めたこと（実装の時）

1. **証拠は 1 つの型**（`Evidence{kind, pep_instance_id, revocation_gen, started_before, close_failed}`）。照合の一覧を持てるのは `ACK` だけ（型の検査）。種類は 3 つの enum で、Lease の期限切れは作れない（E.Z29）。
2. **登録の時の「確かめた世代」は 0**。記録の後に登録した PEP を待たないのは、記録の時の `waits_for`（その時に動いていた PEP）だけで決める。仕組みを 1 つにして、変異 V18 で確かめられるようにした。
3. **`close_failed` のある ack は数えない**が、その ack の `started_before` と `close_failed` は照合の一覧に入れる（【提案】9 章の 1）。
4. **`PROCESS_STOPPED` は世代を問わない**（今の世代以下なら受ける）。止まったプロセスは、どの世代の Receipt も使えない。止まった実体の id は二度と登録しない（G06c の「instance id は 1 回」と同じ）。
5. **証人の記録の署名の値は 64 桁の 16 進**（HMAC-SHA-256 の形。G02 の署名と同じ扱い）。非対称の署名（C2 6.1）にする時は、型を変える（取り込みの時）。
6. **復元の判定は、証人を seq 1 から全部読む**。台帳の hash は、証人の最後の checkpoint の seq の 1 か所だけ比べる（E.Z28：合計でなく seq と連鎖）。
7. **月の使用の下限は 3 つの数の最大**（2.4 の 5）。足さない（同じ使用を 2 度数えないため）。
8. **止めた時も R7 の無効の一覧は返す**（無効にすることは安全の側）。直しの値（下限・新しい世代・失われた期間の Run など）は返さない。止めの判定でも `accepts_permit`・`accepts_approval` は False。
9. pydantic の pattern は Rust の正規表現なので、終わりは `$`（`\Z` は使えない）。

## 7. 試験の後で直したこと（push の前）

1. **範囲に 1 つの文字列を渡すと、1 文字ずつの範囲になっていた**（`record(cause, "tool:a")` が `{"t", "o", ...}` になる）。赤の後、push の前に自分で読み直して見つけた。文字列を `BAD_SCOPE` で拒むようにし、試験 `test_scope_rules` に 1 行を足した（試験の数は 87 のまま）。変異 V24 を足した。
2. 試験の commit の文に試験の数を 88 と書いていたので、push の前に 87 に直した（`git commit --amend`、署名つき。中身は同じ）。

## 8. わかったこと・残ること

1. **失効の帳簿は、まだ保存されない**（メモリの中だけ）。P1 が起動し直した時に `RECORDED` の失効を Journal から読み戻さないと、`ENFORCED` の前に Permit を出してしまう【推測：配線の時の要点】。取り込みの時に Journal の記録（`REVOCATION_RECORDED`・`REVOCATION_ENFORCED`）にする。
2. **証拠を誰が送ったかは確かめていない**。`PROCESS_STOPPED`・`EGRESS_BLOCKED` は信頼する Supervisor から、`ACK` はその PEP からだけ受ける、という送り手の確かめ（IPC の相手の UID など）は配線の時。
3. **`GENERATION_FLOOR` は E 21.4 の表に無い記録の種類**で、足した（2.4 の 7 の理由）。P1 は世代を上げる前に、毎回これを証人に書く必要がある（失効のたびに証人への書き込みが 1 回増える）。
4. **範囲の外**：R1・R2・R4・R5・R8・R9・R10・R12、`deletion_ledger_head`・`key_revocation_head`・`holdout_usage`・`envelope_state` の記録（2.1、2.4 の終わり）。
5. 署名は HMAC の代わりなので、確かめる側も偽れる（G02 と同じ限界）。証人の側の検査（`seq = 前 + 1`、追記だけ）は E 29.3 の前提で、実の証人では確かめていない【推測】。
6. 証人に記録が届く前に起きたことは、証人からは分からない（例：割り当てを証人に書けずに Run を始めない、という 29.1 の約束は呼ぶ側が守る）。

## 9. 判断を仰ぐ点

1. **`close_failed` のある ack を数えない**（6 章の 3）。閉じられなかった接続はまだ送りうるので、その PEP には (b)（停止の確認）か (c)（遮断の確認）を求める。
2. **E 3.3 の (b)「Lease が切れて猶予が過ぎた」を数えない**。E 30.1 と E.Z29 が後で改めた、と読んだ（E 28 章の規則の読み）。
3. **`GENERATION_FLOOR` を証人の記録に足し、無ければ復元を止める**（8 章の 3）。足さないと、復元の世代 + 1 が失われた期間の世代と重なりうる。
4. **Policy Store が証人より新しい時も止める**（2.4 の 4）。書く順を「証人に書いてから Store を変える」と決めることになる。
5. **台帳の巻き戻りは止めずに、証人の値で直す**（2.4 の 5）。証人の checkpoint と同じ seq で hash が違う時（分かれ）だけ止める。巻き戻りを「最新を確かめられない」として止めるかどうか。
6. **`envelope_state` を証人に入れない**（2.4 の終わり：R7 で封筒をすべて無効にするので）。
7. **範囲の形**：名の集まりと全部（`"*"`）。`STOPPED` は全部だけ。名の付け方（`tool:...`・`memory:...` など）は呼ぶ側で決める。

### 9.1 設計担当の決定（G06g-add2、2026-12-09）

- 承認：1（`close_failed` の ack）、2（猶予の過ぎた Lease を数えない）、3（`GENERATION_FLOOR`、無ければ止める）、4（Store が証人より新しい時に止める）。
- 5（台帳の巻き戻り）：証人の値と比べて大きい方だけを採り（下げない）、直した事実を記録に残して報告に出す。G06g で `RestoreDecision` に `ledger_corrections`・`correction_record()`・`report()` を足した（`docs/reviews/G06G_Q15_FIXES.md` の 10 章）。
- 6（`envelope_state`）と 7（範囲の形）：今のまま（P131 の結果しだいで見直す）。

## 10. 取り込みの時にすること

- `RevocationBook` の状態を Journal に記録し、起動の時に読み戻す（8 章の 1）。P1 の消費のトランザクション（E 3.3）で `check_issue` を呼び、返った世代を Permit と Receipt に入れる。
- PEP の ack（G06 の `Ack`）と Supervisor の確かめを IPC で受けて `confirm` に渡す。送り手を確かめる（8 章の 2）。`to_reconcile` を照合の手順につなぐ。
- 証人の実の adapter（17.2 の (c) か (d)）と、書く所：ポリシーの変更の前（`POLICY_VERSION`）、checkpoint（`COST_CHECKPOINT`）、Run の前（`SPEND_ALLOCATION`、書けなければ始めない）、照合の後（`SPEND_RELEASE`）、世代を上げる前（`GENERATION_FLOOR`）。競合は読み直し、応答の消失は確定していないものとして扱う（29.3）。
- 復元の手順（Restore Manager）で `decide_restore` を呼び、通った時に：証人に復元を記録する、hold をすべて `UNKNOWN` にする、承認と封筒を無効にする、新しい世代にする、失われた期間の Run を隔離する、停止の状態は `STOPPED` のまま。
- P1 の鍵の署名（`WitnessVerifier`）を、Spend Ledger の鍵の扱い（G01 7.2 の 3）とそろえる。
- 9 章の判断の結果を反映する。

## 11. G10 での変更（2026-12-10、P131 の直し）

この文書の上の章は G09 の時のまま。P131（`claude/p131-evidence` `b47f592`）の直しで、次が変わった。くわしくは `docs/reviews/G10_P131_FIXES.md`。

- 2.2・6 章の 3（失効）：`close_failed` を挙げた PEP の ack は、その後も数えない。`EGRESS_BLOCKED`（その世代まで）か `PROCESS_STOPPED` だけが確かめになる（G10 の 3.1）。
- 2.4 の 3（証人の巻き戻り）：`decide_restore` は、P1 側の証人の先頭の印 `seen_head`（`WitnessHeadMark`）を必ず受ける。印より後ろ・印と違う証人は止める。印が無い・目録の位置より古い時は `WITNESS_HEAD_UNCONFIRMED`。復元の世代が floor を越えていれば `WITNESS_ROLLED_BACK`（G10 の 3.5）。
- 2.4 の 2・5、6 章の 6（台帳）：台帳の hash は、届くすべての checkpoint で比べる（最後の 1 か所ではない）。月の `confirmed` が下がる・同じ台帳の seq に 2 つの hash がある証人は `WITNESS_INVALID`（G10 の 3.6）。
- 2.4 の 7（世代）：新しい世代は「証人の floor + 1」。
- 10 章（取り込みの時）に足すこと：G10 の 9 章。
