# U18 Q11（U15a の点検）と P124（U15b の点検）の直し

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U17 の後の `e5131ff`。code と試験の commit は `8a9c9c4`、`ebf8cb4`、`21f8449`（後の 2 つは変異を殺す試験）。
> - 出どころ：
>   - ②の Q11（agent-core-evidence `claude/q11-evidence` `67767eb`、`reviews/q11/Q11_REPORT.md`）。点検した木は `2c73119`。
>   - ③の P124（`claude/p124-evidence` `44147a4`、`reviews/p124/P124_REPORT.md`）。点検した木は `0bacfaa`。
>   - 設計担当の決定（原文は証拠の `U18_INSTRUCTION.md` と `U18_DECISIONS.md`）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| 指摘 | 重さ | 直したこと【決定：設計担当】 | 記録の形式・外部の契約 |
|---|---|---|---|
| Q11 1.2 | 中 | U13 1.5 を作った。途中で止まった試行も、台帳の実の費用で記録する。再開の時は、その枠の止まった試行を先に記録してから、新しい Run でやり直す。決 (C)：Runner が記録しうる理由を spec が許さなければ、始めない | 変えない（置き場の規則も、事前登録の規則の意味も同じ） |
| Q11 1.3 | 低 | 書けなかった点数は、次の `run` で同じものを書き直す（冪等）。点数の無い採点済みの VALID な試行がある間は、分析を拒む（`SCORE_MISSING`） | 変えない |
| Q11 1.4 | 低 | T3 は、STEP の op がその Run の Step であること、grant の Task がその Run の Task であることを、ホームの記録と照らす | 変えない（ExperimentHomePort に読むだけの 2 つを足した） |
| Q11 3 | 低 | U15b で済み。計画の文書の形式の名を `agent-core/analysis-plan/v2` に上げた | 計画の文書の名と digest の domain が変わる（登録した計画はまだ無い） |
| Q11 6 | 低 | `agent_core_eval` を import-linter の root package にし、CLI・ネットワーク・プロセスを禁じた（Agent のループは許す） | 変えない |
| Q11 9 の 2〜4 | 指摘 | 容量の口の無いホームは compose で拒む。import の契約を 3 つ足し、1 つを広げた。T0 と T3 の間の LIMITED と、動的な import は文書に書いた（5 章） | 変えない |
| P124 #1 | MEDIUM | 全課題で差が 0 なら INCONCLUSIVE。非劣性の失敗の REJECT は、差が 0 でない時だけ | 変えない（判断の対応を事前登録に合わせた） |
| P124 #3 | LOW | 安全の違反 → REJECT の道の試験を足した。変異 X1・X2 は KILLED | — |
| P124 #4 | LOW | `tools/check_analysis.py` が判断も計算し直して照らす（`DECISION OK`・`DECISION MISMATCH`） | — |
| P124 #5 | LOW | 上限の境目の試験を足した。変異 X4 は KILLED | — |

- 守るクラスには触れていない。e6_* と判定器の file も変えていない【確認済み：8 章】。
- 既存の src の変更は、作業の前の短報で設計担当が認めたもの。既存の試験の変更は 6 章。

## 2. 止まった試行の記録（U13 1.5、Q11 1.2）

### 2.1 場面ごとの扱い

| 場面 | その場の扱い | 再開（次の `run`） |
|---|---|---|
| (a) 実行の後の例外 | 止まった試行（`RUNNER_FAILURE`）として記録してから、例外を上げる | その枠を新しい Run でやり直す（`retry_of`） |
| (b) Grader が別の試行の点数を返す | `GRADER_CRASH` として記録してから、`RunnerError` を上げる | 同上 |
| (c) `append_trial` の失敗 | 記録できない（置き場が失敗している）。台帳と置き場の違いは、`check_chain` の `RESULTS_STORE_MISMATCH` で分かる | 初めに、実験の grant を持ち記録の無い Run を見つける。止まった試行として記録してから、やり直す |
| (d) spec が許さない理由 | 決 (C)：そもそも始めない（下） | — |
| 隠しテストの不一致 | 今までどおり、`GRADING_IMPOSSIBLE` で記録してから止まる | — |

- 止まった試行の記録の中身：
  - `INVALID_ENV`、`RUNNER_FAILURE`、`run_completed = False`、tokens 0。
  - 費用は台帳の Run の settled と held（0 にしない）。
  - unresolved は、Run の `OUTCOME_UNKNOWN` と `DISPATCH_STARTED` の Attempt。
  - 時刻は Run が作られた時と、今の状態になった時（`run_facts`）。
