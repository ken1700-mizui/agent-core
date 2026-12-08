# G06d Q09 の低い所見の直し（再開の署名の台帳の id・止めの書き残し・試験の穴・変異の runner）

> 文書の状態：**DRAFT**（2026-12-08 UTC。実装の前に 2〜4 章を書いた。1・5 章以降は実装と試験の後に書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 元：② の Q09（`agent-core-evidence` `claude/q09-evidence` `b9e3fab` の `reviews/q09/Q09_REPORT.md`、点検の木 `ad87529`）と、設計担当の決定 1〜4（`instruction/G06d_instruction.md`）。G06c を受け取った後の設計担当の追加の決定 1〜5（`instruction/G06d_instruction_2.md`。受け取った文は「停止中は ENVELOPE_CLOSE・C」の所で切れていた。切れた後ろは「今のままでよいもの」の G07 の 2 以降なので、直すものには関わらないと読んだ【推測】）。
> 始めの木：`dev/pre-3a` `f5454f6`（G06c の文書の commit）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- **決定 1**：再開の署名の中身と `MONTH_RESUME` の本文に台帳の id（`ledger_id`）を入れた。同じ記録を持つ 2 つの台帳で、片方の署名は他方の止めを解かない（`LEDGER_MISMATCH`・`OWNER_SIGNATURE`）【確認：試験】。
- **決定 2**：止めの書き込みだけが失敗した時は `SpendStopPendingError`（`CHARGED_STOP_PENDING`・`HELD_STOP_PENDING`・`SETTLED_STOP_PENDING`）を返す。本文は保存済みで、呼び手は本文を書き直さない。後で止めを書く 4 つの道も試験した【確認】。
- **決定 3**：Z5・Z6・Z9・Z10 を殺す試験を足した。Z1・Z8 は振る舞いが変わらない変異で、理由は 5.3【確認：変異と読んで】。
- **決定 4**：変異の runner は回帰と同じ marker と `-W error::ResourceWarning` を使い、`&` を使わず順に走らせ、SIGINT・SIGHUP を既定に戻す wrapper（`tools/sigdfl.py`）を通す。SigIgn を記録した（pytest は `0000000001001000`）【確認】。
- **追加の決定 1〜5**：押さえの和は `amount_max` 以下（`HOLDS_ABOVE_ALLOCATION`）。関門の停止は書きのロックの中で行い、始まった送りを挙げた ack を返す（`stop()`・`resume()`）。`fold` の中の `_apply` の例外は `SpendIntegrityError`。管理用の通信は読みと書きを別に数え、P1 は持っている記録の次からだけ読む。メッセージの定めの 2 つの写しが同じことを試験した【確認】。
- 結果：G06d の変異 29 件は両 UID とも全部 KILLED。Q09 の 11 件は Z1・Z8 だけが生き残った（振る舞いが変わらない変異）。前の G の 307 件は、振る舞いが変わらない S16R・S18 のほかは殺された（代えの形を含む）。回帰は両 UID とも 3396 passed。
- 外の契約（`pyproject.toml` の契約、`tests/support`、C6-A、守るクラス）は変えていない【確認】。

## 2. 作るもの（設計）

### 2.1 決定 1：再開の署名に台帳の id を入れる

- 今の署名の中身（`chain.month_resume_message`）は `month`・`stop_no`・`stop_hash` だけ。記録の hash は seq・前の hash・鍵・本文だけから決まり、HMAC は決まった値になる。だから、同じ鍵で同じ記録を持つ 2 つの台帳では、止めの hash も署名も同じになり、A の止めへの署名が B の止めを解く（Q09 の S5）【確認：Q09 の場面と、読んで】。
- 直し：
  - `MONTH_RESUME` の本文に `ledger_id`（`Ident` の形）を足す。
  - 署名の中身に `ledger_id` を入れる：`month_resume_message(*, ledger_id, month, stop_no, stop_hash)`。
  - 台帳を読む側（`fold`・`SpendLedgerState`）は、自分の台帳の id を持つ。`_check_resume` は、`OWNER_UNVERIFIABLE` の確かめの後に、本文の `ledger_id` が自分の id と違えば `LEDGER_MISMATCH` で拒む。署名を確かめる中身は、自分の id で作る。
  - `fold(..., owner_verifier=..., ledger_id=...)` と `SpendLedger(..., owner_verifier=..., ledger_id=...)`：オーナーの確かめの鍵を渡すなら、台帳の id も要る（無ければ `ValueError("LEDGER_ID_REQUIRED")`）。id の形が `Ident` でなければ `ValueError("BAD_LEDGER_ID")`。
  - `SpendLedger.ledger_id` で id を読める（オーナーが署名する中身を作るため）。台帳の id を持たない `SpendLedger` の `resume_month` は、本文を作る前に `SpendRefusedError("OWNER_UNVERIFIABLE")` で拒む。
- 確かめの順：`NOT_STOPPED` → `STOP_MISMATCH`（番号）→ `STOP_MISMATCH`（hash）→ `OWNER_UNVERIFIABLE` → `LEDGER_MISMATCH` → `OWNER_KEY_IS_P1` → `OWNER_SIGNATURE` → `STILL_OVER`。
- 台帳の id は誰が決めるか：台帳ごとに一意の値を、P1 と読み手の設定に置く（取り込みの時の結線。10 章）。同じ id を 2 つの台帳に設定すれば、署名から見て同じ台帳になる。これは限界として 8 章に書く。
- 鎖の始まり（`GENESIS_HASH`）に id を混ぜる案もある。ただ、記録の形と全部の hash が変わり、決定の範囲（署名の中身）より大きい。今は採らない（9 章の判断の点）。

