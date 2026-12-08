# G03 SpendApproval と RunPlanBinding（E の 4.5・30.2）

> 文書の状態：**DRAFT**（2026-12-07 UTC）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- E 4.5 の `SpendApproval` と、E 30.2 の `RunPlanBinding` の型と検査を、G02 と同じ package `src/agent_core/spend/` に作った（`approval.py`・`binding.py`）【確認】。
- Run の開始の検査は、30.2 の「違いを分ける」の 3 つ（新しい Run・再開・再試行）を分け、載っていない計画・期間の外・古い世代・別の環境とサイト・計画と違う中身・計画より大きい費用を拒む。1 つの計画から Run は 1 つ、1 つの Run に計画は 1 つ（E.Z30）。取り消しと世代の更新（E.Z23）で、使われていない結び付けと使っている結び付けを `VOID` にする。
- G02 の台帳の `ALLOCATE` の本文を、結び付けから作る口（`allocation_for`）を作った。予約・Run の開始への結線はしていない（指示のとおり後）。
- 試験 73 件。変異 30 件はすべて両 UID で KILLED。

## 2. 作るもの（設計）

### 2.1 置き場所と範囲

- G02 と同じ package `src/agent_core/spend/` に、`approval.py`（型）と `binding.py`（結び付けと検査）を足す（設計担当の判断 1・4。G01 の計画の表にあった `types/`・`safety/` の置き場は、判断 4 に合わせて変えた）。
- 型と検査だけを作る。予約（Cost Engine）・Run の開始・Journal への結線は作らない（指示：予約への結線は後）。
- 時刻は外から渡す（`now`。タイムゾーン付きの時刻だけを受ける。設計担当の判断 6 の考えに合わせる）。世代（`approval_epoch`）の今の値も外から渡す。
- 結び付けの帳（`BindingBook`）は記憶の中だけに持つ。保存は取り込みの時に Journal で行う（10 章）。

### 2.2 型

`RunPlan{run_plan_id, task_id, config_id, config_hash, model_id, estimate, max_cost}`

- E 4.5 の `run_plans` の項目に、E 30.2 の「承認の内容」の表の `model_id`・`config_hash` を足した【提案：E 4.5 の項目には `model_id` と `config_hash` が無く、30.2 の表にはある。計画ごとに持つのが確かめやすい】。
- `estimate ≤ max_cost`。金額は G02 と同じ整数（0〜2^63−1）。

`SpendApproval{approval_id, experiment_id?, approver, approval_epoch, valid_from, expires_at, monthly_cap, model_ids, environment_id, site_id, run_plans}`

- E 4.5 の `environment` を、30.2 の `environment_id`・`site_id` に分けた。30.2 の `approval_epoch` を足した。
- 作る時の検査：`valid_from < expires_at`、`model_ids` は 1 つ以上で重ならない、`run_plans` は 1 つ以上で `run_plan_id` が重ならない、各計画の `model_id` は `model_ids` の中、各計画の `max_cost ≤ monthly_cap`、時刻はタイムゾーン付き。

`RunRequest{run_id, run_plan_id, approval_id, approval_epoch, task_id, config_id, config_hash, model_id, environment_id, site_id, max_cost}`：Run を始める（または再開する）時に出すもの。

`RunPlanBinding{run_plan_id, run_id, approval_id, approval_epoch, environment_id, site_id, bound_at, state}`、`state ∈ {AVAILABLE, BOUND, CONSUMED, VOID}`（E 30.2 のまま）。`AVAILABLE` の間は `run_id` と `bound_at` が空。

### 2.3 検査と状態の移り（E 30.2「違いを分ける」「再使用の禁止」、E.Z10、E.Z23、E.Z30）

