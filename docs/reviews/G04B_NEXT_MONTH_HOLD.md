# G04b 次の月の押さえの記録（G04 の決定 3、E 39.3、E.Z37）

> 文書の状態：**DRAFT**（2026-12-07 UTC）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- G04 の決定 3 のとおり、G02 の台帳（`src/agent_core/spend/`）に次の月の押さえの記録 `HOLD_NEXT_MONTH` と、その照合の記録 `HOLD_SETTLE` を足した【確認】。
- 押さえは元の `ALLOCATE` を指し、押さえの月の使用額に数える。`ALLOCATE` の月額の上限の確かめと、`ENVELOPE_OPEN`（封筒がまだ開いていない月）の確かめに入る【確認：試験】。
- 押さえは事実の記録なので、月額の上限や止まった月では拒まない（`CHARGE` と同じ扱い）。封筒の残りには数えない【提案、2.3】。
- G04 の `CallExposure` の候補の月から本文を作る `next_month_holds` を `month.py` に足した。
- 試験 51 件（実装の前に書いて、両 UID で失敗を確認）。変異 16/16 KILLED（両 UID）。回帰は 6 章。
- 変えたのは ⑤ の package（`src/agent_core/spend/` の 5 ファイル）と新しい試験のファイルだけ。既存の本番のファイル、`tests/support/`、`c6_foundation`、守るクラス、`pyproject.toml` は変えていない【確認】。

## 2. 作るもの（設計）

### 2.1 設計担当の決定（2026-12-07）と範囲

- G04 の決定 3：「次の月の押さえ：G02 に新しい記録の種類を足す（例 HOLD_NEXT_MONTH）。元の ALLOCATE を指し、次の月の上限に数える。次の月の封筒がまだ開いていない場合は、封筒を開く時に数える。」
- 変えるのは G02 の package（`src/agent_core/spend/`。⑤ のもの）だけ。既存の本番のファイルは変えない（G01 の約束）。
- G04 の `CallExposure`（記憶の中の計算）から、この記録の本文を作る口を `month.py` に足す。Gateway・Run への結線は作らない。

### 2.2 記録

| 記録 | 中身 | 冪等の鍵 |
|---|---|---|
| `HOLD_NEXT_MONTH` | `hold_id, alloc_id, month, amount` | `hold:<hold_id>` |
| `HOLD_SETTLE` | `hold_id, settle_id, kept` | `hold_settle:<settle_id>` |

- `HOLD_NEXT_MONTH`：割り当て `alloc_id`（元の `ALLOCATE`）の呼び出しが、後の月 `month` に課金されるかもしれないので、その月に `amount` を押さえる。
- `HOLD_SETTLE`：照合で課金の月が決まった時の 1 回だけの記録。`kept` はその月に残す額（その月に課金されなかったら 0、課金されたらその額。押さえの額を超えても全額）。

### 2.3 規則

1. `HOLD_NEXT_MONTH`：
   - 割り当てがあること（`UNKNOWN_ALLOCATION`）。
   - `month` は割り当ての月より後（`HOLD_MONTH_NOT_LATER`）。
   - `amount ≤` 割り当ての `amount_max`（`HOLD_ABOVE_ALLOCATION`）。呼び出しの上限の見積もりは、Run の割り当ての中にあるため【提案】。
   - 1 つの割り当てと 1 つの月に押さえは 1 つ（`HOLD_EXISTS`）。
   - **月額の上限や止まった月では拒まない。** 押さえは「もう起きた呼び出しが次の月に課金されうる」という事実の記録で、拒むと費用が台帳から消える（安全側は「記録して数える」）【提案】。`CHARGE` と同じ扱い。和は 2^63−1 を超えない（`AMOUNT_OVERFLOW`）。
