# G02 Spend Ledger の中心（E の34章）

> 文書の状態：**DRAFT**（2026-12-07 UTC）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- E の 34 章の Spend Ledger の中心を、Journal の台帳（`sqlite_ledger.py` など）とは別の package `src/agent_core/spend/` に作った【確認】。記録は 5 種（`ENVELOPE_OPEN`・`ENVELOPE_CLOSE`・`ALLOCATE`・`CHARGE`・`RELEASE`）で、`seq`・`prev_hash`・署名の連鎖を持つ。
- 書き手は条件付きの追記（先頭の `seq` が読んだ時と同じときだけ追記）で、2 人の書き手が同じ残りを取れない。書き込みの結果が分からないときは読み直してから決め、分からないままなら拒否する（E 34.5）【確認：試験】。
- 読むたびに連鎖と規則を確かめ直す（署名が正しくても規則に合わない記録は受け入れない）【確認：試験と変異】。
- 保存の口は `SpendLedgerStore`（Protocol）だけ。本物の保存（SQLite など）は作っていない。試験は記憶の中の偽物（`tests/pre3a_support/spend_fakes.py`）で行う。
- 試験 89 件（性質の試験を含む）。変異 30 件はすべて両 UID で KILLED。④ の U01・U02 と食い違う所は無かった（止める理由なし）。

## 2. 作るもの（設計）

### 2.1 置き場所と依存

- 新しい package `src/agent_core/spend/`（設計担当の判断 1・4）。型もこの package の中に置き、既存の型のファイルは変えない。
- `agent_core.spend` は、標準ライブラリと pydantic だけを使う。ほかの `agent_core` の module を import しない（`agent_core.types` も使わない。④ が変える型と結び付かないため）。import-linter の契約を足して強制する（`pyproject.toml` の契約の追加は別の commit）。
- 触らないファイル：`adapters/sqlite_ledger.py`・`runtime/experiment_budget.py`・`adapters/sqlite_home_chain.py`・`adapters/experiment_home.py`、`types/` の既存のファイルすべて、`tests/support/`、`tests/prototypes/c6_foundation/`。試験の偽物は新しい `tests/pre3a_support/` に置く。

### 2.2 記録（E 34.1）

| 記録 | 中身 | 冪等の鍵 |
|---|---|---|
| `ENVELOPE_OPEN` | `envelope_id, env_id, month, amount, monthly_cap` | `envelope:<envelope_id>` |
| `ENVELOPE_CLOSE` | `envelope_id` | `close:<envelope_id>` |
| `ALLOCATE` | `alloc_id, run_plan_id, run_id, env_id, month, amount_max` | `alloc:<alloc_id>` |
| `CHARGE` | `alloc_id, charge_id, actual_confirmed, pending_unknown`（その割り当ての**累計**の値） | `charge:<charge_id>` |
| `RELEASE` | `alloc_id, release_id, release_amount` | `release:<release_id>` |

- 各記録は `seq`（1 から連続）、`prev_hash`（前の記録の hash。最初は 0 の hash）、`idempotency_key`（本文から決まる）、署名を持つ。
- 署名は `Signer` の口（設計担当の判断 3）。今は HMAC-SHA-256（`HmacSha256Signer`、鍵は 32 バイト以上、用途のラベルを付ける）。暗号の依存が承認されたら Ed25519 の `Signer` に差し替える。
- 金額は 0 以上 2^63−1 以下の整数（E 4.3）。和が上限を超えたら拒否する（安全側）。

### 2.3 規則（E 34.2〜34.6、E 4.1）

1. 割り当てごとの使用額：`usage = max(amount_max − released, actual_confirmed + pending_unknown)`。
   - これは E 34.2 の「`actual_confirmed ＋ pending_unknown ＋（解放していない残り）`」で、残りを 0 未満にしないもの（実額が上限を超えても実額を数える。E 4.1）。