1. `register(approval)`：承認の各計画に `AVAILABLE` の結び付けを作る。同じ `approval_id`、または帳にすでにある `run_plan_id` は拒否（`run_plan_id` は UNIQUE）。
2. `start(request, now, current_epoch, run_recovering)` の検査の順：
   1. 承認が帳にある（`UNKNOWN_APPROVAL`）。
   2. `now` はタイムゾーン付き。`valid_from ≤ now < expires_at`（`NOT_YET_VALID`・`EXPIRED`）。
   3. 承認の世代 ＝ 今の世代、要求の世代 ＝ 承認の世代（`EPOCH_STALE`）。
   4. `environment_id`・`site_id` が承認と同じ（`ENVIRONMENT_MISMATCH`・`SITE_MISMATCH`）。
   5. 計画が承認の `run_plans` にある（`NOT_IN_PLAN`。E.Z10：載っていない Run は予約できない）。
   6. `task_id`・`config_id`・`config_hash`・`model_id` が計画と同じ（`PLAN_MISMATCH:<項目>`）。
   7. 要求の `max_cost ≤` 計画の `max_cost`（`COST_ABOVE_PLAN`）。
   8. 結び付けの状態：
      - `VOID` → `BINDING_VOID`、`CONSUMED` → `BINDING_CONSUMED`。
      - `AVAILABLE`：その `run_id` がほかの計画に結ばれていれば `RUN_ALREADY_BOUND`。でなければ `BOUND` にする（**新しい Run**）。
      - `BOUND`：別の `run_id` なら `PLAN_ALREADY_BOUND`（1 つの計画から Run は 1 つ）。同じ `run_id` で `run_recovering` が真なら**再開**（同じ結び付けを使う）。偽なら `RESUME_NOT_RECOVERING`。
3. `retry(run_id, now, current_epoch)`：Run の中の Attempt。計画は増やさない。その `run_id` の結び付けが `BOUND` で、承認が期間の中・今の世代であること（`NOT_BOUND`・`BINDING_<状態>`・`EXPIRED` など）。帳は変えない。
4. `consume(run_id)`：Run の終わり。`BOUND` → `CONSUMED`。
5. `void_approval(approval_id)`：承認の取り消し。その承認の `AVAILABLE`・`BOUND` を `VOID` に。
6. `advance_epoch(new_epoch)`：復元（E.Z23）。世代が `new_epoch` より古い承認の `AVAILABLE`・`BOUND` を `VOID` に。世代は下げられない。
   - **G06b で足した（Q07 の 5）**：上げた世代を帳の下限とし、`register` は下限より古い承認を `EPOCH_STALE` で拒む。`start`・`retry` は、呼び手の `current_epoch` が下限より小さければ、ほかの確かめの前に `EPOCH_BELOW_FLOOR` で拒む（`docs/reviews/G06B_Q07_FIXES.md` の 2.5）。
7. `allocation_for(binding, alloc_id, month)`：G02 の `ALLOCATE` の本文を作る（`BOUND` の時だけ。`amount_max` は計画の `max_cost`、`env_id` は承認の `environment_id`）。結び付け 1 つに `ALLOCATE` 1 つ（G02 の台帳が `run_plan_id`・`run_id` の一度だけを守る）。

### 2.4 D5 の文案（E 31.3）との突き合わせ

| D5 の文 | この G の型と検査 |
|---|---|
| 見積額を添えた | `RunPlan.estimate`（`≤ max_cost`） |
| 実行（Run）ごとの承認 | `run_plans` の各項目、`RunPlanBinding` で Run 1 つに 1 つ |
| 月額の上限 | `SpendApproval.monthly_cap`（各計画の `max_cost` はこれ以下。月の和は G02 の台帳で守る） |
| 実験の全体を承認しただけで、範囲の外の Run を自動では承認しない | `NOT_IN_PLAN`、`PLAN_ALREADY_BOUND`、`experiment_id` は検査に使わない |

## 3. 性質と試験

