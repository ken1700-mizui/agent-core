# D59：E-6 の限定の実装（I-1・I-2）の報告

> 文書の状態：**DRAFT**（R-1 の独立の審査を待つ）　作成：2026-11-30　根拠：D59（オーナーの指示）
>
> この文書は、D57 を実装の基準とし、D58-01〜06 を拘束の条件として行った限定の実装の記録です。
>
> **主張しないこと：**
> - D58 の指摘が解消したとは、この文書では判定しません。判定は R-1 とオーナーが行います。
> - 実環境の時間の性能は測っていません。偽の時計の試験は、規則の正しさを示すだけで、1 000 ms の予算の成立を示しません。
>
> **変わらないこと：**
> - E-5 の正式な受入は変わりません。
> - SG-1 は受け入れていません。Phase 2 は 15 の WP のうち 9 が完了です。
> - E-6 の環境の用意、正式な実行、破壊的な試験、NV-1 の実行、CI、費用、証拠の upload は承認されていません。

## 1. 開始の状態とオーナーの判断

| 項目 | 内容 |
|---|---|
| 開始のコミット | `impl/phase-2-evaluation` の `9a9aa8a56a96a489477decfa72abf77ddd1b1c25`。手元とリモートの一致を確認。作業ツリーはきれい |
| オーナーの判断（D59） | 次のことを承認：<br>- D58 の条件つきの受入（READY FOR LIMITED IMPLEMENTATION AUTHORIZATION）<br>- D57 を実装の基準とすること<br>- I-1・I-2 の限定の実装<br>- 合成のデータでの手元の確認<br>- 診断の記録の案 A の採用<br>- 実装のコミット 2 回と push 1 回 |
| 拘束の条件 | D58-01〜06（D59 の指示文に書かれた内容）。D58 の報告そのものは、この session で受け取っていない（指示文が条件を直接定める） |

## 2. I-1 の実装（コミット `c9f6449`）

| 群 | 内容 | 主な場所 |
|---|---|---|
| G1 時間 | 新しい登録は `timing: 2`。`deadline_boot_ms` ＝ B ＝ 登録 ＋ 期限 ＋ 猶予（正の余裕なし）。`final_bound_boot_ms` ＝ H ＝ B ＋ 1 000 ms | `supervisor.py` の `register`（`"timing": TIMING_VERSION`、880 行付近）、`TIMING_VERSION`（145 行） |
| G1 執行の順序 | 周期ごとに、期限に達した対象を期限の早い順に先に処理する（`_dispatch_due`）：<br>1. 観測<br>2. メンバーの読み取り<br>3. 識別に結び付いた kill<br><br>記録はこの後に書く。判断は同じ観測で行い、再観測も再 kill もしない。到達した対象はすべて毎周期処理する（飢餓なし） | `_dispatch_due`（1142 行）、`tick`（1117 行）、`_enforce` |
| G1 目覚め | 「処理の後に 1 秒眠る」を次に置き換えた：<br>- 前の周期の**開始**から数えた周期と、最も早い B の早い方まで眠る<br>- 予約と登録が `Event` で起こす | `next_wait_s`（1173 行）、`wait_next`（1189 行）、`__main__.py` の `enforce` |
| G2 観測 | 判断ごとの `basis` を記録する：<br>- 確認には `confirmation_basis`、閉鎖には `closure_basis`<br>- 判断に使った観測と時刻<br>- `_ended` の分岐と補助の事実<br>- `not_observed`・`not_applicable` とその理由<br>- 条件つきの要求の参照<br>- kill の試みの回数<br><br>L1 の判断の分岐は変えていない | `_ended_why`（557 行）、`_obs_doc`（628 行）、`_request_ref`（666 行）、`_confirmed`（697 行）、`_kill_timed`（727 行） |
| G3 診断の記録 | 案 A。別の認証されたファイル `<record>.diag`。<br>- MAC の領域は行用と head 用で別（主の記録の v2 とも別）<br>- genesis を主の記録の `record_id` に結び付ける<br>- 上限：待ち行列、行の大きさ、ファイルの容量<br>- 書き込みは専用のスレッドで行う<br>- 完全性は begin と seal の番号の照合で確かめる | `diagnostic.py`（`DiagnosticWriter`・`verify_diagnostic`） |
| G3 移行 | 読むだけの移行の検査（`check-transition` の命令）と、排他（drain の門） | `transition.py`、`record.py` の `inspect`（188 行）、`_old_format_open`（1063 行）、`_refuse_while_draining`（1085 行） |
| G4 回帰 | 偽の cgroup・偽の時計・一時ディレクトリだけの試験 | `test_d59_supervisor_timing.py`（22 件）、`test_d59_diagnostic_and_transition.py`（20 関数、parametrize を含め 23 件） |
| E-5 の判定（J3） | 過去の余裕（1 000 ms）は、`timing` のない過去の記録にだけ当てる | `tests/support/e5_judge.py` の `ds_margin_ms` |

