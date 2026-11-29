# D36：停止の主体の証明と証拠の収集の改善（D35-R01）

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-29　承認：D36
> GitHub Actions は実行していません。製品のコード（`src/`）、停止の設定（`deploy/`）、workflow（`.github/`）、固定の 41 件、必須の証拠 19 項目、D33 の 14 の条件は変えていません。停止の主体の証明は、合格の条件に残しています。
> D35 の結果（run `46272039292`、FAIL 40/41）は書き換えていません。新しい判定でも、D35 の記録だけでは不合格のままです（回帰の試験 13）。
> **観測の方法が GitHub の標準の runner で成り立つかは、未確認です**（5 章）。この環境では tracefs を使っていません（マウントされておらず、OS の設定を変えないため）。

## 1. 開始の状態

開始の HEAD `0d5f08e` は、リモートの `impl/phase-2-evaluation` と一致しました。作業ツリーに変更はありませんでした。`main` は `d0b8635`、Phase 1 は `cfb31bf` で、どちらも一致しました。既存の試験は 3 216 件です。

## 2. 採用した観測の方法と根拠（第一候補）

カーネルの tracepoint `signal/signal_generate` を使います（`tests/support/e5_signal_trace.py`、E-5 の試験の専用）。

- **観測の範囲（限定）：** tracefs の**専用のインスタンス**（`instances/agentcore-e5-<乱数>`、独自のバッファ 256 KiB）だけを使います。全体のバッファは使いません。
- **対象のイベント：**
  - `signal/signal_generate`：対象の PID を、コンテナの init と DS の主プロセスに限る。
  - `sched/sched_process_exit`：コンテナの init だけ。終了の確認に使う。
  - `task/task_newtask`：コンテナの init の PID だけ。PID の再利用の検出に使う。
- **時計：** `trace_clock` は mono です。順序を確かめるためだけに使い、原因の判定には使いません。
- **観測の時間：** 異常終了の直前に始め、期限の窓の後に止めて、読み、インスタンスを取り除きます。試験が途中で失敗しても、必ず取り除きます。取り除けなければ記録し、証拠は使えないものとします。
- **根拠：** `signal_generate` の行は、次のことを記録します。
  - 信号を生成した時の current のタスク（行の始めの `comm-TID`）
  - 対象（`comm=`、`pid=`）、信号、`code`、結果（`res`）

  journal と違い、systemd が記録するかどうかに関係なく、カーネルが SIGKILL の生成を記録します。
- **第二候補**（systemd の追加の診断の記録）：今回は採りません。systemd の `LogLevel` を変えても、記録しないと決められた最初の停止を記録させることにはなりません（推定。確かめていません）。また、DS の unit や systemd の設定の変更（製品の設定の変更）になるためです。

## 3. 停止の主体を証明する条件（`sender_of`）

次のすべてを満たす時だけ、送った主体を `ok` とします。

1. 観測が使える：読めた、解析できた、**取りこぼしが 0**（`entries-in-buffer/entries-written` の差、各 CPU の `overrun`・`dropped events`）、インスタンスを取り除けた。
2. 対象の PID の同一性：
   - 異常終了の前に読んだ開始の時刻（`/proc/<pid>/stat`）と、観測の開始の直後に読んだ値が一致する。
   - 観測の中に、その PID の `task_newtask`（PID の再利用）がない。
3. その PID の `sched_process_exit` が 1 回ある。
4. その終了の前に、その PID への SIGKILL（`sig=9`、`res` は届いた 0 か保留中の 2）がある。
5. 対象の `comm` が、前に読んだコンテナの init の `comm` と同じ。
6. `code` が SI_USER（0）か SI_TKILL（-6）である。つまり、タスクの要求による信号（`kill(2)`・`tgkill(2)`、`cgroup.kill` の書き手を含む）。
   - カーネルが自ら生成した信号（SI_KERNEL 128 など。例：OOM killer）は、current のタスクを送り手としません（不明）。