試験は `tests/unit/test_g03_spend_approval.py`（73 件。parametrize を数えた数）。実装の前に書いて、走らせて失敗することを確かめた【確認：`red/red_uid1000.txt`・`red/red_uid0.txt`。両 UID とも rc=2、`ModuleNotFoundError: No module named 'agent_core.spend.approval'`】。実装の前の試験のファイルの写しは `red/test_g03_before_impl.py`。

- 注意：G02 と同じく、失敗は集める段の失敗。規則ごとの効き目は 5 章の変異で確かめた。
- 実装の後に試験のファイルに加えた変更：ruff の指摘で、効いていない `noqa: DTZ001` を 2 つ消し、区切りの注釈の 1 行を短くした。`ruff format` による並べ直し。中身の意味は変えていない。
- G02 の試験 `test_the_spend_package_imports_only_itself_the_stdlib_and_pydantic` の許す module に `datetime` を足した（この G の `binding.py` が使う。標準ライブラリで I/O は無い）。

| 性質 | 試験 |
|---|---|
| 計画の `estimate ≤ max_cost` | `test_a_plan_estimate_cannot_exceed_its_max_cost` |
| 承認の作成の検査：期間が空でない、計画のモデルは `model_ids` の中、モデルは重ならない、各 `max_cost ≤ monthly_cap` | `test_an_approval_is_checked_when_it_is_made`（5 例）、`test_a_max_cost_equal_to_the_monthly_cap_is_allowed` |
| 承認の中で `run_plan_id` は一度だけ | `test_an_approval_lists_each_run_plan_once` |
| 時刻はタイムゾーン付き、計画とモデルは 1 つ以上 | `test_an_approval_needs_aware_times_and_at_least_one_plan_and_model` |
| 型は厳密で変えられない | `test_the_types_are_strict_and_frozen` |
| 登録で、計画ごとに `AVAILABLE` の結び付け 1 つ | `test_register_makes_one_available_binding_per_plan` |
| `run_plan_id` は承認をまたいで一意。同じ承認は 2 度登録できない | `test_a_run_plan_id_is_unique_across_approvals` |
| 載っている計画で新しい Run を始め、`BOUND` にする | `test_a_listed_plan_starts_a_new_run_and_binds_it` |
| 載っていない計画・知らない承認を拒む（E.Z10） | `test_a_plan_not_in_the_approval_is_refused`、`test_an_unknown_approval_is_refused` |
| `task_id`・`config_id`・`config_hash`・`model_id` は計画と同じ | `test_the_run_must_match_its_plan`（4 例） |
| 計画より大きい費用を拒む。小さいのはよい | `test_the_run_cannot_ask_for_more_than_its_plan`、`test_less_than_the_plan_is_allowed` |
| 別の環境・サイトを拒む | `test_another_environment_or_site_is_refused`（2 例） |
| 期間は `valid_from` を含み `expires_at` を含まない。比べるのは時点（タイムゾーンの違いで変わらない） | `test_the_window_is_valid_from_inclusive_to_expires_at_exclusive`、`test_the_window_compares_instants_not_wall_clocks` |
| タイムゾーンの無い `now` を拒む | `test_a_naive_now_is_refused` |
| 古い世代の承認、別の世代を名乗る要求を拒む | `test_an_approval_of_an_older_epoch_is_refused`、`test_a_request_naming_another_epoch_is_refused` |
| 世代を進めると、古い承認の `AVAILABLE`・`BOUND` が `VOID`。`CONSUMED` は残る。世代は戻せない | `test_advancing_the_epoch_voids_available_and_bound_bindings`、`test_advancing_the_epoch_keeps_consumed_bindings_and_cannot_go_back` |
| `BOUND` の計画で別の Run を始められない。結ばれた Run は別の計画を取れない | `test_a_bound_plan_cannot_start_another_run`、`test_a_bound_run_cannot_take_another_plan` |
| 再開は同じ Run が `RECOVERING` から戻る時だけ。同じ結び付けを使う | `test_a_resume_is_the_same_run_coming_back_from_recovering`、`test_the_same_run_again_without_recovering_is_refused` |
| `CONSUMED` の結び付けでは始めも再開もできない。期限の後の再開も拒む | `test_a_consumed_binding_cannot_start_or_resume`、`test_a_resume_after_expiry_is_refused` |
| 取り消しで、その承認の結び付けが `VOID` | `test_revoking_an_approval_voids_its_bindings` |
| 再試行は結ばれた Run の中だけ、計画を増やさない。期限・世代・状態を確かめる | `test_a_retry_uses_the_bound_run_and_adds_no_plan`、`test_a_retry_needs_a_bound_current_run`、`test_a_retry_of_a_voided_run_is_refused` |
| G02 の `ALLOCATE` は、計画の `max_cost` と結ばれた Run で作る。`BOUND` でなければ作らない。G02 の台帳で 1 対 1 | `test_the_allocation_uses_the_plan_max_cost_and_the_bound_run`、`test_no_allocation_for_a_binding_that_is_not_bound`、`test_one_binding_gets_one_allocation_in_the_g02_ledger` |
| 乱数の要求の列（30 の種、各 80 手）：受け入れた開始は計画の範囲・今の世代の中だけ、`BOUND` の計画での受け入れは同じ Run の再開だけ。各手の後で `run_id` が重ならず、`AVAILABLE` と `run_id` の無いことが一致する | `test_random_requests_keep_one_plan_one_run`（30 例） |

