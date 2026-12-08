# U07 SG-1 の後の取り込みの準備（文書と試しの merge）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝 `dev/post-sg1`。
> - 調べた先頭（`git ls-remote`。この作業の間に動いていない）：
>   - `dev/post-sg1` `e01ad30`
>   - A `impl/phase-2-evaluation` `51b5fa9`
>   - B `dev/weekend-e6-development` `433b323`
>   - 判定器 `dev/w-c6-judge` `0e519df`
>   - `main` `d0b8635`
> - A・B には push していない。試しの merge は手元だけの commit（`local/u07-trial-merge`）で、push していない。
> - ラベル：
>   - 【確認済み】走らせて、または読んで確かめた。
>   - 【実験】測った値。
>   - 【推測】確かめていない考え。
>   - 【未確認】調べていない。
>   - 【提案】案。決定ではない。
>   - 【決定】設計担当かオーナーの決定。

## 0. 要約

- **範囲**：SG-1 に入らない WP。
  - WP2-01 の安全以外の部分（評価の記録と Results Store）
  - WP2-05、WP2-06
  - WP2-07（事前登録と統計）
  - WP2-08、WP2-11
  - **足したもの**（1.2）：Phase 1 の WP-09（予算の台帳）と WP-10（CLI の容量の制限）。U01・U02・U04 が変えたので、commit の file の一覧から見つけた。
- **衝突なし**【確認済み】：`git merge-tree --write-tree` で、A `51b5fa9` と `dev/post-sg1` `e01ad30` の間に衝突は無い。
  - 変えた file も重ならない：A が `c15d399` の後に変えた 18 file と、`dev/post-sg1` の 35 file の共通は 0。
  - 手元だけの merge の commit `367db5c` で、既定の試験の集合を両 UID で走らせた：両 UID で 6639 passed、141 deselected、rc 0。静的な検査もすべて rc 0。
- **D121**：U07 の時点では、①の D121（②の判定器 `dev/w-c6-judge` の取り込み）はまだ A に入っていなかった（A の STATUS の「次の作業」）。だから U07 では、D121 の head での試しの merge はしていない。**U12 で、D121 の後の head でやり直した（10 章）**。判定器の枝が `dfe1e09` の後に変えた 17 file と、`dev/post-sg1` の 35 file の共通は 0【確認済み】。
- **WP2-12 の統合の条件**を 3 章にまとめた：20 項目（U11 で、P120 の結果の 21〜25 を足した）。
  - 各条件について、守る今の試験の名を書いた。無いものは「WP2-12 で作る試験」と書いた。
  - 設計担当の指示にあった「置き場は、登録の計画で作った分析かを確かめられない」（U06b）も入れた（3 章の 18）。
- **C02 の LOW**（Q04 の「WP2-12 の前」の 25 本）のうち、この範囲の WP にかかるもの（4 章）：
  - 済み 5 本。
  - 未 9 本。うち、小さい直しが 5 本、設計の判断が要るものが 4 本。
  - 一部済み 1 本。
  - 範囲外 10 本（WP2-09〜15 の試作）。
  - 未のものは、この container で今の木で再現した。
- **WP の受入の表**（5 章。Q03 の形）【提案】：
  - **受入してよい**：WP2-06、WP2-07、WP2-08。
  - **条件付き**：WP2-01（安全以外の部分）。
  - **まだ**：WP2-05（T14-F1・F2 の MEDIUM が残る）、WP2-11（固定がオーナーの承認待ち、T12-F2）。
  - WP2-07 は、U05・U06b の直しの後の木で、模擬の試験 34 件を走らせ直した：両 UID で 34 passed（rc 0）。
- **オーナーの作業**：6 章。0.1.0 の 22 件の隠しテストを含む、10 件（10 は U14 で足した。U13 の決 3）。

## 1. WP ごとの取り込みの一覧

### 1.1 commit と file

`dev/post-sg1` は A の `c15d399` から作った。`c15d399..e01ad30` は 17 commit で、どれも A には無い【確認済み：`git merge-base` は `c15d399`】。

| U | commit | WP | 変えた file（src・tests） | 文書 |
|---|---|---|---|---|
| U01 | `84f56f0`、`2dd3002` | WP2-08、Phase 1 WP-09 | `adapters/sqlite_home_chain.py`、`adapters/sqlite_ledger.py`、`runtime/experiment_budget.py`、`tests/unit/test_u01_budget_overrun.py`（新） | `docs/reviews/U01_BUDGET_OVERRUN.md` |
| U02 | `1db9982`、`81b50d3` | WP2-08、Phase 1 WP-09 | `adapters/sqlite_ledger.py`、`runtime/experiment_budget.py`、`types/ledger.py`（`SetBudgetStop`）、`test_u01_budget_overrun.py`、`test_u02_ledger_stop_resume.py`（新） | `D_EVALUATION_COST.md` 10.2、`WP-09_SAFETY_COST.md` 4.6、`WP2-08_COST_ENGINE.md` 3.1、`U02_LEDGER_STOP_RESUME.md` |
| U03 | `f566c69`、`192c259` | WP2-08 | `cost/reconciliation.py`（新）、`stats/cost_quality.py`（新）、`test_u03_ledger_cancel_timeout.py`（新）、`test_u03_wp208_gaps.py`（新） | `U03_WP208_GAPS.md` |
| U04 | `acca088`、`4522ba2`、`5e59c7c` | WP2-08、Phase 1 WP-09・WP-10 | `stats/cost_quality.py`、`agent_core_cli/environment.py`（`is_new_work`）、`adapters/sqlite_ledger.py`（R4）、`test_u04_small_fixes.py`（新）、`test_u04_q05_followups.py`（新） | `E_INTEGRATION.md` 3.4、`WP2-08_COST_ENGINE.md` 3.1・6 章、`U04_SMALL_FIXES.md` |
| U05 | `121de14`、`f62d40c` | WP2-07、WP2-01 | `stats/engine.py`、`adapters/sqlite_results.py`、`tests/support/evaluation_world.py`、`test_u04_small_fixes.py`、`test_u05_stats_fixes.py`（新） | `U05_STATS_FIXES.md`、`U04_SMALL_FIXES.md` |
| U06 | `da145ae`、`f2fed58` | WP2-11 | `catalog/__init__.py`、`adapters/task_catalog_files.py`、`tests/support/catalog_world.py`（新）、`test_u06_hidden_tests.py`（新）、`test_wp2_11_task_catalog.py` | `WP2-11_TASK_CATALOG.md`、`U06_HIDDEN_TESTS.md` |
| U06b | `ff30b20`、`e01ad30` | WP2-07、WP2-01 | `stats/engine.py`、`adapters/sqlite_results.py`、`test_u05_stats_fixes.py`、`test_u06b_registered_analysis.py`（新） | `U06B_REGISTERED_ANALYSIS.md`、`U05_STATS_FIXES.md` |

