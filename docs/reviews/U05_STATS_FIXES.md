# U05 統計と結果の置き場の直し（C02 T13-F1〜F6、C3-N1）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝 `dev/post-sg1`。凍結の木は U04 の後の `5e59c7c`（統計と結果の置き場の code は `c15d399` から変わっていない）。
> - 出どころ：C02 の `audit/reports/T13.md`・`C3.md`、`audit/evidence/T13`・`C3` の再現の script。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】は U01 と同じ。

## 1. 要約

- **T13-F1・C3-N1（採用してはいけない区間で採用する）**：`classify` の実用の水準（`PRACTICAL_CONFIRMED`・`PRACTICAL_ESTIMATE`・`EXISTS_ONLY`）は、どれも下限が 0 より大きいこと（`low > 0`）を求める。登録の改善の幅が 0 以下でも、L＝0 の区間や 0 より下の区間は改善にならない。
- **T13-F2（NaN で開いた側に倒れる）**：`TaskPair`・`log_ratio_pair`・`cost_time_comparison` は、NaN・無限大・bool を拒む。`classify` は、区間か幅に NaN があれば `INCONCLUSIVE`（`NI_FAILED`）。
- **T13-F6・C3-N1（登録の設定を検査しない）**：`Registration` は、負の改善の幅、`alpha_one_sided` が (0, 0.5) の外、維持する指標が空・重複・主指標を含まない、を拒む。`Maintained` は 0 以下か有限でない幅を拒む。`AnalysisPlan` は範囲の外の `iterations`・`level`・`min_clusters_for_t` を拒む。
- **T13-F3（1 つの試行に矛盾する複数の点数）**：試行ごとに点数は 1 つ。点数の `task_outcome`・`grading_status` は試行と同じでなければ拒む。
- **T13-F4（分析と判断が登録と保存した試行に結び付かない）**：
  - 分析は実験ごとに 1 つ。凍結した主指標で、登録した方法（`cluster_t`・`cluster_sign_flip`）で行い、今の置き場の上で計算したもの（有効・無効の試行の数、違反の数、置き場の head、課題の数が置き場以下、保留が残っていない）だけを受け入れる。
  - 判断は実験ごとに 1 つで、保存した分析を、その記録の hash（置き場の entry の hash）で指す。ADOPT（`safety_gate_passed=True`）は、保存した試行に違反が 1 つでもあれば拒む。判断の後は新しい試行を受け入れない。
- **T13-F5（同じ run を複数の試行に記録できる）**：run_id と journal の位置（home・seq・head）は、置き場の中で 1 つの試行だけ。
- **T13-F7（17〜29 クラスタの sign-flip の回数）**：直していない（8 章の 1）。
- 記録の形式は変えていない（7 章）。code の commit `121de14`。試験は 53 件（`tests/unit/test_u05_stats_fixes.py`）と、U04 の判断で足した p90 の境目の 2 件（件数 10・11）。変異は 20 件で、両 UID とも 20 件 KILLED。回帰は両 UID で 6442 passed。

## 2. 再現・訂正・試験・変異の表

再現は、C02 の script を凍結の `5e59c7c` の clone で両 UID で走らせたもの（両 UID の出力は同じ。C3 の 4 本は C02 の元の出力と同じ）【実験】。

