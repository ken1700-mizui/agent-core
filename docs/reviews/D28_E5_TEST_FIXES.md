# D28：E-5 の試験の不具合の修正

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-28　承認：D28
> **E-5 は開発者の確認で、SG-1 ではない。** SG-1 の合格、Phase 2 の正式な完了は宣言しない。GitHub Actions は実行していない。製品のコード（`src/`）、CI の設定（`.github/`）、固定の 39 件の一覧、合格の基準、期限の条件は変えていない。前回の失敗の記録（`E5_RUN_46186806052.md`）と成果物のハッシュも変えていない。
> **この修正の後の E-5 の試験そのものは、この環境では実行していない（未実行）。** 実際の runner での結果は、承認された3回目の実行でしか分からない。

## 1. 6件の失敗の原因と修正

| # | 試験 | 前回の原因（run 46186806052） | 修正 |
|---|---|---|---|
| 1〜4 | `test_ds_service_abnormal_exit_is_observed`、`..._refuses_new_work_while_down`、`..._starts_a_new_instance`、`..._restores_the_existing_deadlines` | probe の `ds-register-unseen` が予約（`reserve`）なしに登録し、DS が A1 の規則どおり `STATE_MISMATCH: no reservation for it` で拒否した。DS は SIGKILL されず、4件とも確認できなかった | probe を製品の A1 の手順（`reserve` → `register` → `confirm_start`）に合わせた。各事実を、それぞれの証拠から判定する（2章） |
| 5 | `test_supervised_docker_the_supervisor_stops_it_alone_p1_and_p2_gone` | Docker の停止の直後に DS の記録を読み、KILLED がまだ書かれていなかった（`'KILLED' is not in list`） | KILLED（または KILL_UNCONFIRMED）が記録に現れるまで、上限つきで読み直す。期限の条件は記録の時刻で判定し、待つ時間と混同しない（3章） |
| 6 | `test_supervised_docker_a_natural_exit_is_not_a_stop` | probe が、すでに終わった短いプログラムの `/proc/<pid>/cgroup` を読んで `FileNotFoundError` で止まった | probe は「読む前に終わっていた」と記録して続ける。自然な終了は Docker の最後の状態、DS の記録、P2 の動き方で判定する（4章） |

判定は、純粋な関数として `tests/support/e5_judge.py` にまとめた（実際の runner の試験と、手元の回帰の試験が同じ関数を使う）。試験の名前は 39 件とも変えていない。

## 2. DS の再起動の試験（4件）

**手順**（`tests/unit/test_e5_conforming_host.py` の `_collect_restart`、1回だけ SIGKILL する）：

1. 再起動の前の status（instance_id、health、active）。
2. probe `ds-register-unseen 8000`（P2 の利用者として）：`reserve` → `register`（deadline 8 000 ms、grace 0）→ `confirm_start`。予約の target、cgroup_parent、Receipt、Attempt、container、状態を出力する。期限（登録 ＋ 8 000 ＋ 余裕 1 000 ＝ 9 000 ms）は開始の窓（10 000 ms）より前に来るので、閉じるのは期限による。
3. `systemctl show`（MainPID、NRestarts、InvocationID）と、記録の最後の seq（`seq_before_kill`）。
4. `systemctl kill --kill-whom=main --signal=KILL`：**主プロセスだけ**を SIGKILL する。その後の動き（unit の中の残りの停止と再起動）は systemd 自身の反応として観測する。
5. 停止の間に、**status の呼び出し**（`ds-status`）と、**新しい実行の要求**（新しい probe `ds-reserve-new`：開始の最初の手順の予約）を別々に行い、それぞれの時刻（SIGKILL からの秒数）を記録する。
6. 新しいインスタンスを status で待つ。`systemctl show` を再び取る。同じ登録をもう一度送る（`ds-register-again`）。
7. 記録を、その Receipt の EXPIRED_UNSEEN（seq が `seq_before_kill` より後）が現れるまで、上限つき（期限 ＋ 余裕 ＋ 3 tick ＋ 5 秒）で読み直す。
8. journal（その unit の、SIGKILL の1秒前から）を、主プロセスの終了の行が現れるまで上限つきで読む。

