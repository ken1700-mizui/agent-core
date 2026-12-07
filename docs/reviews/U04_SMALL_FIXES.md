# U04 小さな直しの束（U02・U03 の判断 1〜5）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝 `dev/post-sg1`。凍結の木は U03 の後の `192c259`。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】は U01 と同じ。

## 1. 要約

| 判断 | 中身 | U04 でしたこと |
|---|---|---|
| 1 | `sync_stops` は Runner が試行ごとに呼ぶ。呼び忘れが閉じた側に倒れるよう、WP2-12 の統合の条件 10 に「呼ばずに試行を始める試験が失敗すること」を足す | `WP2-08_COST_ENGINE.md` 6 章の 10 を直した。STATUS への追跡は 6 章（取り込み）に書いた |
| 2 | E_INTEGRATION.md の同じ文も直す | `docs/design/phase-0/E_INTEGRATION.md` 3.4「さまざまな場合の扱い」の表の「ストリーミングの途中の切断」の行を直した |
| 3 | 再開の op が scope の止めをすべて消す形でよい。文書に書く | `WP2-08_COST_ENGINE.md` 3.1 に段落を足した |
| 4 | CLI の容量の制限の一覧に `SetBudgetStop` を入れる（閉じた側にそろえる） | CLI の `is_new_work`：**再開（`stopped=False`）だけ**を新しい仕事として `LIMITED` で拒む。停止は拒まない（8 章の 1） |
| 5 | 12.1 の残りの指標を足す。打ち切りの理由の出どころと許容誤差の承認は取り込みの章に書く | `stats/cost_quality.py` に `spend_summary`（総額・平均・中央値・p90・最大値）と `costliest_failures`。6 章に書いた |

- **追加（Q05 の点検、2.1）**：②の Q05（agent-core-evidence `claude/q05-evidence` `626367b`）の R1〜R6。R4（1 つの超過を OVERRUN の記録に 2 回書く）だけ code を直し、ほかは試験を足して閉じていることを確かめた。
- code の commit：`acca088`（判断 4・5）、`4522ba2`（Q05 の R1〜R6）。試験 22 件（`tests/unit/test_u04_small_fixes.py` 12、`tests/unit/test_u04_q05_followups.py` 10）。変異は 12 件と、Q05 の分 8 件（両 UID とも、当てられた 6 件すべて KILLED、2 件は当てる場所が無い。3.1）。回帰は両 UID で 6387 passed。

## 2. 再現・訂正・試験・変異の表

| 項目 | 再現（凍結の `192c259`、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| CLI の再開（判断 4） | `LIMITED` で再開の op が通る（`test_a_budget_resume_is_refused_at_the_capacity_limit`・`test_a_batch_with_a_resume_is_refused_whole` が赤） | `agent_core_cli/environment.py`：`is_new_work(op)`（`NEW_WORK_OWNER_OPS` か、`SetBudgetStop` の再開）。`Session._owner_ops` はこれで判定 | 再開は `LIMITED` で拒否（何も当てない）、停止は `LIMITED` でも通る、`WARNING` では再開も通る、停止と再開の組の batch は全体を拒否、上限の op は前のまま拒否 | N1〜N3 |
| 12.1 の指標（判断 5） | 関数が無い（`AttributeError`。8 件が赤） | `spend_summary`：総額・平均・中央値（偶数の件数は中の 2 つの平均）・p90（最近接順位：小さい方から ceil(0.9 n) 番目。整数だけで計算）・最大値。試行が 0 件なら値は `None`。`costliest_failures`：成功しなかった試行を費用の大きい順に n 件（同じ費用は試行の ID の順）。成功は入れない | 10 件の例（総額 4,600、平均 460、中央値 450、p90 800、最大 1,000）、p90 の 4 つの件数、0 件、負と bool の拒否、費用の大きい失敗の一覧（同じ費用の順、0 件、全部、負の件数の拒否） | S1〜S6、F1〜F3 |

- 凍結の木での赤：`scripts/red.sh` で、両 UID とも 10 failed、2 passed。緑の 2 件は前からの振る舞い（停止は `LIMITED` でも通る、`WARNING` では通る）。

### 2.1 Q05 の R1〜R6（凍結の木は `acca088`）

