# D33：E-5 の実行の前の最終の確認

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-29　承認：D33
> GitHub Actions は実行していません。実行の承認は、この報告の確認の後です。
> 製品のコード（`src/`）、workflow（`.github/`）、固定の 41 件、必須の証拠 19 項目、D32 の修正は変えていません。
> **製品の不具合の可能性を 1 件見つけました（2 章）。製品の設定の変更が必要になりうるため、修正の範囲を広げずに報告します。**

## 1. 開始の状態

開始の SHA `d5c273d` は、リモートの `impl/phase-2-evaluation` と一致しました。作業ツリーに変更はありませんでした。`main` は `d0b8635`、Phase 1 は `cfb31bf` で、どちらも一致しました。

## 2. 報告：主プロセスだけの異常終了で、期限が守られない可能性（製品の不具合の候補）

### 2.1 内容

前提は 2 つです。

- A1 では、コンテナのプロセスが DS の unit の cgroup の中にあります。
- unit の設定（`deploy/deadline-supervisor/agentcore-deadline-supervisor.service`）は `KillMode=control-group` で、`KillSignal`・`TimeoutStopSec`・`SendSIGKILL` は既定のままです。

systemd の文書の既定の動きでは、DS の主プロセスが異常終了すると、次のように進みます。

1. 再起動の前に、unit の cgroup に残るすべてのプロセスへ SIGTERM を送ります（この SIGTERM は journal に記録されません）。
2. cgroup が空になるまで、最大 `TimeoutStopSec`（既定 90 秒）待ちます。
3. その後 SIGKILL を送り、それから再起動します。

この間、DS は動いていません。

### 2.2 この環境での確かめ

E-5 と同じイメージ（`busybox@sha256:a7dbc319…`）と、同じ固定のプログラム（`diag.ignore_term`）を使いました。コマンドは `timeout -s KILL 12 sh -c "trap '' TERM; while :; do sleep 1; done"` です。

起動の後に、コンテナのすべてのプロセスへ SIGTERM を送りました（systemd の動きを模したもの）。結果は次のとおりです。

- コンテナの中の時間切れを見張る `timeout` のプロセスが消えました。
- プログラムは、時間切れの 12 秒を過ぎた 16 秒の時点でも動いていました（`Running true`）。

### 2.3 予想される結果（実環境では未確認）

SIGTERM を無視するプログラムの実行中に DS の主プロセスだけが異常終了すると、次のことが起こりえます。

- コンテナの中の時間切れが失われ、コンテナは systemd の SIGKILL（最大で約 90 秒の後）まで動き続けます。
- その間 DS は再起動しないので、期限で止められません。
- 期限（この試験では登録から 14 秒）を、数十秒超えて動く可能性があります。

### 2.4 重要度と扱い

- **重要度：HIGH の候補。** 期限の強制は、DS の受入の条件 1・2 と P-5 の 3、8、H、A に当たります。
- **実環境では未確認です。** journal に記録されない SIGTERM の段階や、runner の systemd の版による違いがありえます。
- **E-5 の 4 回目への影響：** 主プロセスだけの異常終了の試験（A）は、この場合に失敗するはずです。期限の内に止まらない、再起動の後の期限の強制がない、原因が不明、のどれかで失敗します。
- **修正の案（実施していません。製品の設定の変更なので承認が要ります）：**
  - unit に `KillSignal=SIGKILL` を設定し、残るプロセスを直ちに止める。
  - または、`TimeoutStopSec=` を短くする。
  - いずれの場合も、E-5 で再び確かめます。

## 3. 異常終了の試験の判定の強制（`e5_judge.judge_crash`）

`CRASH_CHECKS[mode]` のすべてが真の時だけ合格にします。事実が足りない場合も、原因が不明な場合も、不合格です。