- 計：35 file（src 11、tests 12、docs 12）、4684 行の追加、69 行の削除【確認済み：`git diff --stat c15d399 e01ad30`】。
- **WP ごとの src**：
  - WP2-01：`adapters/sqlite_results.py`。
  - WP2-07：`stats/engine.py`、`stats/cost_quality.py`。`cost_quality` は D 12 の費用の指標で、WP2-08 と共有する。
  - WP2-08：`runtime/experiment_budget.py`、`adapters/sqlite_home_chain.py`、`cost/reconciliation.py`。
  - WP2-11：`catalog/__init__.py`、`adapters/task_catalog_files.py`。
  - Phase 1 WP-09：`adapters/sqlite_ledger.py`、`types/ledger.py`。
  - Phase 1 WP-10：`agent_core_cli/environment.py`。
- WP2-05・WP2-06 は、`dev/post-sg1` で変えていない。
- **守るもの**：
  - 守るクラスと c6_foundation、tests/support の e6 の 7 file は、どの U でも変えていない（各 U の文書の 4 章）。
  - `evaluation/` のデータも変えていない。

### 1.2 範囲に足した WP（どこで見つけたか）

| WP | 見つけた所 | 中身 | SG-1 との関係 |
|---|---|---|---|
| Phase 1 WP-09（予算の台帳） | 1.1 の file の一覧（U01・U02・U04 の commit の `adapters/sqlite_ledger.py`・`types/ledger.py`）と `WP-09_SAFETY_COST.md` 4.6 | 下限が予約を超えた時の保留と止め（U01）、owner の `SetBudgetStop`（U02）、1 つの超過を 1 回だけ記録（U04 R4） | SG-1 の条件（`SG1_AND_SR04_PLAN.md` 5 章）に入らない。Phase 1 の受入済みの部品の振る舞いを変えたので、取り込みで Phase 1 の試験が通ることを確かめた（2 章） |
| Phase 1 WP-10（CLI） | 同上（U04 の `agent_core_cli/environment.py`） | 容量の制限で、予算の再開だけを新しい仕事として拒む | 同上 |
| WP2-09〜15 | Q04 の LOW の一覧（2.2）、`PHASE_2_IMPLEMENTATION_PLAN.md` 2 章（SG-1 の後） | A には無く、試作（`dev/parallel-wp2-15-prototype`）だけ | この U07 の範囲の外。LOW は 4 章で範囲外とした |

### 1.3 A に無いもの、D121 との重なり

- **A に無いもの**【確認済み】：
  - 上の 17 commit すべて。
  - A の `c15d399` の後の 9 commit（D119・D120。broker と e6 の支え）は、`dev/post-sg1` に無い。
- **file の重なり**【確認済み】：
  - A の `c15d399..51b5fa9`（18 file）と `dev/post-sg1`（35 file）：共通は 0。
  - 判定器の枝 `dev/w-c6-judge` の `dfe1e09..0e519df`（17 file）と `dev/post-sg1`：共通は 0。D121 の取り込みの元が判定器の枝であることは、A の STATUS の「次の作業」で確かめた。
- **D121 で①が変える場所**：A の STATUS では次のとおり。
  - 判定器を A・B に取り込む。
  - B の VM の外の記録の受け渡し。
  - 能力の検出の新しい事実（`image_id` を含む）。
  - PF で保存した format の配線。
  - どれも E-6 の支え（`tests/support/e6_*`、broker）で、`dev/post-sg1` の file と重ならない。
  - ただし、D121 の指示は「別に来る」とあり、中身は見ていない【未確認】。
- **`docs/STATUS.md`**：`dev/post-sg1` は変えていない。取り込みの時の STATUS の追跡の行は、各 U の文書の「取り込みの章」に【提案】として書いてある（7 章にまとめた）。

## 2. 試しの merge

### 2.1 衝突の検査【確認済み】

```
git merge-tree --write-tree --messages 51b5fa9 e01ad30
→ ccec5cb27b9a12151725874e1a5f8a0e220bd952（rc 0、衝突の知らせなし）
```

手元だけの commit：
- `367db5c5c3e7a729984f543cf9f385117b9c675f`（木 `ccec5cb`、親 `51b5fa9` と `e01ad30`）。
- 手元の branch `local/u07-trial-merge` に置いた。push しない。

### 2.2 既定の集合（両 UID）【実験】

方法は U05・U06・U06b の回帰と同じ（`scripts/reg_all.sh` を `nohup setsid` で）。`367db5c` の git clone を 2 つ使った。

| 集合 | UID 0 | UID 1000 |
|---|---|---|
| 既定の集合 | 6639 passed、141 deselected、rc 0（528.88 s） | 6639 passed、141 deselected、rc 0（505.37 s） |
| JUnit | tests 6639、failures 0、errors 0、skipped 0 | 同じ |

- 数の突き合わせ【確認済み：JUnit の試験の file ごとの数】：6639 ＝ 6257 ＋ 219 ＋ 163。
  - 6257 は Q03 が `c15d399` で数えた既定の集合。
  - 219 は U01〜U06b の新しい試験：u01 44、u02 25、u03 5＋34、u04 14＋10、u05 53、u06 12、u06b 22。
  - 163 は A の D120 の新しい試験：`test_d120_c6` 105、`container_check` 29、`docker_api` 5、`inbox` 6、`p2_bounds` 18。
- WP の試験の数は、両 UID で Q03 と同じ（失敗 0）：
  - WP2-01：108。
  - WP2-05：14。
  - WP2-06：11。
  - WP2-07：54。
  - WP2-08：27。
  - WP2-11：13。`test_wp2_11_task_catalog` の 3 件は U06 で書き換えた。
- Phase 1 の試験（予算の台帳と CLI を含む）も既定の集合に入り、すべて成功した。
- 記録の先頭の `SigIgn` は `0000000001001001`（`nohup` で起こした）。
- 静的な検査（UID 0 の clone）：
  - ruff format --check：421 files already formatted。
  - ruff check、mypy（421 source files）。
  - `PYTHONPATH=src lint-imports`：10 kept。
  - `secret_scan` の worktree・index・commit。
  - すべて rc 0。
- 守るもの：守るクラスと c6_foundation、tests/support の e6 の 7 file を、`dev/post-sg1` は変えていない（各 U の文書）。merge の木と A の `51b5fa9` の間で、これらの file の差分は 0 行。守るクラスは AST で 11 SAME【確認済み：`git diff 51b5fa9 367db5c` と `scripts/ast_protected.py 51b5fa9`】。merge の木と A の差は `dev/post-sg1` の 35 file だけ、merge の木と `dev/post-sg1` の差は A の 18 file だけ。`tests/support/e6_c6.py` は A の D120 が変えた。

### 2.3 WP2-07 の模擬の試験（両 UID）【実験】

U05・U06b で `classify` と分析の計画を変えたので、`simulation` の印の 3 file（`test_wp2_07_legacy.py`・`_preregistered.py`・`_simulation.py`）を `e01ad30` の clone で走らせ直した（`scripts/sim_both.sh`、`nohup setsid`）。Q03 は `c15d399` で両 UID とも 34 passed。

