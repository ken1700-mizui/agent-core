# G04 月の境（E の 39 章、AUDIT-02、E.Z44）

> 文書の状態：**DRAFT**（2026-12-07 UTC）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- E 39 の月の境を `src/agent_core/spend/month.py` に作った【確認】。タイムゾーンと余裕は設定（`BudgetMonthConfig`。仮の値 `America/Winnipeg`・30 分）、時計は外から渡す。
- 予算の月は「管理のタイムゾーンの月と UTC の月の遅いほう」、次の境は「次の月の 2 つの初めの早いほう」。境をまたぎそうな呼び出しは始めない（`今 ＋ 最大の時間 ＋ 余裕 < 境`、等しいのも不可）。
- またいだ呼び出し、または 2 つの時計の境の間の呼び出しは、課金の月が分かるまで上限の見積もりを**候補のすべての月**に数え、照合まで解放しない。次の月に続けるには新しい Run・新しい計画・後の月の `ALLOCATE` が要り、Task の上限は引き継ぐ。
- Run の区切り（`PAUSED_BUDGET`）、G02 の台帳、Gateway への結線は作っていない。
- 試験 66 件。変異 25 件はすべて両 UID で KILLED。

## 2. 作るもの（設計）

### 2.1 置き場所と範囲

- 新しい module `src/agent_core/spend/month.py`（G02・G03 と同じ package。設計担当の判断 1・4。G01 の計画の表にあった `cost/budget_month.py` の置き場は、判断 4 に合わせて変えた）。
- 使うのは標準ライブラリの `zoneinfo`・`datetime`（新しい依存なし）。タイムゾーンの表は host の `/usr/share/zoneinfo` を読む（`tzdata` の package は入っていない【確認】）。
- 時計は外から渡す（`Clock` の口。設計担当の判断 6）。実の時刻は読まない。
- タイムゾーンと余裕は設定から取る（`BudgetMonthConfig`。設計担当の指示）。仮の値は `America/Winnipeg` と 30 分（`PROVISIONAL_BUDGET_MONTH`。E 39.1 はオーナーの承認待ち、39.2 の 30 分は PROVISIONAL）。
- Run の状態（`PAUSED_BUDGET`）・Gateway・G02 の台帳への結線は作らない。判定と数え方だけを作る。

### 2.2 規則

1. **予算の月**（E 39.1）：ある時点の予算の月は、管理のタイムゾーンでの月と UTC での月の**遅いほう**（＝早いほうの境をもう越えたら次の月）。月は `YYYY-MM`。
2. **次の境**：月 `M` に入る時刻は、管理のタイムゾーンでの `M` の初め（その地の 0 時）と、UTC での `M` の初めの**早いほう**。ある時点の次の境は、その時点の予算の月の次の月に入る時刻。1 の予算の月は、ちょうどこの時刻で変わる。時点がちょうど境なら、もう次の月にいるので、その次の境を返す。
   - 例（`America/Winnipeg`。UTC より西なので、どの版の時刻表でも UTC の月が先に変わる）：2027-01 に入るのは UTC の 2027-01-01 00:00。その地の 0 時（UTC との差が −6 の表では UTC 06:00、−5 の表では UTC 05:00）は、もう 2027-01 の中なので境ではない。
   - 冬の UTC との差は、時刻表の版によって違う（Q07 の 7：host の tzdata `2026e` では、2026-11-01 から一年中 UTC−5）。試験の判定は版に依らない（UTC の月との遅いほうを取るため）。試験の記録には、使った時刻表の出どころと版を `TZDATA` の行で残す（G06b）。
