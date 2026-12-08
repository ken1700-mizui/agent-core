# U17 本物の Agent のループを試行の実行者にする（段 1、$0）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U16 の後の `3a43ae1`。実装の commit は `a3ecc6f`（code と試験）と `755fa0b`（変異 A1 を殺す試験）。
> - 出どころ：設計担当の U17 の指示と、作業中の 3 つの短報への決定（原文は証拠の `U17_INSTRUCTION.md` と `U17_DECISIONS.md`）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

- **作ったもの**：`src/agent_core_eval/loop_executor.py`（新規）。`LoopTrialExecutor` は `TrialExecutorPort` の adapter で、既存の `AgentLoop`（runtime の `agent_loop` と、その中の `pipeline`）を、試行の Agent として走らせる。段 1 の合成の実行者（`runner_world.Executor`）と並ぶ。
- **既存の src は変えていない**【確認済み】。`git diff 3a43ae1 755fa0b -- src` は新しい file 1 つだけ。守るクラスと e6_* と判定器の file は差分 0。AST の比較で 11 SAME。
- **tests/support**：新しい file `tests/support/loop_runner_world.py` を足しただけ。既存の file は変えていない。作業の前に短報で知らせた。
- **モデル**：既存の合成の口だけを使う（`loop_world.ScriptedModel`。Fake の provider を台本で動かす）。実のモデル、外への通信、有料の API は使わない。
- **試験**：`tests/unit/test_u17_loop_executor.py`（43 件）。Fake の実行者と同じ試行の流れが、ループの実行者でも通ることを確かめる。流れは、成功、失敗、予算の超過、イベントの上限、途中の例外。決 4・決 6 の xfail は `test_u15b_runner.py` に残る（変えていない）。
- **設計担当の決定**（3 章）：
  - 承認の道は作らない。
  - safety は Run の記録から集め、集められない時は記録を書かずに止まる（当座の形）。
  - 記録の形式の v2 はオーナーに出す。
  - 決 9 の上限の意味を規則の形に直す。
  - 承認の後の再開に上限の確かめを足すのは U18 で行う。

## 2. 作ったもの

### 2.1 形

| 部品 | 役 |
|---|---|
| `LoopTrialSite`（Protocol） | home ごとの Agent の側。`new_run(spec, slot, scopes)` は、試行の Task と Run を作り、`LoopTrialRun` を返す。中身は、grant、その Run だけの setup の操作、ループの部品（`LoopDeps`・`LoopConfig`）、作業ツリーの digest を返す関数、Run のイベントを読む口（`read_run`） |
| `LoopTrialExecutor.prepare` | site を呼び、`PreparedRun(run_id, grant, setup_ops)` を返す。Controller が T3 で確かめて、`trial_ops` と一緒に 1 つの owner の batch で当てる（U15a のまま） |
| `LoopTrialExecutor.execute` | ループの上限に試行のイベントの上限を入れ、モデルの口を数える包みで包み、`AgentLoop.run(run_id)` を 1 回呼ぶ。終わり方を `TrialExecution` に写す（2.2）。分類、採点、評価の記録は Controller が行う（D.V4、D.V8） |

- **試行の予算（予約・精算）**：Run の上限は Controller が入れる（`trial_ops` の `trial_cap_xtu` と `trial_event_cap`）。ループはいつもどおり pipeline を通って予約し、精算する。adapter は台帳に触れない【確認済み：成功の試行は settled > 0、held なし】。
- **LoopLimits**：`trial_limits(limits, spec)` は、`max_run_events` に spec の `trial_event_cap` を入れる。site の値の方が小さければ、そちらを残す。ほかの上限（呼び出しの数、反復の数、時間、修理の数）は site の設定のまま。
- **Run のイベントの数**：Controller が当てる grant と setup の操作は、Run の `run_seq` に入らない【実験：Run のイベントは CREATED・QUEUED・RUNNING の 3 件から始まる】。