7. 送り手が 1 つに定まる：
   - 送り手が systemd（TID 1、comm `systemd`）
   - 新しい DS（再起動の後のスレッドの TID）
   - 古い DS（異常終了の前のスレッドの TID）
   - コンテナの中（コンテナの cgroup のスレッド）
   - Docker（`runc`・`containerd-shim`・`dockerd` など）
   - その他

   2 つ以上の送り手は「矛盾」です。

**判定への足し方（D33 の 14 の条件は変えない）：**

- **systemd が送った場合：**
  - journal に、そのコンテナの PID への「Sending signal … on client request」の行があれば、「unit 全体への明示の停止の要求」です。
  - なければ、「systemd の cgroup の停止」（主プロセスへの明示の要求と、systemd による残るプロセスの停止の区別）です。
- **新しい DS が送った場合：** 「再起動した Supervisor」です。DS の停止の要求と確認の条件（D33）も別に要ります。
- **それ以外の送り手**（古い DS、コンテナの中の時間切れ、Docker・P2、その他）：記録しますが、合格の原因として受け付けません（原因は unknown）。
- **最終の原因の決め方：** journal・記録の証拠と、trace の証拠を合わせます。合わせて 1 つの受け付ける原因に定まる時だけ、その原因とします。2 つ以上なら unknown、trace が使えなければ unknown です。
- **時刻の近さ、ExitCode 137、cgroup の消失**だけでは、どの原因にもしません。

## 4. 使えない場合の処理

| 状態 | 意味 | 判定 |
|---|---|---|
| `unavailable` | tracefs のインスタンスや tracepoint がない（観測の機能が使えない） | trace の証拠はないものとします。journal・記録の証拠（D33）だけで決めるので、試験 A は D35 と同じく unknown で不合格です。B は journal の証拠で決まります（D33 のまま） |
| `unusable` | 観測は動いたが信頼できない：取りこぼし、未読、解析の失敗、取り除けない、PID の同一性の不一致、再利用、終了を 1 回見ていない、SIGKILL を見ていない、別の対象、カーネルの生成、送り手の矛盾 | **原因は unknown**（journal の証拠があっても） |
| `ok` | 3 章の条件をすべて満たす | 送り手を証拠に加える |

**機能が使えることと、送り手を識別できることを区別します。** 判定の結果（`stop_sender`：`status`・`kind`・`reason`）を、異常終了の証拠に残します。

## 5. 必要な権限と安全性、GitHub の標準の runner での利用の可否

- **権限：** E-5 の試験のプロセス（runner の中の root。すでに root で動いている）だけが使います。
  - DS、P1、P2 に新しい権限は与えません。
  - 権限の分離、A1 の方式、ネットワークの隔離は変えていません。
  - **workflow の変更や追加の権限は要りません。**
- **安全性：**
  - 観測は専用のインスタンスで、数個の PID に絞ったフィルタだけを使い、短い時間で取り除きます。
  - ホストの全体の記録は取りません。
  - 生の trace は保存も公開もしません。公開するのは、追跡した PID の解析済みの事象（イベントの名前、時刻、current の comm・TID、信号、code、対象の PID・comm、結果）だけです。
  - 秘密や認証の情報は含みません。
  - 新しい外部の依存はありません（標準のライブラリと tracefs のファイルだけ）。
- **GitHub の標準の runner での利用の可否：未確認です。** 確かめていないのは次の点です。
  - Ubuntu 24.04 の runner で、tracefs が `/sys/kernel/tracing` にマウントされているか。
  - root がインスタンスを作り、3 つの tracepoint とフィルタを使えるか。
  - systemd 255 の停止の信号が、current = PID 1 の SI_USER として記録されるか（`cgroup.kill` を使う場合を含む）。
- **使えない場合：** 試験 A は unknown で不合格になり、結果に `unavailable` か `unusable` とその理由が残ります。合格できる判定を無理には作っていません。

## 6. 追加した回帰の試験と結果（`tests/unit/test_d36_stop_sender.py`、30 件、すべて成功）