## 3. I-2 の実装（この報告と同じコミット）

| 内容 | 場所 |
|---|---|
| J1・J2・J3 の判定、作業の全体の終了（同じ識別の EMPTY を優先。trace は全メンバーの exit が完全な時だけ）、帰属（TID → TGID、寿命、再利用、cgroup の識別、窓の完全性。証明できなければ `actor_unknown`）、DQ-8 の出力の判定、事前の確認（PF-01〜15）、診断の記録の判定、上限つきの実行の門（fail closed）、緊急の停止を証拠にしない規則 | `tests/support/e6_evidence.py` |
| NV-1 の照合（実行しない）：<br>- 履歴の 388 件の一覧の厳密な確認<br>- JUnit の識別ごとの結果<br>- 再利用の条件（コミット、識別と parameter、選択の条件、成功、その後の変更）<br>- 証拠がなければ 388 件すべてを対象にする | `tests/support/nv1_match.py` |
| DQ-8 の偽陽性を防ぐ固定の診断のプログラム `diag.tmpfs_limit_v2`・`diag.tmpfs_noexec_v2`。前提（tmpfs であること、試しの書き込み、写しと `cmp` の一致、chmod）を先に確かめ、期待する原因（ENOSPC、EACCES）だけを合格とする。E-5 の既存のプログラムは変えていない | `src/agent_core_broker/docker_backend.py`（159・170 行） |
| E-6 の実環境の試験（印 `e6`）：<br>- 事前の確認<br>- J1・J2<br>- 診断の記録の完全性<br>- DQ-8 v2<br><br>既定では選ばれない。選ばれても、許可（`AGENTCORE_E6=1`）と上限（`AGENTCORE_E6_BOUNDS`）がなければ失敗する。**実装しただけで、実行していない** | `tests/unit/test_e6_real_env.py`、`pyproject.toml`（印）、`tests/conftest.py`（別の区分） |
| 合成の証拠での試験 | `tests/unit/test_d59_e6_evidence.py`（26 関数、parametrize を含め 48 件） |

## 4. D58-01〜06 の対処（R-1 の審査の対象）