| Q05 | 再現（凍結の `acca088`、両 UID） | 訂正 | 試験（`test_u04_q05_followups.py`） | 変異 |
|---|---|---|---|---|
| R1 止まった元のホームで、精算額＝運んだ額ちょうど | 緑（U02 で、止まった元のホームの解決は精算額によらず今のホームを止める） | なし | `test_r1_a_stopped_origin_settled_exactly_at_the_carried_amount_stops_the_tip`（950＋UNEXPLAINED 50＝1,000） | Q9'（Q9 の当て直し） |
| R2 2 つの元のホーム（前が上、後が下） | 緑（U02 で、停止は今のホームの台帳の止めで、後の解決では消えない） | なし | `test_r2_a_later_resolution_below_does_not_lift_an_earlier_stop`（後の解決と `repair` の後も止まったまま、上限は使った分） | Q10'（Q10 の当て直し） |
| R3 請求額だけの道で予約＋1 | 緑（U01 の直しのまま） | なし | `test_r3_a_stated_bill_one_micro_above_the_reservation_is_an_overrun`（5,001：保留 5,001、OVERRUN 1、止まる） | Q1 |
| R4 1 つの超過を 2 回記録 | **赤 3 件**：精算 8,000 で `[3000, 3000]`、8,001 で `[3000, 3001]`、9,000 で `[3000, 4000]` | `sqlite_ledger._record_cost`：精算の時の差額を「精算額 − max（予約、記録済みの下限）」にし、正の時だけ書く（止めもその時だけ足す）。記録の形式は変えていない | `test_r4_one_excess_is_recorded_once`（8,000 → `[3000]`、8,001 → `[3000, 1]`、9,000 → `[3000, 1000]`）、`test_r4_a_settlement_above_the_reservation_without_a_lower_bound_is_one_overrun`（前のまま 1 件） | R4a〜R4c |
| R5 元のホームのほかの予約に UNEXPLAINED、運んだ額以下で精算 | 緑（U02 の `sync_stops` と `resolve` で閉じている） | なし | `test_r5_an_unexplained_elsewhere_in_the_origin_stops_the_tip`（`sync_stops` で止まる。解決の後も）、`test_r5_without_sync_stops_the_resolution_stops_the_tip` | （U02 の X1・X4） |
| R6 T04-F3 | 緑（U02 で直した） | なし | `test_r6_the_s3_experiment_is_not_completable`（`EXPERIMENT_STOPPED`） | （U02 の X11） |

- 凍結の木での赤：`scripts/red.sh acca088` で、両 UID とも 3 failed（R4 の 3 件）、7 passed。
- Q05 の場面の「受け入れの残り 8,700」（R5）は U01 の木での値。今の木では今のホームが止まり、`admit_trial` は `LEDGER_BLOCKED`【実験】。
- R4 の直しで、精算額が記録済みの下限と同じなら、精算の時に新しい OVERRUN の記録も止めも足さない。報告の時に止めてあるので、普通は止まったまま。オーナーが報告と精算の間に再開していれば、再開のままになる（同じ超過は調べ終わっているため）【確認済み：code を読んだ】。**U11 で訂正（P120 #1）**：この文は下限の道（最終でない報告）でだけ正しかった。最終の報告の道では、報告の時に費用（`spent_micro`、`spent_known=1`）が記録されるのに、精算は `max(予約, 下限)` と比べていたので、同じ超過をもう一度記録して止めていた。U11 から、精算は `max(予約, 下限, 記録済みの費用)` と比べる。最終の報告の道でも、1 つの超過は 1 回だけ記録され、再開の後の同じ額の精算では止まらない（`tests/unit/test_u11_p120_fixes.py`）。scope の上限についての OVERRUN の記録（`_check_overrun`）は、費用が変わるたびに「その時に上限を超えている」ことを書く出来事の記録で、前からのまま。差額を足し合わせる読み手は今の `src/` に無い（Q05 の R4 の (b)）。U01 の文書 7 章の「それぞれの差額」は、この直しで「予約を超えた分と、精算で増えた分」になった。

## 3. 変異の試験【実験】

`mut/muts_u04.py` の 12 件を `tests/unit/test_u04_small_fixes.py` に対して両 UID で。**仕様 12 件、各 UID の KILLED 12 件**（突き合わせた）。

