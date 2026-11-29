# D37：停止の主体の証拠の最終確認

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-29　承認：D37
> GitHub Actions は実行していません。変えていないものは次のとおりです。
> - 製品のコード（`src/`）、停止の設定（`deploy/`）、workflow（`.github/`）
> - 固定の 41 件、必須の証拠 19 項目、D33 の判定の条件（main 13・unit 14）
>
> 停止の主体の証明は、合格の条件に残しています。D35 の結果（run `46272039292`、FAIL 40/41）は書き換えていません。
> この環境では tracefs をマウントしていません。**GitHub の標準の runner で tracefs が使えるかは、次回の E-5 で確かめる事項**です。

## 1. 開始の状態

開始の HEAD `ed539cb` は、リモートの `impl/phase-2-evaluation` と一致しました。作業ツリーに変更はありませんでした。`main` は `d0b8635`、Phase 1 は `cfb31bf` で、どちらも一致しました。既存の試験は 3 246 件です。

## 2. 確かめた実装（静的な確認）

| 対象 | 確かめた版 | 確かめたこと |
|---|---|---|
| Linux `kernel/signal.c`、`include/trace/events/signal.h` | mainline（7.4-rc4） | `signal_generate` が記録される時と、記録される `res`・`code` の意味（下の表） |
| Linux `kernel/cgroup/cgroup.c` | mainline（7.4-rc4） | `cgroup.kill` の処理（`__cgroup_kill`） |
| Linux `kernel/trace/trace.c`、`ring_buffer.c` | mainline（7.4-rc4） | per-CPU の `stats` の項目、trace の見出しの件数の意味、`[LOST n EVENTS]` の行 |
| systemd `src/core/unit.c`、`src/basic/cgroup-util.c`、`src/basic/pidref.c` | v255 タグ | 停止の信号の送り方 |

`signal_generate` の記録の意味：

| 値 | 意味 |
|---|---|
| `res`=0（DELIVERED） | 最初の SIGKILL です。SIGKILL は待ち行列を使わず、保留にされたうえで、グループの終了（`SIGNAL_GROUP_EXIT`）を始めます |
| `res`=1（IGNORED） | グループの終了が始まった後の SIGKILL です（`prepare_signal` が捨てる） |
| `res`=2（ALREADY_PENDING） | すでに保留中の場合です |
| `code`=SI_USER（0） | 次の場合に記録され、どれも current のタスクが送り手です<br>- `kill(2)`：`si_code` は SI_USER<br>- `pidfd_send_signal(2)`（info なし）<br>- `cgroup.kill`：`send_sig(SIGKILL, task, 0)`、つまり `SEND_SIG_NOINFO`。current はファイルの書き手 |
| `code`=SI_TKILL（-6） | `tgkill(2)` です |
| `code`=SI_KERNEL（128） | `SEND_SIG_PRIV`（カーネルによる生成）です |

- **`res` 1 と 2 は、最初の送り手を示しません。**
- 生成（`signal_generate`）、配送（この観測では記録しない）、終了（`sched_process_exit`）は別々の事象です。判定に使うのは、最初の生成と、その後の終了の 2 つだけです。
- **`cgroup.kill` の扱い：** 対象の cgroup の**スレッドごとに**、書き手を current として、`code` SI_USER の SIGKILL を生成します。`kill(2)` との区別は、`signal_generate` だけではできません。どちらでも送り手は書き手か呼び手なので、主体の判定には影響しません。
- **systemd v255 の送り方：** `KillMode=control-group` の停止（`unit_kill_context`）は、次の順に送ります。
  1. 主プロセスに `pidref_kill`（`pidfd_send_signal` か `kill`、どちらも SI_USER）。
  2. 残りのプロセスに `cg_kill_recursive` を、pid の集合を付けて呼ぶ。集合を付けて呼ぶため、`cgroup.kill` の経路（`cg_kill_kernel_sigkill`）は使いません。
  3. 残りの各プロセスに `kill` を送る。

  どの場合も current は PID 1（`systemd`）です。

**未確認：**
- runner のカーネル（7.0 系）と Ubuntu の systemd 255.4 の、配布元の修正。
- 上の挙動が runner の版でも同じであること。

推測による修正は繰り返さず、次回の E-5 で確かめる事項として残します（8 章）。

## 3. 確認した問題と修正の内容

