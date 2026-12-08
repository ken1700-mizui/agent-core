# U15b WP2-12 Benchmark Runner の段 1 の続き（分析と判断、ホームの切り替え、イベントの上限、外の検査）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U15a の後の `2c73119`。
> - 出どころ：
>   - U13 の設計と設計担当の決定。
>   - U15a の 2 つの知らせへの設計担当の答え（証拠の `U15B_INSTRUCTION.md`）：
>     - `AnalysisPlanDoc` に baseline・候補の構成を足すこと。
>     - 決 9 の記録を `(BUDGET, EVENTS)`・`OTHER` にすること。
>     - `runner_world.py` に足す形で加えること。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| 項目 | 作ったもの | 外部の契約・記録の形式 |
|---|---|---|
| E1〜E6 | `Controller.analyse`、`Controller.decide`。計算は新しい `agent_core/evaluation/analysis.py`（`task_pairs`、`analysis_record`、`verdict_of_decision`） | 変えない |
| 計画の構成 | `AnalysisPlanDoc` に `baseline_config`・`candidate_config`。`check_plan` が spec の 2 つの構成と照らす。digest に入るので、逆にした計画は照合で拒まれる | 変えない（`AnalysisPlanDoc` は記録ではない。U15a の版から欄が増えた） |
| ホームの切り替え（#9） | T0 で、新しい試行のイベントが P-2 の限りに届くか、作業単位（`events_per_home`）に試行 1 つ分の余りが無ければ、試行と試行の間で閉じて後継を開く（`open_home`）。保留は運び、元のホームで確定したら `resolve_carried` | 変えない |
| イベントの上限（#8、決 9） | `LoopLimits.max_run_events`（任意、既定 None）。Agent のループが各操作の前に、Run の Journal のイベントの数（最後の run_seq）を比べ、`LIMIT_EXCEEDED`（既存の値）で終える。理由の文字は `EVENT_LIMIT` | 変えない（終わりの記録の値は既存の `LIMIT_EXCEEDED`） |
| 外の検査（決 7） | `tools/check_analysis.py`：置き場の entry の順に、各分析の前の試行と計画の文書から、同じ code で計算し直して全欄を比べる。Results Store に読み取りの `entries()` を足した | 変えない |
| S2 | `agent_core_eval.compose.catalog_task_refs`：`TaskCatalog.load` と `experiment_task_refs` | 変えない |

- 決 4・決 6 に頼る所は作っていない。印を付けて残した（4 章）。
- 数（6 章）：
  - 試験：29 本（27 passed、2 xfailed）。
  - 変異：19 件。
  - 回帰：両 UID で 6726 passed、2 xfailed（6699 ＋ 27 ＋ 2）。

## 2. 分析と判断（E1〜E6）

| 段 | 中身【確認済み：code と試験】 |
|---|---|
| E1 | 運んだ保留を解き（`resolve_carried`）、保留を照合する（`reconcile_holds`）。運んだ保留が残れば `CARRIED_HOLDS_UNRESOLVED`、置き場に保留が残れば `HOLDS_UNSETTLED` で止まる。何も書かない |
| E2 | `check_plan`：digest、登録の計画、2 つの構成 |
| E3 | 段 1 で測るのは主な成功だけ。登録が別の指標を名指せば拒む。課題ごとの対（`TaskPair`）は、baseline と候補の両方に有効な試行がある課題だけ（置き場の「対の作れる課題」と同じ定義）。成功率は登録の主な成功（`rules.succeeded`）。クラスタと層は課題の `TaskSpec` から読む（置き場の読み取り `task` を足した）。対が 2 つ未満なら止まる |
| E4 | `results_head` は直前の head、記録の entry の hash を返す（U05 7 章、#15）。下限は切り捨て、上限は切り上げ、推定は四捨五入。記録の幅は分析より狭くならない |
| E5 | `stats.engine.decide` を、そのまま登録と計画で呼ぶ。判断の値（D 9 の 3 つのゲート）は下の表 |
| E6 | `append_decision`。分析が最新でなければ、置き場が「analyse again」で拒む（U11、#25） |

**判断の値**【提案：D 9 の表から】：