| 集合 | UID 0 | UID 1000 |
|---|---|---|
| `-m simulation` の 3 file | 34 passed、rc 0（264.70 s） | 34 passed、rc 0（265.50 s） |

- 事前登録の基準（`WP2-07_PREREGISTRATION.md`）を assert する `test_wp2_07_preregistered` を含む。U05 の `low > 0` と U06b の登録の回数の後も、D 16.1 の偽陽性・被覆率・検出力の基準を満たす。
- 模擬の場面のクラスタは 12 と 40 なので、17〜29 クラスタの 9,999 個の道は、この試験では通らない（U06b の 4 章）。

### 2.4 D121 の head

D121 は A に入っていない（A の head は D120 の `51b5fa9`）。D121 が A に入ったら、同じ手順（`merge-tree` → 手元の commit → `reg_all.sh`）でもう一度走らせる【提案：U08 以降か、①の取り込みの時】。

- **U12 で済み**：D121 の後の A `9689597` と `dev/post-sg1` `19bb7b5` で、試しの merge をやり直した（10 章）。

## 3. WP2-12（Runner）の統合の条件

D20 の 9 項目（`WP2-08_COST_ENGINE.md` 6 章）と、U01〜U06b で足した条件を、一か所にまとめた。「守る試験」は、今の木にある部品の水準の試験。「WP2-12 で作る試験」は、Runner が無いので今は作れない試験。

| # | 条件 | 出どころ | 守る今の試験（部品の水準） | WP2-12 で作る試験 |
|---|---|---|---|---|
| 1 | Run の grant の `experiment_id` が、必ず実験の鎖の先端のホームの EXPERIMENT の範囲になる | D20（6 章の 1） | `test_the_first_home_gets_the_experiment_cap`、`test_a_home_without_an_opening_cannot_use_the_experiment`（`test_wp2_08_experiment_budget`） | Runner が作る Run の grant が先端のホームの範囲であること |
| 2 | 試行の開始は必ず `admit_trial` を通る。Runner のほかに実験の Run を作る道が無い | D20（2） | `test_the_experiment_cap_is_enforced_by_the_ledger`、`test_the_trial_cap_is_enforced_by_the_ledger` | 実験の Run を作る道が Runner の `admit_trial` だけであること（import の契約か試験） |
| 3 | 実験ごとの `flock` を Runner の寿命の全体で持つ | D20（3） | `test_the_chain_has_one_runner`、`test_only_one_successor` | Runner の寿命と lock |
| 4 | 閉じたホームへの新しい割り当てを拒む（台帳の作業単位の上限と `admit_trial` の両方） | D20（4） | `test_closing_refuses_new_trials_even_at_zero_cost`、`test_a_blocked_home_is_not_closed`、`test_no_successor_after_a_block_in_the_closed_home`（U01） | — |
| 5 | 結果不明の Attempt を元のホームで照合してから `resolve`。照合の前に実験を完了にしない | D20（5） | `test_an_unsettled_hold_cannot_be_resolved`、`test_a_carried_hold_is_resolved_once_and_never_subtracted_twice`、`test_r6_the_s3_experiment_is_not_completable`（U04）、`test_check_chain_reports_a_stop_and_a_total_above_the_cap`（U02） | Runner の照合の順序 |
| 6 | 鎖と台帳の不一致で拒む。`repair` は鎖からの値だけを書く | D20（6） | `test_a_cap_raised_outside_the_chain_refuses_new_trials`、`test_a_tampered_chain_refuses_new_trials`、`test_a_raised_work_cap_is_detected`、`test_a_key_column_that_differs_from_the_body_is_refused`（U01） | — |
| 7 | XTU が 0 の試行も、作業単位とイベントの上限で止まる | D20（7） | `test_the_experiment_work_cap_is_a_non_monetary_limit`、`test_closing_refuses_new_trials_even_at_zero_cost` | — |
| 8 | イベントの数の強制（WORK_UNITS の近似ではない） | D20（8） | なし | **WP2-12 で作る試験**（イベントの数の上限で止まる） |
| 9 | ホームのイベント・バイト・起動の時間の上限（P-2）でホームを切り替える | D20（9） | `test_the_number_of_homes_is_bounded` | **WP2-12 で作る試験**（切り替えの判断） |
| 10 | 試行の開始の前に、すべてのホームを渡して `sync_stops` を呼ぶ。`True` なら始めない。呼び忘れが閉じた側に倒れる | U02、U04 の判断 1【決定】 | `test_sync_stops_needs_every_home`、`test_a_stop_reaches_every_later_home`、`test_the_tip_stops_before_the_resolution_is_recorded`、`test_r5_without_sync_stops_the_resolution_stops_the_tip`（U04） | **WP2-12 で作る試験**：呼ばずに試行を始めようとすると失敗する（受入の試験） |
| 11 | 止まった実験の再開は owner の `SetBudgetStop(stopped=False)` だけ。再開は CLI の容量の制限で新しい仕事 | U02、U04 の判断 4【決定】 | `test_only_the_resume_lifts_a_stop`、`test_nothing_but_the_owners_resume_lifts_the_stop`、`test_a_budget_resume_is_refused_at_the_capacity_limit`、`test_a_budget_stop_is_never_refused_at_the_limit` | Runner が自分で止めを解く道を持たないこと |
| 12 | 試行ごとの `cost_at_success`（成功までの費用）を記録し、`stats/cost_quality.TrialCost` を作る | U03（D 12.2） | `test_a_trial_without_success_is_censored_at_the_cost_it_used`、`test_the_kaplan_meier_curve_by_hand` | **WP2-12 で作る試験**：Runner の記録から `TrialCost` を作る |
| 13 | 打ち切りの理由（`BUDGET_CAP`・`OTHER`）の出どころを Runner の記録の欄に決める。決まるまで 12.2 の値は感度の分析としても使わない | U03、U04 の判断 5【決定】 | `test_no_value_when_a_trial_stopped_for_another_reason` | **WP2-12 で作る試験**：試行の終わり方から理由を決める規則 |
| 14 | 照合の許容誤差（`cost/reconciliation.Tolerance`、1.00 と 2 %）は PROVISIONAL。オーナーの承認は WP2-08 の受入の時 | U03、U04 の判断 5【決定】 | `test_the_tolerance_is_the_larger_of_the_floor_and_the_share`、`test_explained_differences_above_the_tolerance_fail`、`test_any_unexplained_difference_fails_whatever_its_size` | — |
| 15 | 分析の `results_head` は「分析を足す直前の置き場の head」。判断の `analysis_ref` は「分析の entry の hash」 | U05 7 章【決定（U05 の後）】 | `test_t13_f4_an_analysis_outside_the_registration_or_the_store_is_refused`、`test_t13_f4_the_decision_names_the_stored_analysis_once` | Runner と判断の記録の手順が、この定義で書くこと |
| 16 | 保留（hold）が残る間は分析を書かない | U05 8 章の 4【決定】 | `test_t13_f4_an_analysis_waits_for_every_hold` | — |
| 17 | `AnalysisResult.n_tasks` は対の作れる課題の数。対の作れない課題は分析に入らない | U06b（決定 3） | `test_n_tasks_is_the_number_of_paired_tasks`、`test_n_tasks_counts_every_paired_task` | Runner の集計が同じ定義を使うこと |
| 18 | 正式の分析は既定の（登録の）`AnalysisPlan` で作る。`registered=False` の出力を `AnalysisResult` にしない。**置き場は、登録の計画で作った分析かを記録から確かめられない**（記録に回数と印の欄が無い） | U06b（決定 1）、設計担当の指示（U07） | `test_t13_f7_a_registered_plan_with_another_count_is_refused`、`test_no_decision_on_a_plan_that_is_not_registered`、`test_a_smaller_count_only_on_a_plan_marked_not_registered` | **WP2-12 で作る試験**：登録でない出力を置き場に書く道が無いこと |
| 19 | `ExperimentSpec.analysis_plan_ref` を `Registration`・`AnalysisPlan` に結び付ける（今は不透明な digest） | U05 5 章・6 章の 2 | なし | **WP2-12 で作る試験**：分析が登録の digest の計画で作られたこと |
| 20 | 採点は、`verify`（`TaskCatalog.load` の `hidden_tests=`）に渡した中身と同じ隠しテストを使い、使う前に `hidden_tests_digest` で参照と照らす。隠しテストの中身（`eval_secret`）を記録や Journal に書かない | U06 6 章 | `test_the_loader_verifies_the_hidden_tests`、`test_verify_checks_the_hidden_tests_after_the_freeze`、`test_experiment_task_refs_need_the_hidden_tests` | **WP2-12 で作る試験**：採点の Sandbox に入れる中身が照らした中身と同じこと。記録に中身が出ないこと |
| 21 | 分析の種（`AnalysisPlan.seed`）は事前登録で決まっていないので、選べる。ただし、`ExperimentSpec.analysis_plan_ref` で計画の digest に結び、正式の分析はその計画で作る（19 と同じ道）。cluster t との境目（30 クラスタ）と sign-flip の回数（9,999）は登録の値で固定（U06b、U11） | U11（P120 #3） | `test_p120_3_a_registered_plan_keeps_the_registered_threshold` | **WP2-12 で作る試験**：計画の digest と種の結び付け |
| 22 | 下限が 0 の近くにある時のモンテカルロの誤差（種で結論が変わりうる）の扱い：境目の幅を決めるか、回数を増やすか | U11（P120 #3） | なし | **WP2-12 で作る試験**（扱いが決まった後） |
| 23 | 差の区間の下限が負の時の記録の形（`Ppm` は 0 以上なので、今は負の下限を書けない）。今の置き場は、ADOPT を `ci_low_ppm > 0` かつ `n_tasks > 0` の分析の上だけにする | U11（P120 #4） | `test_p120_4_adopt_needs_a_positive_lower_bound_and_tasks` | **WP2-12 で決める**（記録の形式） |
| 24 | Benchmark Runner の道で、容量の制限（`LIMITED`）をどう扱うか。今の制限は CLI の `Session._owner_ops` にだけあり、`JournalExperimentHome.apply_owner` は渡された owner をそのまま呼ぶ | U11（P120 #9） | なし | **WP2-12 で作る試験** |
| 25 | 判断は、分析の後に試行・精算・点数が足されていない時だけ（足されたら新しい分析が要る） | U11（P120 #2） | `test_p120_2_a_decision_needs_the_analysis_to_be_the_latest` | Runner の手順がこの順で書くこと |

