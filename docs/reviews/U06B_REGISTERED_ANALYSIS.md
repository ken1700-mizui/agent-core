# U06b 登録した分析を事前登録に合わせる（C02 T13-F7、U05 8 章の 1・3）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではない。独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝は `dev/post-sg1`。
> - 凍結の木：U06 の後の `f2fed58`。統計と結果の置き場の code は U05 の `121de14` から変わっていない。
> - 出どころ：
>   - C02 の `audit/reports/T13.md`（T13-F7）と、`audit/evidence/T13/repro_decision_edges.py` の C の部分。
>   - U05 の報告の 8 章に対する、設計担当の決定（1 と 3）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】の意味は U01 と同じ。

## 1. 要約

### T13-F7：登録した回数の sign-flip

決定 1 に従い、事前登録は直さず、code を事前登録に合わせた。

- **登録した回数を持つ**
  - `AnalysisPlan` に `sign_flip_patterns` を足した。既定は `REGISTERED_SIGN_FLIP_PATTERNS`＝9,999 で、事前登録（`WP2-07_PREREGISTRATION.md` の 2 章）と同じ。
  - `iterations` はブートストラップの回数として残した。ブートストラップは感度の分析だけに使う。
- **正式の分析は登録の回数だけ**
  - `registered=True`（既定）の計画は、9,999 以外の回数を拒む（`ValueError`）。
  - 小さい回数を使えるのは、`registered=False` を明示した計画だけ（模擬と試験のため）。
  - `decide` は `registered=False` の計画を拒む。正式でない分析で判断はしない。
- **sign-flip は主も感度も同じ回数**
  - 主の分析が 17〜29 クラスタの時は、モンテカルロの sign-flip が `sign_flip_patterns` を使う。
  - 主が cluster t の時の感度の sign-flip も、同じ回数を使う。
- **出力**：`AnalysisOutput` に `sign_flip_patterns` と `registered` を足した。
- **記録の形式は変えていない。** `AnalysisResult` の記録に回数の欄はなく、足していない（7 章）。

### U05 8 章の 3：分析の `n_tasks`

決定 3 に従い、分析の `n_tasks` は、置き場の対の作れる課題の数と一致しなければ拒む。

- 対の作れる課題とは、spec のすべての構成に有効な試行がある課題。
- 前の規則（U05）は「有効な試行のある課題の数以下」だった。
- **対の作れない課題は分析に入らない。** 片方の構成にしか有効な試行がない課題も、無効な試行しかない構成がある課題も、入らない。

### 規模

- code の commit は `ff30b20`。
- 試験は新しく 22 件（`tests/unit/test_u06b_registered_analysis.py`）。U05 の試験は助けの関数 1 つだけ変えた（2.3）。
- 変異は 14 件。両 UID とも 14 件 KILLED。

## 2. 再現・訂正・試験・変異の表

| 所見 | 再現（凍結の `f2fed58`、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| T13-F7 | `repro_t13_f7_u06b.py`（C02 の C の部分と同じデータ。20 クラスタ）：既定の計画で `exact=False`。区間 [0.030000, 0.350000] は 2,000 個のものと同じで、9,999 個の [0.028571, 0.350000] と違う。`sign_flip_patterns` は無い | 1 章の T13-F7 | 既定は 9,999 で登録の印あり。20 クラスタの主の区間が 9,999 個の直接の計算と同じ（下限 0.028571）。ブートストラップの回数を変えても主は変わらない。30 クラスタの感度の sign-flip も 9,999 個。登録の計画で 2,000・9,998・10,000・500 を拒む。回数と印の型を検査する。登録でない計画では 2,000 個で、出力に印が出る。登録でない計画では判断しない。判断の中の水準ごとの計画も、9,999 と登録の印を保つ | G1〜G10 |
| U05 8.3 | （U05 の規則）有効な試行のある課題の数以下なら受け入れる | `_check_analysis`：対の作れる課題の数との一致 | 対 1、片方だけ 1、片方は無効だけ 1 の置き場で、0・2・3 を拒み 1 を受け入れる。開き直しで鎖を検査する。3 課題すべて対なら 2 を拒み 3 を受け入れる | G11〜G14 |

