# U15a WP2-12 Benchmark Runner の段 1（試行の流れ、合成の世界）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U14 の後の `2291d38`。
> - 出どころ：
>   - U13 の設計（`docs/reviews/U13_WP212_RUNNER_DESIGN.md`）。
>   - 設計担当の決定：決 1・2・3・5・8・9 は推奨どおり。決 4・決 6 はオーナーの承認待ち。
>   - U15 の指示（証拠の `U14_INSTRUCTION.md`）。
>   - U15a・U15b の分け方と tests/support の新しい file の承認（設計担当の伝言。証拠の `U15A_INSTRUCTION.md`）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

- U13 の設計のうち、決 4・決 6 に頼らない部分を作った。範囲は、実験の開始（S1〜S7）と試行の流れ（T0〜T8）。
- 合成の世界（段 1）で、費用 $0、既定の集合で走る。
- 分析と判断（E1〜E6）は U15b。ほかに U15b に回したもの：
  - 決 7 の外の検査の道具
  - 決 9（イベントの数の上限）
  - ホームの切り替え（#8・#9）
- 外部の契約・記録の形式は変えていない【確認済み】。足したのは次の 2 つで、どちらも記録しない値か、読み取りだけ：
  - Results Store の読み取り `reconciliations`。
  - 2 つの port の口：`ExperimentHomePort.new_work_level`、`ports.capacity.CapacityAdmission`。
- 数（6 章）：
  - 赤：凍結の木では、新しい package が無いので両 UID で集める時の誤り（rc 2）。
  - 試験：38 本。
  - 変異：31 件。
  - 回帰：両 UID で 6699 passed（6661 ＋ 38）。

## 2. 作ったもの

| 場所 | 中身 | U13 |
|---|---|---|
| `src/agent_core/evaluation/plan.py` | `AnalysisPlanDoc`（`AnalysisPlan` と `Registration` の全欄）、`plan_ref`（決まった domain と正規の JSON の digest）、`check_plan`（spec の `analysis_plan_ref` と照らす。登録の計画だけ） | 決 3【決定】 |
| `src/agent_core/evaluation/rules.py` | `censoring_of`：`BUDGET_EXCEEDED` かつ `limits_hit = (BUDGET,)` の時だけ `BUDGET_CAP`、ほかは `OTHER`。分類の規則の版（`ClassificationRules.version`）が知らない版なら拒む。`trial_cost`：確定と、照合した保留から D 12.2 の `TrialCost`。保留が残れば None（0 にしない） | 決 2【決定】 |
| `src/agent_core/evaluation/order.py` | 試行の列：repeat をブロックにし、spec の種でブロックの中を並べ替える。試行ごとの種は、spec の種と枠から決める | 1.2 |
| `src/agent_core/evaluation/grading.py` | `verified_hidden_tests`：採点の Sandbox に入れる直前に、同じ bytes で digest を照らす。`grading_evidence_ref`：参照と結果だけの digest（中身は入れない） | 決 5【決定】 |
| `src/agent_core/evaluation/ports.py` | `TrialExecutorPort`（`prepare`・`execute`）、`PreparedRun`、`TrialExecution` | 1.1 |
| `src/agent_core/evaluation/controller.py` | `Controller.start`（S3・S4・S6）、`run`（T0〜T8、再開は置き場から続ける）、`reconcile_holds`（T5 の後の照合）、`trial_costs`（T7） | 1.2・1.3 |
| `src/agent_core_eval/compose.py` | 組み立ての根：鎖（lock）と Results Store を開いて Controller を作る。命令の入口（console script）は作っていない（オーナーの承認が要る。設計担当が確認） | 決 8【決定】 |
| `src/agent_core/types/capacity.py` | `NEW_WORK_OWNER_OPS`・`is_new_work`・`STOP_ALONE`・`is_stop` を CLI から移した。CLI は同じ名で使う | 決 1【決定】 |
| `src/agent_core/adapters/experiment_home.py` | 任意の `capacity`（`CapacityAdmission`）。`apply_owner` は LIMITED で新しい仕事を CLI と同じく拒む。止めだけの batch は通す。`new_work_level` | 決 1【決定】 |
| `pyproject.toml` | import の契約を末尾に 3 つ足した（4 章） | 決 8 |

**Controller の 1 つの試行**（`controller.py` の docstring と同じ）：

