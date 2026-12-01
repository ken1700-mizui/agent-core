# D63：D62 の指摘（D62-01〜11）の訂正と、環境に依存しない I-2 の完成

> 文書の状態：**DRAFT**（D64 の限定の独立の審査を待つ）　作成：2026-12-01　根拠：D63（オーナーの指示）
>
> **主張しないこと：**
> - D62 の指摘が解消したとは、この文書では判定しません。判定は D64 の独立の審査とオーナーが行います。
> - 実環境の時間の性能は測っていません。実環境での実行もしていません。
> - 今の事前の確認（preflight）の出力を、環境の適格の確認とはみなしません。
>
> **資料：**
> - D62 の報告そのものは、この session で受け取っていません。
> - 反例は、D63 の指示文の記述と実際の source から再構成しました。
>
> **変わらないこと：**
> - E-5 の正式な受入は変わりません。D60-R02 と D60-R05 は再び開いていません。
> - DL-1 Option A（厳密な B と H。B より前に通常の強制の終了をしない）は変わりません。
> - SG-1 は受け入れていません。SC-1・SC-2 は保留のままです。Phase 2 は 15 の WP のうち 9 が完了です。
>
> **D61 の報告は書き換えません。** D61 の記述のうち誤りだったものは 6 章で訂正します。

## 1. 開始の状態

| 項目 | 値 |
|---|---|
| 開始の HEAD | `23921323340ff1d9b9d36ef62e2a68166ac163f6`（手元とリモートが一致、作業ツリーはきれい。親は `06f7df4`） |
| D63-A | `89b54d0`（D62-01・02・06・07） |
| D63-B | この報告のコミット（D62-03・04・05・08・09・10・11 と I-2 の残り） |

## 2. 指摘ごとの対処