2. `HOLD_SETTLE`：押さえがあること（`UNKNOWN_HOLD`）。1 回だけ（`HOLD_SETTLED`）。和は 2^63−1 を超えない。
3. 押さえの使用額：照合の前は `amount`、照合の後は `kept`。
4. **次の月の上限に数える**：月の使用額 ＝ その月の割り当ての使用額の和 ＋ その月の押さえの使用額の和。`ALLOCATE` の月額の上限の確かめに入る。
5. **封筒を開く時に数える**：`ENVELOPE_OPEN` の「その月のほかの封筒の押さえた額」に、その月の押さえの使用額を足す（封筒がまだ無い月の押さえも、開く時に数える）。
6. 押さえは封筒の残りには数えない（押さえはどの封筒にも属さない。月の上限で守る）【提案】。
7. 読むとき（`fold`）は、ほかの記録と同じく、連鎖と規則を確かめ直す。
8. `month.py` の口：`next_month_holds(alloc, call_id, months, max_cost)` は、呼び出しの課金の月の候補のうち、割り当ての月より後の各月に 1 つの `HOLD_NEXT_MONTH` の本文を作る（`hold_id` は呼び出しと月から決める）。

## 3. 性質と試験

試験は `tests/unit/test_g04b_next_month_hold.py`（51 件。parametrize を数えた数）。実装の前に書いて、走らせて失敗することを確かめた【確認：`red/red_uid1000.txt`・`red/red_uid0.txt`。両 UID とも rc=2、`ImportError: cannot import name 'next_month_holds' from 'agent_core.spend.month'`】。実装の前の試験の写しは `red/test_g04b_before_impl.py`、この文書の写しは `red/G04B_doc_before_impl.md`（2026-12-07T22:18:44Z）。

- 注意：G02〜G04 と同じく、失敗は集める段の失敗。規則ごとの効き目は 5 章の変異で確かめた。
- 実装の後に試験のファイルに加えた変更：`ruff format` による折り返しだけ（差分 19 行、意味は同じ）【確認：写しとの diff】。
- 実装で `chain.py` の `message_bytes`・`seal` の本文の型を `AnyBody`（7 種の和）にした（mypy の指摘。動きは同じ）。

| 性質 | 試験 |
|---|---|
| 記録は厳密（月の形、負・bool・上限超えを拒む）。冪等の鍵は本文から | `test_the_hold_records_are_strict_and_keyed_by_their_body` |
| 押さえは押さえの月に数え、割り当ての月には数えない | `test_a_hold_counts_toward_the_later_month_and_not_the_allocation_month` |
| 封筒を開く時に、その月の押さえを数える | `test_a_hold_is_counted_when_the_later_month_envelope_is_opened` |
| `ALLOCATE` の月額の上限に押さえを数える | `test_a_hold_counts_toward_the_later_month_cap_for_allocations` |
| 上限を超えても、止まった月でも、押さえは記録して数える | `test_a_hold_is_recorded_even_above_the_later_month_cap`、`test_a_hold_is_recorded_in_a_stopped_month` |
| 押さえは封筒の残りを使わない | `test_a_hold_does_not_use_the_envelope_room` |
| 割り当てがあること、後の月であること（同じ月・前の月の 2 例）、`amount_max` 以下、1 つの割り当てと月に 1 つ | `test_a_hold_needs_its_allocation`、`test_a_hold_is_for_a_later_month`（2 例）、`test_a_hold_is_at_most_the_allocation`、`test_one_hold_per_allocation_and_month` |
| 押さえ・照合の和の 2^63−1 | `test_hold_sums_beyond_the_integer_bound_are_refused` |
| 照合の後は `kept` を数える（押さえを超えても全額）。照合は 1 回、押さえが要る | `test_settling_keeps_what_was_billed_to_the_later_month`、`test_a_settled_amount_above_the_hold_counts_in_full`、`test_a_hold_is_settled_once_and_must_exist` |
| 割り当ての `RELEASE` では押さえは解けない（照合まで残る） | `test_until_settled_the_hold_is_not_released` |
| 署名のある規則違反の押さえは、読むとき（`fold`）に拒む。保存した記録から読み直しても押さえは残る | `test_a_signed_hold_that_breaks_the_rules_is_refused_on_read`、`test_holds_survive_a_fold_from_the_stored_records` |
| `next_month_holds`：後の候補の月ごとに 1 つ、額は `max_cost`、`hold_id` は決まった値（作り直しても同じ）。台帳に書ける | `test_next_month_holds_cover_each_later_candidate_month`、`test_next_month_holds_go_into_the_ledger` |
| 乱数の列（30 の種）：割り当て・`CHARGE`・押さえ・照合を混ぜ、月の使用額が別に書いた参照の計算と一致する | `test_random_holds_keep_the_month_usage`（30 例） |

