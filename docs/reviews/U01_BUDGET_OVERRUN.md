# U01 C02 の予算超過の 4 本の直し（T03-F1・T04-F1・T04-F2・T08-F2）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝 `dev/post-sg1`（A `impl/phase-2-evaluation` の `c15d399` から作った）。A・B への取り込みは SG-1 の後に①が行う。
> - ラベル：【確認済み】は走らせて、または読んで確かめたこと。【実験】は測った値。【推測】は確かめていない考え。【未確認】は調べていないこと。【提案】は案。

## 1. 要約

- **出どころ**：C02 の夜間の監査（`audit/reports/T03.md`・`T04.md`・`T08.md`、`audit/evidence/T03`・`T04`・`T08` の再現の script）。② の Q03（agent-core-evidence `claude/q03-evidence` `3bfdfb1`）が同じ script を `c15d399` で走らせた出力。② の Q04（`dev/plan-c-sg1` `2964485`、`docs/reviews/Q04_C02_LOW_REGISTER.md`）の WP2-08 の対応表。
- **凍結の木**：`c15d399`。C02 の 4 本の再現の script を両 UID で走らせ、4 本とも元の監査と同じ失敗を再現した。出力は Q03 の出力とバイト単位で同じ【確認済み】。
- **直したこと**（code の commit `84f56f0`）：
  - **T03-F1（台帳）**：最終でない道（請求の仕組みが完全でない、途中の報告、トークンが不明で請求額だけ述べた報告）で、分かっている下限が予約を超えたら、保留を下限まで上げ、OVERRUN を記録し、RUN・TASK・EXPERIMENT・PERIOD を止め、各 scope の上限を確かめる。最終の道（`_record_cost`）と同じ扱い。
  - **T04-F2（実験）**：上の直しで、実験の scope も下限を数える（保留、受け入れの残り、閉じるときに運ぶ額）。実験の scope は止まるので、そのホームは閉じられない（T04-F1 の直し）。
  - **T04-F1（実験の停止）**：止まったホームは閉じない（`LEDGER_BLOCKED`）。閉じた後に止まった前のホームからは次のホームを開かない（`PREVIOUS_BLOCKED`）。運んだ保留が運んだ額より上で精算されたら（元のホームの OVERRUN）、その解決の記録から実験は止まる（`admit_trial`・`close` は `EXPERIMENT_STOPPED`、`repair` は今のホームの上限を使った分まで下げ、二度と上げない）。止まった元のホームで、解決の記録に停止が出ない場合は解決しない（`ORIGIN_BLOCKED`）。
  - **T08-F2（ホームの鎖）**：読むたびに、保存した key の列が MAC の付いた本文から導いた値と同じかを確かめる（違えば `ChainIntegrityError`）。`state()` は 1 つのホームに 2 つの closing、1 つの運んだ保留に 2 つの解決を拒む。
- **試験**：`tests/unit/test_u01_budget_overrun.py` の 44 件。凍結の木で 35 件が赤、9 件は前からの振る舞いを守る試験（両 UID で同じ）【確認済み】。
- **変異**：20 件を作り、両 UID で 20 件とも新しい試験が殺した【確認済み】。
- **外部の契約**：API の形と記録の形式は変えていない。振る舞いは変えた（7 章）。直しきれない部分は契約の変更が要るので、そこで止めた（8 章の 1、9 章）。

## 2. 所見ごとの再現・訂正・試験・変異の表