3. **呼び出しを始めてよい条件**（E 39.2）：`今 ＋ 最大の時間 ＋ 余裕 < 次の境`（ちょうど等しいのは不可）。満たさなければ `NEAR_MONTH_BOUNDARY` で拒む。最大の時間は 0 より大きいこと。時計はその都度読む。
4. **Run を区切る時刻**：`次の境 − 余裕 − 最大の時間`。この時刻より前でなければ呼び出しは始められないので、Run はそれまでに `PAUSED_BUDGET` で区切る（区切る操作は作らない。時刻を返すだけ）。
5. **課金の月の候補**（E 39.3）：呼び出しの始めと、分かっている最後の時刻（まだ続いていれば今）について、管理のタイムゾーンでの月と UTC での月を取り、その最小から最大までのすべての月。
6. **月ごとの押さえ**（E 39.3、E.Z37）：照合していない呼び出しは、上限の見積もり（`max_cost`）を候補の**すべての月**に数える。照合で課金の月と実額が決まったら、その月に実額だけを数える（実額は上限を超えても全額）。照合は 1 回だけ。候補に無い月を課金の月とする照合は拒む（`UNEXPECTED_BILLING_MONTH`）。
7. **次の月に続ける**（E 39.4、E.Z11）：新しい Run（`run_id` が違う）、新しい承認の計画（`run_plan_id` が違う）、後の月の `ALLOCATE`。Task の上限は引き継ぐ：その Task の前の Run の使用額の和 ＋ 新しい `amount_max` ≤ Task の上限。
8. 時刻はタイムゾーン付きだけを受ける（`NAIVE_TIME`）。余裕は 0 以上。知らないタイムゾーンは設定の作成で拒む（`UNKNOWN_TIMEZONE`。UTC に落とさない）。

## 3. 性質と試験

試験は `tests/unit/test_g04_month_boundary.py`（66 件。parametrize を数えた数）。実装の前に書いて、走らせて失敗することを確かめた【確認：`red/red_uid1000.txt`・`red/red_uid0.txt`。両 UID とも rc=2、`ModuleNotFoundError: No module named 'agent_core.spend.month'`】。実装の前の試験の写しは `red/test_g04_before_impl.py`。

- 注意：G02・G03 と同じく、失敗は集める段の失敗。規則ごとの効き目は 5 章の変異で確かめた。
- 実装の後に試験のファイルに加えた変更：ruff と mypy の指摘で、補助の関数 `_u` の引数に型を付け、効いていない `noqa: DTZ001` を消し、区切りの注釈を短くし、lambda の表に型を付けた。`ruff format` による並べ直し。中身の意味は変えていない。
- G02 の試験の import の許可の一覧に `zoneinfo` を足した（標準ライブラリ。host のタイムゾーンの表を読む）。