| 条件 | 実装 | 試験 |
|---|---|---|
| D58-01 測定の境界 | 次の時刻を、それぞれ別の値として記録する：<br>- `wake_ns`（目覚め）<br>- `kill.dispatch_ns`（その対象の処理の開始）<br>- `kill.start_ns`・`kill.return_ns`（失敗も含む）<br>- 観測の `start_ns`・`end_ns`<br>- `u_term_ns`（同じ識別の EMPTY の観測の終わり＝保守的な上限）<br>- 確認の記録の永続の完了（診断の記録の `persisted`）<br><br>L3 の J1 は Q・J・L を区間として計算し、E は一度だけ（宣言の値 ＋ 登録の時刻の切り捨て 1 ms）数える。負の Q は不合格、負の J は未確認、L は max(0, …)。欠落とあいまいさは未確認 | `test_the_request_records_the_actual_operation_times_in_order`、`test_a_kill_write_is_never_a_confirmation_even_when_the_workload_ends_during_it`、`test_j1_*`（7 件） |
| D58-02 J2 | 基準は、その停止の episode の最初の試み（KILL_REQUESTED の `kill.start_ns`）。<br>- 再試行と再起動で基準は変わらない<br>- 失敗した試みは数を記録し、診断の記録にも残す<br>- `kill_at_ms`（L1）の意味は変えていない<br>- 要求のない KILLED は `not_applicable` と、episode の始まりの連番<br>- 遅れて正当に確認された KILLED も、J2 は不合格 | `test_failed_attempts_stay_in_the_evidence_and_the_reference_is_the_first`、`test_the_reference_survives_a_restart`、`test_a_late_valid_confirmation_is_killed_and_keeps_its_late_times`、`test_a_killed_without_a_stop_request_names_where_its_episode_began`、`test_j2_*` |
| D58-03 優先と crash | 識別・inode・所有の検査は省いていない。永続化の順序の変更は 1 つだけ：<br>- 期限の到達した対象では、`members` の記録を kill の**後**に書く（以前は前）<br>- 読み取りと名前空間の init の判定は kill の前に行う<br><br>登録と開始の確認の永続化（durable）は変えていない。crash の点は 6 章 | `test_every_due_target_is_killed_before_any_record_of_the_cycle`、`test_a_target_that_resists_never_starves_a_later_one`、`test_two_targets_due_in_the_same_cycle_are_both_stopped`、`test_crash_*`（2 件）、`test_a_record_that_breaks_*` |
| D58-04 drain と排他 | 読むだけの検査は次をすべて確かめる：<br>- ロックが空いている（動いている DS がない＝受付の経路がない）<br>- 記録の検証<br>- 部分の行がない<br>- 古い形の登録・予約が残っていない（状態の名前だけでなく、保存した期限の前の EXPIRED_UNSEEN を含む）<br>- 実際の cgroup が ABSENT・EMPTY<br><br>新しい DS も、古い形が残る間は新しい時間の作業を拒否する（`UNAVAILABLE`）。保存した期限は書き換えない | `test_a_historical_deadline_is_kept_and_new_timing_waits_for_the_drain`、`test_the_check_*`・`test_*historical*`・`test_a_label_alone_is_not_enough_the_cgroups_are_read`・`test_a_partial_last_line_is_not_ready` |
| D58-05 診断の記録 | 行と head の MAC の領域は、互いにも主の記録とも別。<br>- genesis で主の記録の id に結び付ける<br>- 主の記録への参照がない場合は理由を記録する<br>- 上限：行 4 096 バイト、待ち行列 1 024、ファイル 8 MiB（容量は終わりの行のために予約しておく）<br>- 超えた分は数え、`overflow`・`oversize`・`exhausted` の行として残す（黙って捨てない）<br>- `submit` は I/O をせず、待たない。fsync は専用のスレッドで行う<br>- seal は上限のある待ち行列の外に置き、決して止まらない<br>- 失敗は L1 に影響しない。L1 に再生しない<br>- 完全性：番号 n を begin から seal まですべて、head が最後の行を指すこと、数え上げた損失が 0。有効な前半だけ、seal なし、後ろの欠け、溢れはすべて不完全 | `test_d59_diagnostic_and_transition.py` の 15 件（認証、改ざん、前半だけ、後ろの欠け、待ち行列の溢れ、大きすぎる行、容量の枯渇、fsync の失敗、スレッド、L1 との分離、主の記録への影響なし、削除の行） |
| D58-06 DQ-8 | v2 の 2 つのプログラムと、出力の判定（前提の失敗や無関係な失敗を合格にしない） | `test_the_strengthened_dq8_programs_exist_beside_the_old_ones`、`test_tmpfs_limit_passes_only_on_the_expected_cause`（7 件）、`test_noexec_passes_only_on_eacces_after_a_checked_copy`（6 件） |

## 5. DL-1 の時間の実装と測定の意味

- **B 以前の通常の強制の停止はない：**
  - 判定は `now_ms >= deadline_boot_ms`。
  - BOOTTIME を ms に切り捨てるので、効果として B より早くならない。
- **H は記録するだけ：**
  - H（B ＋ 1 000 ms）は記録するだけで、L1 の判断には使わない。
  - J1 は L3 が判定する。