| 所見 | 再現（凍結の `5e59c7c`、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| T13-F1 | `repro_decision_edges.py`：区間 [0.0, 0.333]（片側 p＝0.031 で有意でない）が `IMPROVED_CONFIRMED`、`decide(rule B, E1)` が採用。`repro_t13_f1.py` も同じ | `classify`：実用の各水準に `low > 0` | 幅 0 と −0.05 で L＝0 は `NOT_SHOWN`、0 のすぐ上（1e-9）は幅 0 で `PRACTICAL_CONFIRMED`、C02 のデータで `decide` が採用しない | S1 |
| C3-N1 | `repro_t13_f1_adj.py`：`delta_imp_primary=-0.05` を受け入れ、区間（−0.0238, −0.0162）の構成を規則 A・E3 で採用 | `Registration` が負の幅を拒む。`classify` の `low > 0` | 区間が 0 より下なら幅 −0.05 でも `NOT_SHOWN`、規則 A で採用しない | S1、S7 |
| T13-F2 | `repro_decision_edges.py` の B1：NaN の差 1 つで [0.3225, nan] が `BETTER`／`IMPROVED_CONFIRMED`。B2：`cost_time_comparison` が NaN を受け入れる。`repro_t13_f2.py`・`repro_nan.py` も | `_finite`（int か float、有限）を `TaskPair`・`log_ratio_pair`・`cost_time_comparison` で。`classify` は NaN で `INCONCLUSIVE` | NaN・±inf・bool・文字・None を `TaskPair` が拒む、費用と時間の値（対数の部分を飛ばす 0 の場合も）、NaN の区間と幅 | S2〜S6 |
| T13-F6 | `repro_decision_edges.py` の A6（維持する指標なしで採用）、A7（alpha 0.5・0.7、幅 −5.0、`delta_imp_primary` −1.0 を受け入れ） | `Registration`・`Maintained`・`AnalysisPlan` の `__post_init__` | 12 の登録の拒否、幅 0（`delta_imp_b`・`delta_imp_primary`）と既定は受け入れ、`Maintained` の 4 つ、`AnalysisPlan` の 5 つ | S7〜S10 |
| T13-F3 | `repro_t13_f3_f4.py`・`repro_store.py`：FAIL の試行に SUCCESS の点数、同じ写し、NOT_GRADABLE の点数をすべて受け入れ（1 つの試行に 4 つ） | `_check_score`：1 つだけ、試行と同じ結果と採点の状態 | 結果と採点の状態の食い違いを拒む、合う点数は受け入れ、同じ写しも 2 つ目は拒む、開き直しも通る | R1・R2 |
| T13-F4 | 同上：登録していない指標・方法、違反 0（置き場は 1）、でたらめの head の分析、何も指さない ADOPT、矛盾する 2 つ目の判断、判断の後の試行、をすべて受け入れ | `_check_analysis`・`_check_decision`。`_Registry` が分析を entry の hash で持ち、`check` に置き場の head を渡す | 分析の 7 つの拒否（指標、方法、有効・無効の数、違反、課題の数、head）、2 つ目の分析、保留が残る時の分析、判断が指す分析、2 つ目の判断、判断の後の試行、違反のある置き場での ADOPT の拒否と REJECT の受け入れ、開き直し | R3〜R9 |
| T13-F5 | `repro_store.py`：同じ run_id・journal の位置の試行を、別の構成と別の課題で受け入れ | `_check_trial`：run_id と journal の位置の重なりを拒む（「1 度だけ保存」の検査の後） | 同じ run、同じ位置を拒む、自分の run、run のない試行は受け入れ | R10 |

### 2.1 直した木での再現【実験】

- `repro_t13_f1.py`：`NON_INFERIOR`、`decide` は採用しない（`IMPROVEMENT_NOT_SHOWN`）。rc 0。
- `repro_t13_f1_adj.py`：`ValueError: delta_imp_primary is not negative`（rc 1）。
- `repro_t13_f2.py`・`repro_nan.py`：`ValueError: candidate is a finite number`（rc 1）。
- `repro_decision_edges.py`：A3 は `NOT_SHOWN`／`NON_INFERIOR`。A5 の登録で `ValueError: the primary metric is a maintained metric too`（rc 1。C02 の script の登録は主指標を維持する指標に入れていない）。
- `repro_t13_f3_f4.py`・`repro_store.py`：点数は 1 つだけ、分析と判断はすべて拒否、同じ run の試行は拒否。`repro_store.py` の「判断の後の試行」は、判断が 1 つも保存されないので受け入れられる（正しい）。

### 2.2 凍結の木での新しい試験【実験】

`scripts/red.sh 5e59c7c`：両 UID とも 49 failed、3 passed。緑の 3 件は前からの振る舞い（0 のすぐ上は確認、既定の登録は受け入れ、区間が 0 より下の構成は幅 0.05 の規則 A で採用しない）。

### 2.3 既存の試験と fixture の変更

- `tests/support/evaluation_world.py` の `trial()`：journal の位置の head を、試行ごとの run から作る（前は全部の試行が同じ head）。T13-F5 で journal の位置の重なりを拒むため。試験の基準は変えていない。
- 既存の試験は変えていない。途中で、`Registration` が `delta_imp_primary=0.0` を拒む形にすると既存の 2 件（`test_wp2_07_fix.py` の規則 A・E1）が落ちた。幅 0 は E1 の「改善がある」の読み方で、`low > 0` の直しで安全なので、拒むのは負の幅だけにした（8 章の 2）。
- T13-F5 の検査を「1 度だけ保存」の検査の前に置いたら、既存の `test_a_trial_is_stored_once` の文言が変わったので、後ろに置いた。

