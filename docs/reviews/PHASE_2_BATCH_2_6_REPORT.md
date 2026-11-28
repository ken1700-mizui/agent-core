# Phase 2 Batch 2.6 の報告（E-5 の準備、資産の管理と Workflow のロードマップ）

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-28　承認：D21
> **SG-1 の合格、Phase 2 の正式な完了は宣言しない。** この環境には cgroup v2、systemd（PID 1）、AppArmor・SELinux がない。そのため、Deadline Supervisor と P-5 の安全の条件は**未達成**のまま。使っていないもの：信頼しないコード、実 API、実モデル、実データ、validation、holdout、GitHub Actions（実行も設定の変更もしていない）。OS の利用者、systemd、cgroup、Docker の設定は変えていない。

## 1. 結果の一覧

| 項目 | 結果 | コミット |
|---|---|---|
| 開始の確認 | HEAD `3636d5d`、main `d0b8635`、Phase 1 `cfb31bf` を確かめた | — |
| D21 の記録と DS-01〜04 の修正 | D1〜D20 は変えずに D21 を追記 | `160d5c7` |
| Docker と Supervisor の接続（DS-04） | コンテナの作成と開始の分離、ID と Receipt と cgroup の照合 | `53afc32` |
| S-R04 の Docker の入出力 | 読みだけの入力、限られた出力、WP-08 の経路だけで反映 | `d592aec` |
| E-5 の試験と計画 | `e5` の区分（16 件、この環境では未実行）、workflow の変更の案（文書だけ） | `a001b26` |
| 資産・Template・Workflow の設計とロードマップ | 設計（製品のコードなし）、ROADMAP の Phase 4〜8、dev タスク 0.2.0 の修正の案 | `4d08f0a` |
| 最終の報告と STATUS | この文書 | （このコミット） |

既存の試験は1件も無効にも削除にもしていない。全体の試験の数は 2860（Batch 2.5 の終わりの 2812 から 48 件を追加）。

## 2. DS-01〜DS-05 の結果

詳細は `docs/design/phase-2/DEADLINE_SUPERVISOR_DESIGN.md` の12章。

| # | 結果 | 確かめた試験 |
|---|---|---|
| DS-01 記録の欠損 | **修正した。** 初期化は明示の `init` だけ。`open` は何も作らない。記録の消失、空のファイル（genesis なし）、完全な行の末尾の欠損、head の消失、内容の変更、別の記録への差し替えは、どれも FAIL_SAFE（新しい作業の拒否と、委任の部分木の停止） | 6つの損傷、初期化は1回だけ |
| DS-02 耐久性 | **修正した。** Broker の記録と同じ方式（独立の head、flock、所有者・権限・通常のファイル・リンクでないことの検査、途中の行の切り捨て、1行遅れの head の前進）。書き込みと fsync の失敗の後は「壊れた」として新しい作業を拒否し、**すでに持つ期限は強制し続ける**（停止の責任を手放さない）。一貫した巻き戻しと root の改ざんは検出を主張しない | 排他、権限、リンク、write・fsync・部分的な書き込みの失敗、途中の行、head の遅れ |
| DS-03 開始の遅れ | **修正した。** 開始していないことを証明できないものは、監視から外さない（EXPIRED_UNSEEN、KILLED、RELEASED も監視）。許されない所に現れたプロセスは止める | 契約の試験（Fake の cgroup）。下の表 |

**DS-03 の異常の時点と試験の対応：**