- **即時の安全の停止の経路は変えていない：**
  - boot の違い
  - 開始の窓・期限の後のプロセス
  - 停止の後・release の後のプロセス
  - 予約の中のプロセス
  - FAIL_SAFE
  - 確認できない開始
- **kill の書き込みの成功は終了の証明にしない。** 同じ周期で確認しない（偽の環境で、書き込みの中で終わる場合も KILL_REQUESTED のまま）。
- **測っていないもの：** Q・J・L・E の実測値、環境の上限（PF-13〜15）。偽の時計の試験は、時間の予算の成立を示しません。

## 6. crash と永続の記録

| 点 | 状態 | 再起動の後 | 試験 |
|---|---|---|---|
| CP-1 | 期限に達した対象を kill した後、記録の前 | 記録は ATTACHED のまま。cgroup は EMPTY で期限の後なので、EXPIRED_UNSEEN（`observed_empty`）として閉じる。確認した停止（KILLED）とは主張しない。D59 より前の順序（kill の後、KILL_REQUESTED の前の crash）と同じ結果 | `test_crash_after_the_dispatched_kill_before_any_record` |
| CP-1' | 同上で、`members` が未記録 | 後で ABSENT になると、記録したメンバーがないので推論ができない。KILL_UNCONFIRMED の側に倒れるか、EMPTY の読み取りで確認する（fail closed） | 規則による（5 章の推論の条件） |
| CP-2 | KILL_REQUESTED の後、KILLED の前 | UNCONFIRMED_STOP。新しい作業は拒否し、確認まで続く | `test_crash_after_the_request_keeps_new_work_refused_until_confirmed` |
| CP-3 | 記録の書き込みの失敗 | `broken` になり、FAIL_SAFE の健康の状態になる（新しい作業は拒否）。執行はメモリで続く | `test_a_record_that_breaks_never_stops_enforcement_and_refuses_new_work` |
| CP-4 | 操作の後、診断の行の前 | その行は欠け、収集は不完全になる。他の主体の推論はしない | `test_a_valid_prefix_without_its_seal_is_incomplete` ほか |

**期限の違反の後の扱い：** 試みは続けます。要求、試み、遅れた確認の時刻は記録に残ります。費用の保留と OUTCOME_UNKNOWN（P1 の側）は変えていません（既存の `test_wp2_04_p5.py::test_item4_*`・`test_item5_*` が成功）。

## 7. 過去の記録との互換と drain

- `timing` のない記録は、保存した `deadline_boot_ms`（B ＋ 過去の余裕）のまま執行する。今の余裕を引かない（`test_a_historical_deadline_is_kept_*`）。
- 古い形が残る間は、新しい時間の予約・登録を拒否する（混在の運用をしない）。移行の規則は実装していない。
- 新しい項目は既存の事象の入れ子だけで、`_ms` で終わる名前を状態に写さない。新しい事象の種類は加えていない。主の記録の MAC v2 と再生は変えていない。
- 診断の記録は別のファイルで、主の記録の読み手は開かない（`test_a_damaged_diagnostic_file_never_affects_the_main_record`）。

## 8. 試験の一覧

**新しい試験：**
- `test_d59_supervisor_timing.py`（22）
- `test_d59_diagnostic_and_transition.py`（23）
- `test_d59_e6_evidence.py`（48）
- `test_e6_real_env.py`（5、実装のみ。実行していない）

**再利用した既存の試験（変えていない）：**
- `test_sr01_deadline_supervisor.py`、`test_d30_01_reservation_kill.py`、`test_d32_stop_window.py`、`test_d39_r02_lost_target.py`、`test_d41_identity_and_unknown_start.py`、`test_e5_r03_a1_parent.py`、`test_sr_sandbox_remaining.py`、`test_wp2_04_p5.py`
- E-5 の判定の試験群（`test_e5_d28_judge.py` ほか）

## 9. 手元の確認の結果（すべて非 root、Docker・systemd・ネットワークなし）