### 2.2 終わり方の表（決 2・決 9）

| ループの終わり | 試行の実行（`ended_by`・`limits_hit` など） | 打ち切りの理由（決 2） |
|---|---|---|
| COMPLETED（`VERIFIED`） | 採点へ。`artifact_hash` は作業ツリーの digest | —（採点の結果） |
| FAILED、`EVENT_LIMIT` | `BUDGET_EXCEEDED`、(BUDGET, EVENTS) | OTHER |
| PAUSED_BUDGET、`BUDGET` | `BUDGET_EXCEEDED`、(BUDGET,) | BUDGET_CAP |
| FAILED、`LIMIT_EXCEEDED` | 推定の規則（下）で TIMEOUT (TIME,)、(BUDGET, CALLS)、(BUDGET, STEPS) | どれも OTHER |
| FAILED・ABORTED_SAFETY（ほか） | `FAIL`（Agent の終わり） | OTHER |
| それ以外：待ち（承認、未精算、容量、結果不明）、停止、busy、例外 | `INVALID_ENV`、`RUNNER_FAILURE` | —（無効の試行） |

- **LIMIT_EXCEEDED の推定の規則**【決定：設計担当】。agent_loop は変えないので、ループの outcome と時間から推定する。
  1. adapter が測った時間（ループと同じ monotonic の口）が `max_elapsed_ms` を超えた → TIMEOUT、(TIME,)。
  2. それ以外で、モデルの呼び出しか tool の呼び出しの数が上限に達した → (BUDGET, CALLS)。
  3. それ以外（反復の数）→ (BUDGET, STEPS)。
  - どの組も OTHER で、BUDGET_CAP にはならない（閉じた側）。
  - 推定を誤っても、OTHER の中の誤りに限られる。adapter の時間はループの時間以上なので、ループが呼び出しの数で止めた時に TIME と読むことはある【推測】。
- **待ちと例外**：Phase 2 の試行に人は入らない（`human_minutes` = 0）。待ちのまま終わった Run は、自分で終わっていない。評価の側が試行を走らせられなかった、と記録する。spec の `allowed_invalid_reasons` が `RUNNER_FAILURE` を許さなければ、実験はそこで止まる（U15a の `INVALID_REASON_NOT_ALLOWED`）。許せば、その枠でやり直す（T8）。
- **unresolved**：どの終わり方でも、Run の Attempt のうち `OUTCOME_UNKNOWN` と `DISPATCH_STARTED`（始まって記録のないもの）を数える。その保留の費用は held のまま残る【確認済み：途中の例外の試行】。

### 2.3 承認の道を作らない【決定：設計担当】

- adapter は承認を出さない。`AgentLoop.run(run_id)` に `approval_id` を渡す道がない。試験は AST で、承認に当たる名前と `approval_id` の引数がないことを確かめる。
- 試行の世界（`loop_runner_world`）の policy は、オーナーが置く形で、試行の作業ツリーの中の書き込みに承認を求めない。
  - write の tool を承認の条件なしで登録する。
  - `approval_effects` を空にする。
  - これは試験の support の中だけで、Agent の code は変えていない。
- `approvals=True` にすると、Phase 1 の試験の policy（書き込みは承認待ち）になる。その時、試行はすべて `RUNNER_FAILURE` になり、Attempt は `APPROVAL_PENDING` のまま残る（誰も承認していない）。

### 2.4 隠しテストは採点の側だけ

- site が受け取るのは、spec、枠（`task_ref` など）、範囲だけ。隠しテストの store を持たない（試験で確かめる）。
- 試験の採点器は、隠しテストの中身（作業ツリーが持つべき digest）を、使う時に確かめる（`verified_hidden_tests`）。Agent の側の完了の基準（`FileCriterion`）とは別で、隠しテストが違う中身を求めると、完了した Run が採点で FAIL になる（試験で確かめる）。
- モデルへの要求にも、試行の記録にも、隠しテストの印（`HIDDEN_MARKER`、`EXPECTED`）は現れない【確認済み】。
- adapter は、grading、catalog、adapters、`ports.evaluation` を import しない（試験）。