| stats の判断 | 記録の判断 | 理由の識別子 |
|---|---|---|
| 採用 | ADOPT | `improvement_shown` |
| 安全の違反、または維持する指標の非劣性が示されない（段階 1） | REJECT（D 9：Safety Gate・段階 1 は不採用） | `safety_violation`、`ni_not_met.success` ほか |
| 改善が示されないだけ | INCONCLUSIVE（D 1 の 6：分からないときは INCONCLUSIVE） | `improvement_not_shown` |

- 識別子は、記録の `Identifier`（小文字と `.`）の形にした。
- ~~すべての差が 0 の場合は区間が退化する。非劣性が示されず REJECT になる（engine の振る舞い）。~~
- **U18 で直した**【決定：設計担当、P124 #1】：すべての課題で差が 0 の場合（両方が全課題で失敗、全課題で成功、同じ課題で成功）は INCONCLUSIVE（理由に `no_difference` を足す）。非劣性の失敗の REJECT は、差が 0 でない時だけ。
  - わけ：事前登録（`WP2-07_PREREGISTRATION.md` 53 行の「分散が 0：安全側、何も決めない」）、D20（`WP2-07_STATISTICS.md` 162 行）、契約の 240 行、E 10.3 が INCONCLUSIVE と決めている。事前登録が正で、上の表（D 9 の表からの対応）はこれに合わせた。
  - 試験の SAME は INCONCLUSIVE にした（`test_u15b_runner.py`）。照らし合わせの一覧は `U18_Q11_P124_FIXES.md` 4 章。

## 3. ホームの切り替えと運んだ保留

- T0 の判断：
  - `new_work_level(trial_event_cap)` が LIMITED。新しい試行のイベントを足すと P-2 の限りに届く。
  - または、実験の作業単位の counter の余りが `trial_event_cap` より小さい。
- **U16 で直した（設計担当の決定）**：次の試行の分に加えて、閉じる操作の分の余り（`CLOSE_RESERVE_EVENTS`。U16 では 16、U24 から 32）が残っているうちに切り替え、限りに達する前に閉じる。閉じる操作は Journal のイベントを書かない（測った）。余りは、試行の上限を超える量（1 回の操作が書くイベントの数の最大と終わりのイベントまで。U17 で測った今の値は 14）と予備。U24（P125 LOW 3）：余りは「1 回の操作のイベントの最大 14 ＋ 試行が課題に書くイベント 1 ＋ 余裕 8 以上」を満たす値で、試験がこの不等式を守る。それでも閉じられない時は、今のまま `CAPACITY_LIMITED` で止まる。
- 切り替え：
  - `close` → `open_home(後継の id)` → `open_successor`。
  - closing の `invalid_trial_xtu` と `retry_xtu` は、そのホームの試行から：無効な試行の確定、有効なやり直しの確定。
  - 無効なやり直しは無効の側だけで数える。2 つは確定の合計の内訳で、`close` が和を確かめるため【提案】。
- 止まる場合（試行の記録は作らない）：
  - `open_home` が無い：`HOME_FULL` か `CAPACITY_LIMITED`。
  - `max_homes` に達した：`MAX_HOMES`。
  - 台帳が拒む：`NOT_SWITCHED:<理由>`。
- **P-2 の限りにすでに達したホームは閉じられない**【確認済み：試験】。
  - 閉じる時に上限を下げる（`SetBudgetCap`）。P-2 の規則（CLI と同じ。U15a で core に移した）では、これは新しい仕事なので、LIMITED では拒まれる。その時、Runner は `CAPACITY_LIMITED` で止まる。
  - 切り替えは、新しい試行の分で限りに届く前（予備を足した `admit` の水準）に行われる。だから、ふつうはこの形にならない。
  - CLI の規則を変えないため、この形は止まる側に倒した【提案】。直すなら、上限を下げる op を新しい仕事から外すことになる（P-2 の規則の変更）。
- 運んだ保留：
  - `resolve_carried` は、元のホームで確定した保留だけを先端で解く（`eb.resolve`）。確定していない保留は待つ。
  - 分析の前（E1）に呼ぶ。
  - 置き場の照合（`reconcile_holds`）は、試行の Journal の位置のホームの予約を読む。

