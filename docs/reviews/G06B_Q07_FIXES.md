# G06b Q07 の指摘の直し（G02〜G04 の Spend Ledger・RunPlanBinding・月の境）

> 文書の状態：**DRAFT**（2026-12-08 UTC、実装の後に 1・3・5〜10 章を書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 元：② の Q07（`agent-core-evidence` `claude/q07-evidence` `19c68b7` の `reviews/q07/Q07_REPORT.md`、点検の木 `ad16be9`）と、設計担当の決定 1〜7。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- ② の Q07 の 7 つの指摘を、設計担当の決定 1〜7 のとおりに直した。コードの commit は `dc998f6`【確認】。
- 1（中）止めを記録にした。超過が起きると止めの借りができ、書き手が `MONTH_STOP` を書く。未確定を下げる `CHARGE` では解けない。解けるのは月が替わる時と、オーナーの署名つきの `MONTH_RESUME`（その時点で月の `actual + pending` と押さえが上限以下の時だけ）。月の上限を超えた時も止める【確認】。
- 2・3 は試験を足した。Q07 の生き残りの変異 QA1・QA4・QB5 は、両方の UID で止まった【確認】。
- 4 は `DUPLICATE` の記録の鍵と署名を確かめ、決まった外の例外を `SpendStoreError` にまとめた。5 は帳の世代の下限を `register`・`start`・`retry` で確かめるようにした。6 は `fold` の中で鍵と本文の一致を確かめるようにした。7 は G04 の試験の注釈と文書を、時刻表の版に依らない書き方にした。試験の記録には、時刻表の版（`TZDATA system:/usr/share/zoneinfo 2026e`）を残す【確認】。
- 試験は新しく 29（`test_g06b_q07_fixes.py`）。G06b の変異は 23 とも両方の UID で止まった。Q07 の 14 と G02〜G04b の前の変異（101 件に、行が変わった M20 の代わりの M20a を足した計 116 件）は、M20 を除く 115 が両方の UID で止まった【確認】。
- 回帰は両方の UID で 3091 passed。静的な検査と守るものも通った【確認】。
- 途中で 1 つ見つけた。G04b の変異 Q13 が、G06b の木で一度生き残った。拒んだ時に何も保存しないことを確かめる試験を足して、止めた（5.2）。

## 2. 作るもの（設計）

### 2.1 範囲と置き場所

- 直すのは ⑤ の G02〜G04b のコード（`src/agent_core/spend/`）と、その試験・文書。G01 の約束（既存の本番のファイルは変えない。`agent_core.spend` は ⑤ のものなので変えてよい）を守る。
- 新しい試験は `tests/unit/test_g06b_q07_fixes.py`。G04 の試験は注釈だけを直す（7）。

### 2.2 決定 1：止めを記録にする（`MONTH_STOP`・`MONTH_RESUME`）

前の決定（G02 の 9.1 の 1「`MONTH_RESUME` は足さない」）を置き換える。

**新しい記録**

- `MONTH_STOP`：`month`、`stop_no`（その月の何番目の止めか、1 から）、`reason`（`ALLOCATION_OVERRUN` か `OVER_MONTH_CAP`）、`cause_seq`（止めを起こした記録の `seq`）。冪等の鍵は `month_stop:<month>:<stop_no>`。
- `MONTH_RESUME`：`month`、`stop_no`（解く止めの番号）、`stop_hash`（解く `MONTH_STOP` の記録の hash）、`owner_signature`（オーナーの署名）。冪等の鍵は `month_resume:<month>:<stop_no>`。
- オーナーが署名する中身：用途の印 `agent-core/v1/spend-ledger/month-resume` と、`month`・`stop_no`・`stop_hash` の正規の JSON（`chain.month_resume_message`）。`stop_hash` を入れるので、署名はその台帳のその止めにしか使えない。

**止めが起きる時（自動）**

