# U28b 決 6 の帯、事前登録の改訂 1、U23・U26 の走り直し

> 文書の状態：**DRAFT**（2026-12-09）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U28a の後の `b8dd16b`。code・試験・事前登録の改訂の commit は `a59ff2f`、変異を殺す試験は `67177ac`、少ないクラスタの確かめの直し（設計担当の決定）は `0ccaebc`。
> - 出どころ：オーナーの承認（2026-12-08、「両方おすすめで進めて」：記録の形式 v2 と決 6 の事前登録の改訂）。設計担当の U28b の指示と、予告への返事（計画の文書の形式を v3 に上げるのは範囲の内。条件 (a)〜(c)）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

- **決 6 の帯**（`stats.engine`）：符号の反転の乱数の道（17〜29 クラスタ）で、比べ（段階 1 の非劣性、規則 A・B の証拠）の結果が、片側 α の k = 3 個のモンテカルロの標準誤差の内で変わるなら、その比べは満たさないとし、理由に `MC_BAND:<指標>`（記録では `mc_band.<指標>`）を書く。`NI_NOT_MET` にはしない。
  - 帯だけなら INCONCLUSIVE。安全の違反と、ほかの指標の明らかな非劣性の失敗は REJECT のまま（条件 (c)、試験で固定）。
  - 見分け方：区間の端の位置を α − kSE（広い区間）と α + kSE（狭い区間）にずらし、同じ分類で比べる。二つで分かれれば p 値が帯の中【確認済み：順序統計量の位置を試験で固定】。
- **計画の文書**（`evaluation/plan.py`）：`registration.mc_band_standard_errors` を足し（U13 決 3 の「帯の幅もここに入れる」）、形式を `agent-core/analysis-plan/v3` に上げた（U15b の v1 → v2 と同じ前例）。v2 の文書（帯の欄が無い）と、3 以外の帯の文書は拒む（条件 (a)）。動いている実験も登録した計画も無いので、v2 の文書を持つ者はいない【確認済み：U18 7 章】。
- **事前登録の改訂 1**（`WP2-07_PREREGISTRATION.md` 6 章。模擬を走らせる前に commit）：帯の規則（6.1）、C ≤ 5 の写像（6.2）、写像の順（6.3）、走り直しの種と場面（6.4）。1〜5 章の文は変えていない。
- **走り直し**【実験、両 UID で同じ数】：
  - U23（2,000 回）：ADOPT 5、INCONCLUSIVE 297、REJECT 1,698。U25 9.1 の見込みと完全に一致。毎回の確かめ（v2 の記録、外の検査 OK、`analysis_plan_ref`、安全を測った、`artifact_ref`）もすべて通った。
  - U23 測れない試行（200 回）：測っていない試行を含む 130 回は、どれも ADOPT にならない（通った）。
  - U23 少ないクラスタ（200 回）：判断は 200 回すべて INCONCLUSIVE。理由は `interval_unbounded` 194、`degenerate` 6（写像の順 6.3 の 4 が 5 より先）。最初に固定した確かめ（理由は `interval_unbounded` だけ）はこの 6 回で落ちた。設計担当の決定で確かめを「INCONCLUSIVE、理由は `interval_unbounded` か `degenerate`」に直し（`0ccaebc`、事前登録 6.4 に訂正として書いた）、この確かめだけを両 UID で走らせ直して通った（6 章）。
  - U26（26 の場面、両 UID で同じ数）：効果なしの ADOPT の率はすべて上限の内（最大 0.0295）。帯が判断を変えたのは 17〜29 クラスタの 5 つの場面だけで、変わった先はすべて INCONCLUSIVE（5 章）。

## 2. 変えた所