| 段 | すること | 拒む時 |
|---|---|---|
| T0 | 先端のホームの P-2 の水準（新しい試行の分のイベントを足して） | LIMITED なら `CAPACITY_LIMITED` で止まる。試行の記録は作らない。ホームの切り替えは U15b |
| T1 | 鎖のすべてのホームを渡して `sync_stops` | 止まっていれば `BUDGET_STOPPED` |
| T2 | 次の試行の範囲を渡して `admit_trial`（U14） | `NOT_ADMITTED:<理由>`。範囲は報告の `scopes` |
| T3 | 実行者が Run を用意する。grant がこの実験と、admit した範囲と、用意した Run を名指すこと、設定の op がその Run の範囲（Run・Task・Step・窓）だけであることを確かめる。grant・設定・試行の上限（`trial_ops`）を 1 つのオーナーの batch で入れる | 違えば `RunnerError`（何も入れない）。LIMITED なら `CAPACITY_LIMITED` |
| T4 | 実行者が Agent を動かし、Run の終わり方を返す | — |
| T6 | 終わった Run の作業ツリーを Grader が採点する | Grader の失敗は無効な試行（`GRADER_CRASH`）。隠しテストが名指したものでなければ、試行を `INVALID_ENV`・`GRADING_IMPOSSIBLE`・`NOT_GRADABLE` で記録してから `HIDDEN_TESTS_MISMATCH` で止まる。spec が許さない無効の理由なら、記録の前に止まる |
| T5 | 費用を台帳から読む（Run の範囲の確定と、予約ごとの保留）。Journal の位置。試行の記録、次に点数 | 記録の形にならなければ `RunnerError` |
| T8 | 無効な試行は、同じ枠で `max_retries` までやり直す（`retry_of`） | — |

- 点数を書くのは、採点した試行だけ。
  - 上限で終わった試行（`TIMEOUT`・`BUDGET_EXCEEDED`）、作業ツリーの無い試行（Agent の `FAIL`、`NOT_GRADABLE`）、無効な試行は、試行の記録だけ。
  - 置き場は、点数の無い試行を拒まない【確認済み】。
- Controller には、止めを解く道が無い（`resume`・`stopped=False`・`ResumeScope` の文字が無い。試験で確かめる）。
- S1・S2（catalog の読み込みと `experiment_task_refs`）は、Controller の外の呼び手の仕事にした。`start` は、課題の `TaskSpec` と spec を受け取る。
  - 本物の組み立ての根での S2 の配線は U15b【提案】。
  - 合成の世界の Grader は、隠しテストの参照を中身から計算している（凍結の manifest の代わり）。

## 3. 試験（`tests/unit/test_u15a_runner.py`、38 本）

| U07 3 章 | 試験 |
|---|---|
| 1 | grant が実験と admit した範囲を名指す。ほかの実験・`experiment_id` なし・ほかの期間の grant は、何かを入れる前に拒む（台帳に grant が無い）。Run の外の設定の op（TENANT、ほかの Task、ほかの Run、EXPERIMENT）を拒む |
| 2 | admit が拒むと Run を用意しない（実行者の `prepare` が呼ばれない）。上限を上げた後の再開で、残りの枠だけが走る（各枠 1 回）。import の契約（4 章） |
| 3 | Runner が鎖を開いている間、2 つ目は `ChainBusyError`。組み立ての根も同じ |
| **10** | 試行ごとに `sync_stops`（ホームの数を渡す）が `admit_trial` の前に呼ばれる（呼び順の記録）。止まった実験では試行を始めない |
| 11 | `agent_core/evaluation` の source に、止めを解く呼び出しが無い |
| **12** | Runner の記録だけから `TrialCost` を作る。保留の残る試行は待ち（0 にしない）。台帳が確定してから 1 回だけ照合を書く。保留より上の確定は書かずに止まる。照合の後の列は、手で作った列と同じ |
| **13** | 終わり方の表（成功、FAIL、BUDGET だけ、BUDGET と TIME、TIMEOUT、BUDGET の印のある FAIL、違反のある SUCCESS）ごとの理由。知らない版の規則は拒む |
| **20** | Grader は、照らした中身だけを Sandbox に入れる。試験の後、tmp の下のすべての file（置き場、Journal、鎖）に隠しテストの印の文字が無い。差し替えた中身で止まる |
| 24 | LIMITED では試行を始めない（実行者の `prepare` も呼ばれない）。ホームは LIMITED で新しい仕事の op を拒み、止めと混ざれば `STOP_ALONE` の文を付け、止めだけは通す |
| **19**・21 | 計画の文書の種や回数を変えると、spec と合わず、`run` も `start` も拒む（何も凍結しない）。登録でない計画は拒む |
| 全体 | 各枠 1 回、置き場に試行と点数。順と種の再現性（同じ spec の 2 つの世界で同じ列、種を変えると列が変わる）。上限・失敗の記録。無効な試行のやり直し。Grader の失敗とやり直しの上限。許されない無効の理由で止まる。点数が別の試行のものなら拒む |