2. 月の使用額 = その月の割り当ての `usage` の和。封筒の使用額 = その封筒の割り当ての `usage` の和。
3. 月額の上限：その月の `ENVELOPE_OPEN` の `monthly_cap` の**最小**（上限は下げられるが、上げられない）【提案：E 34 に上限の記録の置き場が無いため。2.4】。
4. `ALLOCATE`：その環境と月に `OPEN` の封筒があること。月の使用額 ＋ `amount_max` ≤ 月額の上限。封筒の残り（封筒の額 − 封筒の使用額）≥ `amount_max`。`run_plan_id` と `run_id` は台帳の中で一度だけ（E 30.2、34.2）。その月が止まっていないこと。
5. `CHARGE`：割り当てがあること。`actual_confirmed` は前の値より小さくならない。`pending_unknown` は照合で減ってよい。解放の後も記録できる（数え続ける）。
6. `RELEASE`：1 つの割り当てに 1 回だけ（最終の解放）。`release_amount` ≤ `amount_max − actual_confirmed − pending_unknown`（そのときの値）。使った額と未確定の額は解放で消えない（`E.Z37`）。
7. **超過（OVERRUN）**：ある割り当てで `actual_confirmed + pending_unknown > amount_max` なら、その月を止める（その月の新しい `ALLOCATE` と `ENVELOPE_OPEN` を拒む。E 4.1）。ちょうど等しいときは超過ではない。④ の U01（下限 ＞ 予約で OVERRUN、等しいときは超過でない）と同じ境目【確認：U01 の 2 章】。
   - **G06b で変えた（Q07 の 1、設計担当の決定 1）**：止めは今の計算ではなく記録（`MONTH_STOP`）で決める。超過が起きた時点で止めの借りができ、書き手が `MONTH_STOP` を書く。後の `CHARGE` が未確定を下げても止めは解けない。解けるのは月が替わる時と、オーナーの署名つきの `MONTH_RESUME`（その時点で月の `actual + pending` と押さえが上限以下の時だけ）。月の上限を超えた時も止める。詳しくは `docs/reviews/G06B_Q07_FIXES.md` の 2.2。
8. `ENVELOPE_OPEN`：その環境と月に `OPEN` の封筒が無いこと。新しい額 ＋ その月のほかの封筒の押さえた額 ≤ 月額の上限（新しい `monthly_cap` を含めた最小）。押さえた額は、`OPEN` の封筒は `max(額, 使用額)`、`CLOSE` の封筒は使用額（E 34.4、4.6：全額を割り当て直さない）。
9. `ENVELOPE_CLOSE`：`OPEN` の封筒だけ。閉じた後も、その封筒の割り当ては数え続ける（34.4 ②）。
10. 条件付きの追記（E 34.3）：書き手は台帳を読み、規則を確かめ、`expected_head_seq` を付けて追記する。先頭が動いていたら読み直して確かめ直す（上限 3 回）。
11. 書き込みの失敗（E 34.5）：失敗と分かれば拒否（Run を始めない）。分からなければ読み直し、記録があれば成功、無ければ同じ鍵で書き直す。読み直せなければ拒否。
12. 同じ鍵で同じ中身なら何もせず前の記録を返す。同じ鍵で違う中身は `SpendConflictError`。
13. 読むたびに、連鎖（`seq` の連続、`prev_hash`、署名、鍵と本文の一致）と、各記録が**その時点の規則に合うこと**を確かめる。合わなければ `SpendIntegrityError`（署名が正しくても規則に合わない記録は受け入れない）。
14. 復元した Run が部分的にしかない（E 34.6）：解放していない割り当てで、journal の Run が完全でないものは、全額（`amount_max`）を使ったものとして扱い、Run を隔離する判定を返す（`assess_restore`）。`run_plan_id` は使用済みのまま。

### 2.4 設計で決めきれていない所と、この G の扱い

- 月額の上限の置き場（E 34 に無い）：`ENVELOPE_OPEN` に記録し、月の最小を使う（2.3 の 3）。G03 の SpendApproval の `monthly_cap` とのつなぎは取り込みの時。
- 超過で止まった月の再開：E 34 に記録が無い。この G では作らない（止まったまま）。→ G06b で `MONTH_RESUME` を足した（9.2）。④ の U02 は owner の `SetBudgetStop` で再開する。同じ形の owner の記録を足すかは判断を仰ぐ（9 章）。
- 末尾の切り捨て（後ろの記録を消す）と、全部を古い版に戻すことは、この台帳だけでは見つけられない。外の証人（E 21.4、G09）で見つける。

## 3. 性質と試験