| file | 変えた所 |
|---|---|
| `src/agent_core/stats/engine.py` | `Registration.mc_band_standard_errors`（既定 3、0 以上の整数）。`REGISTERED_MC_BAND_STANDARD_ERRORS = 3`。`decide` は 3 以外を拒み、`_decide(band=)` に渡す（帯 0 は模擬の比べだけに使う）。`IntervalResult.ratios`・`AnalysisOutput.sign_flip_ratios`（乱数の道の並べた比。比べ（`==`）にも repr にも入らない）。`monte_carlo_band`。`_bounds_at`（端の位置の計算を一つにした。値は前と同じ） |
| `src/agent_core/evaluation/plan.py` | `RegistrationFields.mc_band_standard_errors`、形式と digest の domain を v3 に。`check_plan` は 3 以外を拒む |
| `src/agent_core/evaluation/analysis.py` | 文だけ（写像の順は変えていない。帯の理由は `ni_not_met` でないので、最後の INCONCLUSIVE に落ちる） |
| `docs/design/phase-2/WP2-07_PREREGISTRATION.md` | 改訂 1（6 章）と冒頭の 1 行 |
| `docs/reviews/U13_WP212_RUNNER_DESIGN.md` | 7 章の決 6 の行（作った所） |

- 規則 B（Holm）：各段で帯の中の指標は通らないとし（次の段で大きい α で照らし直す）、明らかに通った指標が無い時だけ印を書く。A → B の B は採用に効かないので印を書かない。
- 一つの指標が段階 1 と規則 A の両方で帯の中なら、印は 1 回だけ。
- 外部の契約と記録の形式：Results Store の形式・記録の種類・欄は変えていない。判断の記録の理由に `mc_band.<指標>` の値が加わる（`Identifier` の形のまま）。
- `tests/support` は変えていない。守るクラスは 11 SAME（`out/protected_ast.txt`）。

## 3. 試験

- 新しい試験：`tests/unit/test_u28b_mc_band.py`（24 の関数、parametrize を含め 40 件。両 UID）。
  - 登録と計画：帯は 3、数でない帯と 3 以外の帯を拒む、計画の文書は v3 で帯を持つ、v2 の文書を拒む（形式も、帯の欄の無い本体も）、v3 で 3 以外を拒む、帯で digest が変わる。
  - 帯そのもの：順序統計量の位置（202・249・295）、型の数に従う（1,999）、全列挙・t・分散 0・k = 0 では帯が無い、17 と 29 クラスタで帯がある、比が出力の比べを変えない、乱数の道の外では判断が変わらない（8・16・30・34 クラスタ）。
  - 判断：帯の中の採用は INCONCLUSIVE、帯の中の非劣性は INCONCLUSIVE（REJECT でない）、ほかの指標の明らかな非劣性の失敗は REJECT のまま、安全の違反は REJECT のまま、印は 1 回、規則 B の帯、規則 B は帯の横の明らかな指標で採用、A → B は B の帯に関わらず A で採用。
  - Controller：22 クラスタの世界で、帯なしなら ADOPT・REJECT になる 2 つの実験が INCONCLUSIVE（`mc_band.success`）で記録され、外の検査が `DECISION OK`。
- 期待を変えた既存の試験：U15b の決 6 の strict の xfail を外した（通る）。U18 の形式の試験を v3 にし、v1 と v2 を拒むことを確かめる。
- 模擬（`simulation` の印）：`test_u23_runner_simulation.py` に v2 の確かめと 2 つの場面、`test_u26_power_simulation.py` に Controller と同じ写像・帯の数え・2 つの場面と Controller との比べを 1 つ足した。

## 4. 赤・変異【実験】

- **赤**（凍結の木 `b8dd16b` の clone に、新しい試験と変えた既存の試験の file を入れた。両 UID で同じ）：41 failed、66 passed。新しい file（`a59ff2f` の版）の 39 件（parametrize を含む）と、決 6 の印・形式 v3 の 2 本が落ちる。
- **変異**：`muts_u28b.py` の 17 個（U28b で変えた関数だけ）。
  - `67177ac` で両 UID とも KILLED 17。
  - `a59ff2f` での最初の走り（UID 0、`first_run/`）では B14（印を 2 回書く）が生き残った。一つの指標が段階 1 と規則 A の両方で帯の中になる data が無かった。0 に同順位の無い率（繰り返しの率）と幅 1e-9 で、その形を作る試験を足した（`67177ac`）。UID 1000 の最初の走りは、その試験を足すために止めた。

