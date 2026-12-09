# U13 WP2-12（Benchmark Runner）の設計の案

> 文書の状態：**DRAFT**（2026-12-08）。設計の案。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝 `dev/post-sg1`。
> - 文書だけ。code と試験は書いていない。
> - 読んだ木：
>   - `dev/post-sg1` `007135e`（U12 の後）。
>   - A `9689597` の Runner に関わる file は、`dev/post-sg1` と同じ中身（U12 の 10.4）。
> - 元にしたもの：
>   - U07 の 3 章：統合の条件 1〜25。
>   - `PHASE_2_IMPLEMENTATION_PLAN.md` の WP2-12。
>   - `PHASE_2_EVALUATION_CONTRACT.md`：2.4、2.5、4、5、6、7 章。
>   - `D_EVALUATION_COST.md` 12.2。
>   - `WP2-07_PREREGISTRATION.md`、U05・U06・U06b・U11 の文書。
>   - 今の code：
>     - `runtime/experiment_budget.py`、`adapters/sqlite_results.py`、`stats/engine.py`、`stats/cost_quality.py`
>     - `catalog/__init__.py`、`adapters/task_catalog_files.py`、`agent_core_cli/environment.py`
>     - `types/evaluation.py`、`pyproject.toml` の import の契約
> - ラベル：
>   - 【確認済み】今の code か文書を読んで確かめた。
>   - 【提案】案。決定ではない。
>   - 【決定】設計担当かオーナーの決定（出どころを書く）。
>   - 【推測】確かめていない考え。

## 0. 要約

- **形**【提案】：
  - Runner は 2 つの層に分ける。
  - `agent_core.evaluation` は、port だけを使う純粋な手順で、Controller・Runner・Grader の口を持つ。
  - `agent_core_eval` は、adapter をつなぐ組み立ての根で、評価の命令の入口も持つ（決 8）。
  - 試行は 1 本ずつ直列に進む。どの段も、今ある口を呼ぶ（1 章）。
- **統合の条件**：U07 の 3 章の 25 項目に、守る段と、守る試験の形を書いた（2 章）。
  - 「WP2-12 で作る試験」8 項目（#8・9・10・12・13・18・19・20）。
  - U11 で足した 4 項目（#21〜24）。
- **決めることの一覧**（3 章）：

| # | 決めること | 推奨【提案】 | 記録の形式・外部の契約 |
|---|---|---|---|
| 決 1 | LIMITED の時の Runner の扱い（P120 #9） | 新しい仕事の判定を core に移し、`apply_owner` で CLI と同じく拒む。Runner は試行の前に容量を見て、ホームを切り替えるか止める。LIMITED を試行の結果にしない | 変えない |
| 決 2 | 打ち切りの理由を決める欄（#13） | 今の欄から規則で決める。`task_outcome = BUDGET_EXCEEDED` かつ `limits_hit = (BUDGET,)` の時だけ `BUDGET_CAP`、ほかは `OTHER`。規則は分類の規則の版に入れる | 変えない |
| 決 3 | `analysis_plan_ref` を計画（種・閾値・重み）の digest に結ぶ形（#19・21） | 計画と登録の正規の文書（`AnalysisPlanDoc`）の digest を `analysis_plan_ref` にする。Runner は分析と判断の前に digest を計算し直して照らす。文書はオーナーの置き場に置き、Results Store には入れない | 変えない（`analysis_plan_ref` の意味が決まるだけ） |
| 決 4 | 負の下限の記録の形（P120 #4、#23） | `AnalysisResult` の `estimate`・`ci_low`・`ci_high` を符号付きの ppm にする（−10⁶〜10⁶） | **変える**（`AnalysisResult` v2。オーナーの承認が要る） |
| 決 5 | 採点の時の隠しテストの digest の照合（P120 #12、#20） | 採点の Sandbox に入れる直前に、入れるのと同じ bytes で `hidden_tests_digest` を計算し、凍結の manifest の参照と照らす。記録には digest だけを書く | 変えない |
| 決 6 | 境目の近くのモンテカルロの誤差（P120 #3、#22） | 種は決 3 で固定する。17〜29 クラスタの道で、0 が誤差の帯の中なら `INCONCLUSIVE` にする（閉じた側）。帯の幅は事前登録に足す | 変えない（事前登録の改訂。オーナーの承認） |
| 決 7 | 置き場が「登録の計画で作った分析か」を確かめる方法（U06b、#18） | Runner の道で守る【決定：U07 8.1 の 4】。加えて、置き場と計画の文書から分析を計算し直す外の検査を作る。決 4 で `AnalysisResult` を変えるなら、同じ版で `analysis_plan_ref` の欄を足し、置き場が spec と照らす | 決 4 と一緒の時だけ変える |
| 決 8 | Runner の置き場と入口（import の契約） | 新しい `agent_core.evaluation`（純粋）と `agent_core_eval`（組み立ての根と入口）。今の CLI には入れない | import の契約を足す（外部の契約ではない） |
| 決 9 | イベントの数の強制（#8） | Agent のループが各 Step の前に、その Run の Journal のイベントの数を `trial_event_cap` と比べ、`BUDGET_EXCEEDED`（`limits_hit = (BUDGET, EVENTS)`。U15b で直した：記録は `BUDGET_EXCEEDED` に BUDGET の印を要する）で終える | 変えない |