| 時点 | 試験（`test_sr01_deadline_supervisor.py`） | 注 |
|---|---|---|
| 登録の前 | `test_a_failed_registration_discards_the_created_container` | 作成だけで開始しない（開始は確認の後だけ）。登録の失敗で作ったコンテナを捨てる。**P2 の異常終了による「作成の後、登録の前」の残りのコンテナは、P2 の再起動の時の回収（WP2-03 の引き取り）に依る。DS の側の試験はない** |
| 登録の後（確認なしの開始） | `test_an_unconfirmed_start_is_killed` | — |
| 確認の後、開始の要求の途中・応答の消失・期限の後の遅れた開始 | `test_a_confirmed_start_that_arrives_late_is_killed`（3つの遅れ：7.001 秒、11 秒、60 秒） | EXPIRED_UNSEEN で監視を続け、現れたら止める |
| 窓を過ぎた確認 | `test_a_start_window_that_passed_is_refused_and_stays_watched` | — |
| 開始の後で報告の前 | `test_a_start_whose_report_was_lost_is_still_enforced` | — |
| DS の再起動 | `test_an_unseen_registration_survives_a_restart`、`test_after_a_restart_the_deadlines_come_back_from_the_record` | — |
| 回収・停止の後の再出現 | `test_a_released_or_killed_container_that_reappears_is_killed` | — |
| DS-04 Docker の作成と開始 | **修正した。** `create` → 登録（コンテナの ID、64 桁の16進）→ 確認 → `start_created` → `started(pid)`。作成の後に Receipt のラベルを確かめる。開始の後に init の `/proc/<pid>/cgroup` が登録の対象と同じかを確かめる（違えば NOT_A_MEMBER で P2 が止め、結果は不明として扱う）。名前だけでは信頼しない。DS は Docker API を持たない。受入の前の失敗は DEADLINE_UNAVAILABLE で、作ったコンテナは捨てる | 契約の試験と、実際の Docker（sandbox、2件） |
| DS-05 systemd | **確認の結果を記録した。未解決の設計の問題がある。** `Delegate=yes` は別の slice を渡さない。Docker の作る cgroup は root の所有。そのため、**今のテンプレートの配置は A1 を満たさない見込みが高い**。案：DS の委任の部分木の中に登録ごとの親を作り、`HostConfig.CgroupParent` でその下にコンテナを作らせ、DS は親の `cgroup.kill` を書く。**実装していない**（E-5 で成立を確かめてから、別の承認）。Watchdog、再起動、IPC の群は E-5 の項目。A2（root）は使っていない | — |

## 3. Docker の接続と S-R04 の結果

詳細は `docs/design/phase-2/SG1_AND_SR04_PLAN.md` の 1.6。

| 経路 | 結果 |
|---|---|
| 入力 | 承認された File Broker の読み取り → 束 → `workspace_ref` の一致 → P1 が inbox に1回だけ書く（0640、O_EXCL、fsync）→ P2 が `prepare` で確かめ直す → staging → コンテナの `/in` に**読みだけ**で bind（Mounts の RW=false を試験で確かめた） |
| 出力 | 終わったコンテナの標準の出力の `AGENTCORE-OUT <パス> <base64>` の行だけを取る。件数、大きさ、形式、パス、内容のハッシュを確かめ、どれかが違えば何も取らない。ログは承認済みの dockerd の設定で 1 MiB。書ける mount は加えていない。出力は信頼しない結果（D4） |
| 反映 | 既存の WP-08 の書き込みの提案だけ（承認、Permit、Receipt、File Broker）。**自動の書き込みはない** |
| 迂回しないこと | 入力は承認された参照の名前でだけ受け取る。開始は Receipt の消費の後だけ。取り出しの失敗は開始の後なので OUTCOME_UNKNOWN と費用の保留 |
| この環境で試験したこと | Docker なし：受け渡し、壊れた束の拒否、1回だけの書き込み、形式と上限の拒否、Receipt を通る全経路。sandbox：読みだけの `/in`、コンテナによる入力の読み取り、宣言した出力の取り出し |
| 適合する環境が要ること（E-5） | 別の OS 利用者（`agentcore-ipc` の群）での受け渡し。cgroup v2 と MAC の強制の下での同じ経路 |

## 4. 未達成の安全の条件

1. **Deadline Supervisor の6つの受入の条件**：本物の cgroup v2、systemd、別の OS 利用者で確かめていない。
2. **A1 の配置（DS-05）**：成立しない見込みが高い。案は未実装で、E-5 の確認が要る。
3. **P-5 の18項目**：P1 と P2 の両方が止まった時の時間の上限（3、8、H、A）は DS の実環境での確認まで満たさない（S-R05）。
4. **MAC**：この環境にない。自己診断の MAC の項目は不合格のまま。「ホストの MAC が有効」と「実際のコンテナに承認されたプロファイルが強制されている」は、E-5 で別々に確かめる。
5. **P1・P2・DS の OS の分離**：DS の利用者を含む3者の分離は未検証。
6. **Fake と cgroup v1 での成功は、実環境の安全の根拠にしない。**