- 月の未確定を含む額 `month_total(m)` を、その月の割り当ての `actual_confirmed + pending_unknown` の和と、その月の押さえ（G04b）の使用額の和とする。
- `CHARGE`・`HOLD_NEXT_MONTH`・`HOLD_SETTLE` を当てた後、その月が記録で止まっていず、止めの借りも無い時に、次のどちらかなら、その月に「止めの借り」（`reason` と `cause_seq`）ができる。
  - (a) `CHARGE` の後、その割り当ての `actual + pending` が `amount_max` を超え、かつ前より増えた（`ALLOCATION_OVERRUN`。E 4.1 の今の規則）。
  - (b) `month_total(m)` が月の上限を超え、かつ前より増えた（`OVER_MONTH_CAP`。設計担当の決定の「`actual + pending` が月の上限を超えた時点」）。
  - (a) を先に見る。「増えた」を条件にするのは、再開の後に、もう数えた超過で直ちに止め直さないため。
- 月が止まっている（`month_stopped`）とは、その月の `MONTH_STOP` が `MONTH_RESUME` より多いか、止めの借りがあること。今の計算（今の `actual + pending`）では決めない。
- 書き手は、`CHARGE`・`HOLD_NEXT_MONTH`・`HOLD_SETTLE` を書いた後に台帳を読み、借りのある月に `MONTH_STOP` を書く（`write_owed_stops`。外からも呼べる）。書く前に止まった（process が落ちた）場合も、借りは記録（止めを起こした記録）から `fold` が毎回同じに作るので、止めは消えない。`MONTH_STOP` は借りがある時だけ、借りと同じ `reason`・`cause_seq` で書ける（`NOT_OWED`・`STOP_MISMATCH`）。

**止めが解ける時**

- 月が替わる時（止めは月ごと）。
- オーナーの署名つきの `MONTH_RESUME`。受け入れるのは、次のすべてを満たす時だけ。
  1. その月が記録で止まっている（`NOT_STOPPED`）。借りだけで `MONTH_STOP` がまだ無い時は、先に `MONTH_STOP` を書く（`resume_month` が書く）。
  2. `stop_no` が最後の止めの番号で、`stop_hash` がその記録の hash（`STOP_MISMATCH`）。
  3. オーナーの確かめの鍵が渡されている（`OWNER_UNVERIFIABLE`）。署名の鍵の id が P1 の鍵の id と違う（`OWNER_KEY_IS_P1`）。署名が合う（`OWNER_SIGNATURE`）。
  4. その時点で `month_total(m)` が月の上限以下（`STILL_OVER`。上限ちょうどは中）。
- 同じ止めの再開は 1 回だけ（鍵）。再開の後に (a)・(b) がまた起きれば、次の番号の止めになる。
- `SpendLedger(owner_verifier=...)` と `fold(entries, verifier, owner_verifier=...)` がオーナーの確かめの鍵を受ける。P1 の鍵と同じ id の鍵は `ValueError("OWNER_KEY_IS_P1")`。オーナーの鍵も G01 の決定 3 のとおり、`Signer` の後ろの HMAC で代える。

### 2.3 決定 2・3：試験を足す

- 2：`DUPLICATE` の答えの道。(i) 読んでから書くまでの間に、別の書き手が同じ鍵で違う中身を書く → `SpendConflictError`。(ii) 保存の口が `DUPLICATE` を記録なしで答える → `SpendStoreError("BAD_RESPONSE")`。Q07 の変異 QA1・QA4 を殺す。
- 3：`allocation_for` に、`run_id` だけを変えた結び付けの写しを渡す → `NOT_BOUND`。変異 QB5 を殺す。
- Q07 の変異が今のコードに同じ形で当たるように、`ledger.py` の `return _same(result.existing, body)` と `raise SpendStoreError("BAD_RESPONSE")`、`binding.py` の `current != binding` の行は変えない。

### 2.4 決定 4：保存の口の答え

- (i) `DUPLICATE` で返る `existing` は、鍵が書こうとした記録の鍵と同じで、P1 の署名が合う時だけ使う。合わなければ `SpendStoreError("DUPLICATE_NOT_VERIFIED")`（結果の分からない側。Run を始めない）。そのうえで中身を比べる（違えば `SpendConflictError`）。
- (ii) `append_conditional` が決まった 3 つの例外の外の例外を投げたら `SpendStoreError("STORE_ERROR")`、`read` が `StoreReadError` の外の例外を投げたら `SpendStoreError("UNAVAILABLE")` にまとめる（元の例外は `__cause__` に残す。握りつぶさない）。
- `APPENDED` の答えは今のまま信じる（設計担当の決定の範囲の外。8 章）。