- **既存の file**（4 章）：
  - 変えずに済む所：
    - `experiment_budget`、台帳、catalog
    - Statistics Engine の主な計算（決 6 で `decide` に帯の規則を足す以外）
    - Results Store の規則（決 4・決 7 以外）
    - 守るクラスと e6 の file
  - 記録の形式を変える案は、決 4（と決 7 の欄）だけ。
- **試験の段階**（5 章）：
  - 段 1：合成の世界（Fake のモデル、手元の SQLite、手元の採点）。$0 で、既定の集合に入れられる。統合の条件の試験は、ほぼすべてここ。
  - 段 2：simulation の印。決 6 の確かめ。
  - 段 3：sandbox の印。別の採点用の Sandbox。$0 だが E-1/E-2 の環境が要る。
  - 段 4：本物のモデル。Phase 2 の後（Phase 3A）。

## 1. Runner の流れ

### 1.1 部品【提案】

| 部品 | 置き場 | 役目 | 使う口 |
|---|---|---|---|
| Controller | `agent_core/evaluation/controller.py` | 実験の始めと終わり、試行の列、ホームの切り替え、分析と判断 | `EvaluationStorePort`、`HomeChainPort`、`ExperimentHomePort`、`runtime.experiment_budget`、`stats.engine`、`stats.cost_quality` |
| Runner | `agent_core/evaluation/runner.py` | 1 つの試行：Run の準備、Agent の実行、精算、`TrialRecord` | `ExperimentHomePort.apply_owner`、Agent のループ（runtime）、台帳の読み取り |
| Grader | `agent_core/evaluation/grader.py`（口）。実体は adapter | 採点用の Sandbox での採点、`ScoreRecord` | `GraderPort.grade(GradingRequest)` |
| 組み立ての根 | `agent_core_eval/`（新しい top-level の package） | SQLite の adapter、鍵、catalog の読み込み、命令の入口 | adapter のすべて |

- 計画（`PHASE_2_IMPLEMENTATION_PLAN.md`）の「Runner、Grader、Controller を分ける」に合わせた。
- Agent の側（runtime、tool、safety、CLI）は、評価の記録の port を import できない【確認済み：import の契約 `evaluation-records-off-the-agent-path`】。だから評価の側は、Agent の側の外に置く（決 8）。

### 1.2 実験の開始【提案】

| 段 | すること | 呼ぶ既存の口【確認済み：名と引数】 |
|---|---|---|
| S1 | 鍵と隠しテストを、オーナーの置き場から受け取る | — |
| S2 | 凍結した dev の集合を読み、照らす。実験の課題の参照を得る | `TaskCatalog.load(root, DEV, version, owner_key=, hidden_tests=)` → `experiment_task_refs(loaded, key=, hidden_tests=)` |
| S3 | `ExperimentSpec` を作る。`analysis_plan_ref` は計画の文書の digest（決 3） | `ExperimentSpec`（`task_refs`、`config_hashes`、`repeats`、`seed`、`analysis_plan_ref`、`classification`、`budget`） |
| S4 | 課題を登録し、spec を凍結する | `EvaluationStorePort.register_task`、`freeze(spec)` |
| S5 | 実験の鎖の lock を取る。Runner の寿命の全体で持つ | `adapters.sqlite_home_chain.HomeChainStore`（2 つ目は `ChainBusyError`）【確認済み：`test_the_chain_has_one_runner`】 |
| S6 | 最初のホームを開く | `experiment_budget.start(chain, home, spec)` |
| S7 | 試行の列を作る（下の「順番」） | — |

- **順番**【提案】：
  - `repeat_index` を 1 つのブロックにする。
  - ブロックの中で、（課題、構成）の組を `random.Random(spec.seed)` で並べ替える。
  - `order_index` は列の通し番号。試行ごとの種は `sha256(spec.seed, task_ref, config_hash, repeat_index)` から決め、`TrialRecord.seed` に書く。
  - 同じ spec と種で、同じ列になる（再現性、D 16.1）。

### 1.3 試行ごとの流れ

