# G06d（その 4）止まった月の押さえは送らない（G06d の 9 章の 3 への決定）

> 文書の状態：**DRAFT**（2026-12-08 UTC。実装の前に 2〜4 章を書き、1・5〜9 章は実装と試験の後に書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。
> 元：`docs/reviews/G06D_Q09_FIXES.md` の 9 章への決定。「1・2・4〜7 は今のままでよい。3（押さえは書けたが月の止めが書けない `HELD_STOP_PENDING`）は送らないように直す（止めが残るのは月の上限を超えたということなので、閉じた側）。」
> 範囲の確かめ（同じ日の問いへの答え）：「押さえの月が止まっていれば送らない」。止めが書かれていても借りでも、原因を問わない。呼び直しでも同じ答え。前から止まっている月への押さえも送らない。押さえの記録そのものは書く。
> 始めの木：`dev/pre-3a` `6b3aa2a`（G08 の文書の commit）。始める前の先頭：A `1a51f1b`、B `f9927de`、main `d0b8635`。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- `hold_next_month` が値を返した時だけ、呼び出しを送ってよい。例外はどれも「送らない」【確認：説明と試験】。
  - `HELD_STOP_PENDING`（押さえは書けたが、止めが書けない）は送らない（決定）。
  - 押さえの月が止まっていれば（書かれた止めでも借りでも、原因を問わず、押さえの前からでも後からでも）、押さえは書いたうえで、新しい `SpendHoldNotSendableError("HOLD_MONTH_STOPPED")` を返す（範囲の答え）。
  - 呼び直しても、月が止まっている間は同じ答え。オーナーの `MONTH_RESUME` の後は記録を返す。
- 変えたのは `src/agent_core/spend/ledger.py`（`hold_next_month` と説明）と `src/agent_core/spend/errors.py`（新しい例外と説明）だけ。押さえと止めの規則、記録の形、契約は変えていない【確認：差分】。
- 前の試験 2 件（G04b・G06b）は、止まった月に押さえを書くので、押さえの呼び出しを新しい例外で囲んだ。確かめる中身は変えていない（5 章の 2）。
- 変異：H01〜H08 は両 UID で 8 KILLED。前の G の `spend` の変異 200 件の再走は、両 UID で 190 KILLED・3 SURVIVED・7 NOT APPLIED。判定は 200 件すべて G06d（その 3）の最後の走りと同じ【確認】。
- 回帰：既定の 68 file ＋ G の試験 13 file。1 回目は UID 1000 が 3649 passed、UID 0 が 1 failed・3648 passed（A の D118 の実時間の試験 1 件。変更の前の木でも落ちる、時間に頼る失敗。5.4）。2 回目は両 UID とも 3649 passed、rc=0【確認】。

## 2. 今の振る舞いと、直す所

### 2.1 今（`6b3aa2a`）【確認：読んだ】

- `SpendLedger.hold_next_month` は、押さえの記録を書き、借りの止めを書き出す（`_write_then_stops`）。
  - 押さえが書けなければ例外。呼び手は送らない（G06c：呼び手は成功を確かめてから送る）。
  - 止めだけが書けなければ `SpendStopPendingError("HELD_STOP_PENDING")`。説明には「押さえは書けている」とあり、9 章の 3 は「送ってよい」と読んでいた。
  - 止めが書ければ、押さえの月が止まっていても成功を返す。
- 押さえは、月の上限を超えても、止まった月でも拒まない（G04b の 2 章の 1：費用を台帳から消さないため、記録して数える）。
- 同じ押さえを呼び直すと、前の記録を返し、借りの止めを書き出して、成功を返す。

### 2.2 穴

1. `HELD_STOP_PENDING` で送ると、上限を超えた月に課金されうる呼び出しが出る（決定の 3）。
2. `HELD_STOP_PENDING` の後に止めが書けてから同じ押さえを呼び直すと成功が返り、送れる形に戻る（落ちて答えを見失った呼び手の道）。
3. 押さえが自分で月の上限を超えさせても、止めがすぐ書ければ成功（送る）。
4. 前から止まっている月への押さえも成功（送る）。

## 3. 直し（設計）

### 3.1 決まり

- **呼び手の決まり**：`hold_next_month` が値を返した時だけ送ってよい。例外はどれも「送らない」。
- `hold_next_month` は次の順に行う。
  1. 押さえの記録を書く（今と同じ。止まった月でも、上限を超えても拒まない）。書けなければ今と同じ例外。
  2. 借りの止めを書き出す。書けなければ `SpendStopPendingError("HELD_STOP_PENDING")`（今と同じ型と理由）。**送らない。**
  3. 押さえの月が止まっていれば（`month_stopped`：書かれた止めが再開より多いか、借りがある）、新しい例外 `SpendHoldNotSendableError("HOLD_MONTH_STOPPED")` を出す。押さえの記録は書けている（`entry` に持つ）。**送らない。**
  4. そうでなければ記録を返す。送ってよい。