| 所見 | 再現（凍結の `c15d399`、両 UID） | 訂正 | 試験（`test_u01_budget_overrun.py`） | 変異 |
|---|---|---|---|---|
| T03-F1 下限が予約を超えても数えない | `repro_f1_lower_bound_not_counted.py`：B・C・D の 3 つとも、予約 5,000 で下限 8,000 のとき保留 5,000・止まらず、2 つ目の 5,000 を受け入れ、精算の後の RUN は 13,000（上限 10,000） | `sqlite_ledger._report_usage` の最終でない道：保留＝max（予約、下限）。下限＞予約なら OVERRUN（差額）、`_OVERRUN_SCOPES` を止め、`_check_overrun` | `test_a_lower_bound_above_the_reservation_is_held_in_every_scope`、`..._stops_new_reservations`、`..._up_to_the_reservation_keeps_the_hold_and_no_stop`（4,000 と 5,000）、`..._just_above_the_reservation_is_an_overrun`（5,004）、`..._above_a_scope_cap_stops_that_scope`。各 3 つの道で | L1〜L6 |
| T04-F2 実験が下限を運ばない | `repro_f2_lower_bound_across_homes.py` の L：h1 の残り 5,000 で受け入れ、閉じて保留 5,000 を運び、h2 の上限 5,000、精算の後の実験の合計 13,000（上限 10,000）、`check_chain` は完了できる | T03-F1 の直しで、h1 の実験の scope の保留が 8,000、止まる。T04-F1 の直しで h1 は閉じない | `test_an_experiment_counts_a_lower_bound_above_the_reservation`、`test_a_lower_bound_up_to_the_reservation_is_carried_as_the_hold` | L1・L5、E6 |
| T04-F1 実験の停止がホームの切り替えで消える | `repro_f1_block_not_carried.py`：S1（OVERRUN）・S2（UNEXPLAINED）で閉じて次のホームが受け入れる。S3（元のホームで運んだ保留を上で精算）で今のホームが止まらず受け入れる | `experiment_budget`：`close` は止まったホームと止まった実験を拒む。`open_successor` は止まった前のホームを拒む。`_stopped`（解決が運んだ額より上）で `admit_trial`・`close` を拒み、`repair` は上限を使った分まで下げる。`resolve` は止まった元のホームで精算額が運んだ額以下なら拒む | `test_a_blocked_home_is_not_closed`（2）、`test_no_successor_after_a_block_in_the_closed_home`（2）、`test_an_overrun_settled_in_the_origin_stops_the_tip`、`test_the_stop_reaches_a_later_successor`、`test_a_carried_hold_settled_in_full_does_not_stop`、`test_a_blocked_origin_without_an_overrun_is_not_resolved` | E3〜E10 |
| T08-F2 key の列が MAC の外 | `repro_home_chain_replay.py`：正しい解決の行を別の `reservation_id` の列で写すと `state()` が受け入れ、`repair()` が h2 の上限を 9,600 から 10,200 に上げる | `sqlite_home_chain`：`openings`・`closings`・`resolutions` を読むとき、列（opening：home・実験・index・前の closing の hash、closing：home・実験・closing の hash・後継、resolution：実験・元のホーム・予約）を本文から導いた値と比べる。`state()` は closing と解決の重なりを拒む | `test_a_copied_resolution_under_another_key_is_refused`、`test_a_key_column_that_differs_from_the_body_is_refused`（9 列）、`test_a_record_relabelled_from_another_experiment_is_refused`（3 表）、`test_the_chain_state_refuses_a_record_twice`（3） | C1〜C4、E1・E2 |

### 2.1 再現の出力（凍結の木と直した木）【実験】

`scripts/run_repro.sh` で、C02 の script（Q03 の写しと同じ sha256）を、空の一時の cwd で、`PYTHONPATH=<木>/src:<木>/tests:<script の場所>` として走らせた。両 UID の出力は同じ（`cmp`）。

| script | 凍結の `c15d399` | 直した木 |
|---|---|---|
| T03 `repro_f1` | B・C・D：`hold=5000 blocked=False`、2 つ目を受け入れ、`hold+spent=13000 exceeds_cap=True`。rc 0 | B・C・D：`hold=8000 blocked=True`、2 つ目は `BudgetBlockedError: RUN, TASK, PERIOD`、`hold+spent=8000 exceeds_cap=False`。対照の A は同じ。rc 0 |
| T04 `repro_f1` | S1・S2・S3 とも h2 が受け入れる。S3 の `check_chain` は `completable=True` | S1 の `close` で `ExperimentBudgetError: LEDGER_BLOCKED`（script はそこで止まる。rc 1） |
| T04 `repro_f2` | L：合計 13,000（上限 10,000）、`completable=True` | 対照の K で `close` が `LEDGER_BLOCKED`（script はそこで止まる。rc 1） |
| T08 `repro_home_chain_replay` | `repair()` の後の h2 の上限 10,200、受け入れの残り 10,200 | 写した行を読むところで `ChainIntegrityError: a resolution record's key columns differ from its body`（rc 1） |