| 段 | すること | 呼ぶ既存の口 | 失敗の時 |
|---|---|---|---|
| T0 | ホームの切り替えの判断。残りの容量（イベント、バイト）が `trial_event_cap` と見込みに余裕を足した量より小さいか、容量が LIMITED なら切り替える（契約 7.3、決 1） | `CapacityGate.admit(NewWork.RUN, extra_events=)`。切り替えは `close` → `open_successor`。引き継いだ保留は `resolve` | `max_homes` に達したら実験を止める（試行の記録は作らない） |
| T1 | **sync_stops**：鎖のすべてのホームを渡す | `sync_stops(chain, homes, spec)` → `True` なら始めない | 実験は止まる。再開はオーナーの `resume` だけ（#11） |
| T2 | **admit_trial** | `admit_trial(chain, home, spec)` → `Admission` | `ExperimentBudgetError`（`scopes` に止まった範囲）。試行の記録は作らない |
| T3 | **予約**：試行の Run の grant と上限を、オーナーの op で入れる | `trial_ops(spec, run_id)`（`SetBudgetCap`・`SetCounterCap` の RUN の範囲）と Run の grant を `home.apply_owner(...)` で | LIMITED なら拒まれる（決 1）。T0 に戻る |
| T4 | **実行**：新しい Run で Agent を動かす。Fake のモデル、同じ安全の仕組み、同じ Sandbox。イベントの数の上限（決 9） | Agent のループ（runtime）。Agent は評価の記録に触れない | Agent の側の結果（`FAIL`・`TIMEOUT`・`BUDGET_EXCEEDED`）か、評価の側の原因（`INVALID_ENV` と `invalid_reason`） |
| T5 | **報告・精算**：台帳から確定と保留を読み、`TrialRecord` を書く。保留は後で照合し、`CostReconciliation` を追記する | 台帳の `reservation`・`ledger_entries`、`append_trial`、`append_reconciliation` | 置き場の拒否（上限を超える費用、同じ枠の 2 つ目など）は Runner の誤り。実験を止めて調べる |
| T6 | **点数**：Run が終わり反映が済んだ作業ツリーを、別の採点用の Sandbox で採点する（決 5） | `GraderPort.grade(GradingRequest)` → `append_score` | 採点できない時は `NOT_GRADABLE`。`GRADER_CRASH`・`GRADING_IMPOSSIBLE` は評価の側の原因 |
| T7 | **cost_at_success・打ち切りの理由**：試行の記録と点数から `TrialCost` を作る（決 2） | `stats.cost_quality.TrialCost(cost_micro, succeeded, censoring)` | 保留が残る試行は、照合の後に作る（#16 と同じ待ち） |
| T8 | **やり直し**：無効な試行（`INVALID_ENV`）を、`max_retries` まで同じ枠でやり直す | `TrialRecord.retry_of`。置き場が 1 回だけ、上限まで、を拒む【確認済み】 | 上限なら、その枠は無効のまま |

- `cost_at_success` について【提案】：
  - Phase 2 の採点は Run の終わりの後に 1 回だけなので、成功した時点の累積の費用は、その試行の確定の費用（照合の後）と同じ。
  - 品質の水準の途中の判定は無い。

### 1.4 実験の終わり：分析と判断

| 段 | すること | 呼ぶ既存の口 | 置き場が守る規則【確認済み】 |
|---|---|---|---|
| E1 | 引き継いだ保留をすべて照合する | `resolve`、`check_chain(...)` → `completable` | 保留が残る間は分析を書けない |
| E2 | 計画の文書を読み、digest を `spec.analysis_plan_ref` と照らす（決 3） | — | — |
| E3 | **分析**：置き場の試行と点数から、課題ごとの対（`TaskPair`）を作り、登録の計画で分析する | `stats.engine.analyse(tasks, plan)`（`registered=True`） | `results_head` は直前の head。spec、指標、方法、数、対の課題の数、保留 0 |
| E4 | `AnalysisResult` を書く | `append_analysis` | 置き場が変わった後でなければ 2 つ目は拒む（U11） |
| E5 | **判断**：登録と計画で判断する。帯の規則（決 6） | `stats.engine.decide(registration, data, plan, safety_violations=)` | `analysis_ref` は分析の entry の hash。最新の分析だけ。ADOPT は `ci_low_ppm > 0` かつ `n_tasks > 0`。Safety Gate |
| E6 | `Decision` を書く。実験を完了にする | `append_decision` | 判断は 1 回だけ |

- 判断の前に試行・精算・点数が足されたら、E3 からやり直す（#25）。

### 1.5 異常終了と再開【提案】

- 契約 7.5 の表のとおり。
- 加えて、Runner は再開の時に置き場の試行の枠（task、config、repeat、`retry_of`）を読み、済んだ枠を飛ばす。置き場は同じ枠の元の試行の 2 つ目を拒む【確認済み】。
- 試行の途中で止まった Run は、Phase 1 の復旧（OUTCOME_UNKNOWN、保留を保つ）の後、規則で分類する。結果不明の費用は 0 にしない（契約 2.4 の 4）。
- **U18 で作った**【決定：設計担当、Q11 の中 1】：
  - 実行の後の例外は、その場で `RUNNER_FAILURE`、Grader の拒みは `GRADER_CRASH` として、台帳の費用で記録してから上げる。
  - 記録が書けなかった試行（`append_trial` の失敗など）は、再開の初めに、実験の grant を持ち記録の無い Run として見つけ、最初の済んでいない枠の止まった試行として記録してから、新しい Run でやり直す。2 つ以上あれば止まる（`UNRECORDED_RUNS`）。
  - 決 (C)：実験の始めと各 `run` の初めに、Controller と executor が記録しうる無効の理由を spec が許すかを確かめる。許さなければ始めない（費用を使う前）。
  - 詳しくは `U18_Q11_P124_FIXES.md` 2 章。

## 2. 統合の条件ごとの段と試験

- 「段」は 1 章の段の名。
- 「試験の形」は WP2-12 で作る試験の案【提案】。
- **太字**の 8 項目は、U07 の「WP2-12 で作る試験」。
- 試験は、ことわりの無い限り段 1（合成の世界、5 章）で作る。