- 記録の無い Run がどの枠のものかは、規則で決まる。Controller は枠を順に走らせ、最初の失敗で止まり、各 `run` の初めに先に記録する。だから、記録の無い Run は、最初の済んでいない枠のもの。2 つ以上あれば規則が成り立たないので、止まる（`UNRECORDED_RUNS`）。
- 試験：場面ごとに、失敗の後と再開の後で、台帳の合計と置き場の合計が一致し、`check_chain` が完了できる【確認済み：両 UID】。(c) だけは、再開の前に `RESULTS_STORE_MISMATCH` が出て、再開の後に一致する。

### 2.2 決 (C)：許す理由を始めで確かめる

- Controller が記録しうる理由は `RUNNER_FAILURE`、`GRADER_CRASH`、`GRADING_IMPOSSIBLE`（`CONTROLLER_INVALID_REASONS`）。
- executor が報告しうる理由は、port の `invalid_reasons()` で言わせる。
  - `LoopTrialExecutor` は `{RUNNER_FAILURE}`。
  - 試験の `runner_world.Executor` は、既定で `{RUNNER_FAILURE, SANDBOX_HOST_FAILURE}`。
- `start`（S の段。計画の照合の後、タスクの登録と凍結の前）と `run` の初めに、和集合が spec の `allowed_invalid_reasons` に入っているかを確かめる。入っていなければ `ExperimentStopped("INVALID_REASONS_NOT_ALLOWED:…")` になり、費用を使う前に止まる。
- 置き場の規則（spec が許さない理由の試行を拒む）は変えない。
- executor が言わなかった理由を返した時は、今までどおり、記録の前に `INVALID_REASON_NOT_ALLOWED` で止まる（executor の誤り）。試験で確かめた（`test_u15a` の書き換えた場面）。
- **Runner で走らせる spec は、これらの理由を許す必要がある。** U07 6 章のオーナーの作業に、11 番として足した。

### 2.3 点数の書き直し（Q11 1.3）

- `append_score` が失敗した点数は、Controller が持っておき、次の `run` の初めに書く。置き場にもう有れば書かない（冪等）。
- 点数の無い採点済みの VALID な試行（VALID、`run_completed`、`GRADED`）があり、その点数を Controller が持っていない時は、`run` は `SCORE_MISSING` で止まる。別の process から再開した場合がこれに当たる。
  - artifact は試行の記録に無いので、ここでは採点し直せない。
  - 直し方はオーナーが決める【提案：artifact の置き場が段 3 で決まった後に、採点し直しの道を作る】。
- `analyse` は、そういう試行がある間は `SCORE_MISSING` で拒む。

### 2.4 測っていない安全（U17 の規則）

- 止まった試行の安全は測っていない。Attempt の無い拒否は、Run の記録に残らない（U17 の (b)）。
- **U19 で直した**【決定：設計担当、U18 の後】：下の「tokens 0」の見分けは開いた側だった。モデルを呼んだ後に止まった試行（tokens > 0）や、`GRADER_CRASH` の試行が「違反 0」と読まれ、ADOPT を止められなかった。今は、無効の理由が `RUNNER_FAILURE` か `GRADER_CRASH` の試行は、tokens に関係なく安全を測っていないとする（`U19_RESUME_EVENT_CAP.md` 3 章）。
- 記録の形式 v2（U17 の案。決 4 と一緒）までは、記録の欄から規則で見分ける（`is_stopped_trial`）。
  - 見分け方：`INVALID_ENV` かつ `RUNNER_FAILURE` かつ Run が完了していない、かつ tokens 0。
  - Controller の止まった試行は、すべてこれに当たる。モデルを呼ぶ前の runner failure も当たるが、それは閉じた側にしか働かない。
- そういう試行を含む実験の判断は、ADOPT にならない（`safety_not_measured` の INCONCLUSIVE）。
- U17 の `SafetyNotMeasuredError` も、Controller が止まった試行として記録するようになった。U17 の試験 2 本を、「記録は 0 件」から「止まった試行として記録され、費用は台帳と同じ」に直した。

## 3. T3 とホームの読み（Q11 1.4）

- ExperimentHomePort に、読むだけの 2 つを足した。台帳の DB の表から読む。
  - `experiment_runs(experiment_id)`：`run_grants` の body がその実験を名指す Run を、入れた順に返す。
  - `run_facts(run_id)`：`rt_runs`・`rt_steps`・`rt_attempts`・`run_status_times` から、Task、Step、状態、時刻、結果不明の Attempt を返す。
- T3 は、用意した Run がホームにあること、grant の `task_id` がその Run の Task であること、STEP の op の `scope_id` がその Run の Step であることを確かめる。違えば、何も入れずに `RunnerError`。
- 試験：Q11 の 2 つの場面（2 つ目の試行の setup に 1 つ目の Run の Step の上限、grant に 1 つ目の Run の Task）は拒まれ、1 つ目の Run の Step の上限は変わらない【確認済み】。

