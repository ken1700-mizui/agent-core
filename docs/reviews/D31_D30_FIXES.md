# D31：D30 の独立の審査の指摘への対応

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-28　承認：D31
> **指摘の修正と、独立の審査による解消の確認は別のものです。** この文書は修正の内容と開発の環境の試験の結果を記録します。各指摘が解消したかどうかは、Codex の再審査が決めます。
> 次のものは行っていません。
> - GitHub Actions の実行
> - E-6 の実行、外部の VM の作成
> - E-5 の固定の一覧・workflow・権限の変更
>
> E-5 の 39 件の成功（run `46190511330`）は、旧の対象の SHA `41d05e0` での開発者の検証です。**修正の後のコードが合格した証拠には使いません**。過去の E-5 の結果は書き換えていません。
> **受け取っていないもの：** Codex の D30 の審査の本文と E-6 の案の本文は、この session に渡されていません。D30 はオーナーの指示文の要約から記録しました。「環境起因と分類された 388 件」の一覧も受け取っていません（7.3）。

## 1. 開始の状態

開始の HEAD `05374fc` は、リモートの `impl/phase-2-evaluation` と一致しました。作業ツリーに変更はありませんでした。`main` は `d0b8635`、Phase 1 は `cfb31bf` で、どちらも一致しました。既存の試験は 3 039 件です。

## 2. 修正の内容（D30-01〜05）

| 指摘 | 重要度 | commit | 製品のコード | 修正 |
|---|---|---|---|---|
| D30-01 | HIGH | `2cc5baf` | `src/agent_core_supervisor/supervisor.py` | 予約の段階の停止の管理（2.1） |
| D30-02 | MEDIUM | `77c75bf` | `src/agent_core/adapters/sqlite_results.py` | 試行の枠の強制（2.2） |
| D30-03 | MEDIUM | `2a110a3` | `src/agent_core/planning/planner.py` | 最終の検証の依存関係の強制（2.3） |
| D30-04 | MEDIUM | `b3e72c6` | `src/agent_core/adapters/sandbox_inbox.py` | inbox の束の 0640（2.4） |
| D30-05 | MEDIUM | `ba9e5e8` | なし（試験と判定） | 主プロセスの異常終了と unit 全体の停止の区別（2.5） |

### 2.1 D30-01：Deadline Supervisor（予約の段階）

規則の全体は `DEADLINE_SUPERVISOR_DESIGN.md` の 14 章にあります。

- **停止の要求：** 予約の親にプロセスがある場合、または populated を読めない場合は、`cgroup.kill` を書き、`reserve_state` の KILL_REQUESTED を記録します。記録には `kill_at_ms` と `written`（書けたか）が入ります。書けたことは停止の確認ではありません。
- **停止の確認：** 読み取りに成功し、プロセスがないと分かった時だけ KILLED にします。
- **停止の未確認：** 次のどれかなら KILL_UNCONFIRMED にします。
  - `confirm_ms`（2 000 ms、変えていません）を過ぎてもプロセスが残る
  - 読めない
  - boot が変わった

  この間、health は UNCONFIRMED_STOP になり、reserve・register・confirm_start は拒否されます。`status.unconfirmed` にも数えます。
- **未確認の解消の条件：** 読み取りに成功し、プロセスがないと分かった時だけ解消します。再起動、エラーが消えたこと、名前の変化では解消しません。要求の時刻は動かさず、期限の再設定や延長もしません。
- **永続の記録：** `reserve_state` を記録し、再起動で復元します。再生できない記録（未知の予約への事象など）は FAIL_SAFE にします。以前は KeyError で開けませんでした。
- **再起動の直後：** 開く時に、復元した状態を読みます（読むだけ）。すべて読めて、許されない所にプロセスがなければ、すぐに受けます。そうでなければ、すべての読み取りが成功した周期が完了するまで UNAVAILABLE にし、何も受けません。
  - service は、監視のスレッドと待ち受けを同時に始めます。そのため、最初の周期の前に来た要求も、この確認で守られます。
- **書き込みの失敗：** 新しい作業は拒否します（FAIL_SAFE）。すでに持つ予約と期限の監視は続けます。
- **プロセスがあった親：** 登録しません（STATE_MISMATCH）。監視は続け、開始の窓の後に空なら取り除きます。
- **空の親の削除の失敗：** `cleanup_pending` だけに数えます。停止の未確認とは区別します。
  - 以前は kill の失敗も `_cleanup` に入れていました。これが指摘の原因です。
- **変えていないもの：** A1 の方式、権限の分離、費用の保留、既存の安全の条件。