| 指摘 | 修正の前の反例（再構成） | 対処 | 恒久の回帰試験 |
|---|---|---|---|
| D62-01 永続の失敗の後の crash | intent の追記が失敗し、kill は続き、crash の後の再起動の intent（8 000 005 000 ns 付近）が「最初の試み」として記録された。印なし | intent に `first_attempt_proven` を記録する。真になるのは、この実行体が自分で予約・登録した受付だけ（`_local`）。再起動の後の最初の intent は「より前の試みがありえた」（`first_intent: {"not_observed": "earlier_attempt_possible"}`）とし、J2 は PASS にならない。メンバーの一覧をこの実行体が完全に読んでいない受付では、名前空間の init による終了の推論をしない（`member_history: incomplete_after_restart`） | `test_d63_corrections_a.py` の `test_d62_01_*`（3 章の表） |
| D62-02 移行の lease の競合 | 検査と承認と消費と解放が同期していなかった | `TransitionLease`：一つの mutex。承認は一回限りの nonce。`consume` は lease の下で実行。`release` は実行中の消費を待つ。新しい検査は発行済みの承認を無効にする | `test_d62_02_*` |
| D62-03 認証した記録の再生 | 認証した Fake-Supervisor の記録で、KILLED の後に cgroup が作り直され、最後の状態が KILL_UNCONFIRMED でも PASS。同じ受付の二回目の登録（別の target）でも PASS | `replay`：既知の種類だけ、受付ごとに登録は一回、合法な遷移（`_LEGAL`）、target の一致、すべての episode を判定。最後の状態が KILL_UNCONFIRMED なら FAIL。J2 は episode の最初の intent から。manifest の `expect`（`deadline_stop`・`closure`）ごとの受入 | `test_d63_corrections_b.py` の `test_d62_03_*`（端から端までの認証した記録を含む） |
| D62-04 承認の自己認証 | 呼び出し側が設定から自分で作った承認（`Approval` と `config_digest`）が通った | `require_bounds`・`Approval`・`config_digest` を廃止。一つの不変の `RunSpec`（run id、正確な SHA、ケースと上限、manifest、診断の範囲と必須の一覧、必須の trace）を、リポジトリに置いた所有者の承認の一覧（`tests/support/e6_approved_runs.py`、今は空）の正規の digest と照合する。どの欄を変えても別の承認されていない仕様。秘密の欄は形の不一致で拒否 | `test_d62_04_*` |
| D62-05 実行の寿命 | 順序が `limits → arm → disarm → cleanup`。準備の失敗の後は後始末をしない | 保護（外部の緊急の停止）を最初に入れる。どの部分の失敗の後でも後始末を試みる。後始末は期限つきで、検証できたときだけ保護を外す。検証できない後始末は `CleanupIncompleteError`（保護を残す）、外せない保護は `ProtectionStateUnknownError`。上限（操作の数、入力、出力、時間）は adapter の実際の呼び出しに掛かる | `test_d62_05_*`（全分岐） |
| D62-06 診断の一覧の粒度 | 重複と余分の観測があっても `complete=True` | 操作ごとの必須の観測（`RequiredObservation`：種類、target、episode、site、数、必須の欄）。余分と重複は拒否。一覧は run id に結び付ける | `test_d62_06_*` |
| D62-07 診断の寿命 | `flush` が 0.4 s かかりうる（期限の合算。静的に確認）。遅れて止まった writer の fd が残った | 呼び出しごとに一つの絶対の期限。`run_pending` も期限を守る。writer は自分の fd を閉じる | `test_d62_07_*` |
| D62-08 ケース・trace・run の偽の合格 | SV-02 が証拠なしで PASS。空の CPU の集合が完全。`traces={}` が受入。PID の再利用で古い exit が新しいプロセスを終わらせた | ケースごとの証拠（`basis`、`removal`、`supporting`、`refusal`、`refusal_after_restart`、`p1_outcome_unknown`、`invocation`、`stop_sender`、`watchdog_result`）。欠ければ UNCONFIRMED、反すれば FAIL。invocation の変化は記録から取る（`invocation_change`）。必須の trace は仕様に結び付け、欠けも余分も通さない。CPU の集合は空でなく、事象は期待の CPU と窓の中だけ、`entries == read_events == 解析した数`。プロセスは寿命の識別（pid と開始の時刻）。signal の事象は stop_sender の証拠として残す | `test_d62_08_*` |
| D62-09 NV-1 の metadata | 承認した digest が、別の commit・selection でも通った | 承認は組（artifact の digest、commit、selection、環境、設定の digest）。どれかが違えば認証しない。今の環境か設定が違うか不明なら TARGETED | `test_d62_09_*` |
| D62-10 事前の確認の数値 | PF-13 が 2 000 ms で PASS。負の値が PASS | PF-13 は試行の数が承認の数以上、Q・J・L・E がそれぞれ負でない整数で合計 1 000 ms 以下。PF-09・14・15 も負と真偽値を拒否 | `test_d62_10_preflight_numbers_are_validated` |
| D62-11 試験の回復 | D61 が緊急の停止の否定の試験と DQ-8 の否定の場合を減らし、移行の試験の `not report.ready` は常に真で無意味だった | 緊急の停止の試験（2 件）と DQ-8 の否定（5 件）を戻した。`not ready` を `clear is False` と理由の確認に替えた（6 か所）。disarm を後始末の前に置く期待を替えた。準備の途中の失敗でも後始末することを確かめた | 6 章 |

## 3. 永続の失敗と crash の境界の表（D62-01）

| 境界 | 試験 | 結果 |
|---|---|---|
| intent の前（kill の前に crash） | `test_d62_01_new_boot_and_empty_confirmations_still_hold_after_a_restart` | 再起動の後も KILLED（同じ cgroup が空）。この実行体の intent は証明なし（下の限界） |
| 追記の失敗（1 byte も書かない） | `test_d62_01_a_failed_intent_then_a_crash_…[before_bytes]`、`test_d62_01_the_reported_reference_shift_is_marked_uncertain` | 後の intent を最初としない。`earlier_attempt_possible` |
| 途中までの追記 | 同 `[partial]` | 同上。有効な前半から回復 |
| fsync の失敗 | 同 `[fsync]` | 同上 |
| head の更新の失敗 | 同 `[head]` | 同上 |
| 永続の intent の後、kill の前 | `test_d62_01_after_a_durable_intent_and_before_the_kill` | 永続の、証明された最初の intent を使う |
| kill の後、結果の前 | `test_d61_corrections_a.py::test_r03_the_first_attempt_survives_a_crash_before_the_request_record` | 最初の intent を使う |
| 失敗の繰り返し | `test_d62_01_repeated_failed_attempts_keep_the_first_reference` | intent は一つ、基準は最初 |
| メンバーの喪失と追記の失敗（CP-1'） | `test_d62_01_a_member_lost_with_a_failed_append_never_closes_the_target` | KILL_UNCONFIRMED（修正の前は EXPIRED_UNSEEN） |

**限界：** 再起動の後に初めて kill を試みた受付でも、それが本当に最初の試みだと証明できなければ J2 は UNCONFIRMED になります。安全の側に倒しているため、正当な証拠を失う場合があります（偽の合格にはなりません）。