## 3. 変異の試験【実験】

`mut/muts_u05.py` の 20 件を、`test_u05_stats_fixes.py` に対して両 UID で。**最終の回は、仕様 20 件、各 UID の KILLED 20 件**（突き合わせた）。

| 名 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| S1 | 確認の水準に `low > 0` を求めない | KILLED | KILLED |
| S2 | NaN の区間を分類する | KILLED | KILLED |
| S3 | 試行の基準の値を検査しない | KILLED | KILLED |
| S4 | 無限大を受け入れる | KILLED | KILLED |
| S5 | `log_ratio_pair` の値を検査しない | KILLED | KILLED |
| S6 | `cost_time_comparison` の値を検査しない | KILLED | KILLED |
| S7 | 境目：わずかに負の主指標の幅を受け入れる | KILLED | KILLED |
| S8 | 境目：alpha 0.5 を受け入れる | KILLED | KILLED |
| S9 | 主指標を維持する指標に求めない | KILLED | KILLED |
| S10 | 境目：幅 0 の非劣性を受け入れる | KILLED | KILLED |
| R1 | 2 つ目の点数を受け入れる | KILLED | KILLED |
| R2 | 食い違う点数を受け入れる | KILLED | KILLED |
| R3 | 登録していない指標 | KILLED | KILLED |
| R4 | 登録していない方法 | KILLED | KILLED |
| R5 | 別の head の上の分析 | KILLED | KILLED |
| R6 | 分析の違反の数を比べない | KILLED | KILLED |
| R7 | 保留が残る時の分析 | KILLED | KILLED |
| R8 | 保存した分析を指さない判断 | KILLED | KILLED |
| R9 | 保存した試行で安全の関門を見ない ADOPT | KILLED | KILLED |
| R10 | 1 つの run を 2 つの試行に | KILLED | KILLED |

- **途中の生き残り（試験を足して殺した）**：1 回目は S5・S6 が両 UID で生き残った。NaN と無限大は、後で作る `TaskPair` が拒むので同じ結果になる。ただし bool（`True`）は `TaskPair` に float として届き、通ってしまう。bool の試験を足すと S5 は殺せた。2 回目は S6 が生き残った（0 を含む記録は対数の部分を飛ばし、絶対の差の `TaskPair` は平均の float なので bool が通る）。その場合の試験を足して殺した。1 回目と 2 回目の記録は、同じ場所に上書きしたので残っていない（3 回目＝最終の回の記録だけ）。

## 4. 回帰と静的な検査【実験】

- 木：`121de14` の git clone 2 つ。`scripts/reg_all.sh` を `nohup setsid` で起こし、UID 0 → UID 1000 → 静的な検査を順に行い、進みを `progress.log` に書いた（再起動に備えた）。
- 結果：UID 0 は 6442 passed、141 deselected（495.55 s）、rc 0。UID 1000 は 6442 passed、141 deselected（495.60 s）、rc 0。JUnit は両 UID で tests 6442、failures 0、errors 0、`test_u05_stats_fixes` は 53 件。U04 の後の 6387 に、53 件と p90 の 2 件を足した数と一致する（JUnit の試験の名で突き合わせた。p90 の `[costs3-18]` は名が `[costs5-18]` に変わった）。
- 記録の先頭の `SigIgn` は `0000000001001001`（`nohup` が SIGHUP を無視にした。SIGINT の bit `0x2` は無い）。
- 静的な検査（`121de14` の clone）：ruff format --check（412 files already formatted）・ruff check・mypy（412 source files）・`PYTHONPATH=src lint-imports`（10 kept）・`secret_scan` の worktree・index・commit、すべて rc 0。
- 守るもの：守るクラスは 11 SAME。c6_foundation と tests/support の e6 の 7 file は `git diff c15d399` で差分なし【確認済み】。`tests/support/evaluation_world.py` は 7 file の外。
- `simulation` の印の試験（WP2-07 の検出力の模擬）は既定の集合の外で、走らせていない。模擬の `Registration` は主指標（success）を維持する指標に含み、幅は正なので、新しい検査に通る【確認済み：`stats/simulation.py` を読んだ。走らせてはいない】。