C02 の T04 の 2 本は最初の拒否で止まるので、S2・S3・L を直した木で見るために、同じ手順で拒否を印字して先へ進む `u01_t04_scenarios.py` を作った（証拠の枝）。直した木での結果：

- S1・S2：`h1 close: REFUSED LEDGER_BLOCKED`、鎖の opening は 1 つのまま。
- S3：`resolve` は記録（carried 1,000、settled 1,500）。h2 の上限は 0（h2 の使った分）、`admit_trial` は `EXPERIMENT_STOPPED`、台帳の試行は `BudgetExceededError: EXPERIMENT`、`repair` の後も上限 0。`check_chain` は `completable=True`（T04-F3、9 章）。
- K・L：h1 の `admit_trial`・`close` が `LEDGER_BLOCKED`。L の h1 の予約は `hold=8000 spent_lower=8000`。精算の後の実験の合計 8,000。

### 2.2 凍結の木での新しい試験【実験】

`scripts/red.sh`：凍結の `c15d399` の新しい clone に試験の file だけを写し、両 UID で走らせた。両 UID とも **35 failed、9 passed**。

- 赤の 35 件は、すべて「拒否されない」「保留が 5,000」「止まらない」の失敗。ただし `test_a_record_relabelled_from_another_experiment_is_refused[openings]` は、凍結の木でも `CHAIN_INCONSISTENT:LINK`（`ExperimentBudgetError`）で拒否されていた。赤は、拒否の理由が読み出しの検査（`ChainIntegrityError`）でないため。
- 緑の 9 件は、前からの振る舞いを守る試験：下限が予約以下（4,000・5,000 の 2 つ×3 つの道＝6）、下限が予約以下なら保留を運ぶ（1）、運んだ額ちょうどの精算は止めない（1）、opening の重なり（前から index の検査で拒否、1）。

## 3. 変異の試験【実験】

`mut/mutate.py`（D118 の `mutate.py` を元に、UID ごとの作業の場所と既定の印を足した）で、`mut/muts_u01.py` の 20 件を 1 件ずつ木の写しに当て、`tests/unit/test_u01_budget_overrun.py` を `-x` で走らせた。UID 0 と UID 1000（`setpriv`）で 1 回ずつ。**仕様の 20 件、各 UID の記録の `KILLED` 20 件**（数えて突き合わせた）。生き残り 0。

| 名 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| L1 | 保留を下限まで上げない | KILLED | KILLED |
| L2 | 境目：下限＝予約も OVERRUN | KILLED | KILLED |
| L3 | 境目をずらす：予約＋4 まで OVERRUN にしない | KILLED | KILLED |
| L4 | OVERRUN の記録を書かない | KILLED | KILLED |
| L5 | RUN・TASK・EXPERIMENT・PERIOD を止めない | KILLED | KILLED |
| L6 | 各 scope の上限を確かめない | KILLED | KILLED |
| C1 | key の列をまったく比べない | KILLED | KILLED |
| C2 | closing の hash の列を比べない | KILLED | KILLED |
| C3 | 解決の予約の列を比べない | KILLED | KILLED |
| C4 | opening の前の closing の hash の列を比べない | KILLED | KILLED |
| E1 | 1 つのホームの 2 つの closing を受け入れる | KILLED | KILLED |
| E2 | 1 つの保留の 2 つの解決を受け入れる | KILLED | KILLED |
| E3 | 境目：運んだ額ちょうどの精算も停止 | KILLED | KILLED |
| E4 | `admit_trial` が停止を見ない | KILLED | KILLED |
| E5 | `close` が停止を見ない | KILLED | KILLED |
| E6 | `close` が止まったホームを見ない | KILLED | KILLED |
| E7 | `open_successor` が止まった前のホームを見ない | KILLED | KILLED |
| E8 | `resolve` が止まった元のホームを見ない | KILLED | KILLED |
| E9 | 止まった実験で `repair` が上限を chain の値に戻す | KILLED | KILLED |
| E10 | 止まった今のホームの仕事の上限を下げない | KILLED | KILLED |