- **U15a で作った試験**（`tests/unit/test_u15a_runner.py`。WP2-12 の段 1、合成の世界）：1・2・3・10・11・12・13・20・24 と、19・21 の計画の照合。U15b で作る：8・9・15〜19・21（分析の道）・25。22・23 は決 4・決 6 の後（`docs/reviews/U15A_RUNNER_STAGE1.md` 3 章）。
- **U15b で作った試験**（`tests/unit/test_u15b_runner.py`）：5（Runner の照合の順）・8・9・15・16・17・18・19（baseline と候補を逆にした計画、構成の照合）・21・25 と、決 7 の外の検査。22・23 は決 4・決 6 の後で、`xfail(strict=True)` の印を付けた試験がある（`docs/reviews/U15B_RUNNER_STAGE1_ANALYSIS.md`）。
- 実 API の前の条件（D20）はそのまま残す：連鎖の全体の巻き戻しと、別の連鎖の作成に対する独立の証人。
- Runner の全体の再現性（Q04 3 章「再現性」）も、WP2-12 で作る試験に入る。

## 4. C02 の LOW（Q04 の「WP2-12 の前」の 25 本）

Q04 の `Q04_C02_LOW_REGISTER.md` 2.2 の 25 本を、この範囲の WP（WP2-01・05・07・08・11）にかかるかで分けた。

- 再現は、今の `dev/post-sg1`（`e01ad30`）で両 UID で走らせた。両 UID の出力は、一時の path を除いて同じだった【確認済み】。
  - C02 の `T14/repro_rules.py`・`repro_compaction.py`・`repro_isolation.py`：変えずに写して走らせた。出力は C02 の元の出力と同じ。
  - C02 の `T12/repro_catalog.py`：U06 の `freeze` の形に合わせて写し直した（`repro/U07/repro_catalog.py`）。
- 「小さい直し」は、閉じた側に倒すだけで、記録の形式も API の意味も変えずに済むもの。④が U08 以降でやれる【提案】。
- 「設計の判断」は、記録の形式、hash の範囲、規則の意味のどれかを決める必要があるもの。

