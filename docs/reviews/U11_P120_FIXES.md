# U11 P120 の点検の結果の直し（U04〜U06b）と、7b (iii) の厳しい形

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U10 の後の `18b2c2b`。
> - 出どころ：
>   - ③の P120（agent-core-evidence `claude/p120-evidence` `fcae978`、`reviews/p120/P120_REPORT.md`。点検した木は `e01ad30`）。
>   - 設計担当の決定（原文は証拠の `U11_INSTRUCTION.md`）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| # | 重さ | 直したこと | 記録の形式 |
|---|---|---|---|
| 1 | MEDIUM | 精算で比べる額を `max(予約, 下限, 記録済みの費用（spent_known なら spent_micro）)` にした。最終の報告の道でも、1 つの超過は 1 回だけ記録して止める。報告と精算の間の再開の後、同じ額の精算では止まらない | 変えていない |
| 2 | MEDIUM | 判断は、実験の最後の記録が指す分析であるときだけ受け付ける。つまり、分析の後にその実験の試行・点数・精算が足されていないこと。足されていれば、判断を拒む（新しい分析が要る）。分析の後に試行を足すこと自体は拒まない。**U05 の「分析は実験ごとに 1 つ」を、「前の分析の後に実験が変わった時だけ、新しい分析を許す」に書き換えた**（3 章）。判断が指せるのは最新の分析だけ。**U16（P123 #4、設計担当の決定）で直した**：「実験が変わった」は、分析が数える値（試行・精算の数える値の digest）の変化で決める。点数は試行と同じ結果でなければ拒まれる（U05）ので、点数だけでは変わらない。点数の後も分析は最新のままで判断でき、同じ数の分析のやり直しは拒む | 変えていない |
| 3 | LOW | 事前登録（`WP2-07_PREREGISTRATION.md` 2 章）が決めている境目（30 クラスタ）を、9,999 と同じく `registered=True` の計画で固定し、違えば拒む。分析の種は事前登録が決めていないので、選べる。そのうえで、WP2-12 の `analysis_plan_ref` で計画の digest に結ぶ条件として U07 の 3 章に足した（21）。境目の近くのモンテカルロの誤差の扱いも、WP2-12 の条件にした（22） | 変えていない |
| 4 | LOW | ADOPT は、`ci_low_ppm > 0` かつ `n_tasks > 0` の分析の上だけ。負の下限の記録の形は、WP2-12 の条件にした（23） | 変えていない |
| 5 | LOW | batch は全体で拒むまま。停止を含む batch を拒む時は、拒否の文に「send the stop alone」（`STOP_ALONE`）を付ける。U04 の文書の「どんな時も」を「停止だけの batch は、どんな上限でも通る」に直した | 変えていない（CLI の出力の固定の文が 1 つ増える） |
| 6 | LOW | journal の位置の鍵を (home, seq) にした。同じ seq で head が違えば拒む。試験の fixture（`tests/support/evaluation_world.py`）の seq を、試行ごとに変えた | 変えていない |
| 7 | LOW | `hidden_tests` の鍵は、HIDDEN_TESTS の課題の鍵とちょうど同じでなければ拒む（余分な鍵を拒む） | 変えていない |
| 8 | INFO | owner の scope の再開（`ResumeScope`）も、`LIMITED` では新しい仕事として拒む | 変えていない |
| 9 | INFO | 文書だけ：Runner の道での容量の制限は WP2-12 で決める（U07 の 3 章の 24） | — |
| 10 | INFO | 判断の後は点数も拒む | 変えていない |
| 11 | INFO | `classify` は、区間に inf を含めば決めない側（INCONCLUSIVE）に倒す | 変えていない |
| 12 | INFO | 空の隠しテストの中身（`b""`）は拒む。同じ中身を 2 つの課題が名指すのは許す（WP2-11 の記録に書いた）。採点の時の照合は WP2-12（U07 の 3 章の 20） | 変えていない |
| 13 | INFO | 文書だけ：型を偽った計画は、実の `AnalysisPlan`（frozen）では届かない（P120 のとおり） | — |
| U10 7b (iii) | — | 厳しい形にした【決定】。要約が判断を述べているのに、記録された `KEY_DECISION` が 1 つも無い時も拒む。判断を述べない要約は通る | 変えていない |

- code の commit：`4514bc5`。
- 試験：
  - 新しく `tests/unit/test_u11_p120_fixes.py` に 28 件。
  - U10 の試験 1 件の期待を、決定どおり逆にした（判断の記録なしで、判断を述べる要約を拒む）。
  - WP2-05 の試験 2 件に、要約の判断の記録（`KEY_DECISION`）を足した（4 章）。