- 作らなかった変異と理由：`open_successor` で鎖の停止（`_stopped`）を見る検査は、作ってから消した。閉じた後に鎖へ停止が入ることはない（`close` が停止を拒み、閉じたホームは解決を記録しない）ので、その検査は届かない【確認済み：code を読んだ】。opening の重なりの検査も足していない（前からの index の検査が拒む）。

## 4. 回帰と静的な検査【実験】

### 4.1 既定の試験の集合

- 木：`84f56f0` の git clone 2 つ（`/opt/w4/reg/W0` は root、`W1000` は UID 1000 の所有）。印は `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning -p no:cacheprovider`、`PYTHONPATH=src`、SIGINT を既定に戻して（`sigdfl.py`）背景で順に走らせた。UID 0 の basetemp は `/root/rbt-W0`（root、0700）。
- 結果：

| UID | 結果 | rc | JUnit の数 |
|---|---|---|---|
| 0 | 6301 passed、141 deselected（512.79 s） | 0 | tests 6301、failures 0、errors 0、skipped 0 |
| 1000 | 6301 passed、141 deselected（498.20 s） | 0 | tests 6301、failures 0、errors 0、skipped 0 |

- 凍結の `c15d399` の Q03 の値（両 UID で 6257 passed、141 deselected）に、新しい試験の 44 件を足した数と一致する（6257＋44＝6301）。JUnit で `test_u01_budget_overrun` の件数は両 UID で 44。
- 各記録の先頭の `SigIgn` は `0000000001001000`（SIGINT の bit `0x2` は無い）。
- E-5 の 41 件は印で外れ、走っていない（`E5_NOT_RUN` の行）。

### 4.2 静的な検査

`static.sh`（`84f56f0` の clone、UID 0）：ruff format --check（404 files already formatted）・ruff check（All checks passed）・mypy（no issues in 404 source files）・`PYTHONPATH=src lint-imports`（10 kept、0 broken）・`tools/secret_scan.py --mode worktree`・`index`・`commit`、すべて rc 0。commit の前に `--mode index`、後に `--mode commit --rev HEAD` も rc 0。

## 5. 道具（証拠の枝に保存）

- `scripts/run_repro.sh`（C02 の再現 4 本と `u01_t04_scenarios.py` を、指定の木と UID で走らせる）、`scripts/red.sh`（凍結の commit の新しい clone に試験を写して両 UID で走らせる）、`scripts/run_tests.sh`・`make_clones.sh`・`static.sh`・`sigdfl.py`（pre-dev の引き継ぎ `ceee63e` の写し）、`scripts/ast_protected.py`（main-dev の引き継ぎ `194ef3b` の写し）、`mut/mutate.py`・`mut/muts_u01.py`。

## 6. 守るもの【確認済み】

- 守るクラス：`ast_protected.py c15d399` で 11 SAME（`Budget`×2、`_exclusive`×3、`_Ledger`、`OwnershipRegistry`、`_Claims`、`_Gate`、`_running`、`_invocation`）。
- `tests/prototypes/c6_foundation/` と `tests/support/` の `e6_cases.py`・`e6_evidence.py`・`e6_harness.py`・`e6_spec_fixture.py`・`e6_trust.py`・`e6_launcher.py`・`e6_c6.py`：`git diff c15d399` で差分なし。
- 変えた file は `src/agent_core/adapters/sqlite_ledger.py`・`src/agent_core/adapters/sqlite_home_chain.py`・`src/agent_core/runtime/experiment_budget.py` と、新しい試験 1 つ、この文書だけ。`tests/support/` は変えていない。

## 7. 外部の契約