| # | 条件（短く） | 守る段 | 試験の形 |
|---|---|---|---|
| 1 | Run の grant が先端のホームの EXPERIMENT の範囲 | T3 | Runner が作った grant の `experiment_id` と範囲が、先端のホームのものであることを台帳から読む。ホームを切り替えた後の試行でも |
| 2 | 試行は必ず `admit_trial` を通る。ほかの道が無い | T2・T3 | import の契約（`trial_ops` と Run の grant を作る口は `agent_core.evaluation` だけが呼ぶ）と、`admit_trial` が拒むと Run の op が 1 つも書かれない試験 |
| 3 | 実験ごとの lock を Runner の寿命で持つ | S5 | 2 つ目の Runner が同じ実験で `ChainBusyError`。1 つ目が終わるまで |
| 4 | 閉じたホームへの割り当てを拒む | T0・T2 | 部品の試験で足りる（U01）。Runner の試験では、閉じた後の試行が新しいホームで始まることだけ |
| 5 | 結果不明の Attempt を元のホームで照合してから `resolve`。照合の前に完了にしない | T0・E1 | 合成の世界で結果不明を作り、照合の前は `completable = False`、分析が拒まれること |
| 6 | 鎖と台帳の不一致で拒む | T2 | 部品の試験で足りる。Runner は `ExperimentBudgetError` で止まり、試行の記録を作らないこと |
| 7 | XTU が 0 の試行も、作業単位とイベントの上限で止まる | T2・T4 | 部品の試験で足りる。Runner の試験では XTU 0 の Fake で、上限で止まること |
| **8** | イベントの数の強制 | T4（決 9） | 台本の Fake がイベントを出し続け、`trial_event_cap` で `BUDGET_EXCEEDED`、`limits_hit = (BUDGET, EVENTS)` になること（打ち切りの理由は `OTHER`。U15b）。上限を超えたイベントの数が、1 Step の上限の内であること |
| **9** | ホームのイベント・バイト・起動の時間の上限で切り替える | T0（決 1） | ホームの上限を小さくした合成の世界で、試行と試行の間でだけ切り替わり、保留と確定が引き継がれ、実験の上限が増えないこと |
| **10** | 試行の前に `sync_stops`。`True` なら始めない。呼び忘れが閉じた側 | T1 | 前のホームに止めを入れ、次の試行が始まらないこと。受入の試験：`sync_stops` を飛ばした Runner の変種（試験の中だけの差し替え）では `admit_trial` が `LEDGER_BLOCKED` で拒むこと |
| 11 | 再開はオーナーの `SetBudgetStop(stopped=False)` だけ | T1 | Runner の口に止めを解く道が無いこと（`resume` を呼ばない。import の検査）。止まった実験の続きはオーナーの再開の後だけ |
| **12** | 試行ごとの `cost_at_success` と `TrialCost` | T7 | Runner の記録だけから `TrialCost` の列を作り、`success_curve` が手計算と合うこと |
| **13** | 打ち切りの理由の出どころ | T7（決 2） | 終わり方の表（`BUDGET_EXCEEDED` と `limits_hit` の組）ごとに、理由が決まること。`OTHER` の試行は 12.2 の値に入らないこと |
| 14 | 照合の許容誤差は PROVISIONAL | T5 | 部品の試験で足りる。オーナーの承認は WP2-08 の受入の時【決定：U04 の判断 5】 |
| 15 | `results_head` と `analysis_ref` の定義 | E3〜E6 | Runner が書いた分析の `results_head` が直前の head、判断の `analysis_ref` が分析の entry の hash であること |
| 16 | 保留が残る間は分析を書かない | E1 | 部品の試験で足りる。Runner は保留が残ると E3 に進まないこと |
| 17 | `n_tasks` は対の作れる課題の数 | E3 | 対の作れない課題を含む合成の世界で、Runner の集計が置き場の数と同じこと |
| **18** | 登録でない出力を置き場に書く道が無い | E3・E4（決 7） | `registered=False` の計画を Runner に渡すと分析の前に拒むこと。外の検査で、置き場の分析を計画の文書から計算し直して一致すること |
| **19** | `analysis_plan_ref` を `Registration`・`AnalysisPlan` に結ぶ | S3・E2（決 3） | 計画の文書を 1 字変えると digest が spec と合わず、分析も判断もしないこと |
| **20** | 採点は照らした隠しテストと同じ中身で、記録に中身が出ない | T6（決 5） | 置き場の中身を差し替えると採点の前に拒むこと。置き場・Journal・log のすべての bytes に中身の部分の文字列が無いこと（合成の秘密の印で探す） |
| 21 | 分析の種を計画の digest に結ぶ | S3・E2（決 3） | 種だけを変えた計画の文書では digest が合わないこと |
| 22 | 境目の近くのモンテカルロの誤差 | E5（決 6） | 17〜29 クラスタで、0 が帯の中の場面で `INCONCLUSIVE` になり、理由に帯の印が出ること（段 1）。偽陽性・検出力の確かめは段 2 |
| 23 | 負の下限の記録の形 | E4（決 4） | 差が負の場面で分析が書けて、REJECT か INCONCLUSIVE の判断が書けること。ADOPT は今の規則のまま拒むこと |
| 24 | LIMITED の扱い | T0・T3（決 1） | 容量を LIMITED にした合成の世界で：試行の記録が作られない。Run の op が `apply_owner` で拒まれる。ホームの切り替えか停止になる。止めだけの op は通る |
| 25 | 判断は分析が最新の時だけ | E5・E6 | 分析の後に照合を足すと判断が拒まれ、Runner が分析をやり直すこと |