| 性質 | 試験 |
|---|---|
| 仮の設定は Winnipeg と 30 分。設定は settings から読む | `test_the_provisional_configuration_is_winnipeg_and_30_minutes`、`test_the_configuration_is_read_from_settings` |
| 知らないタイムゾーン（path の形を含む）と負の余裕を拒む | `test_an_unknown_time_zone_is_refused`、`test_a_negative_margin_is_refused` |
| 予算の月は早いほうの境で変わる（UTC の西・東の両方） | `test_the_budget_month_takes_the_earlier_boundary_west_of_utc`、`test_the_budget_month_takes_the_earlier_boundary_east_of_utc` |
| 入力の時刻の offset で月が変わらない | `test_the_budget_month_does_not_depend_on_the_offset_of_the_input` |
| 次の境は次の予算の月に入る時刻。もう一方の時計の 0 時を 2 つ目の境にしない。ちょうど境なら次の境 | `test_next_boundary_is_the_turn_into_the_next_budget_month` |
| 夏時間、閏年、月の長さ、年の替わり | `test_next_boundary_in_summer_time`、`test_leap_years_and_month_lengths` |
| タイムゾーンの無い時刻を拒む | `test_naive_times_are_refused`、`test_a_naive_clock_is_refused` |
| 始めてよい条件（直前・ちょうど・直後、余裕は設定から） | `test_a_call_may_start_only_if_it_and_the_margin_end_before_the_boundary`、`test_the_start_condition_around_the_boundary`（6 例）、`test_the_margin_comes_from_the_configuration` |
| 関門は確かめるたびに時計を読む | `test_the_gate_reads_the_clock_at_each_check` |
| 最大の時間は 0 より大きい | `test_a_call_needs_a_positive_maximum_duration` |
| 最後に始められる時刻 ＝ 境 − 余裕 − 最大の時間（その時刻ちょうどは不可） | `test_the_latest_start_is_the_boundary_less_margin_and_duration` |
| 課金の月の候補：1 か月の中、境をまたぐ、2 つの時計の境の間、UTC の境にちょうど届く | `test_a_call_inside_one_month_has_one_candidate`、`test_a_call_across_the_boundary_has_both_months`、`test_a_call_between_the_two_clocks_turns_has_both_months`、`test_a_call_that_ends_on_the_utc_turn_already_touches_the_next_month`、`test_billing_months_need_an_end_not_before_the_start` |
| 照合していない呼び出しは候補のすべての月に上限を数える。照合で課金の月に実額だけ（上限を超えても全額）。候補に無い月・2 回目の照合を拒む | `test_an_unreconciled_call_across_the_boundary_is_held_in_both_months`、`test_reconciling_settles_the_billed_month_and_frees_the_other`、`test_a_reconciled_actual_above_the_estimate_counts_in_full`、`test_a_billing_month_outside_the_candidates_is_refused`、`test_a_call_is_reconciled_once`、`test_the_exposure_book_refuses_unknown_and_repeated_calls` |
| 乱数の呼び出し（30 の種、3 つの設定、各 20 件）：始めと終わりのどちらの時計の月も候補にあり、その月の押さえは上限以上 | `test_random_calls_are_never_under_counted`（30 例） |
| 次の月に続ける：新しい Run・新しい計画・後の月。Task の上限は引き継ぎ、戻らない | `test_continuing_next_month_needs_a_new_run_a_new_plan_and_a_later_month`、`test_the_task_cap_carries_over_and_is_not_reset` |

## 4. 変異の一覧（実装の前に決めたもの）

実装の前に、次の 25 の弱め方を決めた。名前と弱め方はここで固定する。実装の後に、各変異をコードの 1 か所に当てる pattern を `mut/muts_g04.py` に書く。

| 名 | 弱め方 |
|---|---|
| P01 | 次の境に管理のタイムゾーンだけを使う（UTC を見ない） |
| P02 | 次の境に UTC だけを使う（管理のタイムゾーンを見ない） |
| P03 | 次の境に早いほうでなく遅いほうを使う |
| P04 | 始めてよい条件で余裕を足さない |
| P05 | 始めてよい条件で最大の時間を足さない |
| P06 | 始めてよい条件で、ちょうど境に届くのを許す（`<` を `<=` に） |
| P07 | 予算の月に管理のタイムゾーンの月だけを使う |
| P08 | 予算の月に遅いほうでなく早いほうの月を使う |
| P09 | 課金の月の候補に、呼び出しの始めだけを使う |
| P10 | 課金の月の候補に UTC を使わない |
| P11 | 照合していない呼び出しを、候補の最初の月にだけ数える |
| P12 | 候補に無い月を課金の月とする照合を受け入れる |
| P13 | 照合の実額を上限で切る |
| P14 | 続いている呼び出しを延ばしても、候補の月を広げない |
| P15 | 照合を 2 回受け入れる |
| P16 | 次の月に続けるのに、同じ `run_id` を許す |
| P17 | 次の月に続けるのに、同じ `run_plan_id` を許す |
| P18 | 次の月に続けるのに、同じ月（または前の月）を許す |
| P19 | Task の上限を月ごとに戻す（前の Run の使用額を数えない） |
| P20 | Task の上限の境目をずらす（上限 ＋ 1 まで受け入れる） |
| P21 | タイムゾーンの無い時刻を受け入れる |
| P22 | 負の余裕の設定を受け入れる |
| P23 | 知らないタイムゾーンの設定を受け入れる（UTC に落とす） |
| P24 | 0 以下の最大の時間を受け入れる |
| P25 | 呼び出しの関門が、時計を作った時に 1 回だけ読む（古い時刻を使う） |