- 呼び直しも同じ順なので、押さえの月が止まっている間は同じ答え（`HOLD_MONTH_STOPPED`）になる。
- 止めの原因は問わない（`OVER_MONTH_CAP`・`ALLOCATION_OVERRUN`、この押さえが原因でも前からでも）。
- オーナーの署名した `MONTH_RESUME`（月の使用額が上限の内の時だけ通る）で月の止めが解けた後の呼び直しは、値を返す（送ってよい）。

### 3.2 型

- `SpendHoldNotSendableError(SpendLedgerError)`：`reason`（`HOLD_MONTH_STOPPED`）、`entry`（書けた押さえの記録）、`month`。
  - `SpendRefusedError` にしない：`SpendRefusedError` は「何も書いていない」の意味で、押さえは書けているため。
  - `SpendStopPendingError` にもしない：止めは書けている（または前からある）ため。
- `SpendStopPendingError` の説明に、`HELD_STOP_PENDING` は送らないことを足す。

### 3.3 変えないもの

- 押さえの規則（`state.check`、G04b・G06c・G06d の和の規則）、止めの借りの規則、`write_owed_stops`、`resume_month`、記録の形と冪等の鍵。
- `charge`・`settle_hold` の答え（送りの判断ではない）。
- G07 の管理用の通信（P3 は記録を置くだけ）。契約（`pyproject.toml`）。

### 3.4 前の試験への影響（予想）

- G04b の `test_a_hold_is_recorded_even_above_the_later_month_cap` と `test_a_hold_is_recorded_in_a_stopped_month` は、押さえを止まった月に書くので、新しい例外が出る。記録して数えることを確かめる中身は変えず、押さえの呼び出しを `pytest.raises(SpendHoldNotSendableError)` で囲む。
- ほかに、止まった月に押さえを書く前の試験があれば同じく直す。直した試験はすべて 5 章に挙げる。

## 4. 試験と変異

### 4.1 新しい試験（`tests/unit/test_g06d_hold_send.py`）

- 止めの書き込みだけが失敗すると `HELD_STOP_PENDING`（送らない）。その後に止めを書き出してから呼び直すと `HOLD_MONTH_STOPPED`（成功にならない）。
- 押さえが月の上限を超えさせた時：押さえと止めが書かれ、`HOLD_MONTH_STOPPED`。`entry` は書けた押さえの記録。呼び直しても同じ。
- 前から止まっている月（上限を超えた止め、割り当ての超過 `ALLOCATION_OVERRUN` の止め）への押さえ：記録は書かれ、`HOLD_MONTH_STOPPED`。
- 割り当ての月が止まっていても、押さえの月が止まっていなければ値を返す（押さえの月だけを見る）。
- オーナーの `MONTH_RESUME` の後の呼び直しは値を返す。
- 上限の内の押さえは値を返す（今と同じ）。
- 新しい例外は `SpendRefusedError`・`SpendStopPendingError`・`SpendStoreError` でなく、`SpendLedgerError` である。

### 4.2 変異（実装の前に決めた）

| 名 | 変異 | 殺すはずの試験 |
|---|---|---|
| H01 | 止まった月の確かめを外す | 上限を超えさせた押さえの試験 |
| H02 | 押さえの月でなく割り当ての月を見る | 割り当ての月だけが止まった試験・止まった月への押さえの試験 |
| H03 | 止めを書き出す前に月を確かめる（`HELD_STOP_PENDING` が `HOLD_MONTH_STOPPED` になる） | `HELD_STOP_PENDING` の試験 |
| H04 | 再開した月も止まったままと見る | 再開の後の呼び直しの試験 |
| H05 | 例外に書けた記録を持たせない | `entry` の試験 |
| H06 | 押さえでは止めの書き込みの失敗を飲み込む（成功にする） | `HELD_STOP_PENDING` の試験 |
| H07 | 前からある押さえの呼び直しでは確かめない | 呼び直しの試験 |
| H08 | 止まっているかでなく、上限を超えているかを見る | `ALLOCATION_OVERRUN` で止まった月への押さえの試験 |

- 前の G の変異は、変えるのが `ledger.py` の `hold_next_month` と `errors.py` だけなので、`hold_next_month` に当たる前の変異の一覧（G04b・G06c・G06d）を走らせ直す。当たらなくなったもの（形が変わったもの）は、代えの形で走らせる。

## 5. 結果

### 5.1 赤