試験は `tests/unit/test_g02_spend_ledger.py`（89 件。parametrize を数えた数）。実装の前に書いて、走らせて失敗することを確かめた【確認：`red/red_uid1000.txt`・`red/red_uid0.txt`。両 UID とも rc=2、`ModuleNotFoundError: No module named 'agent_core.spend'`】。

- 注意：この失敗は「package が無いので集めることもできない」という段の失敗で、試験ごとの失敗ではない。規則ごとに試験が効くことは、5 章の変異（30 件すべて KILLED）で確かめた。
- 実装の後に試験のファイルに加えた変更（中身の意味は変えていない）：
  - 例外の名を ruff の N818 に合わせて変えた（`StoreWriteFailed`→`StoreWriteError`、`StoreOutcomeUnknown`→`StoreOutcomeUnknownError`、`StoreReadFailed`→`StoreReadError`）。
  - ruff の PT012 に合わせ、`pytest.raises` の中の 2 文のうち 1 文目（同じ記録をもう一度書く）を外に出した。
  - 型が違うと分かっている入力（`amount_max=1.0`、余分な引数）に `# type: ignore[...]` を付けた。
  - `ruff format` による並べ直し。

| 性質 | 試験 |
|---|---|
| 記録は厳密（bool・負・2^63・余分な欄・月の形・識別子の形を拒む） | `test_the_records_are_strict`（9 例） |
| 冪等の鍵は本文から決まる。鍵と本文が合わない記録は作れない | `test_the_idempotency_key_comes_from_the_body` |
| HMAC の鍵は 32 バイト以上 | `test_an_hmac_key_shorter_than_32_bytes_is_refused` |
| 割り当ては月額の上限ちょうどまで。1 でも超えれば `OVER_MONTH_CAP` | `test_an_allocation_fits_the_monthly_cap_exactly_and_no_more` |
| 割り当ては封筒の残りまで（`OVER_ENVELOPE`） | `test_an_allocation_fits_the_envelope` |
| 月額の上限は、その月に記録された最小 | `test_the_monthly_cap_is_the_lowest_recorded_for_the_month` |
| 封筒を開くとき、同じ月のほかの封筒の押さえた額を数える | `test_opening_an_envelope_counts_the_other_envelopes_of_the_month` |
| 閉じた封筒には割り当てない。閉じた封筒の割り当ては数え続ける | `test_a_closed_envelope_takes_no_allocation_but_its_allocations_still_count` |
| 割り当ては同じ月の開いた封筒だけを使う | `test_an_allocation_needs_the_open_envelope_of_its_own_month` |
| 1 つの環境は 1 つの月に開いた封筒を 1 つだけ | `test_an_environment_has_one_open_envelope_per_month` |
| 月の中で環境を移す（閉じて開く。全額を割り当て直さない） | `test_moving_an_environment_inside_a_month` |
| 解放は使った額と未確定の額を消さない。解放は 1 回だけ | `test_a_release_cannot_free_used_or_pending_cost`、`test_each_of_actual_and_pending_bounds_the_release`（2 例） |
| 未確定の額は、後の `CHARGE` が決めるまで数える。解放は最終 | `test_pending_cost_counts_until_a_later_charge_settles_it` |
| 未確定の額だけで割り当てを超えても数える | `test_pending_cost_alone_above_the_allocation_is_counted` |
| 確定した額は減らない | `test_confirmed_cost_never_goes_down` |
| 無い割り当てへの `CHARGE`・`RELEASE` を拒む | `test_a_charge_needs_its_allocation` |
| ちょうど等しいのは超過でない | `test_cost_equal_to_the_allocation_is_not_an_overrun`（3 例） |
| 超えたら全額を数え、その月の `ALLOCATE`・`ENVELOPE_OPEN` を止める | `test_cost_above_the_allocation_is_counted_in_full_and_stops_the_month`（4 例） |
| `run_plan_id`・`run_id` は 1 つの割り当てだけ | `test_a_run_plan_and_a_run_get_one_allocation_each` |
| 同じ記録を 2 回で 1 つ。同じ鍵で違う中身は衝突 | `test_the_same_record_twice_is_one_record_and_a_different_one_conflicts` |
| 2 人の書き手は同じ残りを取れない | `test_two_writers_cannot_both_take_the_last_room` |
| 先頭が動き続けたら確定しない（`NOT_CONFIRMED`） | `test_a_head_that_keeps_moving_is_not_confirmed` |
| 書き込みの失敗は拒否し、何も残さない | `test_a_failed_write_refuses_and_stores_nothing` |
| 結果の分からない書き込み：無ければ 1 回だけ書き直す・有れば読み直しで見つける・読み直せなければ拒否 | `test_an_unknown_write_that_did_not_happen_is_written_again_once`、`test_an_unknown_write_that_happened_is_found_by_reading_again`、`test_an_unknown_write_that_cannot_be_read_again_refuses` |
| 読めない台帳では書かない | `test_an_unreadable_ledger_refuses` |
| 中身を変えた記録・別の鍵の署名・切れた連結・`seq` の飛び・規則に合わない署名済みの記録を拒む | `test_a_changed_body_is_refused`、`test_a_record_signed_with_another_key_is_refused`、`test_a_broken_link_is_refused`、`test_a_gap_in_seq_is_refused`、`test_a_signed_record_that_breaks_the_rules_is_refused` |
| `Signer` は差し替えられる | `test_the_signer_is_replaceable` |
| 和が 2^63−1 を超えたら拒否 | `test_sums_beyond_the_integer_bound_are_refused` |
| 部分的に復元された Run は全額を押さえて隔離。完全な Run は照合。解放済みはそのまま。`run_plan_id` は使用済みのまま | `test_a_partly_restored_run_holds_its_whole_allocation` |
| 乱数の操作の列（40 の種、各 60 手）：受け入れた `ALLOCATE` は月額の上限の中で止まっていない月だけ、受け入れた `RELEASE` は未使用の分だけ。各手の後で、月の使用額が試験の中で別に書いた参照の計算（`_reference_usage`）と一致、各割り当ての使用額 ≥ 実額＋未確定、止まっていない月は上限以下、読み直した連鎖の先頭の hash が同じ | `test_random_operations_keep_the_ledger_rules`（40 例） |
| package は自分と標準ライブラリと pydantic だけを import する | `test_the_spend_package_imports_only_itself_the_stdlib_and_pydantic` |