### 2.5 決定 5：帳の世代の下限

- `register`：`approval_epoch` が帳の世代の下限（`advance_epoch` で上げた値）より古い承認を `EPOCH_STALE` で拒む。
- `start`・`retry`：呼び手の渡す `current_epoch` が下限より小さければ、ほかの確かめの前に `EPOCH_BELOW_FLOOR` で拒む。

### 2.6 決定 6：鍵と本文の一致を `fold` で確かめる

- `fold` は、署名を確かめた後に `entry.idempotency_key == idempotency_key(entry.body)` を確かめる。違えば `SpendIntegrityError("KEY_MISMATCH")`。pydantic の検査を飛ばして作った記録（`model_construct`）にも効く。

### 2.7 決定 7：時刻表の版

- G04 の文書の 2.2 の例と 9 章の 2、G04 の試験の注釈を、冬の Winnipeg の UTC との差（版によって −6 か −5）に依らない書き方にする。試験の判定は、もともと版に依らない（予算の月は UTC の月との遅いほう）。
- 試験の記録に時刻表の版を残す：G04 の試験の module が、使っている時刻表の出どころと版（`TZDATA <出どころ> <版>`）を出す（`-s` の記録に残る）。回帰の script も記録の先頭に版を書く。版の固定は取り込みの時に決める。

## 3. 性質と試験

### 3.1 試験の一覧

`tests/unit/test_g06b_q07_fixes.py`、29 の試験【確認：回帰の数の差 3091 − 3062】。

| 決定 | 性質 | 試験 |
|---|---|---|
| 1 | 超過で `MONTH_STOP` が書かれる（番号・理由・原因の `seq`・鍵） | `test_an_overrun_writes_a_month_stop_record` |
| 1 | 未確定を下げる `CHARGE` で止めは解けない。`ALLOCATE`・`ENVELOPE_OPEN` は `MONTH_STOPPED` | `test_a_charge_that_lowers_the_pending_does_not_lift_the_stop` |
| 1 | 上限の中の `MONTH_RESUME` で解ける | `test_a_resume_inside_the_cap_lifts_the_stop` |
| 1 | 上限の外の `MONTH_RESUME` は `STILL_OVER`。上限ちょうどは中 | `test_a_resume_while_still_over_the_cap_is_refused_and_equal_is_inside` |
| 1 | 次の月は止まっていない | `test_the_next_month_is_not_stopped` |
| 1 | 割り当ての超過が無くても、月の上限を超えれば止まる（`CHARGE`、押さえ）。ちょうどは止まらない | `test_a_month_over_its_cap_stops_without_an_allocation_overrun`、`test_a_hold_that_puts_the_month_over_its_cap_stops_it` |
| 1 | 再開の後は、増える超過だけが止め直す（2 番目の止め） | `test_after_a_resume_only_a_growing_overrun_stops_again` |
| 1 | 再開にはオーナーの署名、最後の止めの番号と hash が要る。止まっていない月は `NOT_STOPPED` | `test_a_resume_needs_the_owner_signature`、`test_a_resume_names_the_last_stop_by_number_and_hash`、`test_a_resume_of_a_month_that_is_not_stopped_is_refused` |
| 1 | P1 の鍵はオーナーの鍵になれない（作る時も、読む時も） | `test_the_p1_key_cannot_be_the_owner_key`、`test_a_resume_signed_with_the_p1_key_is_refused_even_by_a_p1_keyed_reader` |
| 1 | オーナーの確かめの鍵が無いと、再開は読めない・書けない | `test_a_resume_cannot_be_read_without_the_owner_verifier` |
| 1 | 借りの無い `MONTH_STOP`、借りと違う理由・原因の `MONTH_STOP` は信じない | `test_a_month_stop_without_an_owed_stop_is_not_trusted`、`test_a_month_stop_must_carry_the_owed_reason_and_cause` |
| 1 | 書く前に落ちた止めも止める。後で書ける | `test_a_stop_left_unwritten_still_stops_and_is_written_later` |
| （5.2） | 整数の上限を超える押さえは、保存の前に拒み、台帳は読めるまま | `test_a_hold_beyond_the_integer_bound_is_refused_before_it_is_stored`（実装の後に足した） |
| 2 | 別の書き手の同じ鍵・違う中身は `SpendConflictError`。記録なしの `DUPLICATE` は `BAD_RESPONSE` | `test_another_writer_with_the_same_key_and_another_body_is_a_conflict`、`test_a_duplicate_answer_without_the_record_is_a_bad_response` |
| 3 | 変えた写しの結び付けは `NOT_BOUND` | `test_allocation_for_refuses_a_changed_copy_of_the_binding` |
| 4 | `DUPLICATE` の記録の署名が合わない、別の鍵の記録なら `DUPLICATE_NOT_VERIFIED` | `test_a_duplicate_record_with_a_bad_signature_is_not_taken`、`test_a_duplicate_record_of_another_key_is_not_taken` |
| 4 | 決まった外の例外（`OSError`）は `STORE_ERROR`・`UNAVAILABLE`、元の例外は `__cause__` | `test_an_unexpected_append_error_is_a_store_error`、`test_an_unexpected_read_error_is_a_store_error` |
| 5 | 下限より古い承認の登録は `EPOCH_STALE`。下限より小さい `current_epoch` は `EPOCH_BELOW_FLOOR` | `test_register_refuses_an_approval_older_than_the_epoch_floor`、`test_start_and_retry_refuse_a_current_epoch_below_the_floor` |
| 6 | 鍵の持ち主が署名した、鍵と本文の合わない記録は `KEY_MISMATCH` | `test_fold_refuses_a_signed_record_whose_key_does_not_follow_its_body` |
| 7 | 時刻表の出どころと版を出す | `test_the_time_zone_table_is_named_with_its_version`（G04 の試験の module も `TZDATA` の行を出す） |