### 2.1 直した木での再現【実験】

`repro_t13_f7_u06b.py` の結果：

- 既定の計画で `sign_flip_patterns=9999`。区間は [0.028571, 0.350000] で、9,999 個の直接の計算と同じ。
- `sign_flip_patterns=2000` の登録の計画は、`ValueError` で拒まれる。
- `registered=False` を付けると受け入れられる。ただし、その計画で `decide` は `ValueError` で拒まれる。

両 UID の出力は同じ。

C02 の `repro_decision_edges.py` は、C の部分に届かない。U05 から、その前（A5）の登録で `ValueError: the primary metric is a maintained metric too` が出て止まる。凍結の木でも直した木でも同じ（U05 の 2.1）。だから C の部分は U06b の script で再現した。

### 2.2 凍結の木での新しい試験【実験】

`f2fed58` の clone に、新しい試験と U05 の試験（助けの関数を変えたもの）を写し、両 UID で走らせた。

- 結果：22 failed、53 passed。両 UID で同じ。
- 赤の 22 件は、新しい試験のすべて。
- U05 の 53 件は凍結の木でも通る。つまり助けの関数を変えても、U05 の試験は弱くなっていない。

### 2.3 既存の試験の変更

- `tests/unit/test_u05_stats_fixes.py` の `_analysis` の助けは、`n_tasks` を「有効な試行のある課題の数」で作っていた。これを「対の作れる課題の数」（`_paired`）に変えた。
- 理由：`test_t13_f4_an_analysis_waits_for_every_hold` は、片方の構成だけに試行がある置き場を使う。前の数え方では、保留の拒否より先に `n_tasks` の拒否が出てしまう。この試験は保留の拒否を確かめるためのもの。
- ほかの U05 の試験では、二つの数は同じ。拒否の場合の表（`{"n_tasks": 2}`）も、そのまま拒まれる。
- 試験の基準は下げていない。

## 3. 変異の試験【実験】

`mut/muts_u06b.py` の 14 件を、`test_u06b_registered_analysis.py` と `test_u05_stats_fixes.py` に対して、両 UID で走らせた（`nohup` で）。

**1 回目で、仕様 14 件に対し、各 UID で KILLED 14 件。** 数は突き合わせて確かめた。生き残りはない。

| 名 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| G1 | 主の sign-flip がブートストラップの回数を使う | KILLED | KILLED |
| G2 | 感度の sign-flip がブートストラップの回数を使う | KILLED | KILLED |
| G3 | 登録の計画が別の回数を使える | KILLED | KILLED |
| G4 | 境目：登録の計画で、多い回数なら通る | KILLED | KILLED |
| G5 | 回数を検査しない | KILLED | KILLED |
| G6 | 登録の印が bool かを検査しない | KILLED | KILLED |
| G7 | 登録でない計画で判断する | KILLED | KILLED |
| G8 | 出力が常に「登録」と言う | KILLED | KILLED |
| G9 | 出力がブートストラップの回数を報告する | KILLED | KILLED |
| G10 | 判断の水準ごとの計画が回数と印を落とす | KILLED | KILLED |
| G11 | `n_tasks` は有効な課題の数以下（U05 の規則） | KILLED | KILLED |
| G12 | 有効な試行が 1 つでもあれば対とみなす | KILLED | KILLED |
| G13 | 無効な試行でも対になる | KILLED | KILLED |
| G14 | `n_tasks` を検査しない | KILLED | KILLED |

## 4. 回帰と静的な検査【実験】