## 4. 変異の一覧（実装の前に決めたもの）

実装の前に、次の 30 の弱め方を決めた。名前と弱め方はここで固定する。実装の後に、各変異をコードの 1 か所に当てる pattern を `mut/muts_g02.py` に書く。

| 名 | 弱め方 |
|---|---|
| M01 | `ALLOCATE` で月額の上限を確かめない |
| M02 | 月額の上限の境目をずらす（上限 ＋ 1 まで受け入れる） |
| M03 | `ALLOCATE` で封筒の残りを確かめない |
| M04 | `RELEASE` の上限で `pending_unknown` を引かない |
| M05 | `RELEASE` の上限で `actual_confirmed` を引かない |
| M06 | 1 つの割り当てに 2 回目の `RELEASE` を許す |
| M07 | 使用額で超過を数えない（`usage = amount_max − released`） |
| M08 | 使用額で `pending_unknown` を数えない |
| M09 | `run_plan_id` の一度だけを確かめない |
| M10 | `run_id` の一度だけを確かめない |
| M11 | 同じ鍵で違う中身を成功として扱う |
| M12 | 書き手が先頭の移動（`HEAD_MOVED`）を成功として扱う |
| M13 | 結果の分からない書き込みを、読み直さずに成功として扱う |
| M14 | 結果が分からず読み直しもできないときに、拒否しない |
| M15 | 読むときに `prev_hash` を確かめない |
| M16 | 読むときに署名を確かめない |
| M17 | 読むときに `seq` の連続を確かめない |
| M18 | 超過で止まった月の `ALLOCATE` を拒まない |
| M19 | 月額の上限に最小でなく最大を使う |
| M20 | `ENVELOPE_OPEN` でほかの封筒の押さえた額を数えない |
| M21 | 閉じた封筒への `ALLOCATE` を許す |
| M22 | `CHARGE` で `actual_confirmed` が減るのを許す |
| M23 | 和の上限（2^63−1）を確かめない |
| M24 | 読むときに、各記録がその時点の規則に合うかを確かめない |
| M25 | 無い割り当てへの `CHARGE` を許す |
| M26 | HMAC の確かめが鍵の名だけを見る |
| M27 | `ALLOCATE` が月の違う封筒を使う |
| M28 | 部分的な Run の割り当てを、照合してよいものとして扱う |
| M29 | 止まった月の `ENVELOPE_OPEN` を許す |
| M30 | 超過の境目をずらす（`actual_confirmed + pending_unknown` が `amount_max ＋ 1` のときも超過にしない） |

