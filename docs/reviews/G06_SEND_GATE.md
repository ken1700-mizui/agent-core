# G06 送信の関門（E 3.2・3.4・30.1・30.3・35、E.Z31・E.Z32・E.Z39）

> 文書の状態：**DRAFT**（2026-12-07 UTC、実装の後に 1・3・5〜10 章を書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- G05 の package `agent_core_egress` に、送信の関門（`gate.py`）と通信の port（`transport.py`）を足した。偽の通信と時計は `tests/pre3a_support/egress_fakes.py`。実の socket・DNS・TLS は使わない【確認】。
- 作ったもの：Receipt の CAS（1 回だけ）、`pep_instance_id`・`revocation_gen`・期限（余裕を足して 2 つの期限の小さい方）・停止・送信の Lease の確かめ、`DISPATCH_STARTED` を最初の呼び出しの前に記録すること、OS が受け取ったバイトで `FAILED_DEFINITE` と `OUTCOME_UNKNOWN` を分けること、書き込みのたびの確かめ直しと回数の上限、書き手を先にする読み書きのロックによる失効（ack は閉じられなかった接続も挙げる）、自動の再試行をしないことと `may_retry_automatically`【確認】。
- 試験は 62（スレッドを使う 2 つは出来事の順で並べ、時間に頼らない。乱数の並びの性質を 30 の種で）。コードの commit は `86c2a38`【確認】。
- 変異は 25 のうち 24 を両方の UID で止めた。S16（書き込みの続きで `revocation_gen` を確かめ直さない）は残った。今の作りでは見分けられない変異（等価な変異）と考える。理由は 5 章【確認：結果。理由は【推測】を含む】。
- 回帰は両方の UID で 3062 passed。静的な検査は通過。守るもの（11 SAME、`tests/support`・C6-A の差分なし）も保った【確認】。
- 実装の途中で 1 つ設計を足した：失効で閉じる時に `close()` が失敗しても、失効は最後まで進み、ack に `close_failed` として挙げる。試験を先に足してから実装を直した（3 章の 3.3）。

## 2. 作るもの（設計）

### 2.1 置き場所と範囲

- G05 の package `agent_core_egress` に `gate.py`（送信の関門）と `transport.py`（通信の port だけ）を足す。実の socket・DNS・TLS は作らない（G01 の決定 5：偽の通信は本物と同じ口を持つプロセスの中の偽物。送った中身を記録し、socket は使わない）。
- 偽の通信は `tests/pre3a_support/egress_fakes.py`（`tests/support/` は守るので触らない）。
- 単調な時計は外から渡す（G01 の決定 6）。休止の時間も数える時計（E 30.1 の候補 `CLOCK_BOOTTIME`）を使うかは取り込みの時に決める。
- P1 の側（消費のトランザクション、Receipt の発行、失効の 2 段階の記録、`OUTCOME_UNKNOWN` の照合）は作らない（G09 と取り込み）。この G は P3（PEP）の側だけ。

### 2.2 通信の port（`transport.py`）

- `Transport.open(destination_id)`：名前解決・接続・TLS（E 30.3 の X0〜X2）を始める最初の呼び出し。失敗は `TransportFailedError`。
- `Connection.write(data)`：OS が受け取ったバイト数を返す。`0` は受け取らなかった。`TransportWouldBlockError` は「後でやり直せ」（EAGAIN）。`TransportFailedError` は失敗。
- `Connection.close()`。

### 2.3 Receipt と関門の状態