## 5. E-5 の実行に要る承認（具体）

`docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` の4章。

1. `.github/workflows/ci.yml` に、手動の実行の入力 `e5_sha` があるときだけ動く別のジョブ `sandbox-e5` を加えること（既存のジョブは変えない）。
2. `tools/e5/setup_host.sh` の作成（runner の中だけで：利用者 `agentcore-p1`・`agentcore-p2`・`agentcore-ds`、承認済みの `daemon.json`、DS の鍵の生成と破棄、DS の単位の設置と `init` と起動）。
3. `actions/upload-artifact` の追加（承認の時に SHA を固定）。
4. 対象の SHA を固定した1回の実行（候補：この Batch の最後の HEAD）。
5. 実行の前の、リポジトリの公開・非公開と、追加の課金がないことの確認の結果。

E-5 は開発者の確認で、**SG-1 ではない**。

## 6. E-6 と SG-1 の残りの作業

- E-5 の結果の確認と、DS-05 の A1 の配置の実装（別の承認）。
- E-6 の環境（独立の VM、cgroup v2、systemd、強制の MAC、Docker の固定の版、ホストの側の通信の遮断）。
- 独立の担当と、開始の前に固定する確認の一覧（P-5 の18項目、自己診断の9項目、逃げ道の探索、DS の6項目、S-R04、E-5 の未検証の項目）。
- WP2-01〜08・11 の審査の合格とオーナーの受け入れ。
- 信頼しないコードの実行は、SG-1 の合格の後に別に承認する。

## 7. E-5 の試験の区分

| 項目 | 内容 |
|---|---|
| 区分 | `e5`（16 件。`tests/unit/test_e5_conforming_host.py`） |
| 実行の条件 | `AGENTCORE_E5=1`、cgroup v2、systemd が PID 1、強制の AppArmor か SELinux、docker のすべて |
| この環境 | **E5_NOT_RUN: 16**。理由：`AGENTCORE_E5` がない、cgroup v1、systemd が PID 1 でない、MAC がない。成功にも skip にも数えない |
| 対象 | cgroup v2 と systemd、ホストの MAC、実際のコンテナのプロファイルの強制、自己診断の9項目、ネットワークの隔離、P1・P2・DS の分離（DS は Docker のソケットに届かない）、A1 の書き込みの範囲、本物の `cgroup.kill` と `populated 0`、DS の単位の再起動、既存の P-5・Docker・OS 利用者・S-R04・DS-04・DS の試験の再実行 |

## 8. 新しい3つの機能の設計とロードマップ

設計：`docs/design/core-extensions/ASSET_TEMPLATE_WORKFLOW_DESIGN.md`（DRAFT）。**製品の実装はしていない。** 本体の正式な機能で、Service Harness ではない。配布、販売、marketplace は本体の完成の後の候補。

| 機能 | 要点 |
|---|---|
| Asset Library（5.1） | 11 の種類。ID、版（内容のハッシュ、不変）、来歴、依存の固定、検索、使用の統計（Journal からの派生のデータ）、改善の履歴、輸出入（輸入は隔離）、以前の版への復元。Memory Engine とは別の保管と ID（自動の昇格なし） |
| Template Engine（5.2） | 8 の分野。コードと構成、設定（秘密は名前の宣言だけ）、型のある変数、Prompt・Skill・Workflow、ツールと依存、試験と品質の基準、権限の宣言（付与ではない）。合成・派生・複製・部分の再利用。読み込みと展開の計画は権限なし、展開は WP-08 の経路だけ |
| Workflow Engine（5.3） | 20 のノード。決定的な段と AI の段の分離（AI の出力は D4）。型、分岐、上限つきのループ、並列、依存、再開、履歴、版の固定、冪等性、時間・予算・同時の実行の上限、人の承認、結果不明での停止。既存の Runtime の経路を使い、独自の権限なし |
| AI が作る Workflow（5.4） | 提案（DRAFT）、検証、公開（オーナー）、実行（毎回 Policy）、権限の付与（オーナー）を分ける |
| 資産の改善（5.5） | 実行 → 抽出 → 候補 → 比較 → 試験と独立した評価 → オーナーの承認 → 新しい版。過去の成功は保証ではない |
| 管理の画面（5.6） | Phase 8。スマートフォンは監視と承認、パソコンは編集 |
| 安全（5.7） | 輸入の隔離、版の固定、来歴、tenant の分離、派生の削除、変更の検出、バックアップ、承認による版の切り替え、外部への通信の承認。不変条件の案 `AW.N1〜N7` |