- 太字は U07 の「WP2-12 で作る試験」。#18・#19・#21 の残り（分析の道）と #8・#9 は U15b。
- 決 4・決 6 に関わる所は、U15a には無い（分析と判断に入らない）。

## 4. import の契約（`pyproject.toml` の末尾に足した）

| id | 中身 |
|---|---|
| `evaluation-side-off-the-agent-path` | Agent の側（runtime、tool、safety、cost、context、identity、observability、planning、catalog、stats、ports、types、adapters、CLI）は、`agent_core.evaluation` と `agent_core_eval` を import しない |
| `evaluation-is-pure` | `agent_core.evaluation` は adapter・sqlite3・fcntl・CLI・`agent_core_eval`・broker・supervisor を import しない |
| `experiment-runs-only-from-the-evaluation-side` | CLI、Agent のループ、runtime の service・pipeline・context_assembly、tool、context、planning は `runtime.experiment_budget` を import しない（U07 3 章の 2） |

- `agent_core_eval` は `root_packages` に足していない（足すと既存の頭の行を変える）。だから外の module として調べる。pre-3a の `agent_core_egress` と同じ扱い。
- 契約は 13 kept、0 broken。

## 5. 取り込みの章

| 項目 | 中身【確認済み】 |
|---|---|
| tests/support の変更 | U14：`experiment_world.py`（足す形。ホームを作る時に TENANT・USER・今の期間の上限 100,000、`next_scopes`・`shared_caps`・`in_period`・`admit`、`trial(levels=)`）。A は `c15d399` の後にこの file を変えていない（設計担当が確認）。U15a：`runner_world.py` を新しく足しただけで、既存の file は変えていない |
| `is_new_work` の移動 | `agent_core_cli/environment.py` の `NEW_WORK_OWNER_OPS`・`is_new_work`・`STOP_ALONE` は同じ名のまま、`types.capacity` から import する（明示の再 export）。`_is_stop` も同じ。CLI の振る舞いは変えていない：U04・U11 の CLI の試験はそのまま通る。回帰の全体も失敗 0（6 章） |
| ほかの枝との重なり | A `9689597`（D121）：`c15d399` の後に、U15a が変えた file（`types/capacity.py`、`agent_core_cli/environment.py`、`adapters/experiment_home.py`、`adapters/sqlite_results.py`、`ports/capacity.py`・`evaluation.py`・`experiment.py`、`pyproject.toml`、新しい package）を変えていない。⑤の `dev/pre-3a` `f5454f6`：`pyproject.toml` だけが重なる。pre-3a も import の契約を末尾に足している（`spend-ledger-independent`、`core-does-not-import-egress`、`ledger-admin-off-the-agent-path`）（`out/other_branches.txt`） |
| `pyproject.toml` の取り込み | 両方が末尾に足すので、merge では同じ所の衝突になる【推測：git は隣り合う追記を衝突にする】。直し方は「両方の契約の塊を残す」だけ（中身は独立）【提案】 |
| B | B との取り込みの手順は①が決める（U12 と同じ） |

## 6. 赤・変異・回帰【実験】

- 赤：凍結の木 `2291d38` に新しい試験と `runner_world.py` を入れると、両 UID で `ModuleNotFoundError: No module named 'agent_core.evaluation'`（集める時の誤り、rc 2）。新しい package なので、試験ごとの赤ではない。
- 変異（`mut/muts_u15a.py`、31 件、`scripts/bg.sh` から）：両 UID の結果は 7 章の表。
  - Controller の 18 件：T0〜T8、grant・設定の検査、照合、点数の検査、計画の検査。
  - 規則 4 件、計画 2 件、順 1 件、隠しテスト 1 件。
  - ホームの容量 4 件、移した P-2 の規則 1 件。
- 回帰（`f0f9783` の clone、既定の集合の全部）：両 UID で 6699 passed、141 deselected、rc 0。`SigIgn` は `0000000001001000`。
- 静的な検査はすべて rc 0。守るクラスは 11 SAME。守る file の差分は 0 行。

## 7. 変異の結果

（6 章の数の内訳。両 UID の記録は `out/mut/u15a/`。）

| 変異 | UID 0 | UID 1000 |
|---|---|---|
| 31 件すべて | KILLED 31 | KILLED 31 |

## 8. 確かめていないこと・U15b

- 【未確認】本物の Agent のループを動かす実行者（Fake のモデル）。U15a の実行者は、合成の gate を直に動かす試験の世界のもの。
- 【未確認】採点用の Sandbox（段 3）。
- U15b：
  - E1〜E6（分析と判断。決 4・決 6 に頼る所は印を付けて残す）
  - 決 7 の外の検査の道具
  - 決 9
  - イベントと容量でのホームの切り替え（#8・#9）
  - 組み立ての根での S2（catalog）の配線