- Receipt（P1 が発行して PEP に渡す。E 3.3）：`receipt_id`、`permit_id`、`attempt_id`、`pep_instance_id`、`revocation_gen`、`expires_mono`（Receipt の期限）、`approval_expires_mono`（承認の期限）。期限は PEP の単調な時計の秒。
- Receipt の状態：`ISSUED` → `CLAIMED`（CAS、1 回だけ）→ `USED`（送信を始めた）。`CLAIMED` で確かめが通らなければ `NOT_DISPATCHED`。失効で `ISSUED`・`CLAIMED` は `REVOKED`。
- Attempt の状態（PEP の中）：`DISPATCH_AUTHORIZED` → `DISPATCH_STARTED`（最初の呼び出しを始めた、35.2）→ `REQUEST_SENT_POSSIBLY`（OS が 1 バイト以上を受け取った）→ 書き終えた後に `COMPLETED`（応答を受け取った）か `OUTCOME_UNKNOWN`。途中の終わり：`ABORTED_BEFORE_DISPATCH`（最初の呼び出しの前に止めた）、`FAILED_DEFINITE`（1 バイトも OS に渡していない失敗）、`OUTCOME_UNKNOWN`（1 バイト以上を渡した後の失敗や中断）。

### 2.4 規則

1. **読み書きのロック**（E 3.2）：送信の側は読みのロックを短く持つ。失効の側は書きのロックを持つ。書く側が待っていれば、新しい読み手は待つ（失効を飢えさせない）【提案】。
2. **送信の始まり**（読みのロックの中）：
   1. Receipt を `ISSUED` から `CLAIMED` に CAS（1 回だけ。2 回目と、知らない Receipt は送らずに終わる）。
   2. 確かめ：`pep_instance_id` が自分のもの、`revocation_gen` が今の値、`単調な時計の今 ＋ 余裕 < min(Receipt の期限, 承認の期限)`、停止の状態が `RUNNING`、送信の Lease が有効。1 つでも外れたら `ABORTED_BEFORE_DISPATCH`（Receipt は `NOT_DISPATCHED`）。通信の呼び出しは 1 つもしない。
   3. `DISPATCH_AUTHORIZED`。**`DISPATCH_STARTED` を記録してから** `Transport.open` を呼ぶ（35.2：最初の呼び出しを始めた時点）。Receipt は `USED`。`open` の失敗は `FAILED_DEFINITE`（リクエストの中身は OS に渡していない）。
3. **書き込み**（1 回の書き込みごとに関門に入り直す。35.4）：
   - 入るたびに `revocation_gen`・停止の状態・Lease・期限を確かめ直す。外れたら接続を閉じ、1 バイトも渡していなければ `FAILED_DEFINITE`、渡していれば `OUTCOME_UNKNOWN`。
   - `write` が 0 または「後でやり直せ」なら、まだ渡していない（状態は変えない）。1 以上なら `REQUEST_SENT_POSSIBLY`。書いた後の失敗は `OUTCOME_UNKNOWN`、書く前の失敗は `FAILED_DEFINITE`。
   - 書き込みの呼び出しの回数に上限を置く。超えたら接続を閉じて上と同じく分ける。
4. **失効**（書きのロックの中。E 3.2・35.3）：
   - 新しい `revocation_gen` は今の値より大きいこと（そうでなければ拒む）。
   - `ISSUED`・`CLAIMED` の Receipt をすべて `REVOKED` にする。
   - まだ書き終えていない接続を閉じる（1 バイトも渡していなければ `FAILED_DEFINITE`、渡していれば `OUTCOME_UNKNOWN`）。書き終えた接続（応答を待っているもの）はそのまま。
   - ロックを放してから ack を返す。ack には、失効の前に `DISPATCH_STARTED` になった Attempt の一覧を入れる（照合の対象、E 3.2）。
5. **送信の Lease**（E 3.4・30.1）：P1 が与え、更新する。期限は単調な時計の「今 ＋ TTL」。TTL は上限（仮に 3 秒）を超えない。切れたら新しい送信も書き込みの続きも認めない。
6. **自動の再試行をしない**（30.3）：`send` は失敗の後に開き直さない。再試行は新しい Attempt（新しい Receipt）で行う。自動で再試行してよいかの判定 `may_retry_automatically` は、3 つの条件（課金と副作用が無いとマニフェストが宣言、オーナーが `verified_retry_safe` を登録、予算を新しく予約できる）をすべて満たし、かつモデルの呼び出しでない時だけ真。
7. **再起動**（E 3.4）：新しい関門は新しい `pep_instance_id` を持つ。前の Receipt は `pep_instance_id` が合わないので送らない。