## 4. 決 4・決 6 の印（オーナーの承認待ち）

| 決 | 今の振る舞い | 印 |
|---|---|---|
| 決 4（符号付きの `AnalysisResult` v2） | 推定か区間の端が負か無限大なら、分析を書かずに `ANALYSIS_NOT_RECORDABLE` で止まる（閉じた側）。候補が悪い実験は、判断まで行けない | `test_a_worse_candidate_is_not_recorded_until_decision_4`（今の振る舞い）と、`xfail(strict=True)` の `test_decision_4_a_worse_candidate_is_recorded_and_rejected`。v2 を作ったら通るので、strict の xfail は失敗になる。印を外して直す |
| 決 6（17〜29 クラスタの帯の規則） | `stats.engine.decide` をそのまま使う（帯なし） | `xfail(strict=True)` の `test_decision_6_the_registered_plan_names_the_monte_carlo_band`（計画の文書に帯の幅の欄が無い） |

- 外の検査（決 7）は、`AnalysisResult` に計画の欄が無い今、置き場の分析がどの計画で作られたかを示す道。v2 の欄（決 4 と一緒）は、承認の後。

## 5. イベントの上限（決 9）

- `LoopLimits.max_run_events`：任意で、既定は None。既存の `LoopLimits` の使い方は変わらない。CLI の `demo.LIMITS` も渡していない。
- 検査は各操作の前（`_guard`）。比べるのは `sm.state.run_seqs[run_id]`（その Run の Journal の最後の位置）。
- 終わりの記録は、既存の `TerminationReason.LIMIT_EXCEEDED`（記録の値を足さない）。`LoopOutcome.reason` は `EVENT_LIMIT`。
- 試行の記録【決定：設計担当】：`BUDGET_EXCEEDED`、`limits_hit = (BUDGET, EVENTS)`、打ち切りの理由は `OTHER`。U13 の文書の決 9 の文を直した。
- **上限の意味**【決定：設計担当、U15b の後。U17 の後に規則の形に直した】：「Run のイベントがこの数に達したら、次の操作の前に止める。超える量は、1 回の操作が書くイベントの数の最大（と終わりのイベント）まで」。例：今の値は承認なしの tool の操作で 14（U17 の実測）。下の 13 は、書く操作が承認待ちで二つに分かれる loop_world の台本で測った値。
- 超える量【実験】：書く操作と終わりの台本で、上限を 3、9、40、60 にすると、終わりの時のイベントは 7、21、53、…。この台本で測った超える量は 13 で、1 回の操作と終わりの記録の分の内。上限なしでは 82 で COMPLETED。（U24 の注：13 はこの台本での測った値で、上限の意味の「最大」ではない。最大は上の規則で、今の値は 14（U17。再開の道も U19 から 14 以内）。`controller.MAX_OPERATION_EVENTS` = 14 として持ち、試験が実測と照らす）
- 本物の Agent のループを試行の実行者につなぐ所（`TrialExecutorPort` の実装）は、まだ作っていない【未確認】。
  - U15a・U15b の実行者は、試験の世界の合成の gate。
  - つないだ時、実行者は `LoopOutcome.reason == "EVENT_LIMIT"` を `ended_by=BUDGET_EXCEEDED`、`limits=(BUDGET, EVENTS)` にする【提案】。

## 6. 試験・赤・変異・回帰

**試験**（`tests/unit/test_u15b_runner.py`）：