## 5. 変異の結果

- 方法は G02 と同じ（証拠の `mut/mutate.py`、pattern は `mut/muts_g04.py`）。
- 結果【確認】：

| UID | 変異の数（4 章） | KILLED | SURVIVED | NOT APPLIED |
|---|---|---|---|---|
| 1000 | 25 | 25 | 0 | 0 |
| 0 | 25 | 25 | 0 | 0 |

| 名 | 止めた試験（最初に失敗したもの） |
|---|---|
| P01〜P03 | `test_next_boundary_is_the_turn_into_the_next_budget_month` |
| P04〜P06・P25 | `test_a_call_may_start_only_if_it_and_the_margin_end_before_the_boundary` |
| P07・P08 | `test_the_budget_month_takes_the_earlier_boundary_west_of_utc` |
| P09・P10 | `test_a_call_across_the_boundary_has_both_months` |
| P11・P14 | `test_an_unreconciled_call_across_the_boundary_is_held_in_both_months` |
| P12 | `test_a_billing_month_outside_the_candidates_is_refused` |
| P13 | `test_a_reconciled_actual_above_the_estimate_counts_in_full` |
| P15 | `test_a_call_is_reconciled_once` |
| P16〜P18 | `test_continuing_next_month_needs_a_new_run_a_new_plan_and_a_later_month` |
| P19・P20 | `test_the_task_cap_carries_over_and_is_not_reset` |
| P21 | `test_naive_times_are_refused` |
| P22 | `test_a_negative_margin_is_refused` |
| P23 | `test_an_unknown_time_zone_is_refused` |
| P24 | `test_a_call_needs_a_positive_maximum_duration` |

- 気づいたこと：P25（時計を作った時に 1 回だけ読む）は、`CallGate` の作成の所に「その時の時刻を返す時計」に置き換える 3 行を入れる形で当てた。最初に止めたのは、時計を進めて 2 回確かめる試験（`test_a_call_may_start_only_if_..._boundary`）。

## 6. 回帰と静的な検査

対象はコードの commit `b0f3647` を、作業の木とは別の detached の checkout に出したもの【確認】。

| 検査 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（G01 と同じ 68 ファイル）＋ G02・G03・G04 の試験 | 2767 passed、rc=0 | 2767 passed、rc=0 |

- 2767 = 2539 ＋ G02 の 89 ＋ G03 の 73 ＋ この G の 66【確認：足し算】。
- 静的な検査（`static.sh`、基点 `f1dd9d5`）：ruff check 通過、ruff format 419 files already formatted、mypy 419 source files で問題なし、lint-imports 11 kept・0 broken。
- 変異は commit の前の作業の木で走らせた。最後の変異の写し（UID 0）と commit を比べ、当てた 2 行のほかは同じことを確かめた【確認：`logs/mut_tree_vs_commit.txt`】。

## 7. 守るもの

- 守るクラス：11 SAME（`static.sh`）【確認】。
- `tests/support/` と `tests/prototypes/c6_foundation/` の差分：この G（`f1dd9d5..b0f3647`）でも、`dev/pre-3a` の全体（`d99edf8..b0f3647`）でも無し【確認】。
- `sqlite_ledger.py`・`experiment_budget.py`・`sqlite_home_chain.py`・`experiment_home.py`・`src/agent_core/types/`・`pyproject.toml`：この G で差分無し【確認】。
- 変えた既存のファイルは G02 の試験の 1 行（import の許可に `zoneinfo`）だけ。ほかは新しいファイル。

## 8. 未確認の項目