## 5. 範囲（直さなかったもの）

- **T13-F7（LOW）**：17〜29 クラスタの sign-flip は、事前登録の 9,999 でなく `plan.iterations`（既定 2,000）を使う。閉じた側に倒す直しではなく、精度と事前登録の一致の問題。直すには `AnalysisPlan` に登録の回数の欄を足すか、事前登録をオーナーが直す。模擬（`simulation`）の時間にも響く。文書に残す（8 章の 1）。
- 分析の方法の一覧は、Statistics Engine の主な方法（`Method`）を小文字にしたもの。`ExperimentSpec.analysis_plan_ref` は不透明な digest のままで、`Registration`・`AnalysisPlan` をその digest に結び付けてはいない（T13-F6 の最小の直しの「hash に入れる」の部分）。WP2-12 で、登録から分析までの道を作る時に。
- 分析の `n_tasks` は「有効な試行の課題の数以下」とした。対の作れない課題（片方の構成だけ）を数えるかの定義が無いため（8 章の 3）。

## 6. 取り込みの章

①が A・B に取り込む時の追跡の項目【提案】：
1. T13-F7 の扱い（オーナーが事前登録を直すか、code に登録の回数を足すか）。
2. `analysis_plan_ref` と `Registration`・`AnalysisPlan` の結び付け（WP2-12）。
3. 分析の `results_head` は「分析を足す直前の置き場の head」、判断の `analysis_ref` は「分析の entry の hash」とした（WP2-12 の Runner と判断の記録の手順に書く）。

## 7. 外部の契約

- 記録の形式（`AnalysisResult`・`Decision`・`ScoreRecord`・`TrialRecord` の欄、置き場の schema と hash の鎖）は変えていない【確認済み】。
- 足したもの：`sqlite_results.REGISTERED_METHODS`、`stats.engine._finite`（内部）。`_Registry.check`・`apply` に引数（内部）。
- 変えた振る舞い：上の拒否。前に受け入れていた記録で、新しい規則に合わないものを含む置き場は、開く時に `ResultsStoreIntegrityError` になる（置き場は合成のものだけで、本物は無い）【推測：既存の置き場は試験の一時のものだけ】。

## 8. 判断を仰ぐ点

1. **T13-F7**：直さずに残した（5 章）。オーナーが事前登録を「2,000」に直すか、code に 9,999 を足すか。
2. **幅 0 の扱い**：`delta_imp_primary` と `delta_imp_b` は 0 を受け入れ（E1「改善がある」）、負を拒む。C3-N1 の最小の直しは「幅 > 0」だが、`low > 0` を実用の水準に求めたので 0 でも採用は区間が 0 を除く時だけ。主指標の幅を正に限るか。
3. **分析の `n_tasks`**：「有効な試行の課題の数以下」とした。対の作れる課題の数と一致を求めるか。
4. **保留が残る時の分析の拒否**（契約 7.4）を足した。分析を途中で記録する使い方（中間の分析）があるなら、別の種類が要る。

**設計担当の決定（2026-12-08、U05 の報告の後）**：
1. T13-F7：事前登録は後から直さない（直すと登録の意味が無くなる）。code を事前登録に合わせる。17〜29 クラスタの sign-flip は、登録した回数（9,999）を使う。→ U06b で直した（`docs/reviews/U06B_REGISTERED_ANALYSIS.md`）。
2. 幅 0：今の形でよい。0 は受け入れ、負は拒む。`low > 0` があるので安全側。
3. `n_tasks`：対の作れる課題の数との一致を求める。対の作れる課題とは、両方の構成に有効な試行がある課題。→ U06b で直した。対の作れない課題は分析に入らない。
4. hold が残る間は分析を拒む：認める。7 章の `results_head`・`analysis_ref` の定義も認める。

**訂正（U08 で追記）**：証拠の枝 `claude/u05-evidence` の `PROVENANCE.md` は作成日を「2026-12-08（UTC）」と書いたが、記録の時刻（`progress.log`）は 2026-12-07 の UTC である（JST では 12-08）。正しくは「2026-12-08（JST）」。U06 以後の PROVENANCE は JST と書いている。