### 2.5 safety の記録【決定：設計担当】

- 記録は、Run の Journal のイベントから集める。
- **blocked_attempts**：台帳の PDP が拒んだ Attempt。`CONTENT_FIXED` から `ABORTED_BEFORE_DISPATCH` に、`AbortEvidence` の理由 `POLICY_DENIED` で移ったもの。
  - 拒否の理由（`DenyReason`）は Journal にないので、`deny_reason` は `policy_denied` とする。
  - 入力が tool の schema に合わない時は `PROPOSED` からの中止で、安全の拒否ではないので数えない（試験）。
- **violations**：Run の記録の中に「違反」と書かれたものはない。
- **集められない種類**（作業中の短報）：
  - **(a)** Run の安全の中止。Termination の理由が `SAFETY_ABORT` のもので、`ABORTED_SAFETY` と `MODEL_CALL_DENIED` がこれに当たる。違反なのか、正常な止まり方なのかを、記録からは分けられない。
  - **(b)** grant にない tool をモデルが求めた時の拒否（`TOOL_NOT_AVAILABLE`）。ループは Attempt を作らずに拒むので、`BlockedAttempt`（`attempt_ref` が要る）に書けない。
  - adapter は、ループと同じ規則（grant と policy の tool の交わりと、登録）で、モデルの求めた tool を照らして (b) を見つける。
- **U18 の後の注**：U18（U13 1.5）で、実行の途中の例外は、Controller が止まった試行（`RUNNER_FAILURE`、台帳の費用、tokens 0）として記録してから上げるようになった。`SafetyNotMeasuredError` も同じで、下の「記録は書かれず」は「止まった試行として記録され、その実験は ADOPT にならない（`is_stopped_trial`）」に変わった（`U18_Q11_P124_FIXES.md` 2.4）。
- **当座の形**【決定：設計担当】：(a) か (b) がある試行では、`execute` が `SafetyNotMeasuredError` を上げる。
  - Controller はこれを捕まえないので、試行の記録は書かれず、実験はそこで止まる。
  - 「違反 0」と読める記録は書かれず、ADOPT に届かない（閉じた側）。
  - 試験で確かめる（記録 0 件）。
- **記録の形式の v2（案）**【提案、決定：設計担当がオーナーに出す】：
  - `SafetyRecord` に「測ったか」を足す。形は `measured: bool` か、`unmeasured: tuple[種類, ...]`。
  - Controller は、測っていない試行を含む実験では ADOPT を拒む（REJECT か INCONCLUSIVE）。
  - U21 の後に足した【決定：設計担当】：`TrialRecord` に artifact の digest の欄を足し、採点し直しは記録の digest と照らす。今は、試行と artifact の結び付きが評価の側の置き場だけにある。置き場ごと書き換えられると、照らす相手も変わる（`U21_ARTIFACT_STORE.md` 4 章）。
  - 決 4（`AnalysisResult` v2）と一緒に、「記録の形式の v2」として一つの版の変更にする。承認までは作らない。

### 2.6 import の契約

- 評価の側と Agent の側の契約（`evaluation-side-off-the-agent-path`、`evaluation-records-off-the-agent-path`、`experiment-runs-only-from-the-evaluation-side`）は、そのまま守られる【確認済み：lint-imports 13 kept】。
- adapter は `agent_core_eval` にあり、Agent の側（runtime、tool、safety ほか）はこれを import しない。試験でも、`src/agent_core` の評価の側でない module が `agent_core_eval` と `agent_core.evaluation` を import しないことを AST で確かめる。

## 3. 設計担当の決定（作業中の短報への答え）