**判定**（`e5_judge.judge_restart`。各項目は自分の証拠だけで決まる）：

| 項目 | 成功の条件 |
|---|---|
| `reservation_exists` | 記録に、その Receipt の `reserve` がある |
| `receipt_and_attempt` | `reserve` の後に `register` があり、Attempt・container・target が probe の出力と一致する |
| `registered_and_confirmed` | 記録に CONFIRMED があり、probe の確認の状態も CONFIRMED |
| `abnormal_exit` | journal に `Main process exited, code=killed, status=9/KILL` があり、NRestarts が1つ増え、MainPID と InvocationID が変わった。`Stopped.` だけ（unit の停止）は異常終了としない（`stop_kind` で区別して記録する） |
| `status_unavailable_while_down` | 停止の間の status の呼び出しが `unavailable` |
| `new_work_refused_while_down` | 停止の間の予約の要求が拒否され（`refused`）、予約されていない |
| `new_instance` | 再起動の後の health が OK で、instance_id が前と違う |
| `deadline_restored` | 記録の `deadline_boot_ms` が登録の時刻 ＋ 期限 ＋ 猶予 ＋ 余裕に等しく、**新しいインスタンス**（SIGKILL の後の seq）の EXPIRED_UNSEEN の `closed_at_ms` が、その期限から 3 tick 以内。期限より前、または大きく遅れた閉鎖は成功にしない |
| `duplicate_refused` | 同じ登録が DUPLICATE で拒否された。**これだけでは期限の復元の証明にしない**（`deadline_restored` は別に記録から判定する） |

4つの試験の割り当て：異常終了（`stop_kind` と `abnormal_exit`）、停止の間の拒否（status の失敗と新しい実行の拒否を別々の assert）、新しいインスタンス（`new_instance`）、期限の復元（予約、対応、確認、`deadline_restored`、`duplicate_refused`）。収集の途中で失敗した場合は、その理由を残し、後の試験で DS を再び SIGKILL しない（失敗として報告する）。

**試験の上の特別な権限や迂回の経路は加えていない。** probe は P2 の利用者として、製品の `SupervisorClient` の公開の操作（`status`、`reserve`、`register`、`confirm_start`）だけを使う。root の試験が読むのは、systemd・journal・DS の記録（読むだけ）である。

## 3. 独立の停止の待ち方と期限の判定

- Docker の停止を（従来どおり上限 15 秒で）待った後、`e5_judge.wait_for_confirmation` で記録を読み直す。上限は `confirm_ms` ＋ 3 tick ＋ 5 秒（10 秒）。結果は次の4つ：
  - `confirmed`：KILL_REQUESTED の後に KILLED がある。
  - `unconfirmed`：KILL_UNCONFIRMED がある（すぐに失敗）。
  - `not-confirmed-within-wait`：上限まで確認がない。
  - `unreadable`：記録が読めない、または壊れている（行が JSON でない、`seq` や `event` がない）。
- **待つ時間は判定の条件ではない。** 期限の条件は記録の時刻（`at_boot_ms`、`kill_at_ms`、`closed_at_ms`）で判定する。待つ間に KILLED が見えても、要求から 2 000 ms を超えていれば失敗する。
- 判定（`judge_independent_stop`。すべて真のときだけ `passed`）：

| 項目 | 条件 |
|---|---|
| `confirmed_in_the_record` | 待った結果が `confirmed` |
| `same_receipt_registered` | その Receipt の `register` がある（ほかの Receipt の事象は数えない） |
| `request_within_deadline_window` | 期限 ＋ 猶予 ＋ 余裕 ≦ 要求（登録からの ms）≦ その ＋ 3 tick |
| `confirmation_within_confirm_ms` | 0 ≦ 確認 − 要求 ≦ 2 000 ms |
| `no_kill_unconfirmed` | KILL_UNCONFIRMED がない |
| `p2_gone` | P2 の利用者のプロセスが残っていない |
| `docker_stopped` | Running でなく、ExitCode 137 |
| `before_in_container_timeout` | コンテナの実行の時間 ＜ 期限 ＋ コンテナの中の余裕 5 秒 |
| `docker_matches_supervisor` | 要求 − 1 秒 ≦ コンテナの実行の時間 ≦ 確認の時刻 ＋ 1 秒（Docker の停止が DS の要求と確認の間にある） |