- **全体の試験**【提案】：
  - 再現性：同じ spec と種で、置き場の entry の列が同じ hash になる。
  - 分類の規則：契約 2.4 の 1〜6 を、終わり方ごとの表で試す。
  - Agent の障害を `INVALID_ENV` にしない。違反のある試行は安全の集計に残る。結果不明の費用を 0 にしない。

## 3. 決めることの一覧

> **設計担当の決定（2026-12-08、U14 の指示）**：決 1・2・3・5・8・9 は推奨どおり【決定】。決 4（`AnalysisResult` v2）と決 6（帯の規則、事前登録の改訂）は、オーナーの承認が要るので設計担当からケンに出す。承認までは作らない。決 7 の外の検査の道具は作ってよい（v2 の欄は決 4 の後）。詳しくは 7 章。

### 決 1 LIMITED の時の Runner の扱い（P120 #9、#24）

今【確認済み】：
- 容量の制限で新しい仕事を拒むのは、CLI の `Session._owner_ops` だけ（`is_new_work` で判定）。
- `JournalExperimentHome.apply_owner` は、渡された op をそのまま署名して書く。
- だから Runner が `apply_owner` で Run の grant と上限を入れると、制限を通らない。

| 案 | 中身 | 良い点 | 悪い点 |
|---|---|---|---|
| A | Runner だけが、T3 の前に `CapacityGate.admit` を呼ぶ | file の変更が小さい | 守るのが Runner の道だけ。ほかの owner の道（再開など）は守られない |
| B | `is_new_work`・`STOP_ALONE` を core（`runtime/capacity.py` か `types/capacity.py`）に移す。`JournalExperimentHome` が容量の gate を受け取り、CLI と同じ規則で拒む。CLI は移した関数を使う | owner の道がどれも同じ規則になる | adapter と CLI を変える |
| C | LIMITED を試行の結果（`INVALID_ENV`、`RUNNER_FAILURE`）にする | — | 試行と費用の記録が増え、無効な試行の数が環境で変わる。採らない |

- **推奨：B と A の両方**。
  - B で、どの道でも新しい仕事が拒まれる。
  - A で、Runner は拒まれる前に分かり、ホームを切り替えるか（`max_homes` の内）、実験を止めて理由を出す（T0）。
  - LIMITED は試行の結果にしない。止めだけの op は、今と同じくどの水準でも通す。
- 記録の形式：変えない。

### 決 2 打ち切りの理由を決める欄（#13）

`stats.cost_quality.Censoring` は `BUDGET_CAP`（予算の上限だけで止まった）と `OTHER`。今は Runner の記録に理由の欄が無い【確認済み】。

| 案 | 中身 | 記録の形式 |
|---|---|---|
| A | 今の欄から規則で決める。`task_outcome = BUDGET_EXCEEDED` かつ `limits_hit = (BUDGET,)` の時だけ `BUDGET_CAP`、ほかは `OTHER`。イベント・Step・時間の上限は費用の打ち切りではないので `OTHER` | 変えない |
| B | `TrialRecord` に `censoring` の欄を足す | 変える（`TrialRecord` の版） |
| C | 置き場に試行の費用の記録の種類（`cost_at_success` と理由）を足す | 変える（新しい種類） |

- **推奨：A**。
  - 規則は分類の規則（`ClassificationRules`）の版に入れる。版の hash は `spec_hash` に入るので、固定の後に変えられない（契約 2.4）。
  - `limits_hit` に `BUDGET` とほかが一緒にある試行は `OTHER`（閉じた側。12.2 の値が楽観にならない）。
  - 決まるまで 12.2 の値を感度の分析にも使わない【決定：U04 の判断 5】ことは、そのまま。

### 決 3 `analysis_plan_ref` を計画の digest に結ぶ形（#19・21）

今は不透明な digest で、`Registration`・`AnalysisPlan` に結んでいない【確認済み：U05 6 章の 2、試験の世界では `digest("plan")`】。

| 案 | 中身 | 記録の形式 |
|---|---|---|
| A | 計画の文書 `AnalysisPlanDoc` を決める。中身は 2 つ。`analysis_plan_ref` はその正規の JSON の digest（決まった domain の前置き付き）。Runner は S3 で作り、E2 で計算し直して照らす。文書はオーナーの置き場（spec と同じ所）に置く | 変えない |
| A' | A と同じ。ただし文書を Results Store の新しい種類として凍結の時に書き、置き場が digest を照らす | 変える（新しい種類） |
| B | 計画の欄を `ExperimentSpec` に入れる（`spec_hash` が覆う） | 変える（`ExperimentSpec`） |

`AnalysisPlanDoc` の中身：
- `AnalysisPlan` のすべての欄：`seed`、`iterations`、`level`、`weighting`、`min_clusters_for_t`、`sensitivity`、`sign_flip_patterns`、`registered`。
- `Registration` のすべての欄：`rule`、`maintained`（名、`delta_ni`、`allow_degraded_within_margin`）、`primary`、`delta_imp_*`、`evidence_*`、`rule_b`、`alpha_one_sided`。決 6 の帯の幅もここに入れる。

- **推奨：A**。
  - 記録の形式を変えずに、種・閾値・重みが spec に結ばれる。
  - 置き場が自分で照らす必要は、決 7 の外の検査で補う。
  - `registered=True` の計画は、30 クラスタと 9,999 を今の code が固定している【確認済み】。文書の値が違えば、`AnalysisPlan` を作る時に拒まれる。