| 条件 | 判定の項目 | 合格の条件 |
|---|---|---|
| 異常終了の直前の稼働 | `ran_before_the_crash` | 試験の観測、Docker（Running）、親の cgroup（存在、populated）のすべてが稼働を示す |
| Receipt・コンテナ・PID・cgroup の対応 | `receipt_container_pid_cgroup_correspond` | 次のすべてが一致する：<br>- 記録の登録の Receipt と container が P2 の開始と同じ<br>- 登録の target が親の cgroup の名前と同じ<br>- P2 の PID と Docker の PID が同じ<br>- その PID の `/proc` の cgroup が `<親>/<container>`<br>- 親の所有者が DS の利用者 |
| 停止の原因と終了コードの整合 | `exit_code_matches_the_cause` | 原因が分かっていて、終了コードが 137（どの原因も SIGKILL）、OOM でない |
| 停止の後の cgroup | `cgroup_known_after_the_stop` | 親がない、または親があり populated が偽（読めない・未収集は不合格） |
| 主プロセスだけと unit 全体の区別 | `kill_was_main_only`（A）、`kill_was_unit_wide`・`cause_is_the_unit_wide_request`（B） | A：主プロセスだけに信号。B：ほかのプロセスへの信号があり、原因が unit 全体への要求 |
| 元の期限の維持 | `deadline_kept` | 登録の `deadline_boot_ms` が異常終了の前に読んだ値と同じで、再登録がない |
| 期限の実際の強制 | `deadline_enforced_after_the_restart` | **新しいインスタンス**（開始の後）が、その期限から 3 tick 以内に自分で記録を閉じた（EXPIRED_UNSEEN または停止の要求） |
| Supervisor の停止の条件 | `supervisor_stop_within_its_conditions` | KILL_UNCONFIRMED がない。DS が止めた場合は、要求が期限の窓の中で、確認が要求から 2 000 ms 以内 |
| 原因 | `cause_known` | 原因は journal と記録の証拠からだけ決める（時刻の近さでは決めない）。不明なら不合格 |
| 期限の内の停止 | `container_within_its_deadline` | 期限 ＋ 3 tick ＋ 2 000 ms 以内に止まった |
| 停止の間の拒否と新しいインスタンス | `status_unavailable_while_down`、`new_work_refused_while_down`、`new_instance` | 両方の場合に要求する |

実環境の試験（`test_e5_supervisor_crash_cases.py`）は、次の事実を集めるようにしました。

- 異常終了の前の Docker の状態（Running、Pid）と、登録の期限
- 停止の後の cgroup の状態
- DS の利用者の uid
- 期限の窓の後の記録。上限つきで待ってから読み、新しいインスタンスによる記録の閉鎖を確かめます。待つ時間は判定の条件ではありません

**回帰の試験：** `test_d30_05_crash_judge.py` は 13 件から 44 件になりました。各条件に、正常の例と異常の例があります。主な例は次のとおりです。

- 稼働の 4 通り
- 対応の 7 通り
- 終了コードの 4 通り
- cgroup の 5 通り
- unit 全体の場合
- 期限の 5 通り
- DS の停止の 3 通り
- 2 章の予想の場合

D32 の判定では、この 44 件のすべてが失敗することを確かめました。D31 からある 10 件の試験の関数は、名前と意図を保ちました。そのうえで、新しく必要な事実を足した一つの時系列の上に置き直しました。

## 4. 必須の証拠 19 項目の値と型（`tools/e5/stage_artifacts.py`）

キーがあるかだけでなく、値と型（入れ子を含む）を確かめます。数を求める所に真偽の値は受け付けません。

| 項目 | 確かめる値と型 |
|---|---|
| `e5.xml` | testcase が 1 件以上あり、どれも classname と name を持つ |
| `pytest.log` | pytest の要約の行（`== … in N.NNs ==`） |
| `pytest-exit-code` | 整数 |
| `verdict.json` | `success` は真偽、`problem_codes`・`failed`・`skipped`・`not_run` は文字列の list、`expected`・`ran`・`passed` は整数、`pytest_exit` は整数か null、`a1`・`supervised_docker`・`independent_stop` は文字列 |
| `collection-status.tsv` | 3 列で、状態は collected か failed |
| `runner.txt` | 4 つの見出しと、その後の空でない値 |
| `supervisor-unit.txt` | `MainPID` は数字、`User` は空でない |
| `supervisor-process.txt` | `Uid` は 4 つの数字、`CapEff` は 16 桁の 16 進数 |
| `supervisor-cgroup-tree.tsv` | 3 列：名前、`uid:gid`、8 進数の権限 |
| `supervisor-record-events.jsonl` | 各行の `seq` は整数、`event` は object |
| `a1-ready.json` | `uid` は整数、`unit_cgroup`・`parent` は文字列、`outside` は object |
| `a1-result.json` | `parent_kill` は文字列、`populated_before`・`populated_after` は真偽 |
| `placement.json` | `receipt`・`container`・`cgroup_parent`・`proc_cgroup` は文字列、`pid` は整数 |
| `independent_stop.json` | `deadline_check` は object：`passed` は真偽、`wait_outcome` は文字列、2 つの時間は整数か null。`events` は list、`state` は object |
| `supervisor_crash.json` | `stopped_by` は文字列、`final_state` は object、`states` は文字列の list |
| `ds_restart.json` | `verdict` は object：`deadline_restored`・`abnormal_exit` は真偽、`stop_kind` は文字列。`events` は list、`seq_before_kill` は整数 |
| `natural_exit.json` | `verdict.outcome` は文字列、`state` は object、`events` は list |
| `supervisor_crash_main.json`、`supervisor_crash_unit.json` | `verdict` は object：`passed` は真偽、`failed_checks` は文字列の list、`cause` は文字列。`events` は list、`journal_unit_lines` は文字列の list、`clocks_at_kill` の 3 つの時計は整数、`cgroup_before` は object、`cgroup_after` は object か null |