### 2.2 決定 2：止めの書き込みだけが失敗した時の答え

- 今：`charge`・`hold_next_month`・`settle_hold` は、本文を書いた後に `write_owed_stops()` を呼ぶ。止めの追記だけが `StoreWriteError` になると、本文は保存済みなのに `SpendStoreError("WRITE_FAILED")` が出る。呼び手には「`CHARGE` を書けなかった」と読める（Q09 の S7）【確認：Q09 の場面と、読んで】。
- 直し：新しい例外 `SpendStopPendingError(SpendLedgerError)` を作る。
  - `SpendStoreError` の子にしない（「書けなかった、書き直す」の扱いに入らないため）。
  - 持つもの：`reason`、`entry`（保存した本文の記録）、`store_reason`（止めの書き込みで出た `SpendStoreError` の理由）。元の例外は `__cause__`。
  - 理由は本文の種類で決める：`CHARGE` は `CHARGED_STOP_PENDING`、`HOLD_NEXT_MONTH` は `HELD_STOP_PENDING`、`HOLD_SETTLE` は `SETTLED_STOP_PENDING`。
  - 包むのは `write_owed_stops()` の `SpendStoreError` だけ。`SpendIntegrityError`・`SpendRefusedError`・`SpendConflictError` は包まずにそのまま出す（台帳が信じられない時などに「書けた」と言わないため）。
- 止めが書けていなくても、借りの止めで月は止まっている（G06b）。だから、お金の危険は無い。
- 止めを後で書き出す道（どれも試験にする）：
  1. `write_owed_stops()` を呼ぶ。
  2. 同じ `charge_id` の `charge` を呼び直す（冪等に同じ記録を返し、止めを書く）。書き直しではなく、呼び直しで止めが書けることを示す。
  3. 次の `CHARGE`・`HOLD_NEXT_MONTH`・`HOLD_SETTLE` の書き込み（その後で止めを書く）。
  4. `resume_month`（先に借りの止めを書く。2.3 の Z10）。
- `hold_next_month` の説明を直す：`HELD_STOP_PENDING` の時は押さえは書けている。止まるのは押さえの月で、押さえはそれで拒まれない。

### 2.3 決定 3：Q09 の生き残りの変異

- 試験を足して殺すもの：
  - Z5（止まっている月にも 2 つ目の止めの借りを立てる）：止まっている間に超過が増えても、`MONTH_STOP` は 1 つのまま、`owed_stops()` は空、番号 1 の再開が通る。
  - Z6（`HOLD_SETTLE` が止めの借りを立てない）：押さえ 400 を 1,200 で精算して、押さえの月が上限を超えると止まる（`OVER_MONTH_CAP`、`cause_seq` は精算の記録）。
  - Z9（`settle_hold` の後に借りの止めを書かない）：`settle_hold` が返った時に、`MONTH_STOP` が記録されている。
  - Z10（`resume_month` が先に借りの止めを書かない）：
    - 別の月に書かれていない借りがある時、`resume_month` がそれを先に書く。
    - 同じ月で、再開の後に新しい止めの借りがある時、古い番号の再開は、止めが書かれた後に `STOP_MISMATCH` で拒まれる（`NOT_STOPPED` ではない）。
- 文書に理由を書くもの（振る舞いが変わらない）：
  - Z1（月の上限の止め (b) の「増えた」を見ない）と Z8（上限の無い月でも再開できる）。理由は 5 章に書く（実装の後に、読んで確かめる）。

### 2.4 決定 4：変異と回帰の runner

- 変異の runner（`tools/mutate.py`）：
  - 回帰と同じ印の除外 `-m "not privileged and not sandbox and not simulation and not e5 and not e6"` と `-W error::ResourceWarning` を付ける。
  - pytest は wrapper（`tools/sigdfl.py`）を通す。wrapper は SIGINT と SIGHUP を既定に戻し、`/proc/self/status` の `SigIgn` を出してから exec する。runner は変異ごとの行に `SigIgn` を書く。
  - 判定：rc 0 は SURVIVED。rc 1 で失敗の行があれば KILLED。それ以外（収集の誤り、文法の誤り、rc 2〜5）は ERROR として、KILLED に数えない（G06c の S12 の偽の KILLED を防ぐ）。
- 並べて走らせない：`&` を使わず、変異の組と UID を 1 つずつ順に走らせる（`tools/run_mut.sh`）。
- 回帰の runner（`tools/reg_g.sh`、`tools/nonroot.sh`、`tools/root.sh`）：pytest を同じ wrapper で走らせ、記録の先頭に `SigIgn` を書く。`nonroot.sh`・`root.sh` も証拠に入れる。
- 長い走り（変異・回帰）は、外側の script も wrapper を通して始める。期待する `SigIgn` は `0000000001001000`（SIGPIPE と SIGXFSZ だけ。SIGINT・SIGHUP は無視しない）。
- basetemp は自分専用の深いフォルダ（`/tmp/g06d-work/...`）。`/tmp` が 1777 であることを、走らせる前と後で確かめる。

### 2.5 追加の決定 1（G06c の 2）：1 つの割り当ての押さえの和は `amount_max` 以下