| ID | WP | 判定 | 今の木での様子 | 区分【提案】 |
|---|---|---|---|---|
| T04-F3 | WP2-08 | **済み**（U02） | `check_chain` が止めと上限の超えを報告する（`test_check_chain_reports_a_stop_and_a_total_above_the_cap`、`test_r6_the_s3_experiment_is_not_completable`） | — |
| T13-F5 | WP2-01 | **済み**（U05） | `test_t13_f5_one_run_and_one_journal_position_per_trial` | — |
| T13-F6 | WP2-07・01 | **済み**（U05） | `test_t13_f6_*` の 4 つ | — |
| T13-F7 | WP2-07 | **済み**（U06b） | 登録の 9,999 個（`test_t13_f7_*`） | — |
| T25-F4 | WP2-11 | **済み**（U06） | 3 件を合成の隠しテストで固定する形に書き換えた | — |
| T12-F2 | WP2-11 | **未**（再現） | `[H3] start_patch changed: task_ref equal=True`、`repo files+version changed: task_ref equal=True` | **設計の判断**：`TaskSpec` に始めの状態（worktree の hash か repo の版）を入れると `task_ref` の意味と登録の記録が変わる。今は、固定した manifest の MAC が worktree の hash を含むことで緩和されている（C02 の LOW の理由） |
| T12-F3 | WP2-11 | **未**（再現） | `[H1 relative traversal] OK`、`[H1 absolute path] OK`（`root/dev` の外を読む） | **小さい直し**：`version` を SemVer に限る（`..`・`/` を拒む） |
| T12-F4 | WP2-11 | **未**（再現） | 重複した `task_key` の候補を 31 件で読む。固定の読み込みで型のない `ValidationError`。8 バイトの鍵で型のない `ValueError`（H5） | **小さい直し**：重複を `CatalogError` で拒む。`load` の中の `ValidationError`・`ValueError` を型のある誤りに包む。中身を出さない（`hide_input_in_errors`） |
| T12-F5 | WP2-11 | **未**（再現、INFO） | `[H6 0.1.0 frozen.json loaded as version 0.2.0] OK -> (FROZEN, '0.1.0')` | **小さい直し**：`frozen.manifest.version` を求めた版と比べる |
| T14-F3 | WP2-05 | **未**（再現。出力が C02 と同じ） | CRLF の承認した規則が I2 から D2 に下がる | **設計の判断**：承認の digest を生の文と LF に直した文のどちらで取るか |
| T14-F4 | WP2-05 | **未**（同上） | `*` を含む規則のパスで型のない誤り、大小文字だけ違うパスの id の衝突 | **小さい直し**：型のある拒否に包む。大小文字の衝突を拒む【推測：C02 の最小の直しから】 |
| T14-F5 | WP2-05 | **未**（同上） | 切り詰めで文が長くなる、`[` で始まる結果が消えない | **小さい直し**：切り詰めの後の長さを元より短くする。印の判定を形で行う【推測】 |
| T14-F6 | WP2-05 | **未**（同上） | compaction の hash が出どころ・優先度・種類を見ない、同点の順が入力の順に依る | **設計の判断**：hash の範囲を変えると圧縮の記録の hash が変わる |
| T14-F7 | WP2-05 | **未**（同上、INFO） | 要約の命令の除去を抜けられる、B1 5.2 の矛盾の確認が無い、C2 のラベルが無い | **設計の判断**：要約の扱い（B1）とラベル（C2）の仕様 |
| T25-F5..F9 | WP2-05・07・01・11（と E-6 の部品） | **一部済み** | 統計の L＝0（U05）、Results の分析と判断の追記（U05・U06b）、catalog の固定の境（U06）は試験を足した。Context（derived_from・MUST の組・余裕）は未。統計の E2・E3 は一部（U05 の `test_c3_n1_a_worse_configuration_is_not_adopted_by_rule_a` が E3。既定の E2 の道を名指す試験は見ていない【未確認】）。trace の解析は E-6 の部品で範囲外 | 残りは**小さい直し**（試験を足すだけ）。T14 の直しと一緒に |
| T19-F2〜F4 | WP2-15（試作） | **範囲外** | A に無い（`dev/parallel-wp2-15-prototype`） | 試作の扱いを WP2-12 の前に決める（Q04） |
| T20-F3 | WP2-13（試作） | **範囲外** | 同上 | 同上 |
| T20-F4・F5 | WP2-12（試作） | **範囲外** | 同上 | 同上 |
| T20-F6・F7 | WP2-14（試作） | **範囲外** | 同上 | 同上 |
| T21-F3 | WP2-10（試作） | **範囲外** | 同上 | 同上 |
| T21-F4 | WP2-09（試作） | **範囲外** | 同上 | 同上 |

- 数：25 本。
  - 済み 5 本（T04-F3、T13-F5・F6・F7、T25-F4）。
  - 未 9 本：
    - T12-F2〜F5 の 4 本。
    - T14-F3〜F7 の 5 本。
    - 区分は、小さい直し 5 本（T12-F3・F4・F5、T14-F4・F5）、設計の判断 4 本（T12-F2、T14-F3・F6・F7）。
  - 一部済み 1 本（T25-F5..F9）。
  - 範囲外 10 本（T19-F2・F3・F4、T20-F3・F4・F5・F6・F7、T21-F3・F4）。
  - 5＋9＋1＋10＝25。
- 範囲外とした 10 本は、すべて WP2-09〜15 の試作（P）にある。
- **MEDIUM のうち、この範囲で残るもの**：WP2-05 の T14-F1・T14-F2（Q03 で再現。U01〜U06b の列に入っていない）。同じ script（`repro_compaction.py`・`repro_isolation.py`）の出力が C02 と同じなので、今の木でも残る【確認済み】。WP2-01 の T08-F1（Journal の形の検査、MEDIUM）は WP2-01 の安全の部分なので、この範囲の外とした。

## 5. WP ごとの受入の表（Q03 の形）

判定の語は Q03 と同じ（満たす／満たさない／未確認）。基準は Q03 の各 WP の表と同じ。今の `dev/post-sg1`（`e01ad30`）と、試しの merge（`367db5c`）で判定した。Q03 からの変化に「（Q03：…）」を付けた。

### 5.1 WP2-01（安全以外の部分：評価の記録と Results Store）

| # | 基準（Q03 の番号） | 判定 | 根拠 |
|---|---|---|---|
| 1 | 既存と新しい試験が成功（1） | 満たす【確認済み】 | 2 章 |
| 3 | `spec_hash` の決定性（3） | 満たす | Q03 と同じ試験 |
| 4 | 固定の後の変更の拒否（4） | 満たす | 同上 |
| 5 | 連鎖の改ざんの拒否（5） | 満たす | 同上。U05 の新しい規則も開き直しで検査する（`test_n_tasks_is_the_number_of_paired_tasks` の開き直し） |
| 6 | 1 試行に 1 つの採点、分析と判断が事前登録と保存した試行に結び付く（6、【提案】の基準） | **満たす**（Q03：満たさない） | U05（T13-F3・F4・F5）、U06b（`n_tasks`）。試験は 3 章の 15〜17 |

- 2（Journal v3・v4）と 7（Agent の経路から書けない）は、安全の部分として範囲の外。
- 残りの判断：
  - 3 章の 18・19。記録に登録の印が無いこと、`analysis_plan_ref` の結び付け。WP2-12 で。
  - T08-F1。WP2-01 の安全の部分。
- **推奨【提案】：条件付き**。条件は、3 章の 18・19 を WP2-12 の受入の試験に入れること。

### 5.2 WP2-05 Context Engine v1

`dev/post-sg1` では変えていない。Q03 の判定のまま【確認済み：T14 の script の出力が C02 と同じ】。

| # | 基準 | 判定 |
|---|---|---|
| 2 | 上位の命令と安全の制約が切り詰められない | **満たさない**（T14-F2） |
| 6 | B1 の権限の階層、ProtectedFact を保つ | **満たさない**（T14-F1・F2） |
| 3 | 決定性 | 満たす（ただし T14-F6 を再現した。同点の順が入力に依る） |
| ほか（1・4・5・7） | | 満たす（Q03） |