### 決 4 負の下限の記録の形（P120 #4、#23）

今の `Ppm` は 0〜10⁶ なので、差の区間の下限や推定が負の分析は `AnalysisResult` に書けない【確認済み：`types/evaluation.py` の `Ppm`】。差は −1〜1。

| 案 | 中身 | 記録の形式 |
|---|---|---|
| A | `estimate_ppm`・`ci_low_ppm`・`ci_high_ppm` を符号付き（−10⁶〜10⁶）の型にする | 変える（`AnalysisResult` v2）。今の記録は新しい範囲の部分集合なので読める |
| B | 0 に切り詰め、別の欄で符号を書く | 変える（欄を足す）。読み違えやすい |
| C | 変えない。負の分析は書かない | 変えない。REJECT・INCONCLUSIVE の判断が書けない場面が残る（判断は書いた分析を名指すため） |

- **推奨：A**。
  - ADOPT の規則（`ci_low_ppm > 0` かつ `n_tasks > 0`）はそのまま【確認済み：U11】。
  - 外部の記録の形式を変えるので、作業の決まりにより、実装の前に設計担当とオーナーの承認が要る。
  - 決 7 の欄を足すなら、同じ v2 に入れる。

### 決 5 採点の時の隠しテストの digest の照合（P120 #12、#20）

今は、隠しテストの中身を `TaskCatalog.load`・`verify` で照らす【確認済み】。空の中身は拒む（U11）。採点の口 `GradingRequest` は参照だけを持つ。

| 案 | 中身 |
|---|---|
| A | Grader の adapter が、採点の Sandbox に入れる直前に、入れるのと同じ bytes で `hidden_tests_digest(content)` を計算し、凍結の manifest の `hidden_tests_ref` と照らす。違えば `NOT_GRADABLE`（`GRADING_IMPOSSIBLE`）にして実験を止める。`ScoreRecord.evidence_ref` は、`hidden_tests_ref` を含む採点の証拠の digest |
| B | 実験の開始（S2）で 1 回だけ照らし、同じ bytes を手元に持って Grader に渡す |
| C | 隠しテストを採点の image に焼き、image の digest を記録する |

- **推奨：A**。
  - 照らした bytes と使う bytes の間に、もう一度読む隙間が無い。
  - B は S2 と T6 の間に置き場から読み直すと差し替えに弱い。
  - C は Phase 3A の採点の image の設計で考える。
- 記録の形式：変えない。中身はどの記録にも書かない。

### 決 6 境目の近くのモンテカルロの誤差（P120 #3、#22）

今【確認済み：`cluster_sign_flip_interval`】：
- 16 クラスタまでは、すべての符号の型で正確に計算する（誤差なし）。
- 30 クラスタからは cluster t で決まる（誤差なし）。
- 17〜29 クラスタだけ、9,999 個の無作為の型で、区間の端にモンテカルロの誤差がある。種で結論が変わりうる。

| 案 | 中身 | 事前登録 |
|---|---|---|
| A | 種を決 3 で固定するだけ。結論は再現するが、境目では種の選び方に頼る | 変えない |
| B | A に加えて帯の規則を置く。17〜29 クラスタで、0 以下の比の割合と片側の α の差が k 個のモンテカルロの標準誤差（√(α(1−α)/M)）の内なら、`INCONCLUSIVE` にし、理由に印を書く | 帯の幅 k を足す（改訂） |
| C | 17〜29 クラスタで型の数を増やすか、正確な計算の範囲を広げる | 9,999 と 16 を変える（改訂と再検証） |

- **推奨：B**（k = 3 を案とする）。
  - 閉じた側に倒れる（ADOPT が減るだけ）ので、偽陽性は増えない。検出力の低下を段 2 の模擬で測る。
  - 帯の規則は `stats.engine.decide` の中に置く。模擬の試験が同じ道を通るため。
  - `WP2-07_PREREGISTRATION.md` の改訂と、オーナーの承認が要る。

### 決 7 置き場が「登録の計画で作った分析か」を確かめる方法（U06b、#18）

今：記録に回数と印の欄が無いので、置き場は確かめられない【確認済み：U06b】。Runner の道で守ることは決まっている【決定：U07 8.1 の 4】。

| 案 | 中身 | 記録の形式 |
|---|---|---|
| A | `AnalysisResult` に `analysis_plan_ref` の欄を足し、置き場が spec の値と照らす | 変える |
| B | 置き場が自分で計画の文書を読み、分析を計算し直して比べる | 置き場が Statistics Engine に頼る。重い |
| C | Runner の道だけで守る。分析を作る口を 1 つにし、`registered=False` を拒む。import の契約で、ほかの道から `append_analysis` を呼ばせない | 変えない |

- **推奨：C、と外の検査**：
  - 外の検査は、置き場と決 3 の計画の文書から、分析を計算し直して一致を見る。`tools/` の検査の命令と試験として作る。
  - 決 4 で `AnalysisResult` を v2 にするなら、同じ版で A の欄を足す。
- 種は決 3 で固定するので、計算し直しは決定的に一致する【推測：sign-flip と bootstrap は同じ種で同じ値になる。U05 の再現性の試験から】。

### 決 8 Runner の置き場と入口（import の契約）

今【確認済み】：
- 計画は「CLI に評価の命令を加える（承認）」としている。
- しかし import の契約で、`agent_core_cli` は `ports.evaluation` と `adapters.sqlite_results` を import できない。CLI は Agent の側にあるため。