- `HOLD_NEXT_MONTH` の確かめに足す：その割り当ての押さえ（どの月のものも）の使用の和に新しい額を足した値が `amount_max` を超えれば `HOLDS_ABOVE_ALLOCATION` で拒む。ちょうどは通す。
- 押さえの使用は、精算の前は額、精算の後は `kept`（月の和と同じ数え方）。精算で `kept` が額より小さくなれば、その分の余地が戻る。
- `HOLD_SETTLE` は拒まない（起きた請求の記録なので）。精算で和が `amount_max` を超えた後は、その割り当ての新しい押さえが拒まれる。
- 確かめの順：`UNKNOWN_ALLOCATION` → `HOLD_MONTH_NOT_LATER` → `HOLD_ABOVE_ALLOCATION` → `HOLD_ID_EXISTS` → `HOLD_EXISTS` → `HOLDS_ABOVE_ALLOCATION` → `AMOUNT_OVERFLOW`。

### 2.6 追加の決定 2（G06 の 1）：停止も書きのロックの中で行い、ack を返す

- `SendGate.set_stopped(bool)` を、`stop() -> Ack` と `resume()` に分ける。どちらも書きのロックの中で行う。
- `stop()`：止めの印を立て、書き終わっていない送りの接続を閉じ（理由 `STOPPED`。1 バイトでも受け付けられていれば `OUTCOME_UNKNOWN`）、ロックを放してから ack を返す。
  - ack の `revocation_gen` は今の世代。
  - `started_before` は、`DISPATCH_STARTED` に達した送りをすべて挙げる（G06 の 2 の「多めに挙げる」と同じ）。
  - `close_failed` は、閉じられなかった送り。
- だから、`stop()` がロックを取った時に始まっていなかった書き込みは、ack の後には始まらない。ロックを取った時に書いている最中の 1 回の `write` は、終わるまで `stop()` が待つ。
- Lease の期限は時刻で切れるので、ロックを取らない（次の確かめで効く。今のまま）。

### 2.7 追加の決定 3（G06b の 6）：`fold` の中の `_apply` の例外は `SpendIntegrityError`

- `fold` は、`check` を通った記録の `_apply` で例外が出たら、`SpendIntegrityError` に包む。`SpendRefusedError` は `RULE:<理由>`、ほかの例外は `APPLY_ERROR`。元の例外は `__cause__`。
- 今は `check` が先に通るので起きない。試験は白箱（`_apply` の中で例外を起こす）で示す。

### 2.8 追加の決定 4（G07 の 3）：管理用の通信の回数

- (a) P3 は、読み（`LEDGER_READ`）と書き（`LEDGER_APPEND_CONDITIONAL`）を別に数える。上限は `READ_RATE_LIMIT = 60`・`APPEND_RATE_LIMIT = 60`（どちらも 3600 秒。PROVISIONAL のまま）。
  - 大きすぎる要求と形の悪い要求は、どちらの op か決められないので、書きの側に数える（厳しい側）。
  - 数える順：相手が P1 か → 要求を読んで op を決める → その側を数える（上限なら `RATE_LIMITED`）→ 大きさ（`TOO_LARGE`）→ 形（`BAD_REQUEST`）。数えた後に拒んだ要求も数える（今と同じ）。
- (b) P1 の `LedgerAdminStore` は、読んだ記録を持つ。読みは、持っている記録の次（`head_seq + 1`）からだけ P3 に頼み、持っている記録と合わせて返す。
  - 読みが途中で失敗したら、その読みで得た記録は持たない（次の読みは前の `head_seq + 1` から）。
  - いくつかの手が同時に読んでもよいように、持っている記録は、seq 1 からのより長い並びでだけ置き換える（帳は伸びるだけ）。spend の package は標準の library の許された module だけを import するので（G02 の試験）、ロックは使わない。
  - 頼む記録は今と同じく連続であることを確かめる（`NOT_CONTIGUOUS`）。
  - P1 は読んだ記録を毎回 `fold` で確かめ直す（今と同じ）。持っている記録は、P1 が前に読んで確かめたもの。
  - P3 の帳が持っている記録より短くなっても、P1 はそれを受け入れない（次の書き込みは head が合わず `NOT_CONFIRMED`）。巻き戻しを見つけるのは外の witness（G09）。

### 2.9 追加の決定 5（G07 の 6）：メッセージの定めの 2 つの写しが同じことを試験で確かめる

- 両方の module に、メッセージの定めを名前の付いた値として置く：`PROTO`、`APPEND`・`READ`（op の名）、要求の欄の集まり（`APPEND_FIELDS`・`READ_FIELDS`）、答えの種類（`ANSWERS`）、答えの欄の集まり（`APPEND_RESULT_FIELDS`・`READ_RESULT_FIELDS`）、`APPEND_STATUSES`、大きさの上限。client はこれらの値を使って要求を作り、答えを確かめる。
- 試験で、2 つの写しの値が同じこと、`APPEND_STATUSES` が `AppendStatus` と同じこと、P3 の `ENTRY_KINDS` が spend の記録の種類と同じことを確かめる。
- 共通の package にまとめるのは取り込みの時（今のまま）。

## 3. 試験の方針