| 名 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| N1 | 再開を新しい仕事にしない | KILLED | KILLED |
| N2 | 停止も新しい仕事にする | KILLED | KILLED |
| N3 | batch の全部が新しい仕事のときだけ拒む | KILLED | KILLED |
| S1 | 費用を検査しない | KILLED | KILLED |
| S2 | 平均を n＋1 で割る | KILLED | KILLED |
| S3 | 偶数の中央値を上の値にする | KILLED | KILLED |
| S4 | p90 の順位を切り捨てる | KILLED | KILLED |
| S5 | p90 を 1 つ上の順位にする | KILLED | KILLED |
| S6 | 最大値を 2 番目にする | KILLED | KILLED |
| F1 | 費用の小さい失敗を並べる | KILLED | KILLED |
| F2 | 同じ費用の順を逆にする | KILLED | KILLED |
| F3 | 負の件数を受け入れる | KILLED | KILLED |

### 3.1 Q05 の変異（Q1・Q9・Q10）と R4 の変異【実験】

`mut/muts_u04_q05.py` の 8 件を、`test_u04_q05_followups.py`・`test_u01_budget_overrun.py`・`test_u02_ledger_stop_resume.py` に対して両 UID で。両 UID の結果は同じ。

| 名 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| Q1 | Q05 のまま：下限が予約＋1 でも OVERRUN にしない | KILLED | KILLED |
| Q9 | Q05 のまま（U01 の `ORIGIN_BLOCKED` の行） | NOT APPLIED | NOT APPLIED |
| Q10 | Q05 のまま（U01 の `_stopped`） | NOT APPLIED | NOT APPLIED |
| Q9' | 同じ弱め方を U02 の `resolve` に：止まった元のホームで精算額＝運んだ額なら今のホームを止めない | KILLED | KILLED |
| Q10' | 同じ弱め方を U02 の `repair` に：止まった今のホームの上限を、最後の解決だけで決める | KILLED | KILLED |
| R4a | 精算の時の差額を予約から数える（前の形） | KILLED | KILLED |
| R4b | 記録済みの下限を見ない | KILLED | KILLED |
| R4c | 境目：記録済みの額ちょうどの精算を新しい超過とする | KILLED | KILLED |

- Q9・Q10 は、U01 の code の行が U02 で置き換わり（`ORIGIN_BLOCKED` と鎖から導く停止を、台帳の止めに置き換えた）、当てる場所が無い。同じ弱め方を今の場所に当て直したのが Q9'・Q10'（D118 の引き継ぎの 5 章の 6 と同じ扱い）。当てられた 6 件は、各 UID で 6 件 KILLED。

## 4. 回帰と静的な検査【実験】

- 木：`4522ba2` の git clone 2 つ。印と走らせ方は U01 と同じ（背景で順に、`sigdfl.py`）。
- 作業の環境が途中で再起動した。最初の回（`acca088`、両 UID で 6377 passed）は判断 4・5 の分だけで、R1〜R6 の前。R1〜R6 の後の回は、再起動で一度止まり、再起動の後（2026-12-07 20:11 UTC、起動は 20:09 UTC）に同じ命令が初めから走り直した。その記録（JUnit の時刻 20:11・20:20 UTC）だけを使う。
- 結果：UID 0 は 6387 passed、141 deselected（504.98 s）、rc 0。UID 1000 は 6387 passed、141 deselected（507.86 s）、rc 0。JUnit は両 UID で tests 6387、failures 0、errors 0、`test_u04_` の 2 file で 22 件。U03 の後の 6365 に 22 件を足した数と一致する。記録の先頭の `SigIgn` は `0000000001001000`。
- 静的な検査（`static.sh`、`4522ba2` の clone）：ruff format --check（411 files already formatted）・ruff check・mypy（411 source files）・`PYTHONPATH=src lint-imports`（10 kept）・`secret_scan` の worktree・index・commit、すべて rc 0。
- 守るもの：守るクラスは 11 SAME。c6_foundation と tests/support の e6 の 7 file は `git diff c15d399` で差分なし【確認済み】。

## 5. 文書の直し