## 5. U26 の走り直し【実験】

`67177ac` の clone で、両 UID で走らせた。両 UID で 26 の場面と 4 つの比べの数がすべて同じ。2,000 回ずつ。

- 1 回目と 2 回目の走りは、作業環境の再起動で 3 つの場面の後に切れた（`out/sim/u26_*_cut_by_restart*.txt`）。3 回目は、場面ごとに出力を分け、終わった場面を飛ばす形（`scripts/u26_cells.sh`）で最初から走らせ、全部を終えた。切れた走りの 3 つの場面の数は、3 回目と同じ。
- 種と場面は 6.4 のとおり（U26 の 24 と、24 クラスタの 25・26）。

| # | 課題（クラスタ） | 効果 | ADOPT | REJECT（非劣性） | INCONCLUSIVE（うち帯） | 帯が変えた数（帯なし → 帯あり） |
|---|---|---|---|---|---|---|
| 1 | 8（8） | なし | 0 | 1,727 | 273（0） | — |
| 2 | 8（8） | ＋0.10 | 5 | 1,527 | 468（0） | — |
| 3 | 8（8） | −0.05 | 3 | 1,764 | 233（0） | — |
| 4 | 16（16） | なし | 22 | 1,866 | 112（0） | — |
| 5 | 16（16） | ＋0.10 | 53 | 1,648 | 299（0） | — |
| 6 | 16（16） | −0.05 | 8 | 1,921 | 71（0） | — |
| 7 | 22（22） | なし | 19 | 1,767 | 214（64） | ADOPT 4、REJECT 28、INCONCLUSIVE（示せない）32 |
| 8 | 22（22） | ＋0.10 | 103 | 1,402 | 495（128） | ADOPT 9、REJECT 74、INCONCLUSIVE 45 |
| 9 | 22（22） | −0.05 | 9 | 1,873 | 118（37） | ADOPT 1、REJECT 20、INCONCLUSIVE 16 |
| 10 | 32（32） | なし | 59 | 1,710 | 231（0） | — |
| 11 | 32（32） | ＋0.10 | 240 | 1,223 | 537（0） | — |
| 12 | 32（32） | −0.05 | 11 | 1,891 | 98（0） | — |
| 13〜24 | 6 つのリポジトリ（8・16・22・32 課題） | 3 つ | 0〜39 | — | — | —（クラスタ 6：全列挙の道） |
| 25 | 24（24） | なし | 20 | 1,792 | 188（52） | ADOPT 6、REJECT 35、INCONCLUSIVE 11 |
| 26 | 24（24） | ＋0.10 | 117 | 1,381 | 502（133） | ADOPT 16、REJECT 75、INCONCLUSIVE 42 |

- 場面 13〜24 の全部の数は `out/sim/u26/` にある（例：19 の 0.1.0 の 22 件・効果なしは ADOPT 2、REJECT 1,858、INCONCLUSIVE 140（うち `degenerate` 3））。
- **効果なしの ADOPT の率**：13 の場面すべてで上限 0.0355 の内（最大は場面 10 の 0.0295。U26 の最初の走りと同じ）。
- **帯の効き目**：帯は 17〜29 クラスタの場面（7・8・9・25・26）だけで判断を変え、変わった先はすべて INCONCLUSIVE（`mc_band`）。帯の中になった実験は、場面ごとに 1.9〜6.7%。
  - 効果なし（7・25）：ADOPT は 23 → 19、26 → 20 に減った（偽陽性が減る側）。
  - ＋0.10（8・26）：ADOPT は 112 → 103、133 → 117（検出力が 0.0560 → 0.0515、0.0665 → 0.0585 に下がる）。REJECT も 74・75 が INCONCLUSIVE になった。