- 変異：17 件。両 UID とも KILLED 17。
- 回帰：両 UID で 6638 passed（U10 の後の 6610 に、28 件を足した数）。

## 2. 再現と赤【実験】

### 2.1 P120 の probe（新しい木 `4514bc5`、両 UID）

P120 の `scripts/test_p120_*.py` を、`4514bc5` の clone の `tests/unit` に写して走らせた。両 UID の出力は同じ（一時の path を除く）。

| probe | 結果 |
|---|---|
| `test_p120_r4_orders.py` | 16 passed。全部の行が `ok`。最終の報告の道も含む（`final report 8000, then settle 8000` は `[3000]`、`final 8000, resume, settle the same 8000` は止まらない） |
| `test_p120_item3_u05.py` | 10 passed。置き場の行はすべて拒否になった：分析の後の FAIL の試行と保留の試行に続く ADOPT（`analyse again`）、L＝0 の ADOPT（`ADOPT needs`）、判断の後の点数（`decided`）、同じ seq で別の head（`another head`）。inf の区間は `INCONCLUSIVE` |
| `test_p120_item2_stop_resume.py` | 2 passed。停止と再開、停止と上限の batch の拒否の文に `send the stop alone` が付く。scope の再開（G）は `CapacityLimitedError` で拒まれる |
| `test_p120_item4_u06.py` | 1 failed、1 passed。余分な鍵は、固定・`verify`・読み込みのどれでも拒まれる（`not graded by them`）。同じ中身を 2 つの課題が名指す場面は通る。失敗の 1 件は、probe が空の中身（`b""`）の digest を作る所で `hidden tests are not empty` で拒まれたもの（#12 の直しどおり） |
| `test_p120_item5_u06b.py` | 4 passed、1 failed。失敗の 1 件は、probe が登録の計画で境目を 30 以外にする所で、`registered 30 clusters` で拒まれたもの（#3 の直しどおり） |

item2 は、1 回目は一時の場所の権限（0777）のせいで CLI の `init` が落ちた。0700 で走らせ直して上の結果になった（環境の原因。記録は 2 回目のもの）。

### 2.2 凍結の木での新しい試験

`18b2c2b` の clone に、次を写して両 UID で走らせた：U11 の試験、直した U10・WP2-05 の試験、`evaluation_world.py`。

- 結果：22 failed、63 passed（両 UID で同じ）。
- 赤の内訳：U11 の 21 件と、U10 の厳しい形の 1 件。
- U11 の緑の 7 件（前からの振る舞いを確かめるもの）：
  - 報告の時だけの超過と、報告の時に超過の無い場合の 2 件。
  - 再開の後の 8,001 の精算で止まる場合。
  - 変わらない置き場での 2 つ目の分析の拒否。
  - 正の下限での ADOPT。
  - 下限が −inf の区間（前から決めない側になる）。
  - 同じ中身を 2 つの課題が名指す場面。

## 3. U05 の「分析は実験ごとに 1 つ」を書き換えた理由【決定】

- **前の形の問題（U05）**：分析は実験ごとに 1 つで、足す時に「今の置き場の上で」を確かめていた。P120 の #2 のとおり、分析の後に試行を足すと、古い分析を指す判断が通った。
- **決定 #2**：判断の時に分析が最新であることを求める。ただし、これだけを足すと、試行を足した後は 2 つ目の分析が U05 の規則で拒まれる。そうなると、その実験は二度と判断できない。
- **書き換え**（設計担当が認めた形）：2 つ目の分析は、前の分析の後に実験が変わった時（その実験の試行・点数・精算が足された時）だけ許す。何も変わっていなければ、前と同じく「the experiment has its analysis already」で拒む。
- **判断の規則**：判断が指せるのは、実験の最後の記録が指す分析だけ。古い分析を指す判断は「analyse again」で拒む（試験 `test_p120_2_a_decision_names_only_the_latest_analysis`）。
- **実装**：`_Experiment.last` は、その実験の最後の試行・点数・精算・分析の entry の hash。開き直しでも同じ規則で確かめる。
- **鍵を実験ごとにした理由**：置き場全体の head は使わない。別の実験の記録で判断が止まらないようにするため。

## 4. 既存の試験の変更