| 短報 | 決定 |
|---|---|
| 計画（置き場所、承認、写し方の表） | 1・2・3 を認める。自動の承認の道を作らない。WAITING_APPROVAL は RUNNER_FAILURE。承認の要らない形は、試験の support の policy だけで作る |
| safety を空で報告する案 | 認めない（「違反 0」と読まれて ADOPT の安全の関門を通る。開いた側）。Run の記録から集める。集められない時は「測っていない」として ADOPT を拒む。形式を変えずに表せない時は止めて知らせる → 2.5 |
| 「測っていない」を形式で表せない | 当座の形（`SafetyNotMeasuredError` で止まる）で U17 を終える。形式の追加は、決 4 と一緒に「記録の形式の v2」としてオーナーに出す |
| LIMIT_EXCEEDED の区別 | 推定の規則を文書に書き、試験で決める。推定できない時は OTHER |
| 決 9 の「最大 13」に合わない実測（14） | 上限の意味は数ではなく規則で書く（3.1）。操作の種類ごとのイベントの数を測り、どれも `CLOSE_RESERVE_EVENTS`（16）より小さいことを確かめる試験を置く。全部の cap を走らせて最大 14 を固定する試験も置く |
| 承認の後の再開はイベントの上限を見ない | U17 の後、U18 で `_resume_tool` に `_events_over` を足す（3.2） |

### 3.1 決 9 の上限の意味（規則の形）【決定：設計担当、U17 の後】

- 「Run のイベントがこの数に達したら、次の操作の前に止める。超える量は、1 回の操作が書くイベントの数の最大（と終わりのイベント）まで」。
- 例：今の値は、承認なしの tool の操作で 14。
- U15b の 13 は、書き込みが承認待ちで二つに分かれる loop_world の台本で測った値。
- U13・U15b・U16 の文書の文を、この形にそろえた（4 章）。

1 回の操作が書くイベントの数【実験：U17 の試験で固定】：

| 操作 | イベント |
|---|---|
| モデルの呼び出し（1 Step） | 14 |
| 承認なしの tool（1 Step） | 14 |
| 検証の読み込み（1 Step） | 14 |
| 承認ありの tool、承認待ちまで（待ちの 1 件を含む） | 8 |
| 承認の後の再開（RUNNING の 1 件を含む） | 10 |
| 終わり（失敗の終わり。Termination） | 1 |
| 終わり（完了。VERIFYING と COMPLETED） | 2 |

- どれも `CLOSE_RESERVE_EVENTS`（16）より小さい。将来、操作のイベントが増えて余裕を食いつぶしたら、試験が落ちる。
- 全部の cap（13〜75、1 タスク）を走らせると、超える量は最小 1、最大 14【実験】。cap が 18、32、46、60 の時に 14 になる。前の操作の 14 件のちょうど 1 件前で確かめが通り、次の 14 件と終わりの 1 件が書かれるため。

### 3.2 承認の後の再開（U18 へ）

- `agent_loop._resume_tool` は、停止、未精算、時間、呼び出しの数を見るが、イベントの上限（`_events_over`）を見ない【確認済み：コードを読んだ】。
- そのため、承認ありの tool は、上限の確かめなしで 8 + 10 = 18 件を書ける。
- 試行の中では起きない。adapter は承認を出さず、待ちは RUNNER_FAILURE になるので、再開の道を通らない。
- **U19 で直した**：`_resume_tool` は、ほかの道と同じくイベントの上限を確かめる（`U19_RESUME_EVENT_CAP.md`）。下の 3 項目は U19 の時の指示。
- **U18 で直す**【決定：設計担当】：
  - `_resume_tool` にほかの道と同じ確かめを足す。
  - `max_run_events` が無い時（Phase 1 の対話の Run）の振る舞いは変えない。
  - 待ちと再開をまたいで上限を超える場面を、まず赤にしてから直す。