| # | 求められた項目 | 試験 | 結果 |
|---|---|---|---|
| 1 | systemd による対象のコンテナへの SIGKILL を確認できる | `test_1_…`（D35 の A の事実 ＋ trace で原因 systemd、14 の条件がすべて真、合格） | 成功 |
| 2 | Supervisor による停止を確認できる | `test_2_…`（新しい DS のスレッドの送信 ＋ 記録の要求と確認で原因「再起動した Supervisor」。古い DS の送信は受け付けない） | 成功 |
| 3 | unit 全体への明示の停止の要求と区別できる | `test_3_…`（journal の client request ＋ trace の systemd で B は合格、A としては不合格） | 成功 |
| 4 | 送り手が違う | `test_4_…`（runc＝Docker、コンテナの中の timeout、その他：記録して原因は unknown） | 成功（3 件） |
| 5 | 対象の PID が違う | `test_5_…` | 成功 |
| 6 | PID の再利用 | `test_6_…`（`task_newtask`、開始の時刻の不一致） | 成功 |
| 7 | Receipt や cgroup の不一致 | `test_7_…`（対象の comm、Receipt、cgroup） | 成功 |
| 8 | 記録の欠け | `test_8_…`（終了の欠け、未読、解析の失敗） | 成功（3 件） |
| 9 | 観測の機能が使えない | `test_9_…` | 成功 |
| 10 | 記録の取りこぼし | `test_10_…`（件数の差、overrun、dropped events） | 成功（3 件） |
| 11 | 複数の矛盾する証拠 | `test_11_…`（2 つの送り手、trace と記録の不一致、カーネルの生成） | 成功 |
| 12 | 時刻の近さだけ | `test_12_…`（SIGKILL を見ていない終了） | 成功 |
| 13 | D35 の記録だけでは不合格 | `test_13_…`（偽の条件は `cause_known` と `exit_code_matches_the_cause`） | 成功 |

**そのほかの試験：**

- trace の装置のファイルの扱い（偽の tracefs のディレクトリ）
  - 専用のインスタンスのフィルタと時計、全体の設定に触れないこと、取り除きと 1 回だけの読み取り
  - 取り除けない場合の報告と unusable
  - tracefs がない場合の unavailable
  - 公開は解析済みの事象だけであること
- 証拠の型の検査：有効な設定の 7 項目の収集と必須化、信号の証拠の型の 6 通り

既存の試験（D32 の受付の拒否、D33 の判定と型の検査、D34 の停止の設定、CI の失敗の判定、成果物の公開の拒否）は、すべて成功しました（7 章）。

## 7. 有効な停止・再起動の設定の収集の方法

- **収集：** `tools/e5/collect_evidence.sh` の `unit_show` が、`systemctl show` で `KillMode`、`KillSignal`、`TimeoutStopUSec`、`SendSIGKILL`、`FinalKillSignal`、`RestartUSec`、`WatchdogUSec` を記録します（`supervisor-unit.txt`、必須の証拠）。
- **型の検査：** `supervisor-unit.txt` の検査は、この 7 項目がすべて空でないことを求めます。
- **試験の中の確認：** 異常終了の 2 試験は、systemd が報告する値が次のとおりであることを確かめます。
  - `KillMode=control-group`、`KillSignal=9`、`TimeoutStopUSec=2s`、`SendSIGKILL=yes`、`FinalKillSignal=9`、`WatchdogUSec=5s`
  - `RestartUSec=3s`（E-5 の準備の値。製品の雛形は `RestartSec=1` のまま）

  unit のファイルの値だけでは達成としません。

## 8. 証拠の型と公開の制限

- **追加した型：** 異常終了の証拠（`supervisor_crash_main.json`・`supervisor_crash_unit.json`）に、次のものを加えました。
  - `signal_trace`：`available`・`read`・`parsed`・`cleaned_up` は真偽、`lost` は整数か null、`events` は object の list
  - `trace_ids`：`container_pid` は整数、`systemd_tids`・`old_ds_tids` は整数の list
  - `verdict.stop_sender`：`status` は文字列、`kind`・`reason` は文字列か null