## 3. 性質と試験

### 3.1 試験の一覧

`tests/unit/test_g06_send_gate.py`、62 の試験（関数 29、うち期限の 5 つの場合と乱数の 30 の種を parametrize）【確認：回帰の数の差 3062 − 3000】。

| 性質 | 試験 |
|---|---|
| Receipt は 1 回だけ（CAS）。知らないもの・同じ id の 2 回目の登録は拒む | `test_a_receipt_is_used_once`、`test_unknown_and_duplicate_receipts`、`test_receipts_are_well_formed` |
| 他の PEP の Receipt、古い `revocation_gen` の Receipt は送らない | `test_a_receipt_of_another_pep_instance_is_not_sent`、`test_a_receipt_of_an_older_revocation_generation_is_not_sent` |
| 期限：`今 ＋ 余裕 < min(2 つの期限)`（境目の両側、2 つの期限のどちらでも） | `test_the_deadline_needs_the_margin_on_both_expiries`（5 つの場合） |
| 停止・Lease が無ければ送らない。Lease の TTL は 0 より大きく 3 秒以下 | `test_a_stopped_gate_sends_nothing`、`test_without_a_valid_lease_nothing_is_sent`、`test_the_lease_ttl_is_bounded` |
| 再起動した関門は前の instance の Receipt を送らない | `test_a_restarted_gate_refuses_the_receipts_of_the_old_instance` |
| `DISPATCH_STARTED` は `open` の前。`open` の失敗は `FAILED_DEFINITE` で、開き直さない | `test_dispatch_started_is_recorded_before_the_first_call`、`test_a_failed_open_is_not_retried` |
| 0 バイトと「後でやり直せ」はまだ渡していない。最初の 1 バイトで `REQUEST_SENT_POSSIBLY` | `test_zero_bytes_and_would_block_are_not_sent_yet`、`test_the_first_accepted_byte_makes_the_request_possibly_sent` |
| 1 バイト以上の後の失敗は `OUTCOME_UNKNOWN`、その前は `FAILED_DEFINITE` | `test_a_failure_after_a_byte_is_unknown_and_before_any_byte_definite`、`test_a_check_failing_before_any_byte_is_definite` |
| 書き込みの回数の上限。書き終えた後は `COMPLETED` か `OUTCOME_UNKNOWN` | `test_the_write_calls_are_bounded`、`test_a_written_request_completes_or_becomes_unknown` |
| 書き込みの続きで Lease・停止・期限を確かめ直す | `test_a_lost_lease_stops_the_writes`、`test_a_stop_stops_the_writes`、`test_a_passed_deadline_stops_the_writes` |
| 失効：Receipt を `REVOKED`、新しい世代だけ、書き終えていない接続を閉じて分け、始まっていた Attempt を ack に挙げる | `test_revocation_revokes_the_issued_receipts`、`test_revocation_needs_a_newer_generation`、`test_revocation_closes_unsent_connections_and_lists_what_had_started` |
| 閉じるのに失敗しても失効は進み、ack に挙がる | `test_a_failed_close_still_revokes_and_is_reported`（実装の後に足した。3.3） |
| 自動の再試行は 3 つの条件すべてとモデルでないことが要る | `test_automatic_retry_needs_all_three_conditions_and_no_model_call` |
| 失効は関門の中の送信を待ち、ack の後に新しいものは始まらない（2 つのスレッド） | `test_revocation_waits_for_a_send_inside_the_gate_and_nothing_starts_after_the_ack` |
| 失効がロックを持つ間、新しい送信は待つ。放した後は古い世代なので送らない（2 つのスレッド） | `test_a_new_send_waits_while_revocation_holds_the_gate` |
| 乱数の並び（Receipt・始まり・書き込み・失効・時計・停止を 120 回）で、ack の後に古い世代の `open`・`write` が無い、Receipt の使い回しが無い、閉じた後の書き込みが無い、`OUTCOME_UNKNOWN` は 1 バイト以上を渡したものだけ | `test_random_interleavings_never_send_after_an_ack_or_reuse_a_receipt`（30 の種） |