### 3.2 実装の前の写しとの差

- 実装の前の写し（時刻 2026-12-08T02:37:46Z）：文書、試験、`tz_version.py`、注釈を直した G04 の試験。赤は両方の UID で rc=2（`ImportError: cannot import name 'month_resume_message'`）【確認：`red/`】。
- commit との差【確認：`logs/test_g06b_diff_after_impl.txt`・`logs/test_g04_diff_after_red.txt`・`logs/tz_version_diff_after_impl.txt`】：
  - ruff の指摘による書き方の変更（`pytest.raises` の中を 1 文にする、使わない変数の名、`noqa: T201` を外す、format）。
  - 試験を 1 つ足した（`test_a_hold_beyond_the_integer_bound_is_refused_before_it_is_stored`。5.2）。
  - `tz_version.py` は差なし。
- 4 章の変異の一覧は、実装の前の写しと同じ。

## 4. 変異の一覧（実装の前に決めたもの）

実装の前に、次の 23 の弱め方を決めた。名前と弱め方はここで固定する。実装の後に、各変異をコードの 1 か所に当てる pattern を `mut/muts_g06b.py` に書く。ほかに Q07 の変異 14（`muts_q07.py`）と、G02・G03・G04・G04b の前の変異も、同じ木で走らせ直す。

| 名 | 弱め方 |
|---|---|
| T01 | `month_stopped` を今の計算（割り当ての今の超過）に戻す（記録を見ない） |
| T02 | 止めの借りを作らない（`CHARGE` の後に借りを立てない） |
| T03 | `MONTH_RESUME` が、`month_total` が上限を超えたままでも通る |
| T04 | `MONTH_RESUME` のオーナーの署名を確かめない |
| T05 | `MONTH_RESUME` の `stop_hash` を確かめない |
| T06 | `MONTH_RESUME` が P1 の鍵の id の署名を受け入れる |
| T07 | `MONTH_STOP` を借りが無くても受け入れる |
| T08 | 止めの (b)（月の上限）を見ない |
| T09 | 止めの (a)（割り当ての超過）を見ない |
| T10 | `month_total` が押さえを数えない |
| T11 | 書き手が `CHARGE` の後に借りの `MONTH_STOP` を書かない |
| T12 | `MONTH_RESUME` を当てても止めが解けない |
| T13 | 再開の条件が上限ちょうどを外にする（`<=` を `<`） |
| T14 | 止めの (a) が「増えた」を見ない（再開の後の、増えない `CHARGE` で止め直す） |
| T15 | `DUPLICATE` の `existing` の署名を確かめない |
| T16 | `DUPLICATE` の `existing` の鍵を比べない |
| T17 | `append_conditional` の決まった外の例外を `SpendStoreError` にまとめない |
| T18 | `read` の決まった外の例外を `SpendStoreError` にまとめない |
| T19 | `register` が下限より古い承認を受け入れる |
| T20 | `start` が `current_epoch` を下限と比べない |
| T21 | `retry` が `current_epoch` を下限と比べない |
| T22 | `fold` が鍵と本文の一致を確かめない |
| T23 | オーナーの確かめの鍵が無い `fold` が `MONTH_RESUME` を受け入れる |