| # | 問題（D36 まで） | 修正（D37） |
|---|---|---|
| R1 | `parse()` は、見出しや per-CPU の統計がなくても `lost`=0 になった | 完全性が示された時だけ `lost` を整数にします。次の条件のどれか 1 つでも満たされなければ問題として記録し、`lost` を None にします（0 とはしない）：<br>- 見出しの件数が 1 つだけある<br>- オンラインの CPU の数（`#P`）以上の統計がある<br>- 各統計に `entries`・`overrun`・`commit overrun`・`dropped events`・`read events` が負でない整数で揃っている<br>- written − in-buffer が Σoverrun と等しい<br>- Σentries が in-buffer と等しい<br>- 事象の行の数が in-buffer と等しい<br>- `[LOST n EVENTS]` の行がない<br>- 想定しない事象や形式の誤った行がない<br>- 必須の項目と数値の形式が揃っている<br><br>取りこぼしの数は max(written − in-buffer, Σoverrun) に commit overrun、dropped events、read events を足した値です。整数でない `lost`、真偽値の `lost`、負の `lost` は使えないものとします |
| R2 | 送り手を種類で比べたため、同じ種類の別の送り手が 1 つにまとまった | 対象への SIGKILL のすべての（TID, comm）が同じであることを求めます |
| R3 | `res` 2 だけでも送り手が決まった | 最初の送り手を `res` 0 の SIGKILL だけから決めます。`res` 0 がなければ使えないものとし、2 つ以上あれば矛盾とします |
| R4 | 送り手の TID の再利用を確かめていなかった | 次のように確かめます：<br>- 古い DS の TID：終了と再利用（`task_newtask`）を観測し、終了の後の送信は再利用とする<br>- 新しい DS のスレッド：開始の時刻（CLOCK_BOOTTIME の tick を切り上げた値）が信号より前で、異常終了より後であることを求める<br>- PID 1：TID 1 で comm が `systemd`、かつ `systemd_tids` が {1} だけであることを求める<br>- 複数の候補の集合に属する TID：判定しない |
| R5 | `trace_ids` と、判定の対象の Receipt・コンテナ・PID の対応を強制していなかった | 判定（`_traced_cause`）で次の一致を求め、1 つでも違えば使えないものとします：<br>- `receipt`、`container_id`、`container_pid`（P2 と Docker の値）<br>- `container_cgroup`（観測の開始の直後に読む）と異常終了の前の cgroup<br>- `old_ds_main` |
| R6 | 新しい Supervisor による停止を、記録と照合していなかった | 次をすべて満たす時だけ「再起動した Supervisor」とし、満たさなければ使えないものとします：<br>- 新しいインスタンスの記録に KILL_REQUESTED と KILLED がある<br>- `new_ds_main` が systemd の示す MainPID と同じ<br>- 信号の時刻（CLOCK_BOOTTIME）が `kill_at_ms` と `closed_at_ms` の間（±1 ms）にある |
| R7 | 試験 A で systemd が送った場合に、順序を確かめていなかった | 試験 A（コンテナへの明示の要求の記録がない）では、systemd の最初の SIGKILL が**古い主プロセスの終了の後**であることを求めます。これは時刻の近さではなく事象の順序で、systemd は主プロセスの終了を知ってから残りのプロセスを停止します |
| R8 | 標的をコンテナの init の主スレッドだけにしていた | 異常終了の前に読んだ init の各スレッド（TID と comm）を標的にします |
| R9 | 後処理の漏れ：<br>- 開始の失敗で後処理の結果が残らなかった<br>- 読取りの `UnicodeError` や解析の例外ではインスタンスが残り得た<br>- 存在の確認の例外が記録されなかった | 次のように直しました：<br>- 開始の失敗でも削除を試み、`created`・`cleaned_up`・`cleanup_errors` を記録する（`record()`）<br>- `finish()` は、停止・読取り・解析のどれが失敗しても `finally` で削除し、例外はそのまま上げる（握りつぶさない）<br>- 試験の `finally` は `finish_all()` を呼び、残ったインスタンスがあれば失敗とする<br>- 標的が空なら、絞り込みのない観測を作らずに拒否する |
| R10 | `public()` は、`cleaned_up` がなければ真とした | 観測が動いた場合は、`cleaned_up` が明示されていなければ偽とします。問題の一覧と後処理の誤りは、判定の結果の `stop_sender.problems` に残します。公開する trace は、従来どおり解析済みの事象だけです |
| R11 | `/proc/<pid>/stat` の不正な形式で例外になった | 不正な形式や読めない場合は None とし、同一性は示されないものとして扱います |