### 3.2 スレッドの試験の作り

- 偽の通信の `on_open`・`on_close` と、ロックの `on_read_wait`・`on_write_wait`（待ちに入った時に呼ぶ口）で `threading.Event` を立て、出来事の順で 2 つのスレッドを進める。`sleep` は使わない【確認：コード】。
- `WAIT = 10.0` は出来事を待つ上限だけ（壊れた時に試験が止まり続けないため）。S23（ロックが効かない）はこの上限まで待ってから失敗するので、その変異だけ約 10 秒かかる【確認：変異の記録 10.27s】。

### 3.3 実装の後に足した試験と、変えた作り

- 実装を書いている途中で、失効の中で `Connection.close()` が例外を出した時の扱いが決まっていないことに気づいた。先に試験 `test_a_failed_close_still_revokes_and_is_reported` を足し、それが失敗することを見てから実装を直した。
- 直した中身：(1) `Dispatch._end` は、先に状態を分けて（1 バイトも無ければ `FAILED_DEFINITE`、あれば `OUTCOME_UNKNOWN`）から閉じる。`close()` の `TransportFailedError` は捕まえて `close_failed` に記録する（隠さない）。(2) `revoke` は、世代を上げて Receipt を `REVOKED` にしてから接続を閉じる（閉じるのが失敗しても、新しい送信を止める部分は先に済んでいる）。(3) `Ack` に `close_failed`（閉じられなかった Attempt の id）を足した。
- 最初に失敗した時の記録は残していない。代わりに、commit の `gate.py` から `close()` の周りの try/except だけを外した写しで、この試験だけが失敗する（1 failed, 61 passed）ことを再現した【確認：`logs/failed_close_repro.txt`。元の実行ではなく再現】。
- そのほかの実装の前の写しとの差は、ruff の指摘による書き方の変更だけ（assert を 2 行に分ける、長い行を折る、lambda を関数にする）【確認：`logs/test_diff_after_impl.txt`。偽の通信は差なし `logs/fakes_diff_after_impl.txt`】。4 章の変異の一覧は実装の前の写しと同じ【確認：diff】。

## 4. 変異の一覧（実装の前に決めたもの）

実装の前に、次の 25 の弱め方を決めた。名前と弱め方はここで固定する。実装の後に、各変異をコードの 1 か所に当てる pattern を `mut/muts_g06.py` に書く。

| 名 | 弱め方 |
|---|---|
| S01 | CAS が 2 回目の取得を許す（Receipt の使い回し） |
| S02 | `pep_instance_id` を確かめない |
| S03 | 始まりで `revocation_gen` を確かめない |
| S04 | 期限の確かめに余裕を足さない |
| S05 | 期限の確かめが Receipt の期限だけを見る（承認の期限を見ない） |
| S06 | 停止の状態を確かめない |
| S07 | 始まりで Lease を確かめない |
| S08 | Lease の TTL の上限を確かめない |
| S09 | 失効で `ISSUED` の Receipt を `REVOKED` にしない |
| S10 | 失効でまだ書き終えていない接続を閉じない |
| S11 | 失効で今の値以下の `revocation_gen` を受け入れる |
| S12 | `DISPATCH_STARTED` を `open` が成り立った後に記録する（`open` の失敗が `ABORTED_BEFORE_DISPATCH` になる） |
| S13 | 0 バイトの書き込みを「渡した」と数える |
| S14 | 「後でやり直せ」を「渡した」と数える |
| S15 | 一部を書いた後の失敗を `FAILED_DEFINITE` にする |
| S16 | 書き込みの続きで `revocation_gen` を確かめ直さない |
| S17 | 書き込みの続きで Lease を確かめ直さない |
| S18 | 書き込みの続きで停止の状態を確かめ直さない |
| S19 | 書き込みの続きで期限を確かめ直さない |
| S20 | `open` の失敗の後に 1 回だけ自動で開き直す |
| S21 | `may_retry_automatically` がモデルの呼び出しを許す |
| S22 | `may_retry_automatically` がオーナーの登録を見ない |
| S23 | 読みのロックが書きのロックを待たない（ロックが効かない） |
| S24 | 失効で閉じた接続を、書いた量によらず `FAILED_DEFINITE` にする |
| S25 | ack が、失効の前に始まった Attempt を挙げない |