## 4. 変異の一覧（実装の前に決めたもの）

実装の前に、次の 16 の弱め方を決めた。名前と弱め方はここで固定する。実装の後に、各変異をコードの 1 か所に当てる pattern を `mut/muts_g04b.py` に書く。

| 名 | 弱め方 |
|---|---|
| Q01 | 押さえを月の使用額に数えない |
| Q02 | 押さえを、押さえの月でなく割り当ての月に数える |
| Q03 | `ENVELOPE_OPEN` で、その月の押さえを数えない |
| Q04 | 照合の後の押さえを、`kept` でなく 0 として数える |
| Q05 | 無い割り当てへの押さえを受け入れる |
| Q06 | 割り当ての月と同じ（または前の）月の押さえを受け入れる |
| Q07 | `amount_max` を超える押さえを受け入れる |
| Q08 | 同じ割り当てと同じ月の 2 つ目の押さえを受け入れる |
| Q09 | 無い押さえの照合を受け入れる |
| Q10 | 2 回目の照合を受け入れる |
| Q11 | `kept` を押さえの額で切る |
| Q12 | 押さえを月額の上限で拒む（事実の記録が消える） |
| Q13 | 押さえの和の 2^63−1 を確かめない |
| Q14 | `next_month_holds` が割り当ての月そのものにも押さえを作る |
| Q15 | `next_month_holds` が最初の後の月だけに押さえを作る |
| Q16 | `next_month_holds` が `max_cost` でなく 0 を押さえる |

## 5. 変異の結果

- 方法は G02〜G04 と同じ（証拠の `mut/mutate.py`、pattern は `mut/muts_g04b.py`）。各変異を 1 つずつ木の写しに当て、この G の試験を走らせる。
- 結果【確認：`mut/mut_uid1000.txt`・`mut/mut_uid0.txt`】：

| UID | 変異の数（4 章） | KILLED | SURVIVED | NOT APPLIED |
|---|---|---|---|---|
| 1000 | 16 | 16 | 0 | 0 |
| 0 | 16 | 16 | 0 | 0 |

| 名 | 止めた試験（最初に失敗したもの） |
|---|---|
| Q01・Q02 | `test_a_hold_counts_toward_the_later_month_and_not_the_allocation_month` |
| Q03 | `test_a_hold_is_counted_when_the_later_month_envelope_is_opened` |
| Q04 | `test_settling_keeps_what_was_billed_to_the_later_month` |
| Q05 | `test_a_hold_needs_its_allocation` |
| Q06 | `test_a_hold_is_for_a_later_month[2026-12]` |
| Q07 | `test_a_hold_is_at_most_the_allocation` |
| Q08 | `test_one_hold_per_allocation_and_month` |
| Q09・Q10 | `test_a_hold_is_settled_once_and_must_exist` |
| Q11 | `test_a_settled_amount_above_the_hold_counts_in_full` |
| Q12 | `test_a_hold_is_recorded_even_above_the_later_month_cap` |
| Q13 | `test_hold_sums_beyond_the_integer_bound_are_refused` |
| Q14〜Q16 | `test_next_month_holds_cover_each_later_candidate_month` |

- 変異は commit の前の作業の木で走らせた。最後の変異の写し（UID 0、Q16 を当てたもの）と commit `3d21586` を比べ、当てた 1 行のほかは同じことを確かめた【確認：`logs/mut_tree_vs_commit.txt`】。

## 6. 回帰と静的な検査

対象はコードの commit `3d21586` を、作業の木とは別の detached の checkout に出したもの【確認：`reglogs/g04b_head.txt`、未 commit の変更なし】。