### 2.2 D30-02：Results Store

- **反復番号：** `repeat_index` は `spec.repeats` より小さいことを求めます。
- **元の試行の一意性：** (実験, タスク, 構成, 反復番号) の枠ごとに、元の試行（`retry_of` が None）は 1 件だけです。別の trial ID でも重複は拒否します。
- **再試行（`retry_of`）：** 同じ実験の INVALID_ENV の試行で、同じ枠のものに限ります。1 試行に 1 回、`max_retries` 以内という既存の規則は保ちます。別の実験・タスク・構成・反復番号への参照は拒否します。
- **開く時：** 同じ検査を `open` の時にも行います（既存の `_verify` が同じ規則を使います）。記録に矛盾があれば、削除も修正もせず、`ResultsStoreIntegrityError` で拒否します。
- **拒否の時：** 部分的な記録を残しません（検査は書き込みの前）。
- Results Store は費用の台帳の正本ではありません（変えていません）。

### 2.3 D30-03：Planning

- **最終の検証：** ほかのすべての工程を、最終の検証の推移的な前提とします。未接続の作業の経路は拒否します。並列の DAG は保ちます。
- **進捗の順序：** `Progress` は完了の順序（`order`）を持ちます。前提の完了の前に完了した工程は拒否します（`check_against`）。`status` は DONE の判定の前に必ずこれを行います。
- **成果物の変更：** 前提の工程がやり直されると、その後の工程（検証を含む）は古いものになり、DONE になりません。完了の履歴は残します。
- **計画の改訂の後：** 新しい最終の検証は新しい工程に依存するので、以前の検証は流用できません。
  - 完了済みの工程と順序は変えません。
  - 改訂で外した工程の失敗は、履歴として残すだけです。
- Runtime の正式な完了の検査（WP-15）は変えていません。Planning は、まだ Runtime につながっていません（呼び出し元は試験だけ）。

### 2.4 D30-04：S-R04 の inbox

- **ディレクトリ：** inbox は、リンクをたどらずに開きます。書き手が所有し、ほかの誰も書けない（group と other の書き込みの bit がない）ことを求めます。承認された群が指定されれば、その群であることも求めます。
- **ファイル：** 束は inbox の記述子から作ります（O_EXCL、O_NOFOLLOW）。
  - 既存のリンク、ハードリンク、特殊なファイル、前の束は、どれも経由しません。
  - inbox の群を付け、記述子に `fchmod` 0640 を明示します。
  - 書く前に確かめます：通常のファイル、リンクは 1 つ、書き手のもの、0640、その群。
- **fsync：** ファイルとディレクトリの両方を保ちます。
- **umask：** プロセスの umask は変えません。
- **失敗の時：** 作ったファイルを消します。world-readable にも world-writable にもしません。

### 2.5 D30-05：Supervisor の異常終了の試験

- **判定 `e5_judge.judge_crash`：** journal（`short-monotonic`）、DS の記録、Docker の状態からだけ原因を決めます。
  - 原因は次の 4 つのどれかです。
    - `systemd control-group kill`
    - `explicit unit-wide kill request`
    - `restarted supervisor`
    - `unknown`
  - 証拠が 0 個または 2 個以上なら unknown です。時刻の近さだけでは決めません。
  - 新しいインスタンスの開始より前の停止の要求は、新しいインスタンスのものとしません。
- **候補の試験（`e5_candidate`、2 件）：** `tests/unit/test_e5_candidate_supervisor_crash.py`。
  - A：実行中のコンテナがある状態で、`--kill-whom=main`（主プロセスだけ）を送ります。
  - B：実行中のコンテナがある状態で、`--kill-whom=all`（unit 全体への明示の要求。D29 の形）を送ります。
  - 記録する内容：
    - コンテナの状態
    - 主プロセスの PID、開始の時刻（`ExecMainStartTimestampMonotonic`）、InvocationID
    - 新旧のインスタンス
    - 親の cgroup（存在、所有者、所属、populated）の前と直後
    - 停止中の status と予約の拒否
    - 記録の停止の要求と確認
    - 期限（登録の `deadline_boot_ms` が再登録されないこと）
    - 3 つの時計とその差（`clocks_at_kill`、`clock_note`）
- **扱い：** `e5_candidate` の区分は名前を指定した時だけ動きます（`-m e5` では動きません）。固定の 39 件の一覧は変えていません。追加の案は 8 章にあります。
- **既存の試験：** D29 の異常終了の試験（`stopped_by`）は、削除も変更もしていません。

## 3. 回帰の試験