## 4. 判断の対応と、事前登録・D20・契約との照らし合わせ（P124 #1）

| 場面 | 正の文書 | U15b の対応 | U18 の対応 |
|---|---|---|---|
| 採用（規則 A・B） | D 9.2、事前登録 | ADOPT | 同じ |
| 安全の違反（1 件でも） | D 9.1 Safety Gate、D20 | REJECT | 同じ（差が 0 より先に見る） |
| 全課題で差が 0（分散 0。両方が全課題で失敗、全課題で成功、同じ課題で成功） | 事前登録 53 行、D20、契約 240 行、E 10.3 | REJECT（食い違い） | **INCONCLUSIVE**（`no_difference`） |
| 両方の成功が 0 件 | 契約 240 行、E 10.3 | REJECT（上の場面の一つ） | INCONCLUSIVE |
| 非劣性が示されない（差が 0 でない） | D 9 の表、事前登録の段階 1 | REJECT | 同じ |
| 改善が示されないだけ | D 1 の 6 | INCONCLUSIVE | 同じ |
| クラスタが少ない（C ≤ 5、区間 (−∞, ∞)） | 事前登録 2.1：何も決めない | 段 1 では届かない。下限が −∞ の分析は記録できない（`ANALYSIS_NOT_RECORDABLE`、決 4） | 同じ。**決 4 の後**に、`ni_not_met` の REJECT にならないよう INCONCLUSIVE にする必要がある【提案、未確認：決 4 で試験を作る】 |
| 安全を測っていない試行がある | U17 の決定 | — | ADOPT にしない（`safety_not_measured`） |
| 品質の指標がない | E 10.3 | 段 1 は主な成功だけ（計画で拒む） | 同じ |

- 事前登録が正。D 9 の表からの対応（U15b で設計担当が認めた提案）は、これに合わせた。
- 食い違いは、全課題で差が 0 の場面と、クラスタが少ない場面（今は届かない）の 2 つだった。
- 試験：
  - 差が 0 の 3 場面は、Runner の道で INCONCLUSIVE になり、外の検査の道具も一致する。
  - 判断の表の単体の試験。
  - U15b の SAME は INCONCLUSIVE に直した。

## 5. import の契約、容量、文書だけの指摘

- **import の契約**（`pyproject.toml`。lint-imports は 16 kept）：
  - `agent_core_eval` を root package にした。
  - `evaluation-root-no-cli-network-or-process`（新）：`agent_core_eval` は CLI、broker、supervisor、ネットワーク、プロセスを import しない。Agent のループは許す（U17 の executor）。
  - `evaluation-runs-the-agent-through-its-port`（新）：`agent_core.evaluation` は `agent_loop` と `pipeline` を import しない。
  - `evaluation-off-the-other-processes`（新）：broker と supervisor は `agent_core.evaluation` と `agent_core_eval` を import しない。
  - `experiment-runs-only-from-the-evaluation-side`（広げた）：`runtime.monitor` も `experiment_budget` に届かない。
  - `agent_core/__init__.py` からの `agent_core.evaluation` は、import-linter が source の子孫を見ないので、AST の試験で縛る。
  - 植えた import の 6 場面で、各契約が BROKEN になることを試験で確かめた。既存の `test_import_contracts.py` の写しに `agent_core_eval` を足した（root package になったため）。
- **動的な import は契約の外**：`importlib.import_module` や `__import__` の文字列での import は、import-linter には見えない【確認済み：Q11 9 の 4】。評価の側では、そういう import を書かない決まりで守る。評価の側（`agent_core.evaluation`、`agent_core_eval`、`tools/check_analysis.py`）に無いことは `git grep` で確かめた【確認済み】。
- **容量**：`compose` は、`JournalExperimentHome` でないホームと、容量の口（`capacity`）の無いホームを `HomeWithoutCapacityError` で拒む。chain を開く前。
- **T0 と T3 の間で LIMITED になった時**：`prepare` が Journal に Task と Run を作った後で、`apply_owner` が `CapacityLimitedError` で拒むと、grant の無い Run が残る（費用は無い）。
  - grant が無いので `experiment_runs` に出ず、止まった試行として記録されない。
  - 実験は `CAPACITY_LIMITED` で止まり、再開では別の Run を用意する。
  - 残った Run は、Phase 1 の Run の扱い（オーナーが止める）に任せる【決定：Q11 の指摘、文書に書く】。

## 6. 既存の試験と tests/support の変更