- 証拠 `independent_stop.json` には、待つ上限（`wait_for_record_s`）と判定（`deadline_check`）を分けて残す。
- 前回の記録（要求 5 639 ms、確認 1 002 ms）は、回帰の試験でこの判定に通ることを確かめた。同じ記録を待たずに読んだ場合（KILLED の前）は失敗し、確認が 2 001 ms の記録は見えても失敗する。

## 4. 自然な終了の判定の方法

- probe（`p2-broker`）は、`/proc/<pid>/cgroup` を読む前にプロセスが終わっていたら `proc_cgroup: null`、`process_gone_before_read: true` と記録する（`read_proc_cgroup`）。**これだけでは何も決めない。**
- 判定（`judge_natural_exit`）：
  - `natural-exit`：次のすべてが真のとき。Broker を通じて開始した（probe の状態 STARTED、記録に `register` と CONFIRMED）、Docker が終了を示す（Status exited、Running でない、FinishedAt がある）、ExitCode 0、DS の停止の要求がない（KILL_REQUESTED・KILL_UNCONFIRMED・KILLED がない）、P2 が止めていない（P2 は開始の後に終わる `exit` の動き方で、P2 の停止の記録がない）。
  - `unknown`：Docker の最後の状態が分からない（空、running、created）。成功にしない。
  - `not-natural`：それ以外。
- 試験は `outcome == "natural-exit"` だけを成功とする。長く動くコンテナの所属の確認（配置の試験）は変えていない。

## 5. 証拠

- `tools/e5/collect_evidence.sh`：コピーする一覧に `ds_restart.json` を加えた（必要最小限の変更）。
- `tools/e5/stage_artifacts.py`：`natural_exit.json`（`verdict`、`state`）と `ds_restart.json`（`verdict`、`events`）の形式の確認を加えた。形式の確認は、workflow の `--required` に指定された項目だけに働く。**workflow は変えていないので、この2つは必須の項目ではない**（公開の可否は従来どおりの走査で決まる）。
- **「証拠が集まった」と「証拠が安全の条件を満たす」は区別する。** 形式が正しく集まれば `evidence_complete` に数える。条件を満たすかは、証拠の中の `verdict` と試験の結果で決まる（判定が失敗の証拠も、形式が正しければ完全とする回帰の試験を加えた）。
- D25/D26 の制限（許可の一覧、秘密の走査、manifest、公開の記録は要約だけ）は変えていない。`ds_restart.json` には、記録の事象（その Receipt だけ）と journal の systemd の行（unit の名前を含む行だけ。`supervisor-journal.txt` として既に集めている内容の一部）を入れる。

## 6. 追加した回帰の試験（43 件、手元で実行）

| ファイル | 件数 | 内容 |
|---|---|---|
| `tests/unit/test_e5_d28_judge.py` | 34 | 早く読んだ場合と本当に遅い確認の区別、待たずに同じ記録を読むと失敗、2 001 ms の確認は見えても失敗、上限までの未確認、KILL_UNCONFIRMED、読めない・壊れた記録、ほかの Receipt、Docker と P2 の不一致（実行の時間、コンテナの中の時間切れ、P2 の生存）、期限の窓の外の要求、自然な終了の条件、`/proc` がないことだけでは自然な終了にならないこと、結果不明、再起動の各項目がそれぞれの証拠で失敗すること、DUPLICATE だけでは期限の復元にならないこと、早すぎる・遅すぎる閉鎖 |
| `tests/unit/test_e5_d28_probe.py` | 5 | `ds-register-unseen` が reserve → register → confirm の順で、同じ Receipt を使うこと、停止の間の新しい実行の拒否（unavailable、FAIL_SAFE）と受理の区別、終わったプロセスの `/proc` を「終わった」と記録すること |
| `tests/unit/test_e5_d28_evidence.py` | 4 | 収集の一覧に `ds_restart` と `natural_exit` があること、判定が失敗の証拠も形式が正しければ完全、`verdict` のない証拠は invalid |