| # | 命令（要旨） | 結果 |
|---|---|---|
| 1 | `pytest -m "not privileged"`。DS の既存の 8 ファイル（変更の後） | 160 成功、1 除外 |
| 2 | 同。E-5 の判定の 4 ファイル | 181 成功 |
| 3 | 同。D59 の I-1 の新しい 2 ファイル | 45 成功 |
| 4 | 同。Supervisor・E-5 の判定・supervisor_world を使う 20 ファイル | 467 成功、33 除外（e5） |
| 5 | 同。docker_backend・conftest・E-5 の判定を参照する 22 ファイル | 312 成功、102 除外（sandbox 56、e5 41、e6 5） |
| 6 | 同。D59 の新しい 4 ファイル（最終） | 93 成功、5 除外（e6） |
| 7 | `pytest -m e6 tests/unit/test_e6_real_env.py`（許可なし） | 5 件とも許可の確認で失敗（fail closed。Docker と証拠には触れていない） |
| 8 | ruff check、ruff format --check | 合格 |
| 9 | mypy（設定の全範囲、313 ファイル） | 合格 |
| 10 | import-linter | 10 契約を維持、違反 0 |
| 11 | 秘密情報の検査（index、コミット） | 0 件 |

**途中の失敗（修正済み）：**
- 予約に期限がないことによる KeyError（7 件。I-1 の自分の誤り）。
- seal が満杯の待ち行列で止まる設計の誤り（試験が止まった。seal を待ち行列の外に移して解消）。
- 自分の試験の期待の誤り 2 件（偽の環境で init が記録されること、行の数）。

**通常の pytest の全件は実行していません。**

## 10. 実行していない試験と、環境に依存する確認

1. E-6 の実環境の試験 5 件（印 `e6`）。DQ-8 v2 の 2 つのプログラムは、実の Docker で一度も動かしていません。
2. **実装していないもの**（破壊的、または root による故障の注入が要り、別の承認が要る）：
   - FC-01〜09 と SV-01〜04 の実環境の試験の部品
   - 別の UID の inbox
   - 予約の段階の実の停止
   - 資源の枯渇
   - 逃げ道の探索
   - tracefs の収集の部品（`record-tgid`、cgroup の tracepoint）。判定の部品だけを実装した
3. Q・J・L・E の実測（PF-13〜15）。対象のカーネルの tracepoint の対応。
4. NV-1：証拠がないので、388 件すべてが対象のままです（実行していない）。
5. E-5 の固定の 41 件と sandbox の 56 件は、この変更の後に実環境で実行していません。

## 11. 変更したファイル

**I-1（`c9f6449`）：**
- `src/agent_core_supervisor/__main__.py`
- `src/agent_core_supervisor/diagnostic.py`（新規）
- `src/agent_core_supervisor/record.py`
- `src/agent_core_supervisor/supervisor.py`
- `src/agent_core_supervisor/transition.py`（新規）
- `tests/support/e5_judge.py`
- `tests/unit/test_d59_diagnostic_and_transition.py`（新規）
- `tests/unit/test_d59_supervisor_timing.py`（新規）

**I-2（この報告のコミット）：**
- `src/agent_core_broker/docker_backend.py`
- `tests/support/e6_evidence.py`（新規）
- `tests/support/nv1_match.py`（新規）
- `tests/unit/test_d59_e6_evidence.py`（新規）
- `tests/unit/test_e6_real_env.py`（新規）
- `tests/conftest.py`
- `pyproject.toml`（印だけ）
- `docs/reviews/D59_E6_IMPLEMENTATION.md`（新規）
- `docs/STATUS.md`
- `docs/decisions/OWNER_DECISIONS.md`

## 12. R-1 に見てほしい点

1. `_dispatch_due` と `_enforce` の分担：判断が同じ観測に基づくこと、再観測と再 kill がないこと、`_seen_here` の扱い。
2. `members` の記録の順序の変更（CP-1'）の安全性。
3. drain の門で、EXPIRED_UNSEEN を保存した期限まで「開いている」とする判断。
4. 診断の記録の完全性の定義（番号と seal）と、上限の値。
5. `next_wait_s` が、DS の健康の状態の計算と、要求のスレッドのロックの保持を J に含めること。