| 案 | 中身 |
|---|---|
| A | `agent_core.evaluation`（純粋。port と runtime と stats だけ）と、新しい top-level の `agent_core_eval`（組み立ての根、評価の命令の入口）を作る。import の契約を足す：Agent の側は両方を import しない。`agent_core.evaluation` は adapter を import しない |
| B | `agent_core_cli` に評価の submodule を足し、契約に例外を作る |

- **推奨：A**。今の契約を弱めない。【決定：推奨どおり】
- 層の契約では、`agent_core.evaluation` を runtime の上の層に置く。
- **計画の直し**【決定】：`PHASE_2_IMPLEMENTATION_PLAN.md` の WP2-12 の「既存コードへの影響：CLI に評価の命令を加える（承認）」と「変更予定のファイル：`src/agent_core_cli/`」は、「新しい `agent_core_eval` の入口に評価の命令を置く（承認）。`agent_core_cli` は変えない」と読み替える。import の契約 `evaluation-records-off-the-agent-path` が CLI（Agent の側）からの評価の port の import を禁じているため。計画の文書そのものの直しは、WP2-12 の実装の時に、この節を指す 1 行で行う【提案】。
- 命令の追加の承認（計画の「必要な承認」）は、`agent_core_eval` の入口について取る。

### 決 9 イベントの数の強制（#8）

今：試行のイベントの上限は、台帳の WORK_UNITS の数え方（`trial_ops` の `SetCounterCap`）でしか入っていない。イベントの数の counter は無い【確認済み：`CounterKind`】。

| 案 | 中身 | 記録の形式 |
|---|---|---|
| A | Agent のループが、各 Step の前に、その Run の Journal のイベントの数を `trial_event_cap` と比べ、超えそうなら `BUDGET_EXCEEDED`（`limits_hit = (BUDGET, EVENTS)`）で終える。`LimitKind.EVENTS` は今ある | 変えない（runtime の変更） |
| B | 台帳に EVENTS の counter を足し、イベントの追記ごとに数える | 変える（台帳。Phase 1 の部品） |

- **推奨：A**。
  - 検査は Step と Step の間なので、超える量は 1 Step のイベントの数の内になる。その数の上限が今の runtime にあるかは確かめていない【推測】（6 章）。無ければ、1 Step のイベントの上限を決 9 と一緒に決める。

## 4. 既存の file を変える所と、外部の契約への影響【提案】

| 場所 | 変える所 | 決 | 外部の契約・記録の形式 |
|---|---|---|---|
| `src/agent_core/evaluation/`（新） | Controller、Runner、Grader の口、`AnalysisPlanDoc` | 決 3・8 | 新しい |
| `src/agent_core_eval/`（新） | 組み立ての根、評価の命令の入口 | 決 8 | 命令の追加はオーナーの承認 |
| `pyproject.toml`（import の契約） | 新しい package の層と、禁止の契約を足す | 決 8 | 契約を足すだけ。弱めない |
| `runtime/capacity.py` か `types/capacity.py`、`agent_core_cli/environment.py`、`adapters/experiment_home.py` | `is_new_work` を core に移す。`apply_owner` で容量の gate | 決 1 | 変えない |
| `runtime/agent_loop.py` | イベントの数の上限の検査 | 決 9 | 変えない |
| `stats/engine.py` | `decide` に帯の規則（17〜29 クラスタ） | 決 6 | 変えない。事前登録の改訂 |
| `types/evaluation.py`、`adapters/sqlite_results.py` | `AnalysisResult` v2（符号付き。決 7 の欄も） | 決 4・7 | **変える**。承認が要る |
| 分類の規則（`ClassificationRules` の版） | 打ち切りの理由の規則 | 決 2 | 変えない（新しい版） |
| `tools/`（新しい検査） | 分析を計算し直す外の検査 | 決 7 | 変えない |
| `docs/design/phase-2/WP2-07_PREREGISTRATION.md` | 帯の幅 | 決 6 | オーナーの承認 |

**変えずに済む所**【確認済み：1 章の口で足りる】：
- `runtime/experiment_budget.py`：`start`、`admit_trial`、`trial_ops`、`close`、`open_successor`、`resolve`、`sync_stops`、`resume`、`check_chain`。
- `adapters/sqlite_ledger.py`、`types/ledger.py`。
- `catalog/__init__.py`、`adapters/task_catalog_files.py`。
- `stats/cost_quality.py`。
- `cost/reconciliation.py`。
- Results Store の規則：決 4・7 の型を除く。
- 守るクラス、c6_foundation、tests/support の e6 の 7 file：どの案も触らない。

## 5. 試験の段階

