# E-6（SG-1）の実行の計画の整理（D31）

> 文書の状態：**DRAFT**（整理だけ。承認された試験の一覧ではない）　作成：2026-11-28　更新：2026-11-29（D32）　根拠：D31、D32
> **E-6 は実行していない。** この文書は、E-6 の確認の一覧と、承認済みの設計の対応を整理するだけです。E-6 の合格の基準は決めていません。基準を決めるのは、E-6 の担当とオーナーの承認です（`E5_E6_EXECUTION_PLAN.md` 2章：「開始の前に固定する。開発者は変えない」）。
> **Codex の E-6 の案と D30 の原文：** D31 と D32 で保存と照合を求められていますが、本文はこの session に渡されていません（D32 の指示文に「別途渡す」とありますが、指示文にもリポジトリにもありません）。そのため、保存も照合もしていません（**未受領・未照合**）。下の対応は、リポジトリの承認済みの設計からの整理です。要約だけで照合が完了したとはしません。
> **D32 の変更：** 候補の 2 件は、E-5 の固定の一覧に入りました（`test_e5_supervisor_crash_cases.py`、41 件）。必須の証拠は 19 項目です。

## 1. 用語：候補の値と承認済みの値

| 区分 | 例 | 扱い |
|---|---|---|
| **承認済みの値**（製品の設定・既存の基準） | DS：`confirm_ms` 2 000、余裕 `margin_ms` 1 000、tick 1 秒、開始の窓 10 000 ms。コンテナの中の余裕 5 秒。E-5 の判定の窓（要求は期限 ＋ 猶予 ＋ 余裕から 3 tick 以内、確認は要求から 2 000 ms 以内） | E-5 で使った値。E-6 でも同じ値を使う案。ただし E-6 の基準として固定するのはオーナー |
| **候補の値**（この文書の案。未承認） | E-6 の試験の期限と猶予の組み合わせ（例：3 000 ＋ 1 000、12 000 ＋ 1 000）、繰り返しの回数、fork を繰り返すプログラムの数 | 承認されるまで基準ではない |

## 2. 確認の項目と既存の試験の対応

凡例：

- 「開発」：開発の環境（Fake・Docker の dev モード）で成功済みの試験
- 「E-5」：run `46190511330` で成功した試験（旧の対象の SHA `41d05e0`。**D31 の修正の後のコードの証拠ではない**）
- 「要実環境」：E-6 の VM で確かめる必要があるもの

### 2.1 P-5 の 18 項目（`WP2-04_P5.md`）

| 項目 | 既存の試験 | E-6 で要る試験 | 証拠 | 数値の条件 | 未実装・未確認 |
|---|---|---|---|---|---|
| 1 期限を過ぎた CANCELLING・RECOVERING | 開発：`test_item1_*` | 実の Journal と台帳で同じ試験 | Journal の事象 | 1 周期（承認済み） | なし |
| 2 監視は承認などをしない | 開発：`test_item2_*` | 同上 | Journal | — | なし |
| 3 期限の後に必ず止まる（SIGTERM の無視） | 開発、E-5：`test_supervised_docker_the_supervisor_stops_it_alone_p1_and_p2_gone` | P1・P2 を止めた状態で、DS だけが止める（独立の VM） | DS の記録（KILL_REQUESTED、KILLED）、Docker の終了コード 137 | E-5 の判定の窓（承認済みの値） | fork を繰り返すプログラム（DS の受入の条件 1）は E-5 に試験がない（**未実装**） |
| 4 停止の後の OUTCOME_UNKNOWN と保留 | 開発：`test_item4_*` | 実の DS と P2 で | Journal、台帳 | — | 実の DS との組み合わせは未確認 |
| 5 子の異常終了の結果不明 | 開発：`test_item5_*` | 同上 | Journal | — | 同上 |
| 6 時計を戻しても期限は延びない | 開発：`test_item6_*`、DS の契約の試験（boot の時計） | 実環境で壁時計を戻す | DS の記録の boot の時刻 | 期限は延びない | P2 の再起動の後の壁時計の巻き戻しは防げない（既知の残る問題） |
| 7 監視の異常終了で Journal と台帳は変わらない | 開発：`test_item7_*` | 実環境 | Journal、台帳 | — | なし |
| 8 P1 の SIGKILL の後もコンテナ側で止まる | 開発：`test_items_8_h_a_*`、E-5：独立の停止 | 独立の VM | 3 と同じ | 3 と同じ | なし |
| 9 再起動の後の残りの回収 | 開発：`test_item9_*` | 実環境 | Docker の一覧、一時データ | — | なし |
| 10 自己診断の失敗で 1 行も動かない | 開発：`test_a_failed_self_diagnosis_refuses_every_start` | 実環境で MAC を外した場合 | `prepare` の拒否、コンテナが作られない | 0 行 | なし |
| A P2 の外からの期限の停止 | 開発、E-5：独立の停止と `test_ds_service_*` | 独立の VM | 3 と同じ | 3 と同じ | なし |
| B PID 1 の監督を止められるか（保護の根拠にしない） | 開発：`test_item_b_*` | 実環境で記録だけ | 観測 | — | 保護の根拠にしない |
| C 生存の記録は 1 つ | 開発：`test_item_c_*` | — | — | — | なし |
| D P2 の停止中の新しい実行の拒否 | 開発、`test_wp2_02_os_users.py`（E-5 の既存の試験の再実行） | 別の OS 利用者で | IPC の拒否 | — | なし |
| E P2 の停止中の Attempt | 開発：`test_item_e_*` | 実環境 | Journal、Docker | — | P2 の停止中は止まらない（計測済み。DS が止める） |
| F 古い epoch の記録を信じない | 開発：`test_item_f_*` | — | — | — | なし |
| G IPC（UID、ID、重複、古い epoch） | `test_wp2_02_os_users.py` | 別の OS 利用者で | IPC の拒否 | — | なし |
| H P1 の SIGKILL の後も期限で止まる | 開発、E-5：独立の停止 | 独立の VM | 3 と同じ | 3 と同じ | なし |