## 5. 変異の結果

- 方法はこれまでの G と同じ（証拠の `mut/mutate.py`、pattern は `mut/muts_g06.py`）。
- 結果【確認：`mut/mut_uid1000.txt`・`mut/mut_uid0.txt`】：

| UID | 変異の数（4 章） | KILLED | SURVIVED | NOT APPLIED |
|---|---|---|---|---|
| 1000 | 25 | 24 | 1（S16） | 0 |
| 0 | 25 | 24 | 1（S16） | 0 |

| 名 | 止めた試験（最初に失敗したもの） |
|---|---|
| S01 | `test_a_receipt_is_used_once` |
| S02 | `test_a_receipt_of_another_pep_instance_is_not_sent` |
| S03 | `test_a_receipt_of_an_older_revocation_generation_is_not_sent` |
| S04 | `test_the_deadline_needs_the_margin_on_both_expiries[1000.5-1200.0-EXPIRED]` |
| S05 | `test_the_deadline_needs_the_margin_on_both_expiries[1200.0-1000.5-EXPIRED]` |
| S06 | `test_a_stopped_gate_sends_nothing` |
| S07 | `test_without_a_valid_lease_nothing_is_sent` |
| S08 | `test_the_lease_ttl_is_bounded` |
| S09 | `test_revocation_revokes_the_issued_receipts` |
| S10・S24・S25 | `test_revocation_closes_unsent_connections_and_lists_what_had_started` |
| S11 | `test_revocation_needs_a_newer_generation` |
| S12・S20 | `test_dispatch_started_is_recorded_before_the_first_call` |
| S13・S14 | `test_zero_bytes_and_would_block_are_not_sent_yet` |
| S15 | `test_a_failure_after_a_byte_is_unknown_and_before_any_byte_definite` |
| S16 | **止まらなかった**（62 passed） |
| S17 | `test_a_lost_lease_stops_the_writes` |
| S18 | `test_a_stop_stops_the_writes` |
| S19 | `test_a_passed_deadline_stops_the_writes` |
| S21・S22 | `test_automatic_retry_needs_all_three_conditions_and_no_model_call` |
| S23 | `test_a_new_send_waits_while_revocation_holds_the_gate`（約 10 秒、3.2） |

### 5.1 S16 が残った理由

- S16 は、書き込みの続き（`Dispatch.step`）での `revocation_gen` の確かめ直しを外す。
- 今の作りでは、世代が変わるのは `revoke` の中だけで、`revoke` は書きのロックの中で、まだ書き終えていない接続を持つ Attempt をすべて終わらせる（`_end`）。`step` は読みのロックを取ってから、終わった Attempt なら何もせずに戻る。だから、`step` が確かめ直しまで進む時には、その Attempt の Receipt の世代は必ず今の世代と同じで、この確かめが外れる場面は作れない【推測：コードを読んでの考え。外れる場面を作る試験は書けなかった】。
- つまり S16 は振る舞いを変えない変異（等価な変異）と考える。確かめ直しは、`revoke` の閉じ方が将来変わった時（例：閉じるのを後に回す）の守りとして残す。4 章の一覧は変えていない。
- 判断を仰ぐ点（9 章の 4）に挙げる。