## 5. 変異の結果

- 各変異を木の写しの 1 か所に当て、`tests/unit/test_g02_spend_ledger.py` を `-x` で走らせた。pattern がちょうど 1 回現れないときは当てない（NOT APPLIED）。script は証拠の `mut/mutate.py`、pattern は `mut/muts_g02.py`。
- 変異は commit の前の作業の木で走らせた。最後の変異の写し（UID 0）と commit `c7f5355` を比べ、当てた変異の 1 行のほかは、`spend` の 8 ファイル・試験・偽物がすべて同じことを確かめた【確認：`logs/mut_tree_vs_commit.txt`】。
- 結果【確認】：

| UID | 変異の数（4 章） | KILLED | SURVIVED | NOT APPLIED |
|---|---|---|---|---|
| 1000 | 30 | 30 | 0 | 0 |
| 0 | 30 | 30 | 0 | 0 |

| 名 | 当てた所 | 止めた試験（最初に失敗したもの） |
|---|---|---|
| M01 | `_check_allocate` の月額の上限の比較を外す | `test_an_allocation_fits_the_monthly_cap_exactly_and_no_more` |
| M02 | 同じ比較を `> cap + 1` に | 同上 |
| M03 | 封筒の残りの比較を外す | `test_an_allocation_fits_the_envelope` |
| M04 | `unused = amount_max − actual` | `test_a_release_cannot_free_used_or_pending_cost` |
| M05 | `unused = amount_max − pending` | 同上 |
| M06 | `release_done` の確かめを外す | 同上 |
| M07 | `_usage` を `amount_max − released` に | `test_pending_cost_alone_above_the_allocation_is_counted` |
| M08 | `_usage` で `pending` を足さない | 同上 |
| M09 | `run_plan_id` の確かめを外す | `test_a_run_plan_and_a_run_get_one_allocation_each` |
| M10 | `run_id` の確かめを外す | 同上 |
| M11 | `_same` の本文の比較を外す | `test_the_same_record_twice_is_one_record_and_a_different_one_conflicts` |
| M12 | `DUPLICATE` 以外を成功に | `test_two_writers_cannot_both_take_the_last_room` |
| M13 | 結果不明で、読み直さずに成功を返す | `test_an_unknown_write_that_did_not_happen_is_written_again_once` |
| M14 | 結果不明で、読み直しに失敗したら成功を返す | `test_an_unknown_write_that_cannot_be_read_again_refuses` |
| M15 | `fold` の `prev_hash` の確かめを外す | `test_a_broken_link_is_refused` |
| M16 | `fold` の署名の確かめを外す | `test_a_changed_body_is_refused` |
| M17 | `fold` の `seq` の確かめを外す | `test_a_gap_in_seq_is_refused` |
| M18 | `_check_allocate` の止まった月の確かめを外す | `test_cost_above_the_allocation_is_counted_in_full_and_stops_the_month[501-0]` |
| M19 | `_lowest` を `max` に | `test_the_monthly_cap_is_the_lowest_recorded_for_the_month` |
| M20 | `_check_open` の押さえた額を 0 に | 同上 |
| M21 | `_open_envelope_for` で `open` を見ない | `test_a_closed_envelope_takes_no_allocation_but_its_allocations_still_count` |
| M22 | `ACTUAL_DECREASED` の確かめを外す | `test_confirmed_cost_never_goes_down` |
| M23 | `_add` の上限の確かめを外す | `test_sums_beyond_the_integer_bound_are_refused` |
| M24 | `fold` で `check` を呼ばない | `test_a_signed_record_that_breaks_the_rules_is_refused` |
| M25 | `_check_charge` で無い割り当てを通す | `test_a_charge_needs_its_allocation` |
| M26 | `HmacSha256Signer.verify` が鍵の名だけを見る | `test_a_changed_body_is_refused` |
| M27 | `_open_envelope_for` で月を見ない | `test_an_allocation_needs_the_open_envelope_of_its_own_month` |
| M28 | `assess_restore` で `ABSENT` 以外を照合に | `test_a_partly_restored_run_holds_its_whole_allocation` |
| M29 | `_check_open` の止まった月の確かめを外す | `test_cost_above_the_allocation_is_counted_in_full_and_stops_the_month[501-0]` |
| M30 | `_overrun` を `> amount_max + 1` に | 同上 |