| 文書 | 節 | 直したこと |
|---|---|---|
| `docs/design/phase-0/E_INTEGRATION.md` | 3.4 さまざまな場合の扱い（表の「ストリーミングの途中の切断」の行） | 「`hold` は上限のまま」を「上限の見積もりと下限の大きい方。下限が見積もりを超えたら OVERRUN を記録し、新しい予約を止める」に（判断 2） |
| `docs/design/phase-2/WP2-08_COST_ENGINE.md` | 3.1 | 再開は scope の止めを理由によらずすべて消すこと、その理由（オーナーの意図した操作、`BUDGET_RESUME` の監査に残る）、止めの元の台帳の記録は消えないこと、CLI の容量の制限での扱い（判断 3・4） |
| 同 | 6 章の表の 10 | 呼び忘れが閉じた側に倒れること：`sync_stops` を呼ばずに試行を始める道を作らず、それを試す試験を WP2-12 の受入に入れる（判断 1） |

## 6. 取り込みの章（①が A・B に入れる時の追跡の項目）

①が dev/post-sg1 を A・B に取り込む時に、STATUS の追跡の行へ入れる項目【提案】：

1. **WP2-12 の統合の条件 10**（判断 1）：Runner は試行ごとに `sync_stops` を呼ぶ。呼ばずに試行を始める道を作らず、呼ばずに始めようとする試験が失敗することを WP2-12 の受入の試験にする。
2. **打ち切りの理由の出どころ**（判断 5）：`stats/cost_quality.TrialCost.censoring`（`BUDGET_CAP`・`OTHER`）を Runner の記録のどこから決めるかは WP2-12 で決める。決まるまで、12.2 の値は感度の分析としても使わない。
3. **照合の許容誤差**（判断 5）：`cost/reconciliation.Tolerance` の値（1.00 と 2 %）は PROVISIONAL。オーナーの承認は WP2-08 の受入の時に聞く。
4. 再開の op（`SetBudgetStop`、`stopped=False`）は CLI の容量の制限で新しい仕事として扱う（判断 4、8 章の 1）。
5. U01〜U03 の判断を仰ぐ点のうち、設計担当が決めたもの（U02・U03 の判断 1〜5）は、この文書と U02・U03 の文書に記録した。

## 7. 外部の契約

- 足したもの：`agent_core_cli.environment.is_new_work`、`stats.cost_quality.spend_summary`・`SpendSummary`・`costliest_failures`・`CostlyFailure`。
- 変えた振る舞い：CLI で、`LIMITED` のとき予算の再開の owner の op を `CapacityLimitedError` で拒む。
- 変えていないもの【確認済み】：記録の形式、既存の関数の形、`NEW_WORK_OWNER_OPS` の中身。

## 8. 判断を仰ぐ点

**設計担当の決定（2026-12-08、U04 の報告の後）**：
- 判断 4 はこの読み方でよい。新しい仕事として `LIMITED` で拒むのは再開（`stopped=False`）だけ。**停止は安全のための操作なので、どんな上限でも拒まない**（P-2 の「停止・キャンセル・照合・復旧は拒まない」と同じ理由）。**U11 で訂正（P120 #5）**：正しくは「停止だけの batch は、どんな上限でも通る」。新しい仕事（再開、上限など）と停止を混ぜた batch は、全体を拒む（部分的に当てない）。その時の拒否の文には「停止は単独で送る」（`STOP_ALONE`）を付ける。owner の scope の再開（`ResumeScope`）も、予算の再開と同じく新しい仕事として拒む（P120 #8）。「停止は `LIMITED` でも通る」試験は `test_a_budget_stop_is_never_refused_at_the_limit`（U04 から）【確認済み】。
- p90 は最近接順位（補間なし）でよい。**定義：費用を小さい順に並べ、ceil(0.9 n) 番目の値（整数だけで計算）。** 境目の試験は件数 1・10・11（U05 で 11 を足した）・2・9・20（`test_p90_is_the_nearest_rank`、`test_the_actual_cost_summary`）。

以下は報告の時点の問い（上の決定で閉じた）。

1. **判断 4 の読み方**：指示は「一覧に `SetBudgetStop` を入れる（閉じた側にそろえる）」。op の型をそのまま一覧に入れると、停止（`stopped=True`）まで `LIMITED` で拒まれ、止めたい時に止められない（開いた側）。容量の制限の決まり（P-2：停止・キャンセル・照合・復旧は拒まない）に合わせ、**再開だけ**を新しい仕事とした。型ごと入れる形にするなら指示がほしい。
2. p90 は最近接順位（補間なし、整数）にした。補間する定義がよいか。