- 新しい試験の file：`tests/unit/test_g06d_q09_fixes.py`。手助けの関数は G06b の試験から写す（試験の module から import しない）。
- 決定 1：同じ P1 の鍵で、同じ記録を持つ 2 つの台帳（id だけ違う）を作り、どちらも止める。止めの hash が同じことを確かめる。A への署名は A の止めを解き、B では解かない（本文の id が A なら `LEDGER_MISMATCH`、本文の id を B に替えれば `OWNER_SIGNATURE`）。`fold` で読んでも同じ。id なしでオーナーの鍵を渡すと `LEDGER_ID_REQUIRED`。id の形が悪ければ `BAD_LEDGER_ID`。
- 決定 2：止めの追記だけを失敗させ、`SpendStopPendingError` の理由・`entry`・`store_reason`・`__cause__` を確かめる。`SpendStoreError` ではないことも確かめる。台帳に本文があり、月は止まっている。後で書き出す 4 つの道。`HOLD_NEXT_MONTH`・`HOLD_SETTLE` の理由。止めの書き込みの間に台帳が壊れた時は `SpendIntegrityError` のまま出る。
- 決定 3：2.3 のとおり。
- 追加の決定 1〜5：2.5〜2.9 のとおり。停止のロックは、G06 の失効の試験と同じく、書いている最中の `write` を止めた fake の transport で示す。`_apply` の例外は白箱（`monkeypatch`）。
- 前の試験で、追加の決定で仕様が変わる所（`set_stopped`、押さえの和、回数の数え方）も直す（6.2）。
- 期待を緩めた試験は作らない。理由の文字まで比べる。
- 前の試験で直すもの：`MONTH_RESUME` の本文と署名の中身に `ledger_id` が要るので、G06b の試験の手助けと、`month_resume_message`・`MonthResume` を直に使う所。`WRITE_FAILED` を期待していた試験があれば、それも（6.2 に表で書く）。

## 4. 変異の一覧（実装の前に決めた）

G06d の変異（`mut/muts_g06d.py`）。名指しの試験は spend の試験の file 全部（G02、G03、G04、G04b、G06b、G06c の spend の部分を含む file、G06d）。

| 名 | 変える所 | 殺すはずの試験 |
|---|---|---|
| V01 | `month_resume_message` の中身から `ledger_id` を外す | 2 つの台帳の試験（B で `OWNER_SIGNATURE` にならず解ける） |
| V02 | `_check_resume` の `LEDGER_MISMATCH` の確かめを外す | 本文の id が A の時の理由（`LEDGER_MISMATCH`） |
| V03 | `fold` の `LEDGER_ID_REQUIRED` を外す | `fold` に id なしでオーナーの鍵を渡す試験 |
| V04 | `SpendLedger` の `LEDGER_ID_REQUIRED` を外す | `SpendLedger` に id なしでオーナーの鍵を渡す試験 |
| V05 | `resume_month` の id なしの確かめを外す | id の無い台帳での再開（`OWNER_UNVERIFIABLE`） |
| V06 | `_write_then_stops` が止めの失敗を包まない（元の `WRITE_FAILED`） | 止めの書き込みの失敗の試験 |
| V07 | `SpendStopPendingError` を `SpendStoreError` の子にする | `SpendStoreError` ではない確かめ |
| V08 | `entry` を付けない（`None`） | `entry` が保存した記録である確かめ |
| V09 | 理由をいつも `CHARGED_STOP_PENDING` にする | `HOLD_NEXT_MONTH`・`HOLD_SETTLE` の理由 |
| V10 | `SpendLedgerError` を広く包む | 止めの書き込みの間に台帳が壊れた時の `SpendIntegrityError` |
| V11 | `store_reason` を空にする | `store_reason` の確かめ |
| V12 | `fold` が読み手の id の形を確かめない | `BAD_LEDGER_ID` の試験 |

追加の決定の変異（同じ `mut/muts_g06d.py` に足す。実装の前に決めた）。

| 名 | 変える所 | 殺すはずの試験 |
|---|---|---|
| V13 | 押さえの和の確かめを外す | 和が `amount_max` を超える押さえの拒否 |
| V14 | 和がちょうど `amount_max` でも拒む（`>=`） | ちょうどの押さえが通る試験 |
| V15 | 和を精算の前の額で数える（`kept` を見ない） | `kept` が小さい精算の後に余地が戻る試験 |
| V16 | 和をほかの割り当ての押さえも入れて数える | ほかの割り当ての押さえは数えない試験 |
| V17 | `stop()` が書きのロックを取らない | 書いている最中の `write` を `stop()` が待つ試験 |
| V18 | `stop()` が書き終わっていない接続を閉じない | `stop()` の後の接続と状態の試験 |
| V19 | `stop()` の ack が始まった送りを挙げない | ack の `started_before` の試験 |
| V20 | `stop()` が止めの印を立てない | `stop()` の後の `begin` が `STOPPED` の試験 |
| V21 | `resume()` が止めの印を下ろさない | `resume()` の後に送れる試験 |
| V22 | `fold` が `_apply` の `SpendRefusedError` を包まない | `RULE:<理由>` の試験 |
| V23 | `fold` が `_apply` のほかの例外を包まない | `APPLY_ERROR` の試験 |
| V24 | P3 が読みと書きを同じ側で数える | 書きの上限の後も読める試験 |
| V25 | 形の悪い要求を数えない | 形の悪い要求の後の書きが `RATE_LIMITED` の試験 |
| V26 | P1 が持っている記録を使わず、毎回 `from_seq` から読む | 2 回目の読みが `head_seq + 1` から頼む試験 |
| V27 | 途中で失敗した読みの記録を持つ | 失敗の後の読みが前の `head_seq + 1` から頼む試験 |
| V28 | P3 の `ENTRY_KINDS` から 1 つ落とす | 2 つの写しと記録の種類が同じ試験 |
| V29 | client の答えの欄の集まりを変える | 2 つの写しが同じ試験 |

Q09 の変異（`mut/muts_q09_mine.py`、Q09 の証拠の写し）を、G06d の木で走らせ直す。Z5・Z6・Z9・Z10 は KILLED になるはず。Z1・Z8 は SURVIVED のまま（2.3、5 章）。Z2・Z3・Z4・Z7・Z11 は KILLED のまま。

前の G の変異（G06c の証拠の `muts_g06c.py`・`muts_g06c_info.py`・`muts_prev_g06c.py`・`muts_prev_adapted_g06c.py`・`muts_prev_adapted2_g06c.py`）も、新しい runner で両 UID で走らせ直す。当たらなくなったものは、代わりを作って走らせる。