| 指摘 | ファイル | 件数 | 求められた項目との対応 |
|---|---|---|---|
| D30-01 | `test_d30_01_reservation_kill.py` | 14 | 1 停止の操作の失敗（test_1）、2 操作は成功するが確認できない（test_2）、3 populated の読み取りの失敗（test_3）、4 複数の周期の後も未確認（test_4）、5 予約・登録・開始の確認の拒否（test_5）、6 再起動の後も拒否（test_6、test_6b：名前の変化・エラーの解消では戻らない）、7 最初の周期より前の受付（test_7、test_7b）、8 記録の保存の失敗の後の監視（test_8）、9 確認の後の回収（test_9）、10 空の親の削除の失敗との区別（test_10）、記録の互換（古い記録の復元、再生できない記録は FAIL_SAFE） |
| D30-02 | `test_d30_02_trial_slots.py` | 12 | 反復番号 0、0、99 の例、範囲、枠の一意性、再試行の枠、別のタスク・構成・反復・実験への再試行の拒否、INVALID_ENV の規則、開く時の矛盾の拒否（ファイルは変えない）、再試行を含む記録の再オープン、拒否の時に何も残さない |
| D30-03 | `test_d30_03_final_verification.py` | 8 | write と verify が独立の計画、複数の分岐と最終の検証、検証の後の成果物の変更、計画の改訂の後の古い検証、不正な Progress による DONE、順序のない Progress、最終の検証を先に完了 |
| D30-04 | `test_d30_04_inbox_permissions.py` | 14 | umask 0077・0022・0000 で 0640、group と other の書き込みの bit のある inbox、リンクの先の inbox、他人の inbox（root の特権の試験）、群の違い、名前にある symlink・hardlink・fifo・ファイル |
| D30-05 | `test_d30_05_crash_judge.py` | 13 | D29 の journal（unit 全体）、systemd の後片付け、再起動した DS の停止、古いインスタンスの要求、時刻の近さだけ、2 つの証拠、各条件の個別の失敗、left-over のプロセス |
| D30-05 | `test_e5_candidate_supervisor_crash.py` | 2（候補） | A と B（適合する環境だけ。**未実行**） |

すべての修正は、試験を先に書いて、失敗を確かめてから実装しました。D30-04 では、修正の前の実装で新しい試験の 8 件が失敗することも確かめました。

## 4. 既存の設計との整合

- **DS（D30-01）：** D20〜D24 の規則（開始の窓、期限、`confirm_ms`、FAIL_SAFE、A1 の親、KILL_UNCONFIRMED での新しい作業の拒否）を、予約の段階にそのまま広げました。新しい OS の権限は加えていません。
  - 既存の契約の試験（`test_sr01_deadline_supervisor.py`、`test_e5_r03_a1_parent.py`）は、変えずに成功しました。開く時の確認を読むだけにしたのは、このためです。周期を開く時に回すと、「再起動の後、試験より前の状態」を見る既存の試験の前提が崩れます。
- **Results Store（D30-02）：** D.V1（凍結した spec）、O-3、`max_retries` と同じ規則を、枠に広げました。台帳ではありません。
- **Planning（D30-03）：** WP2-06 の規則（改訂は完了した工程を変えない、上限）を保ちました。Runtime の完了の検査は別にあり、変えていません。
- **S-R04（D30-04）：** S-R04 の計画の受け渡し（0640、O_EXCL、fsync）を、umask に依存しない形にしました。P2 の側の確認（`read_bundle`）は変えていません。
- **E-5（D30-05）：** 39 件、D22〜D28 の判定の基準、期限の条件は変えていません。

## 5. 永続の記録の互換性

| 記録 | 変更 | 互換 |
|---|---|---|
| DS の記録 | 新しい事象 `reserve_state` | **古い記録は新しいコードで復元できます**（試験あり）。新しいコードが `reserve_state` を書いた記録を古いコードで開くと、古いコードは KeyError で開けません（起動しない。安全の側）。記録の形式の版は変えていません |
| Results Store | 形式は不変（`user_version` は同じ） | 規則が厳しくなったため、枠に矛盾する既存の記録は開く時に拒否されます（意図どおり。自動の修正はしません）。開発の記録（WP2-07 の結果など）は、Results Store のファイルとしては保存していません |
| Journal v3・v4 | 変更なし | 7章の I の試験 |
| Planning の Progress | メモリの中だけ（永続化なし） | `order` の項目を加えました。`Progress()` と `.done()` の既存の使い方は同じです |

## 6. 試験の総数と増減