- **推奨【提案】：まだ**。T14-F1・F2（MEDIUM）は、圧縮を Agent のループに入れる前に直す（Q03）。U08 の候補にした（8 章）。

### 5.3 WP2-06 Planning Engine v1

- 変えていない。Q03 の 6 基準をすべて満たす。
- 試しの merge で `test_wp2_06_planning` が両 UID で成功した【確認済み：2 章】。
- **推奨【提案】：受入してよい**（Q03 と同じ）。

### 5.4 WP2-07 Statistics Engine と事前登録

| # | 基準（Q03 の番号） | 判定 | 根拠 |
|---|---|---|---|
| 1〜4 | D 16.1 の偽陽性・被覆率・検出力・クラスタ（1〜4） | 満たす【確認済み】 | U05・U06b の後の木（`e01ad30`）で、模擬の試験 34 件を両 UID で走らせた（2.3） |
| 5・6 | 決定性、既知の値（5・6） | 満たす | 既定の集合（2 章） |
| 7 | 分析の計画を固定の後に変えない（7） | 満たす | 加えて、登録の回数と違う計画を拒む（U06b） |
| 8 | 判定の手順が、有意でない・壊れた・害のある結果を採用しない（8） | **満たす**（Q03：満たさない） | U05（T13-F1・F2・C3-N1）。試験は `test_t13_f1_*`・`test_t13_f2_*`・`test_c3_n1_*` |

- 残りの判断：17〜29 クラスタの 9,999 個の被覆率は未検証（D20 のとおり、`WP2-07_STATISTICS.md` 6 章の 1）。
- **推奨【提案】：受入してよい**（Q03：条件付き）。条件だった T13-F1・F2・C3-N1 は直した。

### 5.5 WP2-08 Cost Engine

| # | 基準（Q03 の番号） | 判定 | 根拠 |
|---|---|---|---|
| 1 | どの階層でも上限を超えた件数 0（1） | **満たす**（Q03：満たさない） | U01（T03-F1・T04-F1・F2・T08-F2）。C02 の再現は直した木で閉じる（U01 の文書 2 章） |
| 2 | ホームの切り替えで上限が増えない（2） | **満たす**（Q03：満たさない） | U01・U02（止めがすべてのホームに届く）、U04（Q05 の R1〜R6） |
| 3〜8 | 保留、調整 1 回、異常終了、後継の重複、以前の版の DB、金銭以外の上限（3〜8） | 満たす | Q03 と同じ試験。`test_no_stored_format_changes` も成功 |
| 9 | D 16.1 の BillingScheme・照合・打ち切り・0 の扱い（9） | **一部満たす**（Q03：未確認） | 照合（許容誤差）、打ち切り（12.2）、0 の扱い（12.3）、キャンセル・タイムアウト（10.2）は U03 で足した。**BillingScheme は無い**（Phase 3A、U03 の計画） |
| 10 | 試験用の価格表を本番のモードで使わない（D.V14）（10） | **未確認** | 本番のモードが無い。U03 の文書に Phase 3A の計画 |

- 残りの判断：
  - 照合の許容誤差（PROVISIONAL）をオーナーが承認すること（3 章の 14）。
  - BillingScheme と D.V14 は Phase 3A の前。
- **推奨【提案】：受入してよい**（Q03：まだ）。WP2-08 の受入の条件（上限の超過 0）は満たした。9・10 の残りは Phase 3A の前の条件として持ち越す。許容誤差の承認は、受入の時にオーナーに聞く（U04 の判断 5）。

### 5.6 WP2-11 Task Catalog

| # | 基準（Q03 の番号） | 判定 | 根拠 |
|---|---|---|---|
| 1 | 版が固定され、採点のプログラムと結び付く（1） | **満たさない** | 集合は候補のまま。22 件の `hidden_tests_ref` は None で、オーナーが隠しテストを書くまで固定できない（U06） |
| 2 | 分割の間の重複の検査（2） | 満たす | Q03 と同じ |
| 3 | 版の固定（3） | **一部**（Q03：満たす、ただし T12-F2 が本当なら変わる） | T12-F2 を今の木で再現した（4 章）。固定した manifest の MAC が worktree の hash を含むので、固定した集合では始めの状態の変更は拒まれる。`task_ref` だけでは区別できない |
| 4 | AI からの書き換えの拒否（4） | **満たす**（Q03：満たさない） | U06（T12-F1）。隠しテストの digest が MAC の下にあり、中身の差し替えを拒む |
| 5・6 | validation・holdout を置かない、候補 20〜50 件（5・6） | 満たす | Q03 と同じ |

- 残りの判断：
  - 隠しテストの置き場（オーナー。6 章）。
  - T12-F2（設計の判断。4 章）。
  - T12-F3〜F5（小さい直し）。
- **推奨【提案】：まだ**。オーナーの固定（隠しテストを書いた後）を待つ。

### 5.7 全体

| WP | Q03 の推奨 | U07 の推奨【提案】 | 変わった理由 |
|---|---|---|---|
| WP2-01（安全以外） | 条件付き | 条件付き | 記録の整合（6）は満たした。条件は WP2-12 の試験（3 章の 18・19）に移った |
| WP2-05 | まだ | まだ | 変えていない |
| WP2-06 | 受入してよい | 受入してよい | — |
| WP2-07 | 条件付き | 受入してよい | U05・U06b |
| WP2-08 | まだ | 受入してよい | U01〜U04 |
| WP2-11 | まだ | まだ | T12-F1 は直した。固定はオーナー待ち |

## 6. オーナーの作業の一覧