### 2.2 自己診断の 9 項目（`WP2-03_DOCKER_SANDBOX.md` 3章）

daemon、API の版、seccomp、userns、no-new-privileges、cgroup の制限、イメージ（ID とダイジェスト）、管理外の残り、MAC の 9 項目です。

| 既存の試験 | E-6 で要る試験 | 証拠 | 未確認 |
|---|---|---|---|
| E-5：`test_container_profile_passes_all_nine_self_diagnosis_checks`、`test_container_runs_confined_by_the_approved_mac_profile` | userns-remap を有効にした固定の版の Docker で、9 項目すべて（E-5 の runner は userns-remap ではない） | 自己診断の結果、実際のプロセスの MAC のラベル | userns-remap の環境は未確認 |

### 2.3 隔離の条件（逃げ道の探索。`SG1_AND_SR04_PLAN.md` の確認の一覧）

対象は、コンテナからの脱出、cgroup の外のプロセス、ネットワーク、ホストのファイル、Docker のソケット、時間の上限の回避です。

| 既存の試験 | E-6 で要る試験 | 未実装 |
|---|---|---|
| E-5：`test_container_confinement_is_verified_and_only_then_untrusted_could_be_allowed`、`test_container_has_no_network`、`test_os_p1_reaches_neither_docker_nor_the_supervisor` | 独立の担当による探索（開発者の試験に限らない）。ホストの側の外への通信の遮断 | 探索の手順と項目は E-6 の担当が開始の前に固定する（**未作成**） |

### 2.4 DS の受入の条件の 6 項目（`DEADLINE_SUPERVISOR_DESIGN.md` 8章）

| 条件 | 既存の試験 | E-6 で要る試験 | 未実装・未確認 |
|---|---|---|---|
| 1 P1・P2 の SIGKILL の後、期限の内に populated 0（PID 1 の監督の停止、fork の繰り返しを含む） | E-5：独立の停止 | fork を繰り返すプログラムと、PID 1 の監督を止めるプログラムでの停止 | fork の繰り返しの固定のプログラムが**未実装** |
| 2 DS の SIGKILL で新しい開始の拒否、再起動の後に期限で止まる | E-5：`test_ds_service_*`（4件）。D32：`test_e5_supervisor_crash_cases.py`（2件、固定の一覧の中） | 主プロセスだけの異常終了（実行中のコンテナあり）と、unit 全体の停止を区別して | 2 件は実環境で未実行 |
| 3 壁時計を戻しても延びない。boot ID の違い・記録の破損で FAIL_SAFE | 開発：DS の契約の試験 | 実環境で壁時計を戻す、記録を壊す | 実環境は未確認 |
| 4 委任の部分木の外に触れない、Journal・台帳・Docker のソケットに届かない | E-5：A1 の 8 件、`test_os_the_supervisor_service_has_no_root_no_capabilities_no_docker` | 独立の VM | なし |
| 5 停止を確かめられなければ KILL_UNCONFIRMED、新しい開始の拒否 | 開発：DS の契約の試験。D31：予約の段階（`test_d30_01_*`）。D32：停止の要求から確認までの拒否（`test_d32_stop_window.py`） | 実環境で停止できない状態を作る（例：所有者の違う親） | **実環境は未確認**（予約の段階は D31 で追加、修正の後の E-5 は未実行） |
| 6 systemd の下にない、cgroup v2 でない場合の拒否 | 開発：`test_the_a1_service_refuses_outside_systemd_and_outside_its_own_cgroup` | 実環境 | なし |