## 7. 品質の結果

7章の数は、commit の直前の作業ツリーで測った（手元の Ubuntu 24.04、Python 3.12.3）。

| 検査 | 結果 |
|---|---|
| 8種類の検査（`checks.sh`） | **すべて成功**：秘密情報の走査、`uv lock`（変更なし）、`uv sync`（変更なし）、ruff check、ruff format（285 ファイル）、mypy（285 ファイル、問題なし）、import-linter（10 の契約を維持）、pytest（2 910 成功、129 は対象外：sandbox 56、simulation 34、e5 39）。1回目の実行では `test_wp10_cli_process.py::test_a_whole_session_in_a_child_process` が子プロセスの待ち時間切れで1回失敗した（D28 と無関係のファイル。単独の再実行で 7/7 成功、2回目の全体の実行で成功）。記録として残す |
| 試験の総数 | 3 039 件を収集（既存の 2 996 件 ＋ 新しい 43 件）。既存の試験は削除・無効化していない |
| 固定の 39 件 | `tools/e5/expected_e5_tests.txt` は変えていない（39 件）。`test_the_expected_list_is_exactly_the_e5_tests_of_this_commit` が成功（`-m e5` の収集が一覧と一致） |
| CI の失敗の判定の回帰 | `test_e5_result_checker.py` が成功 |
| 成果物の拒否の回帰 | `test_e5_d25_artifacts.py`、`test_e5_d26_public_output.py`、`test_ci_e5_definition.py` が成功 |
| E-5 の試験（`-m e5`） | **未実行**（この環境は適合するホストではない。E5_NOT_RUN：39） |
| 全体の2回の実行 | 求められていないので行っていない |

## 8. 変えていないこと

- 製品のコード（`src/`）、CI の設定（`.github/`）、`uv.lock`、固定の 39 件、合格の基準、期限の条件（`confirm_ms` 2 000、余裕 1 000、tick 1 000、コンテナの中の余裕 5 秒、3 tick の窓）。
- 前回の失敗の記録（`E5_RUN_46186806052.md`）と成果物のハッシュ。
- `main`、Phase 1 のブランチ。merge、force push はしていない。

## 9. 製品の不具合

新しい製品の不具合は見つかっていない。

## 10. 残る課題

1. 修正の後の 39 件は、実際の runner では未実行。とくに次は初めて観測する：DS の再起動での新しい実行の拒否と status の失敗の時刻（RestartSec 3 秒の間に2つの probe が終わる前提）、新しいインスタンスによる期限の閉鎖の時刻、`--kill-whom=main` での journal の行。
2. 再起動の試験の期限（9 秒）は、再起動にかかる時間（RestartSec 3 秒 ＋ 起動）より長い前提。再起動が期限を過ぎれば、`deadline_restored` は失敗として報告される（基準は緩めない）。
3. `docker_matches_supervisor` は、コンテナの開始が登録から1秒以内である前提（前回は満たした）。
4. `ds_restart.json` と `natural_exit.json` を必須の証拠にするには、workflow の `--required` の変更が要る（CI の設定の変更なので、別の承認が要る）。
5. SG-1 への残り：E-5 の 39 件の成功、E-6（独立の担当と VM）、WP2-01〜08・11 の審査の合格とオーナーの受け入れ。

## 11. E-5 の3回目の実行の承認の案

> **D29（案）：E-5 の3回目の1回の実行**
> - 対象のブランチ：`impl/phase-2-evaluation`
> - workflow の SHA と対象の SHA：同じ commit（D28 の修正を含むリモートの HEAD。最終の報告に記す SHA）。入力 `e5_sha` と `e5_workflow_sha` にその SHA を指定する
> - 試験：固定の 39 件（`tools/e5/expected_e5_tests.txt`）。合格の基準は D22〜D28 のまま
> - runner：GitHub の標準の runner（`ubuntu-24.04`、公開のリポジトリ）。larger runner と self-hosted は使わない。追加の課金なし
> - 実行：手動（`workflow_dispatch`）で1回だけ。失敗しても、承認のない再実行はしない
> - 結果：run、job、usage、成果物（staging の後だけ）を記録し、判定を報告して停止する