| # | 作業 | 出どころ | 何を待つか |
|---|---|---|---|
| 1 | dev 0.1.0 の HIDDEN_TESTS の 22 件の隠しテストを書き、`hidden_tests_digest` を `tasks.json` の `hidden_tests_ref` に記録する | U06、設計担当がケンに伝える【決定】 | WP2-11 の固定 |
| 2 | 隠しテストの本物の置き場を決める（公開のリポジトリの外。Test Vault か、オーナーだけが書ける別のリポジトリか）と、`TaskCatalog.load(hidden_tests=)` への渡し方 | U06 8 章の 1 | 同上 |
| 3 | dev の集合の固定の承認（オーナーの鍵での `freeze` と `frozen.json`） | `WP2-11_TASK_CATALOG.md` 3 章 | 1・2 の後 |
| 4 | 採点のプログラム（`pytest_hidden` ほか）の実装の承認 | `WP2-11_TASK_CATALOG.md` 3 章の 3（WP2-09） | SG-1 の後 |
| 5 | 評価の側での validation の指紋との重複の確認 | `WP2-11_TASK_CATALOG.md` 3 章の 5 | 固定の前 |
| 6 | 照合の許容誤差（`Tolerance`：1.00 と 2 %、PROVISIONAL）の承認 | U03、U04 の判断 5【決定：WP2-08 の受入の時に聞く】 | WP2-08 の受入 |
| 7 | WP2-01（安全以外）・05・06・07・08・11 の受入（SG-1 の条件 6 との関係を含む。Q03 13 章の 1） | Q03、`SG1_AND_SR04_PLAN.md` 5 章の 6 | 5 章の表 |
| 8 | 予算の停止と再開の op（`SetBudgetStop`）の owner の鍵の扱い。owner の MAC で署名する。再開は CLI の容量の制限を受ける | U02、U04 の判断 4 | Runner（WP2-12）を動かす前【推測：鍵の保管はオーナーの運用】 |
| 9 | BillingScheme と本物の価格表、D.V14（試験用の価格表を本番で拒む）の承認 | U03 の計画、Q04 3 章 | Phase 3A の前 |
| 10 | 分析の計画の文書（`AnalysisPlanDoc`：`AnalysisPlan` と `Registration` の全欄。その digest が `ExperimentSpec.analysis_plan_ref`）の置き場を決める。spec と同じオーナーの置き場の案 | U13 の決 3【決定：設計担当、置き場はオーナーの作業】 | WP2-12 で実験を凍結する前 |
| 11 | spec を作る時の決まり：Runner で走らせる spec の `allowed_invalid_reasons` は、Runner が記録しうる理由（`RUNNER_FAILURE`、`GRADER_CRASH`、`GRADING_IMPOSSIBLE` と、executor が `invalid_reasons()` で言うもの）を許す。許さない spec は Runner が始めで拒む | U18 の決 (C)【決定：設計担当】 | WP2-12 で実験を凍結する前 |

## 7. 取り込みの時の STATUS の追跡の行【提案】

各 U の文書の取り込みの章をまとめた。①が A・B に取り込む時に、STATUS に入れる候補。

1. WP2-12 の統合の条件（3 章の 1〜20）を、`WP2-08_COST_ENGINE.md` 6 章に加えるか、この文書を指す 1 行にする。
2. `freeze` の呼び方の変更（U06）。A `51b5fa9`・B `433b323` の src・tools に呼び手は無い。tests では `test_wp2_11_task_catalog.py` だけが使い、U06 で書き換えた。B のこの file は A と同じ【確認済み：git grep と git diff】。
3. C02 の LOW のうち未の 9 本（4 章）の期限：WP2-11 の 4 本は固定の前、WP2-05 の 5 本は圧縮を Agent のループに入れる前。
4. 範囲外の 10 本（試作）は、Q04 のとおり WP2-12 の前に試作の扱いを決める。

## 8. 判断を仰ぐ点と U08 の候補

### 8.1 判断を仰ぐ点

1. **T12-F2**（`task_ref` が始めの状態を含まない）：`TaskSpec` に始めの状態を足して `task_ref` を変えるか（登録の記録の意味が変わる）、固定した manifest の MAC で足りるとして文書に残すか。【提案】WP2-11 の固定の前に決める。
2. **T14-F3・F6・F7**（WP2-05）：承認の digest の文の形、compaction の hash の範囲、要約とラベルの仕様。WP2-05 の担当（①か④）と時期。
3. **WP2-05 の T14-F1・F2（MEDIUM）**：U01〜U06b の列に入っていない。誰がいつ直すか。【提案】U08 で④が、T14-F4・F5 と一緒に（再現の script は C02 にある）。
4. **記録に登録の印が無いこと**（3 章の 18）：WP2-12 の Runner の道で守る、で決まった【決定】。記録の形式に欄を足すかは WP2-12 の設計で。
5. **WP2-07・08 の推奨の変更**（「受入してよい」）：オーナーの受入に進めるか。

### 8.2 U08 の候補（小さい直し）【提案】

| # | 中身 | WP | 大きさの見込み【推測】 |
|---|---|---|---|
| 1 | T12-F3：`TaskCatalog.load` の `version` を SemVer に限る | WP2-11 | 小（検査 1 つと試験） |
| 2 | T12-F4：重複した `task_key` を拒む。`load` の型のない例外を `CatalogError`・`CatalogTamperedError` に包む。誤りに中身を出さない | WP2-11 | 小 |
| 3 | T12-F5：固定の manifest の版を、求めた版と比べる | WP2-11 | 小 |
| 4 | T14-F4・F5：規則のパスの型のある拒否と大小文字の衝突、切り詰めの長さと `[` の判定 | WP2-05 | 小〜中 |
| 5 | T25-F5..F9 の残り：Context と統計の E2・E3 の既定の道の試験 | WP2-05・07 | 小（試験だけ） |
| 6 | T14-F1・F2（MEDIUM）：8.1 の 3 で決まれば | WP2-05 | 中 |
| 7 | 試しの merge を D121 の head でもう一度（2.4） | — | 小（走らせるだけ） |

## 9. 確かめていないこと

- 【未確認】D121 の指示の中身。2.4 のとおり、A に入った後に試しの merge をし直す。
- B（`433b323`）については、指示は A だけなので、試しの merge はしていない。分かったこと【確認済み】：
  - `git merge-tree --write-tree 433b323 e01ad30` は `refusing to merge unrelated histories` で止まる。B と `dev/post-sg1` に共通の祖先が無い。
  - A `51b5fa9` と B `433b323` の差の 73 file と、`dev/post-sg1` の 35 file の共通は 0。
  - `dev/post-sg1` が変えた src と試験の file は、A と B で同じ中身（`git diff 51b5fa9 433b323` が 0 行）。
  - B への取り込みの手順（cherry-pick か、file の写し）は①が決める【提案】。
- 【未確認】`sandbox`・`privileged`・`e5`・`e6` の印の試験は走らせていない（いつもどおり）。
- 【推測】範囲外とした試作の LOW 10 本の今の状態は、試作の枝を走らせていないので C02 の時点のまま。

## 10. U12：D121 の後の試しの merge（追記、2026-12-08）

> - 書いた者：Claude Code ④（post-sg1）。設計担当の D121 の合図による。
> - 調べた先頭（`git ls-remote`）：
>   - `dev/post-sg1` `19bb7b5`
>   - A `9689597`
>   - B `e42d5cd`
>   - 判定器 `dev/w-c6-judge` `0e519df`（U07 の時と同じ）
>   - `main` `d0b8635`
> - A・B には push していない。試しの merge は手元だけの commit で、push していない。
> - 記録は `claude/u12-evidence`。

### 10.1 衝突の検査【確認済み】

```
git merge-tree --write-tree --messages 9689597 19bb7b5
→ 3a2518301cfe496cb2fcd29d14465fe798decb9d（rc 0、衝突の知らせなし）
```

- 共通の祖先は `c15d399`（U07 と同じ）。
- 手元だけの commit：
  - `2bea82a2550ea9ba9a1a5c32edd0a84cc25cd55f`（木 `3a25183`、親 `9689597` と `19bb7b5`）。
  - 手元の branch `local/u12-trial-merge` に置いた。push しない。