## 5. 変異の結果

- 方法：G06 と同じ runner を、安全の確かめを足して使った（`mut/mutate.py`）。作業の写しと basetemp は `/tmp/g06b-work/mut/` の下だけ。`/tmp` の 1777 を、始める前と各変異の後に確かめた（どの記録も 0o1777）【確認】。
- G06b の変異（`mut/muts_g06b.py`、名指しの試験は `test_g06b_q07_fixes.py`）【確認：`mut/muts_g06b_uid*.txt`】：

| UID | 変異の数（4 章） | KILLED | SURVIVED | NOT APPLIED |
|---|---|---|---|---|
| 1000 | 23 | 23 | 0 | 0 |
| 0 | 23 | 23 | 0 | 0 |

- 前の変異と Q07 の変異（`mut/muts_prev_all.py`）【確認：`mut/muts_prev_all_uid*.txt`】：
  - 中身：G02 の 30、G03 の 30、G04 の 25、G04b の 16、Q07 の 14、M20a。各変異で G02・G03・G04・G04b・G06b の試験の file を全部走らせた（Q07 と同じく、名指しの file だけにしない）。

| UID | 数 | KILLED | SURVIVED | NOT APPLIED |
|---|---|---|---|---|
| 1000 | 116 | 115 | 0 | 1（G02 の M20） |
| 0 | 116 | 115 | 0 | 1（G02 の M20） |

- Q07 の生き残りの 3 つは、足した試験が止めた【確認】。
  - QA1：`test_another_writer_with_the_same_key_and_another_body_is_a_conflict`
  - QA4：`test_a_duplicate_answer_without_the_record_is_a_bad_response`
  - QB5：`test_allocation_for_refuses_a_changed_copy_of_the_binding`
- G02 の M20 が当たらないのは、G04b が同じ行に押さえの和を足して形を変えたため（`ce4dca8` でも当たらない）【確認】。同じ弱め方を今の行に当てる M20a を足し、両方の UID で止まった。

### 5.1 変異の時の木と commit

- 最後の変異（2 回目）は commit の前の作業の木で走らせた。始めの時の 14 の file の git hash を記録した。commit `dc998f6` と比べると、13 は同じ。`errors.py` だけが違い、その差は `SpendStoreError` の説明の文に新しい理由を書き足しただけ【確認：`logs/mut_tree_vs_commit.txt`、`logs/errors_docstring_after_mut.diff`】。

### 5.2 1 回目の変異で G04b の Q13 が生き残った

- 1 回目（`mut/run1_*.txt`）では、G04b の Q13（押さえの和を 2^63−1 と比べない）が両方の UID で生き残った。G04b の時（`ce4dca8` より前）には止まっていた【確認】。
- わけ【確認：Q13 を当てた写しで再現した】：
  - Q13 の木では、押さえの記録の確かめが通り、記録が保存される（5 件から 6 件）。
  - その後、書き手が止めの借りを見るために台帳を読み直すと、`_apply` の中の月の和の計算が `AMOUNT_OVERFLOW` を出す。試験は理由だけを見ていたので、すり抜けた。
  - その木では台帳が読めなくなる。