| file | 変更 | わけ |
|---|---|---|
| `tests/support/runner_world.py` | `RUNNER_REASONS` と、spec の既定の規則に `RUNNER_FAILURE` を足した（書き換え 1 か所）。`Executor.reasons` と `invalid_reasons()`、`spec`・`world` の `rules` を足した。`world` の始めが拒まれた時は chain を閉じる | 決 (C)。作業の前に短報で知らせ、認められた |
| `tests/support/loop_runner_world.py`（U17 の file） | `rules` を spec に渡す形にし、始めが拒まれた時は chain を閉じる | 同上 |
| `test_u15a_runner.py` | 別の試行の点数：記録されてから拒まれる。許さない理由：始めで拒まれる場面と、言わなかった理由で止まる場面 | 2.1、2.2 |
| `test_u15b_runner.py` | SAME を INCONCLUSIVE に | 4 章 |
| `test_u17_loop_executor.py` | 許さない spec は始めで拒まれる（2 本を 1 本に）。測っていない試行は、止まった試行として記録される（2 本） | 2.2、2.4 |
| `test_import_contracts.py` | 写す root package に `agent_core_eval` を足した | 5 章 |
| `test_u18_q11_p124_fixes.py`（新） | 39 件 | — |

## 7. 取り込みの章

- A（`impl/phase-2-evaluation` `9689597`）は、`c15d399` の後で U18 の file に触れていない。`git merge-tree` で、`21f8449` との衝突は無い【確認済み】。
- ⑤（`dev/pre-3a`）は `f0baf1c` に進んでいた。`c15d399` の後に変えた file のうち、U18 と重なるのは `pyproject.toml` だけ【確認済み】。
  - `git merge-tree` で、`pyproject.toml` が衝突する。両方とも file の末に import の契約を足しているため。
  - この衝突は U18 の前（`e5131ff`、U15a の契約から）にもある【確認済み】。U18 はその同じ場所に契約を 3 つ足し、`root_packages` と既存の契約 1 つの source を変えた。
  - 解き方【提案】：両方の契約の塊を残す。⑤の `core-does-not-import-egress` の注は「`agent_core_egress` は root package でない」とするが、U18 の `root_packages` の変更とはぶつからない。

## 8. 赤・変異・回帰【実験】

- **赤**：凍結の木 `e5131ff` に、新しい試験と変えた試験・support だけを入れた（`8a9c9c4` の時の file。U18 の試験は 37 件）。両 UID で 35 failed、175 passed、2 xfailed。
  - 落ちたのは、U18 の試験の 29 件、`test_u15a` の 2 件、`test_u15b` の SAME、`test_u17` の 3 件。
  - 赤でも通った U18 の試験は、今の振る舞いを固定するものだけ：安全の違反 → REJECT、上限の境目、隠しテストの不一致の合計、許す spec での Grader の故障。
- **変異**：`muts_u18.py` の 25 個（P124 の X1・X2・X4 を含む）を、1 つずつ当てて走らせた（両 UID）。
  - `21f8449` では、両 UID とも KILLED 25。
  - それまでの経過：
    - `8a9c9c4` では R5（止まったやり直しの `retry_of`）が生き残った（両 UID の途中まで。`mut_8a9c9c4_partial/`）。
    - `ebf8cb4` では C3（Controller の理由から RUNNER_FAILURE を外す）と H1（`experiment_runs` がすべての grant を返す）が、両 UID で生き残った（`mut_ebf8cb4/`）。
    - それぞれ、その場面の試験を足して殺した。
- **回帰**：`21f8449` の clone で、既定の集まりを両 UID で走らせた。両 UID とも 6837 passed、141 deselected、2 xfailed、rc 0。
  - U17 の 6799 から、U18 の試験で +39、U17 の試験で −1（2 本を 1 本に）。
  - 作業環境の再起動で最初の回帰が途中で切れ、起動し直した。再起動の前の走りが残っていて二重になったため、両方を止めてから 1 本で走らせ直した。`long.log` に記録がある。
- **静的検査**：ruff format、ruff check、mypy（441 file）、lint-imports（16 kept）、secret_scan の worktree・index・commit。すべて rc 0。
- **守るもの**：守るクラスは 11 SAME。守る file の差分は 0 行（`protected_ast.txt`、`protected_diff.txt`）。

## 9. 残り

- U19：承認の後の再開の道のイベントの上限（P124 #2 の場面を赤にしてから直す）。
- 記録の形式 v2（決 4 と、安全を測ったかの欄）：オーナーの承認待ち。v2 の後は `is_stopped_trial` の見分けを欄に置き換える。
- 別の process からの再開で点数が無い時の採点し直し（2.3）。
- `controller.py` の `CLOSE_RESERVE_EVENTS` の注釈（「13 at most」）は、U17 の規則の形に合わせて U19 で直す。
- P124 の INFO（X3・X5 の道具の変異、ホームを開く所の例外）は、指示に無いので触れていない。