| 段 | 中身 | 費用・環境 | 入る試験 |
|---|---|---|---|
| 段 0（今） | 部品の試験（U07 の 3 章の「守る今の試験」） | $0、既定の集合 | — |
| 段 1 | 合成の世界：Fake のモデル（台本と決まった規則、種を記録）、手元の SQLite のホーム・台帳・置き場、手元の Grader の fake（Sandbox なし）、合成の隠しテスト | $0、既定の集合。root も Docker も要らない | 2 章の 1〜25 の試験のほぼすべて。再現性、分類の規則、決 1・2・3・5・7・9 の試験 |
| 段 2 | simulation の印：帯の規則（決 6）の偽陽性・被覆率・検出力。Runner を通した終わりから終わりの模擬 | $0、分けた印（分の単位） | #22、決 6 |
| 段 3 | sandbox の印：別の採点用の Sandbox、隠しテストを採点の側にだけ入れる、Agent の Sandbox に入らないこと | $0。E-1/E-2 の環境（Docker、P1/P2 の利用者、root）が要る。この作業の決まりでは走らせない | #20 の Sandbox の部分、契約 5 章 |
| 段 4 | 本物のモデル：実 API、本物の価格表、BillingScheme と D.V14、validation の外の課題の元（`TaskSource`）、`rubric_ai` | 有料。Phase 2 の後（Phase 3A） | 性能の主張。Phase 2 の結果は性能の向上として報告しない（契約 4.3） |

- 段 1 で Agent Core の効果は測らない。測るのは、評価の仕組みが正しく動くことだけ（契約 4.3）。
- 段 3 と段 4 の前の条件（D20）はそのまま：連鎖の全体の巻き戻しと、別の連鎖の作成に対する独立の証人（U07 の 3 章の下）。

## 6. 確かめていないこと

- 【推測】決 7 の計算し直しが、浮動小数点まで一致すること。同じ種と同じ順の入力なら一致するはずだが、Runner の対の作り方の順を決めて試験で確かめる。
- 【推測】決 9 の超える量の上限：1 Step のイベントの数の上限の値は、実装の時に runtime から確かめる。
- 【未確認】validation の外の課題の元（`TaskSource`）からの実行と、集計だけの返却。計画の範囲にあるが、この文書では扱っていない（Phase 2 は dev だけで作る）。
- 【未確認】Baseline A・B の構成（WP2-13）が Runner に求めること。

## 7. 設計担当の決定（2026-12-08）

| # | 決定 | 次の作業 |
|---|---|---|
| 決 1 | 推奨どおり | U15（Runner の段 1）で、新しい仕事の判定を core に移し、`apply_owner` で拒む |
| 決 2 | 推奨どおり | U15 で、終わり方から打ち切りの理由を決める規則を作る |
| 決 3 | 推奨どおり。計画の文書の置き場はオーナーの作業の一覧に足す | U07 の 6 章の 10 に足した（U14） |
| 決 4 | **オーナーが 2026-12-08 に承認した**（「両方おすすめで進めて」、設計担当の伝言による。記録の形式 v2：`U25_RECORD_V2_DESIGN.md`、U28a で作った）。それまでは「オーナーの承認待ち（設計担当からケンに出す）。承認までは作らない」。**決 4 の後の項目**（U18 で見つけた。U19 で記録）：クラスタが少ない（C ≤ 5、区間 (−∞, ∞)）分析が記録できるようになると、今の判断の対応では非劣性の失敗の REJECT になる。事前登録 2.1 は「何も決めない」なので、決 4 の時に INCONCLUSIVE にし、試験を作る | — |
| 決 5 | 推奨どおり | U15 で、Grader の口と合成の世界の照合 |
| 決 6 | **オーナーが 2026-12-08 に承認した**（同じ伝言。17〜29 クラスタの帯、k = 3 の標準誤差で INCONCLUSIVE。事前登録の改訂）。それまでは「オーナーの承認待ち。承認までは作らない」。**U28b で作った**：`stats.engine.decide` の帯（帯の中の比べは満たさず `MC_BAND:<指標>`。帯だけなら INCONCLUSIVE、明らかな非劣性の失敗は REJECT のまま）、計画の文書の帯の幅（形式 v3。決 3 の「帯の幅もここに入れる」）、事前登録の改訂 1（`WP2-07_PREREGISTRATION.md` 6 章）。`docs/reviews/U28B_MC_BAND_AND_RERUNS.md` | U28b（事前登録の改訂と `stats.engine.decide` の帯） |
| 決 7 | 外の検査の道具は作ってよい。v2 の欄は決 4 の後。**決 4 と一緒に承認され、U28a で `AnalysisResultV2.analysis_plan_ref` を足した**（置き場が spec と照らす） | U15、U28a |
| 決 8 | 推奨どおり。計画の食い違いは、この文書に計画の直しとして書く | 決 8 の節に書いた |
| 決 9 | 推奨どおり。上限の意味は「この数に達したら次の操作の前に止める。超える量は、1 回の操作が書くイベントの数の最大（と終わりのイベント）まで」（例：今の値は承認なしの tool の操作で 14）【決定：設計担当、U17 の後。U15b の後の「最大 13」から規則の形に直した】。U19 で、承認の後の再開の道にも同じ確かめを足した（P124 #2。それまでは再開で 18 超えた）。U24 で、この最大を `controller.MAX_OPERATION_EVENTS` = 14 として持ち、閉じる分の余り（`CLOSE_RESERVE_EVENTS` = 32）の不等式に使う（P125 LOW 3）。記録は `limits_hit = (BUDGET, EVENTS)`、打ち切りの理由は `OTHER`（Kaplan–Meier の予算の打ち切りに数えない）【決定：設計担当、U15a の知らせへの答え】。`TrialRecord` の検査が `BUDGET_EXCEEDED` に BUDGET の印を要するため、上の「`(EVENTS,)`」の文は U15b で直した | U15b（`LoopLimits.max_run_events`） |