- 気づいたこと【確認：読んで】：
  - M01・M02 は、拒否の理由（`OVER_MONTH_CAP` のはずが `OVER_ENVELOPE`）の違いで止まった。今の規則では、`ENVELOPE_OPEN` が「月のすべての封筒の押さえた額 ≤ 月額の上限」を守るので、`ALLOCATE` の月額の確かめを外しても封筒の確かめが同じ額を拒む（二重の守り）。お金の上では、どちらか 1 つが残れば超えない。
  - M14 の当て所は、4 章を決めた時に考えていた所（ループの前の変数）と違う。実装でその変数を置かなかったので、結果不明の分岐（`except StoreOutcomeUnknownError`）に「読み直しに失敗したら成功とする」を入れる形にした。弱め方（4 章の文）は同じ。
  - M25 を当てると、`CHARGE` は確かめを通り、`_apply` で `KeyError` になる。試験は `SpendRefusedError` を待つので失敗する（変異は止まる）。

## 6. 回帰と静的な検査

対象は commit `2e71832`（コードの commit `c7f5355` と契約の commit `2e71832`）を、作業の木とは別の detached の checkout に出したもの【確認】。

| 検査 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（G01 と同じ 68 ファイル）＋ `test_g02_spend_ledger.py` | 2628 passed、rc=0 | 2628 passed、rc=0 |

- 2628 = G01 の既定の集合の 2539 ＋ この G の 89【確認：G01 の証拠の数と足し算】。
- 印の除外は引き継ぎ文の runner のまま（`not privileged and not sandbox and not simulation and not e5 and not e6`、`-W error::ResourceWarning`）。
- 1 回目の UID 1000 の実行は、走らせ始めてすぐ `Permission denied`（rc=126）で止まった。原因は私の操作：G03 の失敗の確認で、UID 0 の runner に basetemp `/tmp/g03-root-red` を渡したため、runner が親の `/tmp` を `0700` にした。`/tmp` を `1777` に戻して、UID 1000 だけを走らせ直した（上の表の値）。止まった記録も証拠に残した（`reglogs/g02_set_uid1000_FAILED_tmp_mode700.txt`）。UID 0 の実行と G02 の変異の実行は、`/tmp` が変わる前に始まったか、UID 0 なので影響を受けない【確認：時刻と記録】。

静的な検査（引き継ぎ文の `static.sh`、基点 `d99edf8`）：ruff check 通過、ruff format 414 files already formatted、mypy 414 source files で問題なし、lint-imports 11 kept・0 broken（G01 の 10 ＋ この G の 1）。

契約の効き目：`agent_core.spend.errors` に `import agent_core.cost` を一時的に足すと、`spend-ledger-independent` が BROKEN になることを確かめて戻した【確認】。

## 7. 守るもの

- 守るクラス：11 SAME（`static.sh`）【確認】。
- `tests/support/` と `tests/prototypes/c6_foundation/` の差分（`d99edf8..2e71832`）：無し【確認】。
- `sqlite_ledger.py`・`experiment_budget.py`・`sqlite_home_chain.py`・`experiment_home.py`・`src/agent_core/types/`：差分無し【確認】。
- 変えた既存のファイルは `pyproject.toml`（契約を末尾に足しただけ。消した行は 0）【確認】。ほかは新しいファイル。

## 8. 未確認の項目

- 本物の保存（SQLite の別のファイル、または別の場所）での条件付きの追記は作っておらず、確かめていない。偽物は 1 つの process の中で `expected_head_seq` を比べるだけ。
- 2 つの process が同時に書くときの振る舞い（OS の lock、transaction の分離）は確かめていない。
- Ed25519 などの公開鍵の署名には差し替えていない（暗号の依存が未承認）。HMAC では、確かめる側も書く鍵を持つので、「書けないが確かめられる」監査役は作れない【推測：E 21.4 の外の証人の設計に効く】。
- 末尾の切り捨て・全体の巻き戻しは、この台帳だけでは見つけられない（G09 の外の証人）。
- E 34 の文に、`CHARGE` の値が累計か差分かの明記は無い。この G は累計とした（`actual_confirmed` が減らない規則と合わせやすいため）【提案】。