- 正しいコードでは、記録の確かめが保存の前に拒む。拒んだ時に何も保存せず、台帳も読めるままのことを確かめる試験を、G06b の file に足した（実装の後に足した試験）。2 回目では、この試験が Q13 を両方の UID で止めた【確認】。
- 正しいコードの `_apply` は、確かめが和を先に確かめているので、`AMOUNT_OVERFLOW` を出さない【推測：コードを読んでの考え】。`fold` が `_apply` の例外を `SpendIntegrityError` に包まない点は、9 章の 6 に挙げた。

## 6. 回帰と静的な検査

対象はコードの commit `dc998f6` を、作業の木とは別の detached の checkout に出したもの【確認：`reglogs/g06b_head.txt`、未 commit の変更なし】。

| 検査 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（G01 と同じ 68 ファイル）＋ G02・G03・G04・G04b・G05・G06・G06b の試験 | 3091 passed、rc=0 | 3091 passed、rc=0 |

- 3091 = G06 の 3062 ＋ この G の 29【確認：足し算】。
- basetemp は、UID 1000 が `/tmp/g06b-work/u1000/g06b`、UID 0 が `/tmp/g06b-work/root/g06b`（自分専用の深いフォルダ）。`/tmp` は、走らせる前、UID 1000 の後、UID 0 の後のどれも `1777 root:root`【確認：`reglogs/g06b_head.txt`】。
- 時刻表：`tzdata: # version 2026e`（記録の先頭）。試験の記録にも `TZDATA system:/usr/share/zoneinfo 2026e`【確認】。
- 静的な検査（`static.sh`、基点 `ce4dca8`）【確認：`logs/static_dc998f6….txt`】：
  - ruff check は通過。ruff format は 433 files already formatted。
  - mypy は 433 source files で問題なし。
  - lint-imports は 12 kept・0 broken（`spend-ledger-independent` を含む）。
- A の枝の今の先頭 `9689597`（前の G の時の `51b5fa9` から、別のチームが進めた）との merge-tree は、衝突なし・重なるファイルなし【確認：`logs/merge_check_vs_A.txt`】。
- ② の Q07 の場面の script（`q07_scen.py`。読んで、合成の値だけで file や通信を触らないことを確かめた）を、`dc998f6` と同じ木で両方の UID で走らせた。出力は両方の UID で同じ【確認：`logs/q07_scen_g06b_uid*.out`】。
  - `ad16be9` の時との差は、指摘の所だけ【確認：`logs/q07_scen_diff_ad16be9_vs_g06b.txt`】。
    - G02-2：`KEY_MISMATCH`。
    - G02-6：`STORE_ERROR` と `DUPLICATE_NOT_VERIFIED`。
    - G02-7：止まったまま、`ALLOCATE` は `MONTH_STOPPED`。
    - G03-3：`EPOCH_STALE`、`EPOCH_BELOW_FLOOR`。

## 7. 守るもの

- 守るクラス：11 SAME（`static.sh`）【確認】。
- `tests/support/` と `tests/prototypes/c6_foundation/` の差分：この G（`ce4dca8..dc998f6`）でも、`dev/pre-3a` の全体（`d99edf8..dc998f6`）でも無し【確認：`logs/protect_dc998f6.txt`】。
- 変えたファイルは `src/agent_core/spend/` の 7 つ、`tests/unit/test_g04_month_boundary.py`（注釈と、版を出す fixture）、新しい `tests/unit/test_g06b_q07_fixes.py` と `tests/pre3a_support/tz_version.py`【確認】。
- `src/agent_core/` のほかの所、`src/agent_core/types/`、`pyproject.toml`、`docs/STATUS.md`、broker・supervisor・CLI は変えていない【確認】。
- 文書は G02・G03・G04 の review に、G06b の変更の印と 9.2 の決定を足した（文書の commit）。
- 実の通信・課金・外の VM は使っていない。偽の保存の口は file も socket も使わない【確認：コード】。

## 8. 未確認の項目