- **全項目に固有の検査：** 19 項目のすべてに、それぞれの検査があります（「空でない」への後退はありません）。これを試験で確かめました。
- **実データとの照合：** run `46190511330`（D29）の検査済みの成果物の 17 項目は、新しい検査に合格しました。残る 2 項目（異常終了の 2 つの場合）は、当時はありませんでした。
- **完全さと合否の区別：** 判定が失敗の証拠も、形式が正しければ完全と数えます。
- **変えていないもの：** D25・D26 の秘密情報の検査、公開の制限、ハッシュの照合。
- **回帰の試験：** `test_d33_evidence_types.py`（51 件）。19 項目の正常の例に加え、型の誤り（真偽と数の取り違え、文字列、null、入れ子のキーの欠け、list の要素の型）と、文字の項目の形式の誤りを確かめます。D32 の検査では、このうち 27 件が失敗します。
- **既存の試験の調整：** D26・D28・D32 の試験の「正しい形式」の見本を、型を満たすものに置き換えました（共通の見本は `tests/support/e5_evidence_samples.py`）。試験の意図は同じです。

## 5. D32 の修正の維持

次のものは変えていません。

- 停止の要求から確認までの新しい受付の拒否
- A1 の方式、権限の分離、費用の保留、期限と安全の条件
- 固定の 41 件（一覧との一致の試験が成功）
- 必須の証拠 19 項目（`ci.yml` の `--required` は同じ）

## 6. 品質の検査

| 検査 | 結果 |
|---|---|
| 8 種類の検査（作業ツリー） | **すべて成功**：秘密情報、`uv lock`、`uv sync`、ruff check、ruff format（295 ファイル）、mypy（295 ファイル）、import-linter（10）、pytest（3 078 成功、131 は対象外：sandbox 56、simulation 34、e5 41） |
| 今回の回帰の試験 | `test_d30_05_crash_judge.py` 44 件、`test_d33_evidence_types.py` 51 件、関連の D26・D28・D32 の試験：成功 |
| 実環境の E-5 の 41 件 | **未実行** |

## 7. 試験の総数と増減

3 127 件から **3 209 件** になりました（+82：異常終了の判定 +31、証拠の型 +51）。削除・無効化は 0 件です。e5 は 41 件のままです。

## 8. E-5 の 4 回目の実行の準備（承認の案）

- **ブランチ：** `impl/phase-2-evaluation`。
- **workflow の SHA と対象の SHA：** どちらも、この報告の commit を含むリモートの HEAD にします（正確な値は最終の報告に記します）。最後のコード・試験の変更は `6ae2a84` です。
- **試験：** 固定の 41 件。合格の基準は 41 件すべての成功です（失敗、skip、未実行は全体の失敗）。
- **必須の証拠：** 19 項目（値と型を含む）。
- **runner：** 標準の `ubuntu-24.04`、公開のリポジトリです。larger runner と self-hosted は使いません。成果物の保存を含め、追加の課金は 0 ドルです。確かめられなければ実行しません。
- **実行：** 手動で 1 回です。承認のない再実行はしません。
- **2 章の予想：** この SHA で実行すると、主プロセスだけの異常終了の試験（A）は失敗する見込みです。オーナーの判断は、次のどちらかです。
  - そのまま実行して、実環境の動きを確かめる。
  - 先に unit の設定を直す（別の承認）。

## 9. 未受領のもの

D30 の原文、Codex の E-6 の案、388 件の一覧は、**未受領・未照合**のままです。要約だけで照合済みとはしません。