| U07 3 章 | 試験 |
|---|---|
| E 段の全体 | 改善の実験で ADOPT。対の 8 課題、区間 [333,333, 1,000,000] ppm。わずかな差は INCONCLUSIVE。差 0 は REJECT |
| 5 | ホームを切り替えた後の運んだ保留：元のホームで確定する前は分析が止まる。確定の後で解け、照合は 1 回、`check_chain` は完了にできる |
| 8 | 上限なしで COMPLETED。上限 3・9・40・60 で FAILED・`EVENT_LIMIT`。この台本では超える量は 13 以下（最大の規則は 5 章。今の値 14）。記録は `(BUDGET, EVENTS)` で `OTHER` |
| 9 | 3 試行ごとに切り替わり、2 つ目のホームの上限は `実験の上限 − 900`。`check_chain` は一致。提供者なしでは `HOME_FULL`。新しい試行の分で限りに届くホームは切り替わる。すでに限りのホームは閉じられず止まる |
| 15 | `results_head` と `analysis_ref` |
| 16 | 保留が残れば分析を書かない。照合の後に書く |
| 17 | 無効な試行しか無い課題は対にならない（`n_tasks` 7） |
| 18 | 登録でない計画での分析を拒む |
| 19・21 | baseline と候補を逆にした計画は digest が違い拒まれる。spec の 2 つでない構成の計画は、spec がその計画を名指していても拒まれる |
| 25 | 途中の分析の後に試行が足されると判断は拒まれ、分析し直すと判断できる |
| 決 7 | 外の検査が分析を計算し直して OK。別の水準で作った分析を MISMATCH にする。別の計画の文書では拒む（status 2）。命令として走る |
| S2 | 候補の集合（0.1.0）からは実験の課題を得られない（`CatalogNotFrozenError`） |

**赤**：凍結の木 `2c73119` に新しい試験と `runner_world.py` を入れると、両 UID で `ModuleNotFoundError: No module named 'check_analysis'`（集める時の誤り、rc 2）。

**変異**（`mut/muts_u15b.py`、19 件、`scripts/bg.sh` から）：両 UID で KILLED 19。

| 区分 | 件数 | 弱め方の例 |
|---|---|---|
| 分析 | 6 | 対でない課題を入れる、負の値を記録する、下限を切り上げる、非劣性の失敗を INCONCLUSIVE にする、採用しない、方法の名を engine のまま |
| Controller | 8 | E1 の 2 つの検査を外す、主な成功以外を通す、後の head を名指す、ちょうど試行 1 つ分の余りで切り替える、確定していない運んだ保留を解く、限りのホームを止めずに閉じる、切り替えない |
| 計画 | 1 | 構成を照らさない |
| ループ | 2 | イベントの上限を見ない、None の時も比べる |
| 外の検査 | 2 | 比べない、後の head を使う |

**回帰**（`5c6e3b6` の clone、既定の集合の全部）：両 UID で 6726 passed、141 deselected、2 xfailed、rc 0。`SigIgn` は `0000000001001000`。静的な検査はすべて rc 0。守るクラスは 11 SAME。守る file の差分は 0 行。

## 7. 取り込みの章

| 項目 | 中身【確認済み】 |
|---|---|
| tests/support | `runner_world.py`（U15a で足した file）に足す形で加えた：`tasks`・`hidden_of`、`spec` の `task_specs`、`plan_doc` の baseline・候補、`world` の `task_specs`・`switch_homes`・`repeats`、`Grader.task_specs`、`Capacity.trial_limited`、後継のホーム。既定の値は前と同じ（`TASKS`・`HIDDEN` は同じ中身）。`plan_doc` は、今は 2 つの構成を計画の文書に入れる（承認された欄の追加による）。ほかの tests/support の file・e6_*・判定器・wp15 の助けは変えていない |
| ほかの枝 | A `9689597`・`dev/pre-3a` `f5454f6` は、U15b が変えた file（`runtime/agent_loop.py`、`adapters/sqlite_results.py`、`ports/evaluation.py`、`tools/check_analysis.py`、`agent_core/evaluation`、`agent_core_eval`、`runner_world.py`）を `c15d399` の後に変えていない（`out/other_branches.txt`） |
| 計画の文書 | `PHASE_2_IMPLEMENTATION_PLAN.md` の WP2-12 に、U13 の決 8 の計画の直しを 1 行足した |

## 8. 確かめていないこと

- 【未確認】本物の Agent のループ（Fake のモデル）を試行の実行者にすること。
- 【未確認】採点用の Sandbox（段 3）。
- 【未確認】`MAX_HOMES` で止まる道。spec の検査（`required_homes ≤ max_homes`）があるので、合成の世界の作業単位（1 試行 1 つ）では届かない。
- 【提案】判断の値の対応（2 章）は D 9 の表から作った。設計担当が別の対応を決めるなら直す。