- **新しい証拠のファイル：** 作っていません（既存の異常終了の証拠に加えた）。必須の証拠は 19 項目のままです。
- **変えていないもの：** D25・D26・D33 の公開の制限、秘密情報の走査、manifest、ハッシュの照合。

## 9. 品質の検査の結果

| 検査 | 結果 |
|---|---|
| 8 種類の検査（作業ツリー、commit `55a0f65` の内容） | **すべて成功**：秘密情報、`uv lock`、`uv sync`、ruff check、ruff format（298 ファイル）、mypy（298 ファイル）、import-linter（10）、pytest（3 115 成功、131 は対象外：sandbox 56、simulation 34、e5 41） |
| 追加の回帰の試験 | 30 件成功 |
| D32 の停止の確認までの受付の拒否 | 成功（`test_d32_stop_window.py`） |
| D33 の異常終了の判定 | 成功（`test_d30_05_crash_judge.py` 44 件。trace がない場合は D33 のまま） |
| D34 の停止の設定 | 成功（`test_d34_unit_stop_settings.py`） |
| CI の失敗の判定 | 成功（`test_e5_result_checker.py`、`test_d32_e5_41.py`） |
| 成果物の公開の拒否と型の検査 | 成功（`test_e5_d25_artifacts.py`、`test_e5_d26_public_output.py`、`test_d33_evidence_types.py`） |
| 全試験の 2 回の実行 | 今回は必須ではないため、行っていない（製品のコードと設定を変えていない） |
| 実環境の E-5 の 41 件 | **未実行** |

## 10. 試験の総数と増減

3 216 件から **3 246 件** になりました（+30：`test_d36_stop_sender.py`）。削除・無効化は 0 件です。e5 は 41 件のままです（異常終了の 2 試験に、trace と 7 項目の設定の確認を加えた。名前と件数は同じ）。

## 11. E-5 の 5 回目の実行の承認の案

- **ブランチ：** `impl/phase-2-evaluation`。
- **workflow の SHA と試験の対象の SHA：** どちらも、この報告の commit を含むリモートの HEAD にします（正確な値は最終の報告に記します）。最後の試験・収集の変更は `55a0f65` です。
- **試験：** 固定の 41 件。合格の基準は 41 件すべての成功です（失敗、skip、未実行は全体の失敗）。
- **必須の証拠：** 19 項目（値と型を含む。`supervisor-unit.txt` は有効な停止と再起動の 7 項目を要する）。
- **判定：** D33 の 14 の条件と D36 の停止の主体の証拠。A と B を区別し、停止の主体が不明なら不合格です。
- **runner：** 標準の `ubuntu-24.04`、公開のリポジトリです。larger runner と self-hosted は使いません。成果物の保存を含め、追加の課金は 0 ドルです。確かめられなければ実行しません。
- **実行：** 手動で 1 回です。無断の再実行はしません。
- **注意：** runner で tracefs が使えなければ、試験 A は D35 と同じく unknown で不合格になります。結果に、その理由（`stop_sender`）が残ります。

## 12. Codex による独立の再審査への引き継ぎ

1. `tests/support/e5_signal_trace.py`：観測の範囲と後始末、`sender_of` の条件（とくに SI_USER・SI_TKILL だけを送り手とし、カーネルの生成を送り手としないこと、PID の同一性と再利用、取りこぼし）。
2. `e5_judge.judge_crash` への trace の足し方：14 の条件を変えず、矛盾は unknown、使えない場合の扱い。
3. systemd 255 の停止の信号の実際の記録のされ方（`cgroup.kill` を使う場合の current と code を含む）。カーネルの実装の確かめが要ります（未確認）。
4. D35 の結果を書き換えていないこと（回帰の試験 13）。
5. D30 の原文、Codex の E-6 の案、388 件の一覧は、未受領・未照合のままです。