| 区分 | 件数 |
|---|---|
| 開始（D29 の後） | 3 039 |
| 追加（通常の試験） | 61（D30-01 14、D30-02 12、D30-03 8、D30-04 14、D30-05 13） |
| 追加（候補の e5 の試験、`e5_candidate`） | 2 |
| 削除・無効化 | 0 |
| **合計** | **3 102** |

既存の試験は変えていません。変えたのは、試験の補助（`tests/support/supervisor_world.py` に故障の切り替え 2 つ、`tests/support/e5_judge.py` に判定）と、`tests/conftest.py`・`pyproject.toml`（`e5_candidate` の区分）です。

## 7. 品質の検査の結果

### 7.1 8 種類の検査（作業ツリー、commit の前）

**すべて成功しました。** 内訳：秘密情報の走査、`uv lock`（変更なし）、`uv sync`（変更なし）、ruff check、ruff format（291 ファイル）、mypy（291 ファイル）、import-linter（10 の契約）、pytest（2 971 成功、131 は対象外。対象外の内訳は sandbox 56、simulation 34、e5 39、e5_candidate 2）。

### 7.2 試験の組み合わせ（実行できる全試験を 2 回）

対象は commit `ba9e5e8`（D30-01〜05 の修正。A は一般の利用者 `nobody` の所有する clone、ほかは作業ツリー）です。

| # | 組み合わせ | 結果 |
|---|---|---|
| A | 一般の利用者（`nobody`）、`-m "not privileged"` | **2 964 成功**、138 は対象外（privileged 7、sandbox 56、simulation 34、e5 39、e5_candidate 2） |
| B | root、特権の試験（`-m privileged`） | **7 成功** |
| C | root、Sandbox の開発用の試験（`-m sandbox`、Docker あり） | **56 成功** |
| D | simulation（`-m simulation`） | **34 成功**（317 秒） |
| E | ネットワークの遮断（`unshare -n`）、既定の試験 | **2 971 成功** |
| F | ネットワークの遮断、Sandbox | **56 成功** |
| G | 実行できる全試験（1 回目） | **3 061 成功**、41 は対象外（e5 39、e5_candidate 2：適合するホストでない） |
| H | 実行できる全試験（2 回目） | **3 061 成功**、同上 |
| I | Journal v3・v4 の互換（`test_event_versions.py`、`test_wp2_01_journal_v4.py`、`test_types_serialization.py`） | **103 成功** |
| J | 予算と Recovery（`test_budget_ledger.py`、`test_wp12_recovery.py`、`test_wp2_08_experiment_budget.py`） | **115 成功** |

- **失敗は 0 件です。** 実行していないのは e5 の 39 件と e5_candidate の 2 件だけで、成功には含めていません。
- CI の失敗の判定の回帰（`test_e5_result_checker.py`）と成果物の公開の拒否の回帰（`test_e5_d25_artifacts.py`、`test_e5_d26_public_output.py`、`test_ci_e5_definition.py`）は、A・E・G・H に含まれ、成功しました。
- **D28 の CLI の時間切れ**（`test_wp10_cli_process.py::test_a_whole_session_in_a_child_process`）：8 種類の検査、A、E、G、H のどれでも**再発していません**。
- 別の UID の P1・P2 による inbox の実際の受け渡し（D30-04）は、**未実行**です。この環境では、新しい OS の利用者を加えずに行える試験がありません。

### 7.3 Codex の環境で環境起因とされた 388 件

一覧を受け取っていないため、1 件ずつの対応はできません。参考として、この環境で動く条件が異なる区分を示します。

| 区分 | 件数 | 必要な環境 | 今回の結果 |
|---|---|---|---|
| privileged | 7（D30-04 の 1 件を含む） | root | 7.2 の B |
| sandbox | 56 | Docker、P1・P2 の OS 利用者、root | 7.2 の C、F |
| simulation | 34 | 長い時間 | 7.2 の D |
| e5 | 39 | 適合するホスト（cgroup v2、systemd、MAC） | 未実行（E5_NOT_RUN） |
| e5_candidate | 2 | 同上 | 未実行（E5_CANDIDATE_NOT_RUN） |
| 一般の利用者での通常の試験 | — | root でないこと | 7.2 の A |

この表は、388 件の内訳と一致することを主張しません。388 件の一覧を受け取れば照合します。

## 8. 証拠の必須化と、E-5 の固定の一覧の変更の案（承認の案。実施していない）

### 8.1 固定の一覧の新旧の対応（39 件 → 41 件の案）