## 5. 結果

### 5.1 G06d の変異（`mut/muts_g06d.py`）

- 最後の木 `193102f`（離した checkout `/tmp/g06d-work/final`）で、UID 1000・UID 0 とも **29 KILLED**（V01〜V29）【確認：`mut/final/muts_g06d_uid*.txt`】。
- 決定 1〜4 の分（V01〜V12）は、決定 1〜4 だけを直した木でも両 UID とも 12 KILLED だった（`mut/run1_partial/`）。追加の決定の分を入れた試しの走り（UID 0、`mut/trial/`）も 29 KILLED。

### 5.2 Q09 の変異（`mut/muts_q09_g06d.py`）

- 両 UID とも **9 KILLED、2 SURVIVED（Z1・Z8）**【確認：`mut/final/muts_q09_g06d_uid*.txt`】。Q09 で生き残った Z5・Z6・Z9・Z10 は、決定 3 の試験で殺された。
- 一覧は Q09 の `muts_q09.py`（sha256 が Q09 の写しと同じ。`mut/muts_q09_mine.py`）に、G06c・G06d・G07 の試験の file を足したもの。

### 5.3 Z1・Z8 の振る舞いが変わらない理由【確認：読んで】

- 前提（読んで確かめた）：
  - 上限（`month_cap`）は、その月の封筒の `monthly_cap` の最も低い値。封筒は消えないので、一度上限ができた月は、上限を持ち続ける。
  - 止まっていない月（記録の止めが再開の数以下、かつ借りの止めが無い）では、`month_total ≤ month_cap` が保たれる。理由：
    - `month_total`（`actual + pending` と押さえ）を増やせるのは `CHARGE`・`HOLD_NEXT_MONTH`・`HOLD_SETTLE` だけ。どれも、上限を超えて増えれば (b) の止めの借りを立てる。
    - 上限を下げられるのは `ENVELOPE_OPEN` だけ。これは「ほかの封筒が持つ分（開いた封筒は額と使用の大きい方、閉じた封筒は使用）と押さえと新しい額」が新しい上限に収まる時だけ通る。使用は `actual + pending` 以上なので、通った後も `month_total ≤ month_cap`。止まった月の `ENVELOPE_OPEN` は拒まれる。
    - 再開（`MONTH_RESUME`）は `month_total ≤ month_cap` の時だけ通る。
    - `ALLOCATE`・`RELEASE`・`ENVELOPE_CLOSE` は `month_total` を変えない。
- **Z1**（(b) で「増えた」を見ない）：
  - 違いが出るのは、止まっていない月で、記録の後に `total > cap` かつ `total ≤ before_total` の時だけ。
  - その時は、記録の前に `before_total > cap` だったことになる。これは上の不変に反する。止まっている月では、`_owe_stop` は理由を見る前に戻る。
  - だから、この変異で振る舞いは変わらない。`fold` で読む記録も同じ `check` と `_apply` を通るので、植えた記録でも同じ。
- **Z8**（上限の無い月でも再開できる）：
  - 再開には、その月に記録の止めが要る（`NOT_STOPPED`）。
  - 止めの借りが立つのは、(a) 割り当ての超過の時と、(b) 上限を超えた時だけ。
    - (a) の割り当ては、その月の開いた封筒が要る（`ALLOCATE` の `NO_OPEN_ENVELOPE`）。
    - (b) は上限があることが条件。
  - どちらの時も月に上限があり、上限は消えない。だから、再開を確かめる時に上限が無いことは起きず、この変異で振る舞いは変わらない。

### 5.4 前の G の変異（`mut/muts_prev_g06d.py`）

- 307 件（G02〜G07、G06b、G06c の一覧と、その代えの形）。両 UID とも **284 KILLED、2 SURVIVED、1 ERROR、20 NOT APPLIED**。判定は 2 つの UID で 1 件ずつ同じ【確認：`mut/final/muts_prev_g06d_uid*.txt`】。
  - NOT APPLIED の 20 件は、直した行が変わって型が合わなくなったもの。20 件すべてに代えの形（G06c の `R14a`〜`R31a`・`S15a`・`S25a`・`Q08a`・`M20a`、G06d で足した `T11a`・`T23a`・`S24a`・`L03a`〜`L06a`・`C05a`・`A03a`）があり、両 UID とも全部 KILLED。
  - ERROR の 1 件は S12（変異が文法の誤りを作り、集める所で止まる。G06c と同じ）。代えの S12a は KILLED。
  - SURVIVED の 2 件は、S16R（G06c で「生き残る見込み」とした乱れた順だけの版。G06c と同じ）と S18（下に理由）。

#### S18 が生き残った理由（追加の決定 2 で振る舞いが変わらない変異になった）【確認：読んで】

S18 は「書き込みの続き（`Dispatch.step`）で、停止の状態（`STOPPED`）を確かめ直さない」。G06 では `test_a_stop_stops_the_writes` が殺していた。追加の決定 2 の後は、次の 3 つにより、`step` の確かめが `STOPPED` を返す道が無い。

1. 接続（`connection`）が付くのは `begin` の中だけで、読みのロックの下、`_started` に足した後（`gate.py` の `begin`）。
2. `stop()` は書きのロックの中で `_stopped` を立て、`_started` の中の、書き終わっていない・接続のある送りをすべて `_end("STOPPED")` で終える（`_close_unfinished`）。終えた送りは `unfinished` でなくなり、`step` は確かめの前に `True` を返す。`step` は読みのロックを持つので、`stop()` と重ならない。
3. 止まっている間は、`begin` の確かめ（`_problem`）が `STOPPED` を返し、送りは `ABORTED_BEFORE_DISPATCH` で始まらない。`resume()` の後は `_stopped` が偽。