- 試験を書いた後、実装の前の木（`6b3aa2a` に新しい試験の file だけを足した離した checkout）で走らせた。
- 両 UID とも `ImportError: cannot import name 'SpendHoldNotSendableError'`、`1 error`、rc=2。SigIgn `0000000001001000`。`/tmp` は前と後で 1777【確認：`red/`】。
- 新しい試験の file は、赤の後に変えていない。

### 5.2 前の試験の直し（2 件）

| 試験 | 前 | 後 |
|---|---|---|
| `test_g04b_next_month_hold.py::test_a_hold_is_recorded_in_a_stopped_month` | 止まった月への押さえが値を返す | 押さえの呼び出しを `pytest.raises(SpendHoldNotSendableError)` で囲む。記録されて数えること（`month_usage == 151`）はそのまま確かめる |
| `test_g06b_q07_fixes.py::test_a_hold_that_puts_the_month_over_its_cap_stops_it` | 上限を超えさせる押さえが値を返す | 同じく囲む。`month_total == 1001`・止めが 1 つで `OVER_MONTH_CAP`・12 月は止まらないことはそのまま |

- 3.4 で挙げた G04b の `test_a_hold_is_recorded_even_above_the_later_month_cap` は、直さずに通った。止めは `month_total`（確定・未確定・押さえ）で決まり、割り当ての枠（`month_usage`）では決まらない。この試験では `month_total` が 300 で上限 1000 の内なので、月は止まらない【確認：読んで、走らせた】。3.4 の予想が外れた。
- ほかの前の試験は直さずに通った【確認：G02〜G08 の試験 1110 passed】。

### 5.3 変異

- 試験の commit `62d0f88` の離した checkout（差分なし）で、UID 1000 の後に UID 0 を、1 つずつ走らせた（`&` なし）。作業の写しと basetemp は `/tmp/g06d-work/mut/` の下だけ。
- **H01〜H08**：両 UID とも 8 KILLED【確認：`mut/muts_hold_send_uid*.txt`】。

| 名 | 殺した試験（最初に落ちたもの） |
|---|---|
| H01 | `test_held_stop_pending_is_not_sent_and_a_later_call_again_is_not_sent_either`（呼び直しが値を返す） |
| H02 | 同じ（12 月は止まっていないので、呼び直しが値を返す） |
| H03 | 同じ（`HELD_STOP_PENDING` の代わりに `HOLD_MONTH_STOPPED`） |
| H04 | `test_after_the_owners_resume_the_same_call_again_may_be_sent` |
| H05 | `test_held_stop_pending_is_not_sent_and_a_later_call_again_is_not_sent_either`（`entry` が無い） |
| H06 | 同じ（`HELD_STOP_PENDING` で値が返る） |
| H07 | 同じ（前からある押さえの呼び直しが値を返す） |
| H08 | `test_a_hold_into_a_month_stopped_by_an_allocation_overrun_is_not_sent` |

- **前の G の `spend` の変異**：G06d（その 3）の最後の走りの spec 5 つ（`muts_g06d`・`muts_prev_g06d`・`muts_q09_g06d`・`muts_q10_g06d`・`muts_g06d_adapted3`）から、`src/agent_core/spend/` に当てる 200 件を集めて走らせ直した（`mut/muts_prev_spend.py`）。`ledger.py`・`errors.py` と前の試験 2 件を変えたため。
  - 両 UID とも 190 KILLED・3 SURVIVED・7 NOT APPLIED。判定は両 UID で同じ【確認：`mut/muts_prev_spend_uid*.txt`】。
  - 名ごとに、G06d（その 3）の最後の走り（`final3`・`final3_adapted`）の判定と比べた：200 件で違いは 0【確認】。
  - 生き残りの 3 件は、前から生き残っていたもの：V27（P1 が途中で失敗した読みの記録を持つ。Q10 の直しで正しい振る舞いになったもの）、Z1・Z8（振る舞いが変わらない変異。`G06D_Q09_FIXES.md` の 5.3）。
  - NOT APPLIED の 7 件（V26・M20・Q08・T11・T23・C05・C05a）は、G06d（その 3）の最後の走りでも NOT APPLIED で、代えの形（V26a ほか）が同じ集合に入っている。今回の変更で増えた NOT APPLIED は 0【確認】。
- pytest の SigIgn はすべて `0000000001001000`。runner の bash は `0000000001001004`（SIGQUIT。前と同じ）。`/tmp` は始める前と各変異の後で 1777。

### 5.4 回帰