| 旧（39 件） | 新（41 件） |
|---|---|
| 39 件すべて | そのまま（名前も変えない） |
| — | 追加：`tests/unit/test_e5_candidate_supervisor_crash.py::test_e5_candidate_the_supervisors_main_process_alone_crashes_with_a_running_container`（A） |
| — | 追加：`tests/unit/test_e5_candidate_supervisor_crash.py::test_e5_candidate_an_explicit_kill_of_the_whole_unit_with_a_running_container`（B） |

変更の内容は次のとおりです。

- 2 件の `pytestmark` を `e5_candidate` から `e5` にする。
- `tools/e5/expected_e5_tests.txt` に 2 行を加える。
- `check_results.py` の「Supervisor 付きの Docker」の判定に含めるかを決める（案：含める）。

### 8.2 証拠の必須化（workflow の変更。別の承認）

| 証拠 | 収集（`collect_evidence.sh`） | 形式の確認（`stage_artifacts.py`） | `--required`（`ci.yml`） |
|---|---|---|---|
| `ds_restart.json` | 済み（D28） | 済み：`verdict`、`events` | **追加の案** |
| `natural_exit.json` | 済み | 済み：`verdict`、`state` | **追加の案** |
| `supervisor_crash_main.json`（A） | **追加の案** | **追加の案**：`verdict`、`journal_unit_lines`、`clocks_at_kill` | **追加の案** |
| `supervisor_crash_unit.json`（B） | **追加の案** | 同上 | **追加の案** |

D25・D26 の公開の制限（許可の一覧、走査、manifest、公開の記録は要約だけ）は変えない案です。

## 9. 修正の後の E-5 の実行の承認の案（D32 案）

- **ブランチ：** `impl/phase-2-evaluation`。
- **SHA：** workflow の SHA と対象の SHA は同じ commit にします（この報告の commit の後のリモートの HEAD。最終の報告に記す SHA）。
- **選択肢 1（変更なし）：** 固定の 39 件だけを実行します。D31 の修正の後のコードで、既存の 39 件が成功するかを確かめます。
- **選択肢 2（8 章の承認の後）：** 41 件と、必須の証拠の追加を含めて実行します。
  - workflow と一覧の変更は、実行の承認とは別に承認します。
  - 変更の commit の後の SHA を対象にします。
- **runner：** 標準の `ubuntu-24.04`、公開のリポジトリです。larger runner と self-hosted は使わず、追加の課金はありません。
- **実行：** 手動で 1 回です。承認のない再実行はしません。

## 10. Codex による再審査の対象

1. D30-01：`supervisor.py` の差分（`_enforce_reservations`、`_startup_check`、`_health`、`register`、記録の再生）と 14 件の試験。とくに、開く時の確認を読むだけにした判断と、その間の受付の条件。
2. D30-02：`sqlite_results.py` の枠の規則と 12 件。
3. D30-03：`planner.py`（`validate`、`Progress.order`、`_current`、`status`）と 8 件。
4. D30-04：`sandbox_inbox.py` と 14 件。別の UID の受け渡しは未実行です。
5. D30-05：`judge_crash` の原因の判定と、候補の 2 件の試験（未実行）。
6. 試験の区分 `e5_candidate`（`conftest.py`）が、`-m e5` と固定の一覧に影響しないこと。

## 11. E-6 の実行の計画の案と、残る条件

`docs/design/phase-2/E6_EXECUTION_PLAN_DRAFT.md` にまとめました。

- 対象：P-5 の 18 項目、自己診断の 9 項目、隔離、DS の 6 項目、S-R04、D30-01〜05、D29 の未確認の項目。
- 各項目について、既存の試験、E-6 で要る試験、証拠、数値の条件、未実装の部分を示しています。
- 候補の値と承認済みの値は区別しています。
- E-6 の基準は決めていません。

残る条件は次のとおりです。

- Codex の再審査
- 修正の後の E-5
- 一覧の変更の承認
- E-6 の担当と VM（費用は別の承認）
- 未実装の試験：fork の繰り返し、逃げ道の探索、予約の段階の実環境の停止、別の UID の受け渡し
- Codex の E-6 の案の本文の受領と照合
- WP の審査とオーナーの受け入れ

## 12. 変えていないこと

- CI の設定（`.github/`）、`tools/e5/expected_e5_tests.txt`、`uv.lock`。依存関係の追加もありません。
- 合格の基準と期限の条件。
- 過去の E-5 の記録と成果物。
- `main`、Phase 1 のブランチ。merge と force push はしていません。
- Asset Library・Template Engine・Workflow Engine の計画と、長期の機能の選別の方針。