だから、`step` で `STOPPED` を確かめ直す行は、壊れた時のための守り（深さの守り）で、今の木では届かない。G06c の S16R（取り消しの世代）と同じ形【確認：G06c の文書 5.1】。行は消さない（停止の作り方が変わった時の守り）。`test_a_stop_stops_the_writes` は、`stop()` が閉じて `STOPPED` で終えることを確かめる試験として残る（今は `stop()` の中で終わる）。

### 5.5 runner（決定 4）

- 変異の runner（`tools/mutate.py`）は、回帰と同じ marker の除き（`-m` の式）と `-W error::ResourceWarning` で pytest を走らせ、変異ごとに pytest の SigIgn を記録する。`tools/run_mut.sh` は spec ごとに UID 1000 → UID 0 を順に走らせ、`&` を使わない。全体を `tools/sigdfl.py`（SIGINT・SIGHUP を既定に戻してから exec する wrapper）を通して始め、各 `mutate.py` と各 pytest もそれを通す。
- 記録：pytest を走らせた 654 件（347 件 × 2 UID − NOT APPLIED の 40）の SigIgn はすべて `0000000001001000`（SIGPIPE・SIGXFSZ だけ）。`/tmp` は始める前と各変異の後とも 0o1777（660 行）【確認】。
- `run_mut.sh` 自身（bash）の SigIgn は `0000000001001004`（`mut/final/run_mut_sig.txt`）。差の bit 2 は SIGQUIT で、bash が自分で無視するもの。子の `mutate.py` と pytest は sigdfl を通るので `0000000001001000`【確認】。

## 6. 試験

### 6.1 新しい試験（`tests/unit/test_g06d_q09_fixes.py`、関数 42、集めると 50）

| 決定 | 試験 |
|---|---|
| 1 | 同じ記録の 2 つの台帳は止めの hash が同じ／A への署名は B の止めを解かない（`OWNER_SIGNATURE`）、A では解ける、B は自分の署名で解ける／A の再開の記録を B に植えると `fold` が `RULE:LEDGER_MISMATCH`／B の id と A の署名の記録は `RULE:OWNER_SIGNATURE`／署名の中身に id が入る／`LEDGER_ID_REQUIRED`（`SpendLedger`・`fold`）／`BAD_LEDGER_ID`（5 つの形）／`ledger_id` を読める／id の無い台帳、id があってオーナーの鍵の無い台帳の再開は `OWNER_UNVERIFIABLE` |
| 2 | `CHARGED_STOP_PENDING`（`entry`・`store_reason`・`__cause__`・`SpendStoreError` でない・本文は保存済み・月は止まる）／読みの失敗でも `CHARGED_STOP_PENDING`（`store_reason` は `UNAVAILABLE`）／後で書き出す 4 つの道（`write_owed_stops`・同じ `charge` の呼び直し・次の `CHARGE`・`resume_month`）／`HELD_STOP_PENDING`／`SETTLED_STOP_PENDING`／止めを書く間に台帳が壊れたら `SpendIntegrityError` のまま |
| 3 | Z5（止まっている間に超過が増えても止めは 1 つ、再開も通る）／Z6・Z9（精算で上限を超えると、`settle_hold` が返った時に止めが記録されている）／Z6（上限ちょうどの精算は止めない）／Z10（再開が別の月の借りの止めを先に書く。古い再開を送り直すと新しい止めが書かれ、何も解けない） |
| 追加 1 | 押さえの和はどの月のものも数え、ちょうどは通り、1 超えると `HOLDS_ABOVE_ALLOCATION`（何も書かれない）／`kept` の小さい精算で余地が戻る／額を超える精算は記録され、その後の押さえは拒む／ほかの割り当ての押さえは数えない／植えた押さえは `fold` が `RULE:HOLDS_ABOVE_ALLOCATION` |
| 追加 2 | `stop()` は関門の中の送りを待ち、ack の後は何も始まらない（スレッドと event で順を決める）／書き終わっていない送りを閉じ、始まった送りをすべて ack に挙げる（書き終わった送りは閉じない）／閉じられなかった接続を `close_failed` に挙げる／`resume()` の後だけ送れる、`set_stopped` は無い |
| 追加 3 | `_apply` の中の `SpendRefusedError` は `RULE:<理由>`、ほかの例外は `APPLY_ERROR`（`seq` と `__cause__` も） |
| 追加 4 | 上限は読み 60・書き 60（`RATE_LIMIT` は無い）／読みの上限の後も書ける、書きの上限の後も読める／形の悪い要求と大きすぎる要求は書きの側に数える／ほかの相手の要求はどちらにも数えない／P1 は持っている記録の次からだけ読む（帳を通した台帳でも）／途中で失敗した読みの記録は持たない |
| 追加 5 | 2 つの写しの値が同じ（11 の名）、`APPEND_STATUSES` と `AppendStatus`、`ENTRY_KINDS` と spend の記録の種類／P3 の答えと client の要求の欄が定めと同じ |

### 6.2 直した前の試験（仕様が変わったため）