## 4. 停止の主体を証明する条件（`sender_of` と `_traced_cause`）

次のすべてを満たす時だけ、送り手を `ok` とし、原因の証拠に加えます。

1. **後処理：** インスタンスを取り除いたことが明示されている（`cleaned_up` が真）。
2. **完全性：** 読めた、解析できた、問題が 0 件、`lost` が整数の 0（R1）。
3. **対象の同一性：**
   - コンテナの init の PID の開始の時刻が、異常終了の前と観測の開始の直後で一致する。
   - init の各スレッドの comm が、記録したものと一致する。
   - 観測の中に、init と古い DS の TID の再利用がない。
4. **終了：** init の主スレッドの終了を 1 回だけ観測した。
5. **最初の SIGKILL：**
   - 終了の前に、init のスレッドへの SIGKILL がある。
   - その中で `res` 0 のものがちょうど 1 つある。
   - 対象への SIGKILL のすべてが、利用者からの要求（SI_USER・SI_TKILL）である。
6. **送り手：**
   - 対象への SIGKILL のすべてが、同じ（TID, comm）から来ている。
   - その TID が、候補の集合のどれか 1 つだけに属する。
   - 再利用ではない（R4）。
7. **受け付ける原因と、他の証拠との一致：**
   - **systemd：** 次のどちらかです。
     - journal にコンテナへの client request の行があれば、「unit 全体への明示の停止の要求」。
     - なければ、古い主プロセスの終了の後の送信である時だけ、「systemd の cgroup の停止」（R7）。
   - **新しい DS：** 記録と照合できた時だけ、「再起動した Supervisor」（R6）。
   - **その他**（古い DS、コンテナの中、Docker、その他）：記録しますが、原因としては受け付けません。
   - trace の Receipt・コンテナ・PID・cgroup が、判定の対象と一致する（R5）。
8. **最終の原因：** journal・記録・trace の証拠を合わせて、1 つの受け付ける原因に定まる時だけ、その原因とします。それ以外は unknown です。時刻の近さ、ExitCode 137、cgroup の消失だけでは、原因を決めません。

## 5. 証拠の欠損と後処理の扱い

| 状況 | 記録 | `stop_sender` | 試験 A | 試験 B |
|---|---|---|---|---|
| tracefs や tracepoint がない／標的が空（何も作っていない） | `available` 偽、`cleaned_up` 真 | unavailable | unknown で不合格（D35 と同じ） | journal で判定（D33 のまま） |
| 有効にする途中で失敗し、削除できた | `available` 偽、`problems` に `start: …` | unavailable | 不合格 | journal で判定 |
| 有効にする途中で失敗し、**削除もできない** | `available` 真、`cleaned_up` 偽、`cleanup_errors` | unusable（the instance was not removed） | 不合格 | **不合格** |
| 停止・読取りの失敗（`OSError`、`UnicodeError`、統計のファイルがない） | `read` 偽（インスタンスは削除する） | unusable | 不合格 | 不合格 |
| 解析の失敗（実装の誤り） | インスタンスを削除し、例外を上げる | （試験の失敗） | 失敗 | 失敗 |
| 試験の途中の例外 | `finish_all()` が削除する。残れば `RuntimeError` | （試験の失敗） | 失敗 | 失敗 |
| 完全性が示されない、または矛盾がある（R1） | `lost` は None、`problems` | unusable | 不合格 | 不合格 |
| 取りこぼしがある | `lost` は 1 以上 | unusable（events were lost） | 不合格 | 不合格 |

- 生の trace は保存も公開もしません。
- 公開するのは、解析済みの事象（事象の名前、時刻、current の comm・TID、信号、code、対象の TID・comm、結果）と、状態の真偽値・件数だけです。
- 問題と後処理の誤りは、短い文字列で判定の結果に残します。例：`rmdir: OSError`。

## 6. 追加した回帰の試験と結果（`tests/unit/test_d37_stop_sender_evidence.py`、73 件、すべて成功）