- 変えていないもの【確認済み】：公開の関数と型の形（`ExperimentHomePort`・`HomeChainPort`・`admit_trial` などの引数と戻り値、`ScopeUsage`・`ReservationView`・`ChainCheck`）、記録の形式（台帳と journal の schema、`JOURNAL_SCHEMA_VERSION` 8、ホームの鎖の表と MAC の範囲、`OpeningStatement`・`ClosingStatement`・`CarriedHoldResolved` の欄）。台帳の記録の種類は前からある `OVERRUN` だけを使う。
- 変えた振る舞い：
  - UNKNOWN の予約の保留が予約より大きくなることがある（下限が予約を超えたとき）。そのとき OVERRUN の記録が 1 つ増え、精算でもう 1 つ書かれる（それぞれの差額）。
  - `close`・`open_successor`・`resolve`・`admit_trial` が新しい理由で拒む（`LEDGER_BLOCKED`・`PREVIOUS_BLOCKED`・`ORIGIN_BLOCKED`・`EXPERIMENT_STOPPED`）。例外の型は同じ `ExperimentBudgetError`。
  - 止まった実験の `repair` は、今のホームの上限を鎖の値ではなく使った分にする。
  - ホームの鎖を読むと、列と本文が違う行で `ChainIntegrityError`（前は通った）。`state()` の新しい理由 `CHAIN_INCONSISTENT:DUPLICATE_CLOSING`・`DUPLICATE_RESOLUTION`。

## 8. 未確認の項目

1. **直しきれない停止の伝わり方**（契約の変更が要る。9 章の 1）【確認済み：code を読んだ。試験は作っていない】：
   - (a) 閉じたホームで、運んだ保留のない予約に後から UNEXPLAINED などが付いて止まった場合。次の `open_successor` の前のホームでなければ、その停止は今のホームに届かない（金額は `check_chain` の `SETTLED_MISMATCH` で最後に分かる。C02 T04 の H10）。
   - (b) 止まった元のホームで、運んだ保留の精算額が運んだ額以下の場合。`resolve` は拒むので実験は完了できないが、今のホームは上限の内で受け入れ続ける。
   - (c) 元のホームで精算してから `resolve` を呼ぶまでの間は、今のホームは停止を知らない。
2. 設計の文書との違い：WP-09 4.6、D の打ち切りの行は「保留は見積もりのまま」と書く。下限が見積もりを超える場合は書いていない（C02 T03 の 8 章）。この直しは保留を下限まで上げた。設計の文書は変えていない【確認済み】。
3. `_mark_unknown`・`_recover` は保留を予約の額にする。この 2 つの道で下限が 0 でないことは起きない（下限を書くのは ACTIVE からの最終でない報告だけで、その後は UNKNOWN から報告を受けない）と考え、変えていない【推測：状態の遷移を読んだだけ】。
4. 止まった実験で、今のホームの実行中の予約が予約を超えて精算されると、`repair` は上限を新しい使った分まで上げる（上げても余りは 0）。試験していない【推測】。
5. 実の請求（BillingScheme）、Runner（WP2-12）からの呼び方は無い。合成の XTU と試験の価格表だけで確かめた。
6. 費用は $0。実のモデル、有料の API、外部の VM、E-5・E-6、`privileged` の試験は使っていない。

## 9. 判断を仰ぐ点

1. **契約の変更の要否（8 章の 1）**：止まった停止を今のホームに確実に届けるには、次のどれかが要る。【提案】WP2-12 の前に決める。
   - (i) 鎖に停止を記録する（例：`CarriedHoldResolved` に欄を足す、停止の記録の種類を足す）。記録の形式の変更。
   - (ii) owner の台帳の操作で scope を止める（新しい `LedgerOp`）。記録の形式の変更。
   - (iii) `admit_trial`・`repair` が鎖のすべてのホームを読む（引数を足す）。API の変更。
2. **保留を下限まで上げること**（8 章の 2）：「保留は見積もりのまま」の文を「保留は見積もりと分かっている下限の大きい方」に直すか。直すなら WP-09 4.6 と D の行。
3. **止まった実験の再開**：台帳の停止（`budget_blocks`）を解く操作は無いので、止まった実験はそのホームで止まったまま、ほかのホームにも移れない。調べ終わった後の扱い（新しい実験にするか、解く操作を作るか）。
4. **T04-F3（LOW）**：`check_chain` は停止と上限の超えを見ないので、S3 の直した木でも `completable=True`。Q04 は T04-F1・F2 と同じ直しで扱うとした。U01 の範囲（4 本）の外としたので、次の作業に入れるか。
5. **止まった今のホームの上限**：`repair` が「鎖からの絶対の値」の原則の例外になる（使った分まで下げる）。この形でよいか。
6. **`ORIGIN_BLOCKED`**：止まった元のホームの保留を解決しないので、その実験は完了できない（閉じた側）。オーナーの調べの後の道は無い（3 と同じ）。