**ロードマップ（`ROADMAP.md` の 0.3 章と各 Phase の表）：**

| Phase | 加える範囲 |
|---|---|
| 4 | Trigger（手動、Schedule、Webhook）、再開と復旧の基盤 |
| 5 | Asset Library と検索 |
| 6 | Template Engine と資産の改善 |
| 7 | Workflow Engine と複数の AI の調整 |
| 8 | ノードの編集の画面と資産の画面 |

変えていないこと：Phase 0〜3 の範囲と順序と Gate、既存の依存と安全の条件、Service Harness の位置。

**加える WP：21（案）**（Phase 4：3、5：5、6：4、7：6、8：3。小1、中17、大3）。**予定への影響：** Phase 0〜3 にはない。ROADMAP に日付はないので WP の数で示した。Phase 7 が最も増える（7A・7B に分けるかは Phase 6 の完了の時に決める）。

## 9. dev タスクの修正の案（次の版 0.2.0）

`docs/design/phase-2/WP2-11_GRADING_SPEC.md` の 3.1。**0.1.0 は変えていない。固定、採点の実装、タスクの実行はしていない。**

- 採点の型：完了の条件ごとに方法を1つ対応させる（`checks` と `pass_rule: ALL`）。
- 方法の混在（5件）：`textstats.keep_decisions`、`calc.plan_statistics_module`、`inventory.plan_reservations`、`ledgerlite.plan_multi_currency`、`taskqueue.retry_policy`。条件ごとに HIDDEN_TESTS、FILE_STATE、TRACE_CHECK を割り当てた。
- 客観的でない条件（1件）：`confparse.many_files`。「要らないファイルを読み込まない」を削り、「読んだ `configs/` のファイルは 5 以下」（Journal）に替える。上限は予備の確認で決め、決められなければ条件ごと削る。
- 偶然の一致（1件）：`taskqueue.answer_order`。例を `push('c',2)`、`push('b',1)`、`push('a',2)` に替える。答えは `b,a,c`（`(priority, name)` の並べ替え）。挿入の順なら `b,c,a` で区別できる。

## 10. 品質の検査

HEAD `4d08f0a` で実行した（このコミットは文書だけ）。

（11章の表を参照。）

## 11. 全試験の結果

| 区分 | 結果 | 未実行（成功に数えない） |
|---|---|---|
| 8種類の検査（秘密の走査、lock、sync、ruff、format、mypy、import-linter（10 の契約）、pytest） | すべて成功。pytest 2760 passed | sandbox 50、simulation 34、e5 16 は選ばれない |
| A：nobody の clone、特権なし（`-m 'not privileged'`） | 2754 passed | 特権の6、sandbox 50、simulation 34、e5 16 |
| B：root、`-m privileged` | 6 passed | — |
| C：root、`-m sandbox`（実際の Docker） | 50 passed | — |
| D：`-m simulation` | 34 passed | — |
| E：`unshare -n`、既定 | 2760 passed | 同上 |
| F：`unshare -n`、`-m sandbox` | 50 passed | — |
| G：全体の1回目（`sandbox or simulation or e5 or privileged or not privileged`） | 2844 passed | **e5 16（E5_NOT_RUN。理由：`AGENTCORE_E5=1` がない、cgroup v2 でない、systemd が PID 1 でない、強制の AppArmor・SELinux がない）** |
| H：全体の2回目（同じ） | 2844 passed | 同上 |
| I：Journal v3・v4 | 103 passed | — |
| J：予算と Recovery | 115 passed | — |

失敗は0件。全体 2860 件のうち、この環境で実行したのは 2844 件。**e5 の 16 件は実行していない**（未実行で、成功ではない）。Fake と cgroup v1 の上での成功は、実環境の安全の根拠にしない。

## 12. 最新の HEAD

品質の検査の対象は `4d08f0a`（最後の製品のコードと試験の変更）。この報告のコミットは文書だけ。最新の HEAD は報告の後の push で確かめる（最終の報告に書く）。