| file | 直したこと | 理由 |
|---|---|---|
| `tests/unit/test_g06b_q07_fixes.py` | `LEDGER_ID` を足し、`SpendLedger`・`fold` にオーナーの鍵を渡す所で `ledger_id` を渡す。`month_resume_message` と `MonthResume` に `ledger_id` を足す（9 か所）。期待（理由の文字、例外の型、値）は 1 つも変えていない | 決定 1：署名の中身と `MONTH_RESUME` の本文に台帳の id が要る |
| `tests/unit/test_g06_send_gate.py` | `set_stopped(True)` を `stop()`、`set_stopped(False)` を `resume()` に替えた（3 か所。乱れた順の試験は 3 割で `stop()`、ほかは `resume()`）。期待は変えていない | 追加 2：停止は `stop()`・`resume()` |
| `tests/unit/test_g06c_p121_fixes.py` | 乱れた順の試験の `set_stopped` を同じく替えた（1 か所） | 追加 2 |
| `tests/unit/test_g07_ledger_admin.py` | 定数の試験の `RATE_LIMIT` を `READ_RATE_LIMIT`・`APPEND_RATE_LIMIT` に替えた。「数えた後に拒んだ要求も数える」の試験は、60 の形の悪い要求の後に、読みではなく書きが `RATE_LIMITED` になることを確かめる形にした。「client は上限を超える要求を送らない」の試験は、上限を 100 から 50 にし、`read(10**60)` を `read(1)` にした（読みは持っている記録の次から頼むので、大きな `from_seq` は送られない） | 追加 4 |
| `tests/unit/test_g04b_next_month_hold.py` | 「精算で後の月に請求された分を残す」の試験の 2 つ目の押さえを 200 から 100 にした（割り当ての `amount_max` は 300）。精算と期待は変えていない | 追加 1：押さえの和は `amount_max` 以下 |

- 消した試験・飛ばした試験は無い。`WRITE_FAILED` を期待する前の試験（G02・G07）は、止めの書き込みではない書き込みの失敗なので、変えていない【確認】。
- G02 の「spend の package は標準の library の決まった module だけを import する」の試験は変えていない。P1 の記録の持ち方は、この試験に合わせて `threading` を使わない形にした（2.8）。

### 6.3 赤（直す前の木 `f5454f6` に、直した後の試験を置いて）

- 両 UID とも 53 failed、4 passed。落ちた試験の集まりは両 UID で同じ（`red/red_uid*.txt`。SigIgn は両方 `0000000001001000`）【確認】。
- G06d の試験（決定 1〜4 の分。その時の file は集めると 28）は全部落ちた。Z5・Z6・Z9・Z10 の試験も落ちたのは、直す前の `SpendLedger` が `ledger_id` を受けないため（手助けの `_ledger` が渡す）。これらは振る舞いの試験で、直す前の木の振る舞いも正しい（Q09 の S8・S9）。殺す力は 5.2 の変異で示す。
- G06b の試験の 25 が落ちたのも同じ理由（`ledger_id`）。通った 4 は、オーナーの鍵を使わない試験。
- **追加の決定の赤**（`red/red2_uid*.txt`）：追加の決定の試験を書いた木 `829611a`（決定 1〜4 は直した後、追加の決定は直す前）で、G06d・G06・G06c・G07 の 4 つの file を走らせた。両 UID とも 53 failed、314 passed、1 error で、落ちた試験の集まりは同じ（SigIgn は両方 `0000000001001000`）【確認】。
  - G06d の追加の試験の 19 が落ちた（押さえの和 5、停止 4、`_apply` 2、回数 4、P1 の記録 2、写し 2）。error の 1 は「`stop()` は関門の中の送りを待つ」の試験の後片付け（`stop` が無くて試験が落ちた後、待っている送りの thread を片付ける所）で、同じ試験の FAILED と同じ原因。
  - G06 の 32（乱れた順の試験の 30 と停止の試験の 2）と G06c の 1 は `stop()`・`resume()` が無いため。G07 の 1 は `READ_RATE_LIMIT` が無いため。
  - G04b の試験の直し（押さえの額を 200 から 100 へ）は、直す前の木でも通る（和の上限が無いので）。

## 7. 回帰・静的な検査・守るもの

- **回帰**：試験の commit `193102f` の離した checkout（`/tmp/g06d-work/final`、`git status` は空）で、既定の集合（G01 と同じ 68 file）＋ G02〜G07・G06b・G06c・G06d の試験 10 file。UID 1000・UID 0 とも **3396 passed、rc=0**。pytest の SigIgn は両方 `0000000001001000`。basetemp は `/tmp/g06d-work/u1000/g06d` と `/tmp/g06d-work/root/g06d`。`/tmp` は前・UID 1000 の後・UID 0 の後とも 1777。tzdata `2026e`【確認：`reglogs/`】。
- **静的な検査**（`193102f`）：ruff check・ruff format（439 files）・mypy（439 source files）・lint-imports（13 kept、0 broken）がすべて通った。守るクラスは 11 SAME。判定器と C6-A の試作の差分なし【確認：`logs/static_193102f.txt`】。
- **守るもの**：`tests/support` と `tests/prototypes/c6_foundation` の差分は `f5454f6` から 0。`pyproject.toml` は変えていない【確認】。
- **A との試しの merge**：`git merge-tree` で A（`impl/phase-2-evaluation` `9689597`）と `193102f` は衝突なく合わさる。変えたファイルの重なりは 0【確認：`logs/merge_check_A_193102f.txt`】。

## 8. 残る限界