- 変異は commit の前の作業の木で走らせた。変異の時の 4 つのファイルは commit `86c2a38` のものと同じ【確認：`logs/mut_tree_vs_commit.txt`、git の hash が一致】。

## 6. 回帰と静的な検査

対象はコードの commit `86c2a38` を、作業の木とは別の detached の checkout に出したもの【確認：`reglogs/g06_head.txt`、未 commit の変更なし】。

| 検査 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（G01 と同じ 68 ファイル）＋ G02・G03・G04・G04b・G05・G06 の試験 | 3062 passed、rc=0 | 3062 passed、rc=0 |

- 3062 = G05 の 3000 ＋ この G の 62【確認：足し算】。
- 1 回目は G03 の試験のファイル名を間違えて渡し（`test_g03_run_plan.py`、無いファイル）、走らずに rc=2 で終わった（UID 1000 の記録で確かめた。その記録は消した）。正しい名前（`test_g03_spend_approval.py`）で走らせ直した。上の表は走らせ直したもの【確認】。
- 静的な検査（`static.sh`、基点 `5664049`）：ruff check 通過、ruff format 431 files already formatted、mypy 431 source files で問題なし、lint-imports 12 kept・0 broken【確認：`logs/static_86c2a38….txt`】。新しいファイルは G05 で足した契約 `core-does-not-import-egress` の範囲に入る（package が同じ）。
- `/tmp` は回帰の後に `drwxrwxrwt`（root の基点は `/tmp/g06-root/<名>`）【確認】。回帰の前は記録していない。
- A の枝（`impl/phase-2-evaluation` 51b5fa9）との merge-tree は衝突なし、重なるファイルなし【確認：`logs/merge_check_vs_A.txt`】。

## 7. 守るもの

- 守るクラス：11 SAME（`static.sh`）【確認】。
- `tests/support/` と `tests/prototypes/c6_foundation/` の差分：この G（`5664049..86c2a38`）でも、`dev/pre-3a` の全体（`d99edf8..86c2a38`）でも無し【確認：`logs/protect_86c2a38.txt`】。
- 変えたファイルは新しい 4 つだけ（`src/agent_core_egress/gate.py`・`transport.py`、`tests/pre3a_support/egress_fakes.py`、`tests/unit/test_g06_send_gate.py`）。`src/agent_core/`・`pyproject.toml`・既存の試験は変えていない【確認】。
- 実の通信・課金・外の VM は使っていない。偽の通信は socket を開かない【確認：コード】。

## 8. 未確認の項目

- C1 12.2 は読んでいない。この G の規則と食い違いが無いかは確かめていない。
- TLS の上での「OS が 1 バイト受け取った」の意味【推測】：実の接続では、TLS の握手（ClientHello など）がリクエストの前に出る。`write` が返すのが暗号化の層に渡した平文のバイト数か、OS に渡した暗号文のバイト数かで、`REQUEST_SENT_POSSIBLY` に移る時点が変わる。この G は「`write` が 1 以上を返した」で数えるだけ。実の通信の作り（取り込み）で決める。
- 休止（OS の sleep）の扱い：E 30.1 は休止の時間も数える時計（`CLOCK_BOOTTIME`）と、休止から戻った時の Lease の取り直しを挙げている。この G は時計を外から渡すだけで、休止の検出も Lease の取り直しも作っていない。
- スレッドの試験は CPython（GIL あり）でだけ走らせた。GIL の無い Python では確かめていない。`_stopped`・`_lease_until` はロックの外で書くので、GIL の無い環境では見え方を確かめる必要がある【推測】。
- 実の `EAGAIN`・一部の書き込み・接続の切れ方は、偽の通信の台本（`write_scripts`）で真似ただけ。

## 9. 判断を仰ぐ点