- 帯の外の場面（8・16・32 クラスタ、6 つのリポジトリ）の数は、U26 の最初の走りと同じ。ただし場面 13〜21 では、U27 で写像に入った `degenerate`（クラスタの間に違いが無い）の分が、REJECT から INCONCLUSIVE に移っている（例：場面 19 の REJECT 1,861 → 1,858）。
- **直の道と Controller の道**：場面 1（200 回）、19（50 回）、11（30 回）、7（50 回、帯の道：帯の中 3 回を含む）で、1 回ごとに同じ判断（両 UID）。

## 6. U23 の走り直しと、少ないクラスタの確かめの直し【実験】

- U23 の 3 つの場面は `67177ac` の clone で両 UID で走らせた（`out/sim/u23_uid{0,1000}.txt`）。
  - 主な場面（2,000 回）：ADOPT 5、INCONCLUSIVE 297、REJECT 1,698。ADOPT の率 0.0025 ≦ 0.0355。U25 9.1 の見込みと同じ数（6.4 の確かめ）。最初の 50 回の再現性も同じ。
  - 測れない試行（200 回）：測っていない試行を含む 130 回は、REJECT 113、INCONCLUSIVE 17、ADOPT 0。含まない 70 回は、ADOPT 1、REJECT 60、INCONCLUSIVE 9。
- 6.4 で固定した少ないクラスタの確かめは「すべて INCONCLUSIVE（`interval_unbounded`）」。走りは種 20261569 で落ちた（両 UID で同じ）。判断は INCONCLUSIVE、理由は `ni_not_met.success`・`improvement_not_shown`・`degenerate`。
- 原因【確認済み】：写像の順（6.3、U27 で `degenerate` を足した後の順）は、クラスタの間に違いが無い（4）を、端が無限（5）より先に見る。U25 9.1 の見込みは U27 の前に作ったので、`degenerate` が無かった。改訂 1 の 6.4 の文は、6.3 の順と食い違っていた（私の書き損じ）。
- 走りの後に、同じ 200 回を UID 0 で数え直した（開示：結果の後の数え。`out/sim/c4_posthoc.txt`）：INCONCLUSIVE 200（`interval_unbounded` 194、`degenerate` 6）。REJECT と ADOPT は 0。
- 【決定：設計担当】判断はどちらも INCONCLUSIVE で、決定の上はどちらの理由でも正しい。確かめを「INCONCLUSIVE で、理由が `interval_unbounded` か `degenerate`」に直す（`0ccaebc`。事前登録 6.4 の行に訂正として書いた。写像の順は変えない）。
- 直した確かめだけを `0ccaebc` の clone で両 UID で走らせた（U23 の残りは走らせ直していない）：通った。200 回で `interval_unbounded` 194、`degenerate` 6（両 UID で同じ。`out/sim/u23_c4_uid{0,1000}.txt`）。

## 7. 回帰と静的な検査

- 回帰（`0ccaebc` の git clone の中、tests/ 全体、両 UID、1 回）：UID 0 も UID 1000 も 7070 passed、174 deselected、失敗 0（rc 0）。deselected は長い模擬（U23・U26 など。5・6 章で別に走らせた）。
- 静的な検査（同じ木）：ruff format --check、ruff check、mypy、lint-imports、secret_scan（worktree・index・commit）はすべて rc 0。
- 記録は `out/regf/`。この章は、④が利用の上限で止まった後に、設計担当が記録の数を写して埋めた（走りは④のもの。走らせ直しはしていない）。証拠の枝は、このセッションに push の権限が無いので未 push。

## 8. 限界

- 帯は ADOPT と REJECT を INCONCLUSIVE に変えるだけで、区間は変えない。被覆率は変わらない。
- 帯の幅は p 値のモンテカルロの誤差の近似（α での二項の標準誤差）。比の分布の離散（2 値のデータでは比 0 が多い）では、広い区間の端が 0 に重なりやすい【推測】。
- 決 6 の帯は Controller の写像の外（外の検査）でも同じ `decide` を通るので、同じ値になる。置き場（Results Store）は帯を計算し直さない（ADOPT の規則は前のまま）。