## 4. 変異の一覧（実装の前に決めたもの）

実装の前に、次の 30 の弱め方を決めた。名前と弱め方はここで固定する。実装の後に、各変異をコードの 1 か所に当てる pattern を `mut/muts_g03.py` に書く。

| 名 | 弱め方 |
|---|---|
| N01 | 承認の `run_plans` に無い計画を通す |
| N02 | `task_id` を比べない |
| N03 | `config_id` を比べない |
| N04 | `config_hash` を比べない |
| N05 | `model_id` を比べない |
| N06 | 承認の作成で、`model_ids` に無い計画のモデルを通す |
| N07 | 期限の境目：`now == expires_at` を通す |
| N08 | `now < valid_from` を通す |
| N09 | `environment_id` を比べない |
| N10 | `site_id` を比べない |
| N11 | 承認の世代と今の世代を比べない |
| N12 | 要求の世代と承認の世代を比べない |
| N13 | `BOUND` の計画を別の `run_id` に使わせる |
| N14 | ほかの計画に結ばれた `run_id` を新しい計画に結ぶ |
| N15 | `RECOVERING` でない再開を通す |
| N16 | `CONSUMED` の結び付けで始める |
| N17 | `VOID` の結び付けで始める |
| N18 | 世代を進めても `BOUND` を `VOID` にしない |
| N19 | 世代を進めても `AVAILABLE` を `VOID` にしない |
| N20 | 承認の取り消しで `VOID` にしない |
| N21 | 要求の `max_cost` が計画の `max_cost` を超えても通す |
| N22 | 承認の中の重なった `run_plan_id` を通す |
| N23 | `valid_from ≥ expires_at` の承認を通す |
| N24 | `estimate > max_cost` の計画を通す |
| N25 | `max_cost > monthly_cap` の計画を通す |
| N26 | `allocation_for` が `max_cost` でなく `estimate` を使う |
| N27 | `retry` が `BOUND` でない Run を通す |
| N28 | `register` が、帳にすでにある `run_plan_id` を通す |
| N29 | タイムゾーンの無い `now` を通す |
| N30 | `allocation_for` が `BOUND` でない結び付けにも本文を作る |

## 5. 変異の結果

- 方法は G02 と同じ（証拠の `mut/mutate.py`、pattern は `mut/muts_g03.py`）。
- 結果【確認】：

| UID | 変異の数（4 章） | KILLED | SURVIVED | NOT APPLIED |
|---|---|---|---|---|
| 1000 | 30 | 30 | 0 | 0 |
| 0 | 30 | 30 | 0 | 0 |