- プロバイダーの課金の月が、どのタイムゾーンで区切られるか（E 39.1 のとおり、確かめていない）。
- 境の 0 時が夏時間の切り替えで存在しない、または 2 回ある地域：`zoneinfo` の既定（`fold=0`）に任せた。Winnipeg（切り替えは 2 時）と東京（夏時間なし）では起きない。ほかの地域では確かめていない。
- host のタイムゾーンの表（`/usr/share/zoneinfo`）の版。表が無い host では、設定の作成が `UNKNOWN_TIMEZONE` で止まる（安全側）。`tzdata` の package は入れていない（新しい依存になる）。→ G06b から、試験の記録に版を残す（`TZDATA system:/usr/share/zoneinfo 2026e` など）。版の固定は取り込みの時に決める。
- 夏時間の切り替えの日とほかの地域：② の Q07 が、host の表の全部のタイムゾーンで 2000〜2037 年の月の初めを走査した（Q07 の 3 章の 3。⑤ は走らせ直していない）。
- 呼び出しの最大の時間が 1 か月を超える場合：候補の月を最小から最大まで並べるので数えはするが、試験していない。
- Gateway の時刻と、呼び出しの終わりの時刻をどう測るか（単調な時計と壁の時計のずれ）。G05・G06 で扱う。

## 9. 判断を仰ぐ点

1. 予算の管理のタイムゾーン（E 39.1。今は仮の `America/Winnipeg`）と、余裕（39.2。仮の 30 分）の正式な値。owner の判断。
2. 2 つの時計の境の間（Winnipeg では UTC の 1 日 0 時からその地の 0 時まで。時刻表の版によって UTC の 5 時か 6 時まで）は、予算の月を次の月とし、その間の呼び出しは両方の月に数える。どちらの時計で課金されても足りるので安全側だが、その間の呼び出しは前の月の使用額も押さえる。これでよいか。
3. 両方の月に数える押さえを G02 の台帳に入れる形（今の `ALLOCATE` は 1 つの月だけを持つ。次の月の押さえの記録の種類を足すか、次の月の封筒に別の割り当てを書くか）。取り込みの前に決める必要がある（10 章）。

### 9.1 設計担当の決定（2026-12-07、G04b の指示で受け取った）

1. タイムゾーンと余裕の正式な値は owner の判断。今は仮の値（`America/Winnipeg`、30 分）のまま進める。
2. 2 つの時計の境の間は、両方の月に数える。今のままでよい（安全側）。
3. 次の月の押さえ：G02 に新しい記録の種類を足す。元の `ALLOCATE` を指し、次の月の上限に数える。次の月の封筒がまだ開いていない場合は、封筒を開く時に数える。→ G04b で作った（`docs/reviews/G04B_NEXT_MONTH_HOLD.md`）。

## 10. 取り込む時に要る変更

- G02 の台帳に、またいだ呼び出しの次の月の押さえを書く記録が要る（9 章の 3）。→ G04b で `HOLD_NEXT_MONTH`・`HOLD_SETTLE` と、`CallExposure` の候補の月から本文を作る `next_month_holds` を足した。`CallExposure.reconcile` と `HOLD_SETTLE` を同じ照合で書く結線は、取り込みの時に作る。
- Cost Engine の予約と Gateway の呼び出しの前に `CallGate.check` を呼び、拒まれたら Run を `PAUSED_BUDGET` で区切る結線（`latest_call_start` を使う）。今は作っていない。
- G02 の `ALLOCATE` の `month` を `budget_month` から決める結線。
- 設定の置き場（`BudgetMonthConfig.from_settings` に渡す settings をどこから読むか）。owner の値が決まったら `PROVISIONAL_BUDGET_MONTH` を置き換える。
- G02 の試験の import の許可の一覧に `zoneinfo` を足した（この G の commit に入れた）。
- `docs/STATUS.md` は ① のものなので変えていない。