- merge の木と A の差は、`dev/post-sg1` が `c15d399` の後に変えた 56 file と一致した。merge の木と `dev/post-sg1` の差は、A が `c15d399` の後に変えた 45 file と一致した。

### 10.2 既定の集合と全体（両 UID）【実験】

方法は 2.2・2.3 と同じ（`scripts/reg_all.sh`、`run_tests.sh`、`nohup setsid`）。`2bea82a` の git clone を使った。

| 集合 | UID 0 | UID 1000 |
|---|---|---|
| 既定の集合 | 7553 passed、141 deselected、rc 0（464.60 s） | 7553 passed、141 deselected、rc 0（459.81 s） |
| JUnit | tests 7553、failures 0、errors 0、skipped 0 | 同じ |
| `-m simulation`（`tests/` の全体） | 34 passed、7660 deselected、rc 0（273.42 s） | 34 passed、7660 deselected、rc 0（271.28 s） |

- **全体**：集めた 7694 件のうち、$0 で、root・Docker・VM・`AGENTCORE_E5/E6` なしに走る 7587 件（既定の 7553 と simulation の 34）を走らせた。すべて成功した。
- **走らせていない 107 件**：privileged 7、sandbox 56、e5 41、e6 3。どれも作業の決まり（特権の試験と E-5/E-6 は走らせない）か、環境（E-1/E-2、適合した host）で走らない。
  - 141 の deselected の内訳：privileged 7、sandbox 56、simulation 34、e5 41、e6 3【確認済み：`--collect-only` を印ごとに】。
  - e5 は、`-m` で名指しても、適合した host でなければ conftest が外す。
  - 141 は U07 の時（A `51b5fa9`）とも、`dev/post-sg1` `19bb7b5` とも同じ。D121 は印の付いた試験を足していない。
- 静的な検査（UID 0 の clone）：すべて rc 0。
  - ruff format --check：441 files already formatted。
  - ruff check。
  - mypy：441 source files。
  - `lint-imports`：10 kept。
  - `secret_scan` の worktree・index・commit。
- 記録の先頭の `SigIgn` は `0000000001001001`（`nohup` で起こした）。

**U07 の数（6639）との差**【確認済み：先頭ごとの `--collect-only` と、試験の file ごとの数】：

7553 ＝ 6639 ＋ 752 ＋ 162。

- **752 は D121 で A に入った試験**（A の既定の集合：`51b5fa9` で 6420 → `9689597` で 7172）。
  - 判定器の取り込みで 681：`test_w53_wc6_judge` 135、`w55` 92、`w56` 37、`w57` 117、`w58` 47、`w59_wc6_judge6` 116、`w59_wc6_p116_survivors` 19、`w59_wc6_t17f5` 81、`w60` 37。
  - D121 自身で 71：`test_d121_container_labels` 23、`ds_bounds` 19、`e6_no_cli_serve` 2、`preflight_records` 12、`start_cleanup` 14、`test_wp10_cli_process` に 1（1024 より上の descriptor）。
- **162 は U08〜U11 で `dev/post-sg1` に足した試験**（`e01ad30` → `19bb7b5`、`dev/post-sg1` だけの既定の集合は 6476 → 6638）。
  - `test_u08_catalog` 22、`u08_context_compaction` 23、`u08_q06_followups` 21、`u08_t25_tests` 25、`u10_wp205_spec` 43、`u11_p120_fixes` 28。
- 検算：7553 ＝ 6257（`c15d399`）＋ 915（A：D120 の 163 と D121 の 752）＋ 381（`dev/post-sg1`：U01〜U06b の 219 と U08〜U11 の 162）。

### 10.3 守るもの【確認済み】

- merge の木と A `9689597` の間で、守る file（c6_foundation と、tests/support の e6 の 7 file）の差分は 0 行。守るクラスは AST で 11 SAME。
- merge の木と `c15d399` の間でも、守るクラスは AST で 11 SAME。
- `dev/post-sg1` は守る file を変えていない（`git diff c15d399 19bb7b5` が 0 行）。
- tests/support の e6 の 7 file は、A が D120・D121 で変えた（`c15d399..9689597` で 7 file、1196 行の追加、102 行の削除）。merge の木はそれを A のまま持つ。

### 10.4 file の重なり【確認済み】

`dev/post-sg1` の 56 file（`c15d399..19bb7b5`）との共通：

| 比べた集合 | file の数 | 共通 |
|---|---|---|
| A が `c15d399` の後に変えた file（`c15d399..9689597`） | 45 | 0 |
| A の D121（`51b5fa9..9689597`。判定器の取り込み、P119 #1 の直しを含む） | 32 | 0 |
| 判定器の枝が変えた file（`dfe1e09..0e519df`） | 17 | 0 |
| B の D121（`433b323..e42d5cd`） | 64 | 0 |
| A `9689597` と B `e42d5cd` の差 | 74 | 0 |

- 判定器の 17 file は、A の D121 の 32 file にすべて入っている。A `9689597` での中身は `0e519df` と同じ（`git diff` が 0 行）。
- A の D121 の残りの 15 file はどれも `dev/post-sg1` の外にある：
  - `src/agent_core_broker/docker_backend.py`・`server.py`、`src/agent_core_supervisor/client.py`
  - tests/support の `e6_launcher`・`e6_trust`・`slow_docker`
  - `test_d121_*` の 5 file、`test_wp10_cli_process.py`
  - `STATUS.md`、`OWNER_DECISIONS.md`、`D121_JUDGE_MERGE.md`
- 近い所が 1 つある：
  - D121 は `test_wp10_cli_process.py` に、1024 より上の descriptor で読む試験を足した。
  - `dev/post-sg1` は `agent_core_cli/environment.py`（容量の制限、U04・U11）を変えた。
  - 足した試験は `environment.py` を使わない。merge の木で、WP-10 の試験はどちらもすべて成功した（10.2）。

### 10.5 B `e42d5cd`【確認済み】

- `git merge-tree --write-tree e42d5cd 19bb7b5` は `refusing to merge unrelated histories` で止まる（rc 128）。`git merge-base` も共通の祖先を返さない（U07 と同じ）。
- 指示どおり、file の重なりだけを確かめた（10.4 の表）：
  - B の D121 の 64 file と、A・B の差の 74 file は、どちらも `dev/post-sg1` の 56 file と重ならない。
  - だから `dev/post-sg1` が変えた file は、A `9689597` と B `e42d5cd` で、どちらも `c15d399` の中身のまま同じ。
- B への取り込みの手順（cherry-pick か、file の写し）は、今も①が決める【提案】。

### 10.6 確かめていないこと

- 【未確認】privileged・sandbox・e5・e6 の 107 件は走らせていない（10.2）。
- 【未確認】B と `dev/post-sg1` の merge の木での試験。共通の祖先が無いので、試しの merge をしていない。