## 9. 判断を仰ぐ点

いずれも G03・G04 を止めるものではないので、作業を続けた。まとめの報告で挙げる。

1. 超過で止まった月を再開する記録：E 34 に無い。④ の U02 は owner の `SetBudgetStop` で止める・再開する。Spend Ledger にも owner の記録（例：`MONTH_RESUME`、署名は owner の鍵）を足すか。足すまでは、止まった月は月が替わるまで止まったまま。
2. 月額の上限の置き場：E 34 に無いので `ENVELOPE_OPEN` の `monthly_cap` に置き、月の最小を使う（下げられるが上げられない）。G03 の `SpendApproval.monthly_cap` を正とするなら、取り込みの時に `ALLOCATE` を承認と結ぶ（G03 の 10 章）。
3. `RELEASE` は 1 つの割り当てに 1 回（最終）とした。部分の解放を何度も許す設計にするか。

### 9.1 設計担当の決定（2026-12-07、G04b の指示で受け取った）

1. `MONTH_RESUME` は足さない。上限を超えた事実による止めは、再開の旗では解かない（④ の U02・Q06 と同じ）。止まった月は、月が替わるまで止まったまま。→ 今の実装のまま。→ **9.2 の決定で置き換えた。**
2. 月額の上限は、封筒の `monthly_cap` と承認（G03）の `monthly_cap` の小さいほうが効く。`ALLOCATE` は両方を確かめる。取り込みの時に結ぶ。台帳が最後の守り。→ 10 章に足した。
3. `RELEASE` は 1 つの割り当てに 1 回（最終）のまま。→ 今の実装のまま。

### 9.2 設計担当の決定（2026-12-08、Q07 を受けた G06b の指示）

1. 止めを記録にする（`MONTH_STOP`、自動）。解けるのは月が替わる時と、オーナーの署名つきの `MONTH_RESUME`（その時点で `actual + pending` が上限の中の時だけ）。9.1 の 1 を置き換える。→ G06b で作った。
2〜6. `DUPLICATE` の答えの道と `allocation_for` の試験、保存の口の答えの確かめと決まった外の例外、帳の世代の下限、`fold` の中の鍵と本文の一致。→ G06b で作った（`docs/reviews/G06B_Q07_FIXES.md`）。

## 10. 取り込む時に要る変更

- `pyproject.toml`：import-linter の契約 `spend-ledger-independent` を末尾に足した（別の commit）。既存の契約の行は変えていない。取り込む時に、`agent_core.spend` を既存の層の契約（`ports-and-adapters-layers`）のどこに置くかを決める（今は独立）。
- 本物の `SpendLedgerStore`：`agent_core.adapters` に、Journal の db とは別の保存として作る。`append_conditional` は 1 つの transaction の中で「先頭の `seq` を確かめて追記」を行う。`spend` からは import しない（契約で禁止）。
- `Signer`：暗号の依存が承認されたら Ed25519 の実装に替える。鍵の置き場と鍵の名（`key_id`）の切り替えは C2 の鍵の管理に従う。
- `ALLOCATE` を Run の開始の前に書く結線（E 34.3）と、`CHARGE`・`RELEASE` を Run の終わりと照合で書く結線は作っていない（runtime を触らないため）。G03 の承認と結んでから行う。
- `ALLOCATE` を書く前に、封筒の `monthly_cap` と承認（G03 の `SpendApproval.monthly_cap`）の両方を確かめ、小さいほうを効かせる（9.1 の 2）。台帳は封筒の上限で最後に守る。
- 次の月の押さえの記録（`HOLD_NEXT_MONTH`・`HOLD_SETTLE`）は G04b で足した（`docs/reviews/G04B_NEXT_MONTH_HOLD.md`）。
- `assess_restore` の結果（隔離）を Journal の `RECOVERING` に渡す結線は作っていない。
- 試験の偽物は `tests/pre3a_support/` に置いた（`tests/support/` は守るため触らない）。取り込む時に置き場を決める。`pyproject.toml` の pytest の `pythonpath` に `tests` があるので、`pre3a_support` はそのまま import できる。
- `docs/STATUS.md` は ① のものなので変えていない。