| 検査 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（G01 と同じ 68 ファイル）＋ G02・G03・G04・G04b の試験 | 2818 passed、rc=0 | 2818 passed、rc=0 |

- 2818 = G04 の 2767 ＋ この G の 51【確認：足し算】。G02〜G04 の試験はすべて通った（押さえを足しても、前の規則は変わらない）。
- 静的な検査（`static.sh`、基点 `ad16be9`）：ruff check 通過、ruff format 420 files already formatted、mypy 420 source files で問題なし、lint-imports 11 kept・0 broken【確認：`logs/static.txt`】。
- `/tmp` は回帰の前後とも `drwxrwxrwt`（root の走らせ方の基点は `/tmp/g04b-root/<名>`。G03 の時の事故を繰り返さない形）【確認】。

## 7. 守るもの

- 守るクラス：11 SAME（`static.sh`）【確認】。
- `tests/support/` と `tests/prototypes/c6_foundation/` の差分：この G（`ad16be9..3d21586`）でも、`dev/pre-3a` の全体（`d99edf8..3d21586`）でも無し【確認】。
- `pyproject.toml`・`src/agent_core/types/`・既存の本番のファイル：この G で差分無し【確認】。変えたのは `src/agent_core/spend/` の `types.py`・`state.py`・`ledger.py`・`chain.py`・`month.py`（⑤ の package。G01 の約束で変えてよいもの）と、新しい試験のファイル 1 つ。
- G02〜G04 の試験は変えていない。

## 8. 未確認の項目

- プロバイダーの課金の月がどのタイムゾーンで区切られるか（G04 の 8 章と同じ。確かめていない）。押さえは 2 つの時計の候補の月のすべてに置くので、どちらで区切られても数える。
- 1 つの呼び出しが 3 つ以上の月にまたがる場合：`next_month_holds` は後の候補の月のすべてに押さえを作る（試験は 3 か月の候補まで）。1 か月を超える呼び出しは試験していない。
- 押さえの `amount`（呼び出しの上限の見積もり）を、Gateway のどの値から取るか（G05 の要求の形で決まる）。
- 照合（`CallExposure.reconcile`）と `HOLD_SETTLE` を同じ時に書く順と、途中で落ちた時の扱い（取り込みの時の結線。10 章）。

## 9. 判断を仰ぐ点

いずれも G05・G06 を止めるものではないので、作業を続けた。

1. 押さえを月額の上限や止まった月で拒まない（事実の記録として必ず数える）とした。拒むと、もう起きた呼び出しの費用が次の月の台帳から消えるため。上限を超える押さえが書かれた月は、その後の `ALLOCATE`・`ENVELOPE_OPEN` が上限で拒まれる。これでよいか。
2. 押さえは封筒の残りに数えない（どの封筒にも属さず、月の上限で守る）とした。次の月の封筒の残りにも数えるほうがよいか。
3. 押さえの額は割り当ての `amount_max` 以下とした（呼び出しの見積もりは Run の割り当ての中にあるため）。

## 10. 取り込む時に要る変更

- Gateway の呼び出しの前（`CallGate.check` の後）に、`CallExposure.months_of` の候補から `next_month_holds` で本文を作り、`SpendLedger.hold_next_month` で書いてから送る。押さえを書けなければ送らない（fail-closed）。今は結線していない。
- 照合で課金の月が決まったら、各押さえに `HOLD_SETTLE` を書く（課金された月は実額、ほかは 0）。`CallExposure.reconcile` と同じ照合で書く。
- 本物の `SpendLedgerStore`（G02 の 10 章）でも、新しい 2 種の記録をそのまま保存する（本文は判別子 `kind` 付きの JSON。保存の形は変わらない）。
- 冪等の鍵 `hold:<hold_id>`・`hold_settle:<settle_id>` は、G02 の鍵の名前の空間に足した。保存の側の UNIQUE の制約もこの鍵で守る。
- `docs/STATUS.md` は ① のものなので変えていない。