### 2.5 S-R04 の受入の条件（`SG1_AND_SR04_PLAN.md` 1.4）

| 条件 | 既存の試験 | E-6 で要る試験 | 未確認 |
|---|---|---|---|
| 作業ツリーへの書き込みはすべて WP-08 の経路（Permit なしは 0 件） | 開発：`test_sr04_docker_io*.py`、E-5 の再実行 | 実環境 | — |
| 出力からの自動の反映 0 件 | 同上 | 同上 | — |
| P1 → P2 の受け渡し（inbox）。D31：0640 を umask に依存しない（D30-04） | 開発：`test_d30_04_inbox_permissions.py`（同じ利用者） | **別の UID の P1 が書き、P2 が読む** | 別の UID の受け渡しは**未実行**（この環境では行っていない） |

### 2.6 D30-01〜05 の回帰の確認

| 指摘 | 開発の環境の回帰の試験 | E-6（または修正の後の E-5）で要る確認 |
|---|---|---|
| D30-01 予約の段階の停止 | `test_d30_01_reservation_kill.py`（14件） | 予約の親に置いたプロセスの停止の実環境の確認（候補。試験は未作成） |
| D30-02 試行の枠 | `test_d30_02_trial_slots.py` | 実環境は不要（純粋な検査） |
| D30-03 最終の検証 | `test_d30_03_final_verification.py` | 実環境は不要 |
| D30-04 inbox の権限 | `test_d30_04_inbox_permissions.py` | 別の UID の受け渡し（2.5） |
| D30-05 異常終了の区別 | `test_d30_05_crash_judge.py`、`test_e5_supervisor_crash_cases.py`（D32 で固定の一覧に入った） | 2 件を実環境で（修正の後の E-5） |

### 2.7 D29 で残った未確認の項目

| 項目 | 対応 |
|---|---|
| 主プロセスだけの異常終了のとき、委任の cgroup に残ったコンテナを systemd が止めるか | D30-05 の A（`test_supervised_docker_the_main_process_alone_crashes_with_a_running_container`）。実環境は未実行 |
| journal の時刻と DS の記録の時刻を同じ時計とみなしたこと | 候補の試験は、kill の時点で 3 つの時計（MONOTONIC、BOOTTIME、REALTIME）を同時に測り、その差で変換して記録する（`clocks_at_kill`、`clock_note`） |
| 異常終了の試験の `stopped_by` の文言が journal と一致しない | D30-05 の B が unit 全体の停止を明示的に判定する。D32：既存の試験の `stopped_by` も、時刻の窓ではなく journal と記録の証拠で決める（`crash_stop_cause`）。この試験は主プロセスだけの異常終了の証拠にしない |

## 3. E-6 の開始の前に必要なこと（残る条件）

1. D31 の修正の Codex による再審査と、修正の後の E-5 の実行（別の承認）。
2. D32 で、固定の一覧の変更（41 件）と証拠の必須化（19 項目）を実施した。修正の後の E-5 の 4 回目の実行の承認（`D32_D31_RESIDUAL_AND_E5_41.md`）。
3. E-6 の担当（開発者でない者）と独立の VM の手配。オーナーの判断で、**外部の VM の作成と費用は別の承認**。
4. E-6 の確認の一覧と合格の基準の固定（担当とオーナー）。この文書の候補の値は基準ではない。
5. 未実装の試験：fork を繰り返すプログラムの停止、逃げ道の探索の手順、予約の段階の停止の実環境の試験、別の UID の inbox の受け渡し。
6. Codex の E-6 の案と D30 の原文の受領と、この整理との照合（未受領・未照合）。388 件の一覧の受領と照合（未受領・未照合）。
7. WP2-01〜08・11 の審査の合格と、オーナーの受け入れ。