## 4. 修正の前の再現（2392132 の worktree。削除済み）

| 指摘 | 修正の前 | 修正の後 |
|---|---|---|
| D62-03 KILLED の後の最後の KILL_UNCONFIRMED（認証した記録） | PASS | FAIL |
| D62-03 二回目の登録（別の target） | PASS | 受付 FAIL、記録 FAIL |
| D62-04 自分で作った承認 | 受け入れた | API を廃止。承認の一覧にない仕様は拒否 |
| D62-05 順序 | `limits, arm, disarm, cleanup` | `arm, limits, …, cleanup, disarm` |
| D62-05 準備の失敗 | `limits` だけ（後始末なし） | 後始末を試みる |
| D62-08 SV-02 の証拠なし | PASS | UNCONFIRMED |
| D62-08 空の CPU の集合 | PASS | UNCONFIRMED |
| D62-08 `traces={}` | PASS | 受け入れない |
| D62-08 PID の再利用 | PASS | UNCONFIRMED |
| D62-09 別の commit・selection の承認した digest | 認証した | 認証しない |
| D62-10 PF-13 が 2 000 ms | PASS | FAIL |
| D62-10 PF-14 が負 | PASS | FAIL |

D62-01・02・06・07 の再現は D63-A で行いました（2 章の表）。D62-07 の `flush` の遅れは、時間では再現せず、source で確認しました。

## 5. 偽の部品での実行の範囲（Fake）

本物の Supervisor の論理と偽の cgroup で確かめたもの：

- FC-01・02・03・04・05・09、RS-01、SV-01（D61-B の試験を、ケースごとの証拠を要する形に直した）
- FC-06：停止の途中の解放と新しい受付の拒否
- FC-07：単位の再起動の後も拒否が続く
- FC-08：開始を確認した後の親の削除で KILL_UNCONFIRMED。P1 は OUTCOME_UNKNOWN で費用の保留を残す（製品の経路は `test_wp2_04_p5` の item 4 と同じ）。保留が外れていれば FAIL
- 予約・登録・開始の報告を、未確認の停止の間に、それぞれ個別に拒否する
- 回復：読めるようになった後の有効な確認でだけ KILLED
- 繰り返しの fork：部分木が空になるまで KILLED にしない
- 例外の後でも故障を元に戻す
- SV-02・03・04 の証拠の判定（invocation、stop_sender、watchdog の結果）

**限界：**
- FC-01 の `removal`、SV-02・03 の `stop_sender`、SV-04 の `watchdog_result` は、偽の部品では作れません。試験では判定器の結果（Verdict）や値を与え、「証拠がなければ PASS にならない」「反する証拠は FAIL」を確かめました。本物の証拠は実環境の adapter が要ります。
- FC-08 の P1 の証拠と DS の記録は、別々の偽の世界から来ています。両者を一つの実行でつなぐのは実環境です。

## 6. D61 の記述の訂正

D61 の報告の 7 章には「消した試験はありません」とあります。これは**誤り**でした。報告そのものは残し、ここで訂正します。

| D61 での変更 | 実際 | D63 の対処 |
|---|---|---|
| 緊急の停止の否定の試験（`harness_emergency_stop`、`vm_destroyed` の 2 件） | 削除していた | 戻した |
| DQ-8 の parametrize（tmpfs 7 件 → 4 件と 1 件、noexec 6 件 → 3 件） | 減らしていた。多くは D61 の R10 の試験が覆うが、空の出力、/tmp が tmpfs でない場合、写しの不一致は覆っていなかった | 5 件を今の出力の形で戻した（`test_dq8_restored_negatives`） |
| 移行の試験の `not report.ready` | `ready` は常に偽で、確認として無意味だった | `clear is False` と理由に替えた |

## 7. 試験の変更の一覧（D63-B）