1. **停止と Lease の切れ目に ack が無い**：`set_stopped` と Lease の期限は、次の書き込みの確かめで効く（書いている最中の 1 回の `write` は止めない）。失効と違って、書きのロックを取らず、ack も返さない。【提案】停止も失効と同じく書きのロックの中で行い、ack（始まっていた Attempt の一覧）を返す形にするか、今のまま「次の確かめで効く」でよいか。
2. **ack の `started_before` は古い世代の Attempt をすべて挙げる**：既に `COMPLETED`・`FAILED_DEFINITE` のものや、前の失効で挙げたものも入る（多めに挙げる、安全側）。【提案】今のままにし、照合済みのものを除くのは P1 の側（取り込み）で行う。
3. **閉じられなかった接続（`close_failed`）の扱い**：今は Attempt を終わったものとして分け、ack に挙げるだけ。【提案】P1 は `close_failed` を受けたら、その PEP を止めて新しい `pep_instance_id` で起こし直す（E 3.4 の再起動）。
4. **S16（等価な変異）**：書き込みの続きでの `revocation_gen` の確かめ直しは、今の作りでは効く場面が無い。守りの重ねとして残すか、外して作りを簡単にするか。【提案】残す（5.1）。
5. **仮の値**：期限の余裕（試験は 0.5 秒）、Lease の TTL の上限 3 秒（E 3.4 の仮の値）、書き込みの回数の上限 64。正式な値。
6. **書き手を先にする読み書きのロック**（2.4 の 1、【提案】のまま）：失効を飢えさせないために、書き手が待っていれば新しい読み手を待たせる。この決め方でよいか。

## 10. 取り込む時に要る変更

1. **P1 の側**：Receipt の発行（消費のトランザクションの中）、失効の 2 段階の記録、`OUTCOME_UNKNOWN` と `started_before` の照合、Lease の定期の更新（仮に 1 秒ごと）と PEP への渡し方（IPC）。G09 と取り込みで作る。
2. **`DISPATCH_STARTED` を残る記録にする**：この G では関門の中の状態（メモリ）だけ。取り込みでは、`open` を呼ぶ前に journal に書いて fsync する（35.2 の「最初の呼び出しの前に記録」を再起動の後も保つ）。
3. **実の通信**：`Transport` の実の作り（名前解決・接続・TLS、E 30.3 の X0〜X2、非同期の書き込みと `EAGAIN`）。`DISPATCH_STARTED` は名前解決の前に置く。8 章の TLS のバイトの数え方を決める。
4. **時計**：`MonotonicClock` の実の作り（`CLOCK_BOOTTIME` か `CLOCK_MONOTONIC` か）と、休止から戻った時の Lease の取り直し（E 30.1）。
5. **停止の入り口**：P1 の停止・kill switch から `set_stopped` への道。9 章の 1 の決定によっては、停止も書きのロックと ack の形にする。
6. **G05 とのつなぎ**：`send` に渡す `wire` は G05 の `build_http11` の出力で、`egress_check` と最終の検査を通ったもの。Receipt と `SealedRequest`（`request_hash`）・Permit を結ぶ確かめ（同じリクエストか）はこの G に無い。取り込みで Receipt に `request_hash` を持たせて、`begin` で比べる。
7. **型の置き場**：`Receipt`・`AttemptState` は新しい package の中にある（G01 の決定 4）。E 3.3・3.1 の正式な型と合わせ、本番の型のファイルに移すかを取り込みで決める。
8. **読みのロックは入れ子にできない**：送信のスレッドの中から `revoke` を呼ぶと止まり続ける。取り込みでは、失効は別のスレッド（P1 からの知らせを受ける側）から呼ぶ。
9. **仮の値**：期限の余裕、Lease の TTL、書き込みの回数の上限（9 章の 5）を設定に出す。
10. import の向き：新しい契約は要らない（G05 の `core-does-not-import-egress` が `agent_core_egress` 全体を覆う）。