| 名 | 止めた試験（最初に失敗したもの） |
|---|---|
| N01 | `test_a_plan_not_in_the_approval_is_refused` |
| N02〜N05 | `test_the_run_must_match_its_plan[task_id / config_id / config_hash / model_id]` |
| N06 | `test_an_approval_is_checked_when_it_is_made[MODEL_NOT_APPROVED]` |
| N07・N08 | `test_the_window_is_valid_from_inclusive_to_expires_at_exclusive` |
| N09・N10 | `test_another_environment_or_site_is_refused` |
| N11 | `test_an_approval_of_an_older_epoch_is_refused` |
| N12 | `test_a_request_naming_another_epoch_is_refused` |
| N13 | `test_a_bound_plan_cannot_start_another_run` |
| N14 | `test_a_bound_run_cannot_take_another_plan` |
| N15 | `test_the_same_run_again_without_recovering_is_refused` |
| N16 | `test_a_consumed_binding_cannot_start_or_resume` |
| N17・N20 | `test_revoking_an_approval_voids_its_bindings` |
| N18・N19 | `test_advancing_the_epoch_voids_available_and_bound_bindings` |
| N21 | `test_the_run_cannot_ask_for_more_than_its_plan` |
| N22 | `test_an_approval_lists_each_run_plan_once` |
| N23 | `test_an_approval_is_checked_when_it_is_made[WINDOW_EMPTY]` |
| N24 | `test_a_plan_estimate_cannot_exceed_its_max_cost` |
| N25 | `test_an_approval_is_checked_when_it_is_made[MAX_COST_ABOVE_MONTHLY_CAP]` |
| N26 | `test_the_allocation_uses_the_plan_max_cost_and_the_bound_run` |
| N27 | `test_a_retry_needs_a_bound_current_run` |
| N28 | `test_a_run_plan_id_is_unique_across_approvals` |
| N29 | `test_a_naive_now_is_refused` |
| N30 | `test_no_allocation_for_a_binding_that_is_not_bound` |

- 気づいたこと【確認：読んで】：
  - N01 は、`plan()` が無い計画の代わりに最初の計画を返す形で当てた。試験の要求は `task-3` を持つので、計画の比べ（`PLAN_MISMATCH:task_id`）で拒まれ、理由の違いで止まった。中身まで最初の計画と同じ要求なら、N01 は最初の計画の結び付けを使ってしまう【推測：その形の試験は無い】。
  - N29 を当てると、タイムゾーンの無い `now` はタイムゾーン付きの時刻と比べる所で `TypeError` になる（通りはしない）。試験は `ValueError("NAIVE_TIME")` を待つので止まった。

## 6. 回帰と静的な検査

対象はコードの commit `e5469f0` を、作業の木とは別の detached の checkout に出したもの【確認】。

| 検査 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（G01 と同じ 68 ファイル）＋ `test_g02_spend_ledger.py` ＋ `test_g03_spend_approval.py` | 2701 passed、rc=0 | 2701 passed、rc=0 |

- 2701 = 2539 ＋ G02 の 89 ＋ この G の 73【確認：足し算】。
- 静的な検査（`static.sh`、基点 `674d936`）：ruff check 通過、ruff format 417 files already formatted、mypy 417 source files で問題なし、lint-imports 11 kept・0 broken（G02 の契約 `spend-ledger-independent` は新しい 2 つの module にも効く）。
- 変異は commit の前の作業の木で走らせた。最後の変異の写し（UID 0）と commit を比べ、当てた 1 行のほかは同じことを確かめた【確認：`logs/mut_tree_vs_commit.txt`】。
- 変異の UID 1000 の 1 回目は、`Permission denied` で走らなかった。原因は私の操作：この G の失敗の確認で、UID 0 の runner に basetemp `/tmp/g03-root-red` を渡し、runner が親の `/tmp` を `0700` にした。`/tmp` を `1777` に戻して走らせ直した（5 章の値）。