| ファイル | 変更 | 件数 |
|---|---|---|
| `test_d59_e6_evidence.py` | intent に `first_attempt_proven`。trace の終了を寿命の識別で。上限の試験を `_validate_bounds` に（承認の結び付きは RunSpec の試験へ）。緊急の停止と DQ-8 の否定を戻した。NV-1 の新しい引数 | 41 → 48。`test_a_destructive_category_needs_its_own_approval` を `test_a_destructive_category_is_a_known_one` に置き換え |
| `test_d61_corrections_b.py` | adapter の偽物（保護が先、期限つきの後始末、disarm の結果、`execute`）。順序の期待を「後始末の後に disarm」に。準備の失敗の後の後始末。NV-1 の組。FC-01 の removal、RS-01 の refusal、SV-01 の invocation（記録から）。trace の窓と識別。必須の trace | 56 → 56。`test_r09_an_approval_is_bound_to_its_case_category_and_configuration` を `test_r09_bounds_are_exact_and_categories_known` に置き換え |
| `test_d59_diagnostic_and_transition.py` | `not ready` を `clear is False` と理由に（6 か所） | 23 → 23 |
| `test_e6_real_env.py` | 門を RunSpec に（`AGENTCORE_E6_RUN_SPEC`、`AGENTCORE_E6_EXECUTION_SHA`、承認の一覧）。承認されていなければ `E6_NOT_APPROVED` で失敗 | 5 → 5（印 e6、通常は除外） |
| `test_d63_corrections_b.py` | 新規 | 61 |

**置き換えた 2 件について：** 廃止した `Approval` と `require_bounds` を呼ぶ試験です。その API は自己認証で、D62-04 の反例そのものでした。確かめていた性質（承認がケース・分類・設定に結び付くこと）は、`test_d62_04_any_substituted_field_is_another_unapproved_spec` などがより強い形で確かめます。

## 8. 実環境の adapter の前提（未実装）

- E-6 の VM と、root の故障の注入の手段（rmdir、chown、cgroup.procs、tmpfs の権限）
- systemd の `systemctl`（restart、kill、watchdog）と単位の `InvocationID`・`Result`
- tracefs の `options/record-tgid`、cgroup・sched・signal の tracepoint、cgroup の id と inode の対応、CPU ごとの統計（entries、overrun、dropped、read events）
- 試験用のネットワークの宛先
- VM の側の外部の緊急の停止（arm と disarm と状態の照会）、期限つきの後始末と、その検証
- P1・P2・DS の別の OS 利用者
- 承認された RunSpec（その digest を `e6_approved_runs.py` に置くことは、オーナーの承認が要る）
- 秘密の鍵は RunSpec にも証拠の書き出しにも入れない（鍵の受け渡しは別の承認）

これらは環境の承認の後でしか作れません。部分的な実装を完成とは呼びません。

## 9. 手元の確認（非 root。Docker・systemd・ネットワークなし）

| # | 命令（要旨） | 結果 |
|---|---|---|
| 1 | 再構成の script（修正の前、`2392132` の worktree） | D62-03・04・05・08・09・10 の反例を再現（4 章） |
| 2 | `test_d63_corrections_b.py` | 61 成功 |
| 3 | `test_d61_corrections_b.py`、`test_d59_e6_evidence.py`、`test_d59_diagnostic_and_transition.py` | 56、48、23 成功 |
| 4 | 影響のある 74 ファイル（Supervisor、broker、E-5・E-6 の判定、診断、移行、NV-1 を使うもの） | 1610 成功、102 除外（sandbox 56、e5 41、e6 5） |
| 5 | `pytest -m e6 tests/unit/test_e6_real_env.py`（許可なし、承認されていない仕様） | 5 件とも門で失敗（`E6_NOT_AUTHORIZED`、`E6_NOT_APPROVED`）。skip なし |
| 6 | ruff check、ruff format --check | 合格 |
| 7 | mypy（320 ファイル） | 合格 |
| 8 | import-linter | 10 契約を維持 |
| 9 | 秘密情報の検査（index、コミット） | 0 件 |

D63-A の確認（633 成功、102 除外。D63-A の回帰試験 22 成功）は D63-A のコミットの時点のものです。

**途中の失敗（修正済み）：** 古い API を前提にした D59・D61 の試験（7 章）、偽物の登録の段階（開始の確認の欠け）、RunSpec の欄の名前、型と lint の指摘。

**全件の pytest は実行していません。**

## 10. 実行していないもの

- E-5 の再実行、E-6 の実環境の実行、実の Docker・systemd の試験、実の故障の注入、特権・破壊的な操作
- NV-1 の過去の実行、CI、VM、費用、実モデル、証拠のリポジトリ、holdout・validation
- Q・J・L・E の実測、kill の前の fsync による遅れの増加の測定

## 11. オーナーの判断が要る事項

- D64 の限定の独立の審査。
- 実環境の adapter の作成と、その環境・費用。
- 承認する RunSpec の digest（`e6_approved_runs.py`）。
- 3 章の限界（再起動の後の最初の試みの証明）を受け入れるか、証明の手段を足すか。