- 木：`ff30b20` の git clone を 2 つ。`scripts/reg_all.sh` を `nohup setsid` で走らせた。
- 結果：UID 0 は 6476 passed、141 deselected（488.23 s）、rc 0。UID 1000 は 6476 passed、141 deselected（495.28 s）、rc 0。JUnit は両 UID で tests 6476、failures 0、errors 0、`test_u06b_registered_analysis` は 22 件。U06 の後の 6454 に 22 件を足した数と一致する。`SigIgn` は `0000000001001001`。
- 静的な検査（`ff30b20` の clone）：ruff format --check（415 files already formatted）・ruff check・mypy（415 source files）・`PYTHONPATH=src lint-imports`（10 kept）・`secret_scan` の worktree・index・commit、すべて rc 0。
- 守るもの【確認済み】：
  - 守るクラスは 11 SAME。
  - c6_foundation と、tests/support の e6 の 7 file は、`git diff c15d399` で差分なし。
- 模擬（`simulation` の印）の試験は、既定の集合の外なので走らせていない。
  - 模擬の場面のクラスタは 40 と 12。40 は cluster t、12 は全部の符号を数える正確な計算で、どちらもモンテカルロの sign-flip を使わない。
  - 感度は切ってある（`sensitivity=False`）。
  - だから、模擬の結果は変わらない【推測：`stats/simulation.py` と `test_wp2_07_preregistered.py` の場面を読んだ。走らせてはいない】。
  - `run_procedure` の `decide` は、既定の（登録の）計画を使うので通る。

## 5. 範囲（直さなかったもの）

- 17〜29 クラスタでの 9,999 個の被覆率と偽陽性の率は、まだ確かめていない。`WP2-07_STATISTICS.md` の 6 章の 1 のとおり。
- `AnalysisResult` の記録に回数と登録の印はない。記録の形式を変えないため（7 章）。
  - 置き場は今、分析が登録の計画で作られたかを、記録からは確かめられない。
  - 置き場は、登録した方法の名前と、置き場の数と head を確かめる（U05）。
  - 登録でない計画からの分析を置き場に書かない手順は、WP2-12 の Runner の道で守る（6 章）。

## 6. 取り込みの章

①が A・B に取り込む時に追跡する項目【提案】：

1. WP2-12 の Runner は、正式の分析を既定の（登録の）`AnalysisPlan` で作る。`registered=False` の出力（`AnalysisOutput.registered`）を `AnalysisResult` にしない。統合の試験で、登録でない出力を書く道が無いことを確かめる。
2. `AnalysisResult.n_tasks` は、対の作れる課題の数。対の作れない課題は分析に入らない。Runner の集計も同じ定義を使う。

## 7. 外部の契約

- 記録の形式は変えていない【確認済み】。変えていないもの：`AnalysisResult`・`Decision` の欄、置き場の schema、hash の鎖。
- API に足したもの：
  - `stats.engine.REGISTERED_SIGN_FLIP_PATTERNS`。
  - `AnalysisPlan.sign_flip_patterns`・`registered`（キーワード。既定は登録の値）。
  - `AnalysisOutput.sign_flip_patterns`・`registered`。
- 変えた振る舞い：
  - 登録の計画で 9,999 以外の回数を拒む。
  - 登録でない計画での `decide` を拒む。
  - 既定の計画で、17〜29 クラスタの区間の値が変わる（2,000 個から 9,999 個になったため）。
  - 主が cluster t の時の、感度の sign-flip の値が変わる。
  - 分析の `n_tasks` は一致を求める。
- 前の規則で受け入れていた分析の記録のうち、新しい規則に合わないものを含む置き場は、開く時に `ResultsStoreIntegrityError` になる。置き場は合成のものだけで、本物は無い【推測】。

## 8. 判断を仰ぐ点

なし。決定 1 と 3 のとおりに直した。5 章の、記録に回数と登録の印がない点は、記録の形式の判断になる（WP2-12 で要るなら）。