## 7. 守るもの

- 守るクラス：11 SAME（`static.sh`）【確認】。
- `tests/support/` と `tests/prototypes/c6_foundation/` の差分（`674d936..e5469f0`）：無し【確認】。
- `sqlite_ledger.py`・`experiment_budget.py`・`sqlite_home_chain.py`・`experiment_home.py`・`src/agent_core/types/`・`pyproject.toml`：差分無し【確認】。
- 変えた既存のファイルは G02 の試験の 1 行（import の許可に `datetime`）だけ。ほかは新しいファイル。

## 8. 未確認の項目

- 承認そのものの真正さ（owner が出したこと）は確かめていない。E 4.5 の項目に署名が無く、E の表（547 行）は承認を Journal に置くとする。取り込みの時に、Journal の owner の記録として入れるか、署名を足すかを決める【推測】。
- `RECOVERING` かどうかは、呼ぶ側が `run_recovering` で渡す。Run の状態機械とのつなぎは作っていない。
- 結び付けの帳は記憶の中だけ。process が落ちた後の保存と復元は作っていない。
- 復元の後の世代（`approval_epoch`）を誰が進めるかの結線は作っていない（`advance_epoch` を呼ぶ口だけ）。

## 9. 判断を仰ぐ点

いずれも G04 を止めるものではない。

1. `RunPlan` に `model_id` と `config_hash` を持たせた（E 4.5 の項目に無く、30.2 の表にある）。D5 の文案の項目と合わせるときに、E 4.5 の形を直すか。
2. 承認の `monthly_cap` と G02 の封筒の `monthly_cap` のどちらを正とするか（G02 の 9 章の 2）。今は、承認の作成で各計画の `max_cost ≤ monthly_cap` だけを確かめ、月の和は G02 の台帳で守る。承認の計画の `max_cost` の和が `monthly_cap` を超えることは許している。
3. 期限の後の再開を拒む（安全側）。長い Run が期限をまたぐ時の扱い（承認を取り直す）は、G04 の月の境と合わせて決める。

### 9.1 設計担当の決定（2026-12-07、G04b の指示で受け取った）

1. `RunPlan` に `model_id` と `config_hash` を持たせたままでよい。E 4.5 の形は取り込みの時に合わせる。→ 10 章に足した。
2. G02 の 9.1 の 2 と同じ：封筒と承認の `monthly_cap` の小さいほうが効く。`ALLOCATE` は両方を確かめる（取り込みの時に結ぶ）。→ 10 章に足した。
3. 期限の後の再開は拒む（今のまま）。期限をまたぐ長い Run は、承認を取り直す。→ 今の実装のまま。

## 10. 取り込む時に要る変更

- 予約（Cost Engine）で `BindingBook.start` を呼び、受け入れたら `allocation_for` で G02 の `ALLOCATE` を書いてから Run を始める（E 34.3 の順）。今は結線していない。
- E 4.5 の `RunPlan` の項目に `model_id`・`config_hash` を合わせる（E 30.2 の表にあり、4.5 に無い。9.1 の 1）。D5 の文案とも合わせる。
- `allocation_for` で `ALLOCATE` を作る前に、承認の `monthly_cap` と、その月の封筒の `monthly_cap` の小さいほうで、月の使用額＋`max_cost` を確かめる（9.1 の 2）。
- 結び付けの帳を Journal に保存する（`run_plan_id`・`run_id` の UNIQUE を db の制約でも守る）。
- 承認の取り消し・予算の上限の引き下げを `revocation_gen` に入れる（E の失効の仕組み。G09）。
- `approval_epoch` を、復元の世代（E.Z23）から渡す。
- G02 の試験の import の許可の一覧に `datetime` を足した（この G の commit に入れた）。
- `docs/STATUS.md` は ① のものなので変えていない。