1. **台帳の id は設定の値**：同じ id を 2 つの台帳に設定すれば、署名から見て同じ台帳になる。id を台帳の記録（鎖の始まり）から導けば設定の誤りを防げるが、記録の形と全部の hash が変わる（9 章の 1）。
2. **`SpendStopPendingError` の後の止めの書き出しは、呼び手か次の書き込みに任せる**：書き出すまで、記録の上には止めが無い（借りの止めで月は止まっている）。外の読み手が記録だけを見ると、止めが遅れて見える。
3. **HMAC の限界**（Q09 の指摘だけの 2）：鍵の中身が同じなら、P1 が再開に署名できる。鍵の id が同じものは拒むが、中身が違うことは確かめられない。Ed25519 に替えれば、オーナーの秘密の鍵を P1 が持たない形になる（10 章）。
4. 止まった月でも `CHARGE`・`RELEASE`・`HOLD_NEXT_MONTH` は通る（Q09 の指摘だけの 3。設計のとおり）。
5. **P1 は帳の巻き戻しを見つけない**（追加の決定 4 (b)）：P3 の帳が持っている記録より短くなると、読みは新しい記録を返さず、P1 は持っている記録で答え続ける。次の書き込みは head が合わず `NOT_CONFIRMED` になるので、間違った記録は書かれない。巻き戻しを知らせるのは外の witness（G09）。
6. **P1 が持つ記録は process の間ずっと増える**：`fold` が毎回すべての記録を読むのは今と同じなので、memory の使い方は前と同じ桁。上限は無い。
7. **停止の ack は始まった送りをすべて挙げる**（追加の決定 2）：書き終わった送りも挙げる（多めに挙げる。G06 の 2 と同じ）。外の照合は、挙がった送りの結果を `DISPATCH_STARTED` の記録と照らす。
8. 回数の上限の値（読み 60・書き 60、3600 秒）は PROVISIONAL のまま。

## 9. 判断を仰ぐ点

1. **台帳の id の出どころ**：今は設定の値（`SpendLedger(ledger_id=...)`）。鎖の始まり（`GENESIS_HASH`）を id から導く案は、記録の形が変わるので採っていない【提案：取り込みの時に、台帳を作る時の記録（たとえば最初の記録の本文）に id を入れて、設定と照らす】。
2. **`SpendStopPendingError` の呼び手の扱い**：呼び手は本文を書き直さず、`write_owed_stops()` を後で呼ぶ（P1 の起動の時の書き出しと同じ道）。止めが書けない間の Run の扱い（`PAUSED_BUDGET` の結線）は G04・G06b と同じく作っていない。
3. **`HELD_STOP_PENDING` の後の送り**：押さえは書けているので、呼び出しは送ってよい（押さえは止めで拒まれない）。止まるのは押さえの月で、今の月ではない。この読みでよいか。
4. **形の悪い要求と大きすぎる要求を書きの側に数える**（追加の決定 4 (a)）：op が決められないので、厳しい側（書き）に数えた。読みの回数を使い切った相手が、壊れた要求で書きの回数を減らせる形になる（相手は P1 だけなので、壊れた要求は P1 の不具合）。両方に数える案もある。
5. **停止の ack の `started_before`**：`stop()` の時までに `DISPATCH_STARTED` に達した送りを、書き終わったものも含めてすべて挙げた（取り消しの ack と同じ形）。書き終わっていない送りだけを挙げる案より多めになる。
6. **押さえの和を数える範囲**：その割り当ての押さえを、どの月のものも数えた（精算の後は `kept`）。月ごとに数える案は採っていない（割り当ての `amount_max` は Run の全体の上限なので）。
7. **P1 の記録の持ち方にロックを使わない**：spend の package の import の決まり（G02 の試験）に `threading` が無いため。同時の読みが同じ記録を 2 回取りに行くことはあるが、持つのは seq 1 からのより長い並びだけなので、結果は変わらない【確認：試験は 1 つの thread の順だけ。同時の読みは読んで確かめた】。

## 10. 取り込む時に要る変更

1. **台帳の id の結線**：P1 と、台帳を読むすべての部品に、同じ台帳の id を渡す。台帳ごとに一意にする（試験用と本番で別の id）。オーナーの道具は、`chain.month_resume_message(ledger_id=...)` に署名する。
2. **読み手にオーナーの確かめの鍵を渡す結線**（Q09 の指摘だけの 1）：再開の記録がある台帳は、オーナーの確かめの鍵と台帳の id を持たない読み手には読めない（`RULE:OWNER_UNVERIFIABLE`、閉じた側）。P1 のほかに台帳を読む部品（G05・G06 の Gateway の側で読むものがあれば、それも）すべてに、オーナーの確かめの鍵と台帳の id を渡す。
3. **HMAC から Ed25519 へ**（Q09 の指摘だけの 2）：`Signer` の後ろを Ed25519 に替える時（G09 と取り込みの時）、オーナーの確かめの鍵は公開の鍵になり、P1 は再開に署名できなくなる。依存の追加には承認が要る。
4. **`SpendStopPendingError`**：呼び手（Run の開始・照合）は、`SpendStoreError` と分けて扱う。本文を書き直さず、止めの書き出しを後で呼ぶ。
5. `MONTH_RESUME` の本文に `ledger_id` が増えた。⑤ の帳はまだ本番の記録を持たないので、移す記録は無い【確認：`dev/pre-3a` の外に Spend Ledger の記録は無い】。
6. **メッセージの定めの共通の package**（追加の決定 5）：今は `agent_core_egress.ledger_admin` と `agent_core.spend.admin_client` に同じ値の写しを置き、試験で同じことを確かめている。取り込みの時に 1 つの package にまとめる（import-linter の契約に、両方から import してよい層として足す必要がある）。
7. **停止の呼び手**：`set_stopped` は無くなった。停止を呼ぶ部品（月の止め・オーナーの停止）は `stop()` の ack を受け取り、`started_before` を外の照合に渡す。
8. import-linter の契約（`pyproject.toml`）は変えていない。`docs/STATUS.md` と `OWNER_DECISIONS.md` は変えていない。