- 既定の集合（68 file）＋ G02〜G08・G06b・G06c・G06d（Q09・Q10・その 4）の試験 13 file を、`62d0f88` の離した checkout で走らせた。
- **1 回目**（`reglogs/`）：UID 1000 は 3649 passed、rc=0。UID 0 は 1 failed・3648 passed、rc=1。
  - 落ちたのは `tests/unit/test_d118_p2_time_bounds.py::test_n3_real_time_p1_receives_the_reason_within_its_timeout[True]`（`assert 'answered' == 'SANDBOX_FAILURE'`）。A の broker の、実の時計で 50 ms の期限を使う試験。
  - この試験と broker・supervisor は `6b3aa2a..62d0f88` で変えていない【確認：差分なし】。前の G の回帰の記録には、この試験の失敗は無い【確認：保存した記録を探した】。
  - 確かめ（`flake/`）：その file だけを、直した木で UID 1000 と UID 0 に 5 回ずつ、変更の前の木（`6b3aa2a`）で UID 0 に 5 回走らせた。直した木は 10 回とも 36 passed。前の木は 5 回のうち 1 回、同じ試験が同じ assert で落ちた【確認】。
  - だから、この失敗は今回の変更によらず、共有の機械の負荷で時間に頼る試験が落ちたもの【推測：負荷の大きさは測っていない】。A の試験なので、⑤ では直さない。
- **2 回目**（`reglogs2/`、同じ木）：両 UID とも **3649 passed**、rc=0（G08 の後の 3640 ＋ この試験の 9）。
- 両方の回とも、pytest の SigIgn `0000000001001000`、木の差分なし、`/tmp` は前・UID 1000 の後・UID 0 の後とも 1777。tzdata `2026e`。
- basetemp は `/tmp/g06d-work/{u1000,root}/hs`（1 回目）、`hs2`（2 回目）、`flake*`・`flakebase*`（確かめ）【確認】。

### 5.5 静的な検査・守るもの・A との merge

- 静的な検査（`62d0f88` の別の離した checkout）：ruff・ruff format（443 files）・mypy（443 files）・lint-imports 13 kept 0 broken・守るクラス 11 SAME・判定器と C6-A の差分なし【確認：`logs/static_62d0f88.txt`】。
- 守るもの：`6b3aa2a..62d0f88` で `tests/support`・`tests/prototypes/c6_foundation`・`pyproject.toml` の差分なし。A の基 `68d2f72` からも `tests/support` と C6-A の差分なし【確認：`logs/protect_62d0f88.txt`】。
- A `1a51f1b` との `git merge-tree --write-tree`：rc=0、衝突なし、変えたファイルの重なり 0【確認：`logs/merge_tree_A_1a51f1b.txt`】。

## 6. 実装の時に決めたこと

1. 確かめは、止めの書き出しの後に 1 回だけ読む（`self.state().month_stopped(month)`）。止めの書き出しが失敗した時は、その前に `HELD_STOP_PENDING` で出る（3.1 の 2 が 3 より先）。
2. 例外の文は `HOLD_MONTH_STOPPED (<月>)`。額も入力の文も入れない（`errors.py` の決まり）。
3. 確かめのための読みは、書き込みの後のもう 1 回の読み（`state()`）。読みが失敗すれば `SpendStoreError`（送らない）。押さえは書けているので、呼び直しで答えが分かる【確認：読んだ。`state()` の失敗は `SpendStoreError`】。

## 7. わかったこと・残ること

1. **前から止まっている月への押さえも送らない**ので、`next_month_holds`（G04 の決定 3）で次の月が候補に入る呼び出しは、次の月が止まっている間はどれも送れない。月の境の近くの呼び出しは、次の月の止めが解けるまで止まる【推測：今の月が上限の内でも】。範囲の答えどおり。
2. 押さえの記録は残り、月の使用額に数え続ける。送らなかった呼び出しの押さえは、照合（`HOLD_SETTLE`、`kept=0`）で外す道がある。外すのは呼び手（統合）の仕事で、今は作っていない【推測】。
3. 呼び手（送りの流れ）はまだ無い。「値を返した時だけ送る」は、統合の時に送りの流れで守る（G06c と同じ）。

## 8. 判断を仰ぐ点

0. （⑤ の範囲の外）A の `test_n3_real_time_p1_receives_the_reason_within_its_timeout[True]` は、負荷のある機械で時々落ちる（5.4）。A の側で見てもらうか。

1. 送らなかった呼び出しの押さえを、照合で外す（`kept=0`）か、残すか（7 章の 2）。残すと、その月の使用額に数え続け、止めが解けにくい。
2. 新しい例外の名前と置き場所（`SpendHoldNotSendableError`、`agent_core.spend.errors`）。

## 9. 取り込みの時にすること

- 送りの流れで、`hold_next_month` が値を返した時だけ送る。`SpendHoldNotSendableError` と `SpendStopPendingError`（`HELD_STOP_PENDING`）は送らない。`HELD_STOP_PENDING` の後は `write_owed_stops()` を呼ぶ（G06d の 9 章の 2 のまま）。
- 8 章の判断の結果を反映する。