| 求められた項目 | 試験（件数） |
|---|---|
| 正常な例が通ること | 完全な記録で systemd、試験 A は合格（1） |
| 統計情報が欠けている | 統計なし・CPU の数より少ない・見出しなし・見出しが 2 つ（4）、各項目の欠け（5）、不正な数値（4） |
| 記録の欠損がある | 4 種の欠損の指標（4）、件数の矛盾（3）、LOST の行・項目の欠け・数値でない項目・想定しない事象・壊れた行（5）、0 と示されない `lost`（4） |
| 送り手が複数存在する | 同じ種類の別のプロセス・PID 1 と別の `systemd`・新しい DS の 2 スレッド（3）、最初の SIGKILL が 2 つ（1）、2 つの集合に属する TID・PID 1 以外を含む systemd の集合（1） |
| PID が一致しても開始の時刻が違う | 開始の時刻の違い・読めない・init のスレッドが不明・comm の違い（4）、TID の再利用（1）、古い DS の終了の後の送信（1）、新しい DS のスレッドの開始が信号より後・異常終了より前・不明（3）、`/proc` の読取りの安全（1） |
| 停止の対象が違う | 別の対象・別の comm（1）、Receipt・コンテナ・cgroup・古い主プロセスの違いと項目の欠け（5）、コンテナの PID の違い（1） |
| ALREADY_PENDING しか確認できない | `res` 2・`res` 1 だけ（2）、同じ送り手の後の SIGKILL は最初を変えない（1）、カーネルが生成した後の SIGKILL は矛盾（1） |
| 観測の開始で失敗し、後処理にも失敗する | 開始と削除の両方の失敗で unusable、試験 B も不合格（1）。そのほか次の試験（計 9）：<br>- 削除できた開始の失敗は unavailable（1）<br>- 標的が空（1）<br>- 停止・統計・文字コードの読取りの失敗（3）<br>- 解析の例外（1）<br>- `finish_all`（1）<br>- 絞り込み（1）<br>- 削除の明示（1） |
| 順序と記録の照合 | 試験 A の systemd の送信が主プロセスの終了より前・終了が見えない（1）、新しい DS の記録との照合（1） |
| D35 の証拠だけでは不合格 | 観測なし・unavailable・D35 の時刻だけ（3） |
| D33 の条件を緩めない | `CRASH_CHECKS` が D36 の HEAD と同じ（1）、新しい証拠の型（1） |

**既存の D36 の試験（30 件）について：**
- 合成の記録の fixture は、厳しくなった完全性の要件と識別の情報に合わせて直しました。完全な統計、古い主プロセスの終了、Receipt などの識別がそれにあたります。
- assert の条件は変えていません。試験の削除・無効化もしていません。

## 7. 品質の検査の結果

9 章を見てください（commit の内容で実行）。

## 8. 次回の E-5 で確かめる事項（実環境の確認事項）

1. tracefs が `/sys/kernel/tracing` にマウントされているか。root がインスタンスを作れるか。3 つの tracepoint、フィルタ（`pid == …`）、`trace_clock` の mono が使えるか。
2. per-CPU の `stats` の項目と trace の見出しの形式が、mainline と同じか。件数の対応（R1）が実際に成り立つか。
3. systemd 255.4（Ubuntu）の停止の信号が、current = PID 1（`systemd`）、`code` SI_USER、`res` 0 として記録されるか。試験 A で、その信号が古い主プロセスの終了の後であるか。
4. コンテナの init の最初の SIGKILL が、標的にしたスレッドで観測されるか。異常終了の後に作られたスレッドが先に信号を受けた場合は、unusable になります（安全側）。

いずれかが成り立たなければ、試験は unusable か unknown で不合格になり、その理由が `stop_sender` に残ります。合格の判定を無理に作ることはしません。

## 9. 品質の検査、試験の総数、HEAD

最終の報告に記します（STATUS にも記録します）。

## 10. E-5 の 5 回目の実行の承認の案

- **ブランチ：** `impl/phase-2-evaluation`。
- **workflow の SHA と試験の対象の SHA：** どちらも、この報告を含む最終の HEAD にします（最終の報告に正確な値を記します）。
- **試験：** 固定の 41 件。41 件すべての成功で合格です（失敗、skip、未実行は全体の失敗）。
- **必須の証拠：** 19 項目（値と型を含む。異常終了の証拠には D37 の識別の項目を含む）。
- **判定：** D33 の判定の条件（main 13・unit 14）、D36・D37 の停止の主体の証拠。A と B を区別します。
- **runner：** 標準の `ubuntu-24.04`、公開のリポジトリです。larger runner と self-hosted は使いません。成果物の保存を含め、追加の課金は 0 ドルです。
- **実行：** 手動で 1 回です。無断の再実行はしません。
- **確かめる事項：** 8 章を実行の結果で確かめます。