| 試験 | 変更 | 理由 |
|---|---|---|
| `tests/unit/test_u10_wp205_spec.py` の `test_t14_f7_7b_with_no_recorded_decision_there_is_nothing_to_differ` | `test_t14_f7_7b_with_no_recorded_decision_a_stated_decision_is_refused` に替えた。判断の記録なしで判断を述べる要約は拒み、判断を述べない要約は通る | 7b (iii) の厳しい形【決定】 |
| `tests/unit/test_wp2_05_context_v1.py` の `test_a_summary_is_data_derived_from_its_sources`、`test_a_handoff_keeps_authoritative_facts_apart_from_the_summary` | 要約の判断「Use the short format.」を、`KEY_DECISION` の事実として facts に足した | 同上。主張（要約は D4、引継ぎは権威の事実と分ける）は変えていない |
| `tests/support/evaluation_world.py` の `trial()` | journal の位置の seq を、試行ごとに変えた（`itertools.count`） | #6。前は全部が seq 10 で、head だけが違った |

## 5. 変異の試験【実験】

`mut/muts_u11.py` の 17 件を、両 UID で走らせた（`nohup`）。結果は、仕様の 17 件に対して、各 UID で KILLED 17。途中の probe（UID 0）でも 1 回目で全部 KILLED だった。

| 名 | 弱め方 | 名 | 弱め方 |
|---|---|---|---|
| P1 | 精算が記録済みの費用を見ない（#1） | P10 | 判断の後の点数を受け入れる（#10） |
| P2 | 最新でない分析で判断（#2） | P11 | 境目を固定しない（#3） |
| P3 | 変わらない置き場で 2 つ目の分析（#2） | P12 | inf の区間を分類する（#11） |
| P4 | 変わった後も 2 つ目の分析を拒む（U05 の規則）（#2） | P13 | 余分な隠しテストの鍵を通す（#7） |
| P5 | 点数が実験の最後の記録を動かさない（#2） | P14 | 空の隠しテストを通す（#12） |
| P6 | 下限 0 で ADOPT（#4） | P15 | scope の再開が新しい仕事でない（#8） |
| P7 | 課題 0 で ADOPT（#4） | P16 | 停止を含む batch の拒否に注記が無い（#5） |
| P8 | 同じ seq の別の head を同じ位置とみなす（#6） | P17 | 7b (iii) が厳しくない（記録なしなら何でも通す） |
| P9 | 位置の鍵に head を残す（U05 の鍵）（#6） | | |

## 6. 回帰と静的な検査【実験】

- 回帰の木：`4514bc5` の git clone 2 つ。`nohup setsid` の script（`scripts/u11_long.sh`）で、変異の後に回帰を走らせた。
- 結果：

  | UID | passed | deselected | 時間 | rc |
  |---|---|---|---|---|
  | 0 | 6638 | 141 | 490.32 s | 0 |
  | 1000 | 6638 | 141 | 489.81 s | 0 |

  - JUnit は両 UID で tests 6638、failures 0、errors 0。そのうち `test_u11_p120_fixes` は 28 件。
  - `SigIgn` は `0000000001001001`。
- 静的な検査（`4514bc5` の clone）は、すべて rc 0。
  - ruff format --check（421 files already formatted）
  - ruff check
  - mypy（421 source files）
  - `PYTHONPATH=src lint-imports`（10 kept）
  - `secret_scan` の worktree・index・commit
- 守るもの【確認済み】：
  - 守るクラスは 11 SAME。
  - c6_foundation と、tests/support の e6 の 7 file は、`git diff c15d399` で差分なし。
  - `tests/support/evaluation_world.py` は 7 file の外にある（U05 でも変えた）。
- 模擬（`simulation`）の試験：U11 は統計の engine（登録の境目、inf の区間）を変えたので、走らせ直した。結果は両 UID とも 34 passed（UID 0 は 263.94 s、UID 1000 は 261.93 s）、rc 0。

## 7. 外部の契約

- 記録の形式は変えていない【確認済み】。
- 変えた振る舞い（1 章のとおり）：
  - 分析を 1 つに限る規則の書き換え（3 章）。
  - 判断の拒否、点数の拒否、journal の位置の拒否。
  - 隠しテストの鍵と空の中身の拒否。
  - 登録の計画の境目の固定。
  - inf の区間の扱い。
  - CLI の拒否の文。
  - `LIMITED` での `ResumeScope`。
  - 要約の判断の厳しい形。
- 内部の API に足したもの：
  - `REGISTERED_MIN_CLUSTERS_FOR_T`
  - `environment.STOP_ALONE`
  - `_Experiment.last`

## 8. 判断を仰ぐ点

なし。WP2-12 の条件は U07 の 3 章の 21〜25 に足した。