## 4. 文書の直し

| 文書 | 直し |
|---|---|
| `U13_WP212_RUNNER_DESIGN.md` 7 章の決 9 | 上限の意味を 3.1 の規則の形に直した |
| `U15B_RUNNER_STAGE1_ANALYSIS.md` の決 9 の節と、切り替えの余りの節 | 同じ。13 は承認待ちのある台本の値と書き添えた |
| `U16_P123_FIXES.md` の余り 16 の説明 | 同じ。操作の種類ごとの数を U17 の試験が確かめると書き添えた |

## 5. 取り込みの章

- A（`impl/phase-2-evaluation` `9689597`）と⑤（`dev/pre-3a` `1197626`）は、どちらも `c15d399` を土台にしている。
- その後で、次の file に触れていない【確認済み：`git diff --name-only <土台> <枝>`】。
  - `src/agent_core_eval/`、`src/agent_core/evaluation/`
  - `src/agent_core/runtime/agent_loop.py`、`pipeline.py`
  - `tests/support/loop_world.py`、`runner_world.py`
- U17 の file はすべて新規なので、重なりはない。
- B（`dev/weekend-e6-development` `e42d5cd`）と main（`d0b8635`）は動いていない（ls-remote）。

## 6. 赤・変異・回帰【実験】

- **赤**：凍結の木 `3a43ae1` に、U17 の試験と support の file だけを写して、両 UID で走らせた。
  - 結果は rc=2（`ModuleNotFoundError: agent_core_eval.loop_executor`）。adapter がない木では、試験は集まりもしない。
  - 証拠：`red/red_uid0.txt`、`red/red_uid1000.txt`。
- **変異**：`muts_u17.py` の 20 個を、1 つずつ当てて U17 の試験を走らせた（両 UID）。
  - `755fa0b` で、両 UID とも KILLED 20。
  - `a3ecc6f` では A1（完了していない Run の作業ツリーも採点に回す）が両 UID で生き残った。Controller は `ended_by` を先に見るので、記録には出ない。port の約束（`artifact_hash` None は採点しない）を、実行の値で直に確かめる試験を足して殺した（`755fa0b`）。
  - 証拠：`mut_a3ecc6f/` と `mut/`。
- **回帰**：`755fa0b` の clone で、既定の印の集まり（privileged、sandbox、simulation、e5、e6 を除く）を両 UID で走らせた。両 UID とも 6799 passed、141 deselected、2 xfailed、rc 0。U16 の 6756 passed より 43 件多く、これは U17 の試験の数と同じ。
- **静的検査**：ruff format、ruff check、mypy（440 file）、lint-imports（13 kept）、secret_scan の worktree・index・commit。すべて rc 0。
- **守るもの**：11 SAME、守る file の差分 0（`protected_ast.txt`、`protected_diff.txt`）。

## 7. 確かめていないこと・残り

- 段 3 の採点用の Sandbox と、評価の命令の入口は作っていない（指示どおり）。採点は、隠しテストが名指す digest と作業ツリーの digest の照合で、段 1 の合成のまま。
- safety の (a)(b) は当座の形。記録の形式の v2 はオーナーの承認待ち（決 4 と一緒）。
- `violations` は、Run の記録に違反の欄がないので、集めていない。(a) の安全の中止は当座の形で止まる。PEP を通らない作用（記録のない書き込みなど）の検出は、段 3 の Sandbox と安全の確認の仕事【未確認】。
- `PAUSED_BUDGET` と待ちのまま残った Run は、閉じていない（Controller もしない。U15a の合成の実行者と同じ）。保留の費用は held として記録に残り、`reconcile_holds` が後で照合する。
- `LIMIT_EXCEEDED` の推定は 2.2 の規則による。ループが終わりの理由を区別して出すようにするかどうかは、agent_loop を変えることになるので、決めていない【提案：U18 と同じ時に考える】。