- オーナーの署名は HMAC で代えている（G01 の決定 3）。HMAC では、確かめの鍵を持つ者（P1）が署名も作れる。そのため、本当の意味での「オーナーだけが解ける」は、非対称の署名（Ed25519 など。依存の承認が要る）に替えるまで成り立たない【推測：HMAC の性質】。G02 の文書の P1 の鍵と同じ限界。
- `APPENDED` の答えは今も保存の口を信じる（設計担当の決定の範囲の外）。本物の保存の口は未確認のまま（G02 の 8 章）。
- 止めの借りがあって `MONTH_STOP` がまだ無い間は、借りで止まる。誰も書かないと、記録は書かれないまま。書き手は `CHARGE`・`HOLD_NEXT_MONTH`・`HOLD_SETTLE` の後と `resume_month` の前に書く。P1 の起動の時に `write_owed_stops` を呼ぶ結線は無い（10 章）。
- 時刻表の版は記録するだけで、固定していない。表の中身が現実の制度と合うかは確かめていない（Q07 と同じ）。
- 帳（`BindingBook`）の世代の下限はメモリの中だけ。再起動の後の下限は、保存の結線で決まる（G03 と同じ）。
- ② の時刻表の走査（`q07_tzscan*.py`）は走らせ直していない。

## 9. 判断を仰ぐ点

いずれも G07 を止めるものではないので、作業を続ける。

1. **止めの条件の読み方**：決定の「`actual + pending` が月の上限を超えた時点」を (b) とした。Q07 の場面（月の上限 10,000 の中で、割り当て 500 に未確定 600）を止めるため、E 4.1 の今の規則 (a)（割り当ての超過）も残した。どちらでも止める。これでよいか。
2. **再開の条件**：決定のとおり「月の `actual + pending`（と押さえ）が月の上限以下」だけを見る。割り当てが超過したままでも、月が上限の中なら再開できる。確定した超過は減らないので、割り当ての超過も見ると、その月は月末まで再開できなくなる。これでよいか。
3. **月の和に押さえを数える**：`month_total` は、未確定と同じく、押さえ（G04b、照合の前は押さえた額）を数える（課金されるかもしれない額）。これでよいか。
4. **止め直しは「増えた」時だけ**：再開の後に、もう数えた超過で直ちに止め直さないため、(a)・(b) とも前より増えた時だけ止める。これでよいか。
5. **再開の前に `MONTH_STOP` を求める**：借りだけで記録の無い止めは、先に `MONTH_STOP` を書いてから再開する（オーナーの署名が止めの記録の hash を指すため）。`resume_month` が自分で書く。
6. **`fold` の中の `_apply` の例外**：今は確かめが先に通るので起きない。ただ、起きた時は `SpendRefusedError` のまま `fold` の外に出る（5.2 の Q13 の木）。`SpendIntegrityError` に包むべきか【提案：包む。取り込みの前に足す】。
7. **オーナーの鍵の置き場と鍵の名**：P1 と別の鍵（別の `key_id`）を求める。置き場と、Ed25519 への切り替えの時期。

## 10. 取り込む時に要る変更

1. **オーナーの再開の道**：オーナーの道具が `chain.month_resume_message` に署名し、P1 が `resume_month` で書く。オーナーの確かめの鍵を P1 に渡す方法と、鍵の置き場（P1 の鍵と別）。非対称の署名に替える時、`Signer` の後ろを替える。
2. **起動の時の止めの書き出し**：P1 の起動と復元（E 34.6）の後に `write_owed_stops` を呼ぶ。
3. **止めと Run**：止まった月の Run を `PAUSED_BUDGET` にする結線（G04 と同じく作っていない）。止めの理由（`ALLOCATION_OVERRUN`・`OVER_MONTH_CAP`）と原因の `seq` をオーナーに見せる。
4. **新しい `SpendStoreError` の理由**：`STORE_ERROR`・`DUPLICATE_NOT_VERIFIED` は、ほかの理由と同じく「確かめられない、Run を始めない」として扱う。本物の保存の口の例外の種類は、取り込みの時の結線で決める（Q07 の 4 の提案）。
5. **帳の世代の下限の保存**：`BindingBook` を Journal に保存する時に、下限も保存する。
6. **時刻表の固定**：`tzdata` の package にするか host の表にするか（新しい依存なら承認が要る）。今は試験の記録に版を残すだけ。
7. 9 章の 6 を決めたら、`fold` の `_apply` を包む。
8. 試験の偽物と `tz_version.py` は `tests/pre3a_support/` に置いた（`tests/support/` は守るため触らない）。