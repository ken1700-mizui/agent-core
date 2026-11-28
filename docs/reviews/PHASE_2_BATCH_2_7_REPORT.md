# Phase 2 Batch 2.7 の報告（E-5 の実環境の検証の準備）

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-28　承認：D22
> **GitHub Actions は実行していない。** E-5 は準備だけで、実行は別の承認。**SG-1 の合格、Phase 2 の正式な完了は宣言しない。** この開発の環境には cgroup v2、systemd（PID 1）、AppArmor・SELinux がなく、Deadline Supervisor と P-5 の安全の条件は**未達成**のまま。OS の利用者の追加、systemd の設定、cgroup の委任は、この環境ではしていない。使っていないもの：信頼しないコード、実 API、実モデル、実データ、validation、holdout。

## 1. 結果の一覧

| 項目 | 結果 | コミット |
|---|---|---|
| 開始の確認 | HEAD `8a5b5e1`、main `d0b8635`、Phase 1 `cfb31bf` がリモートと一致。`4d08f0a` は履歴にある | — |
| D22 の記録、追加の機能の設計の受入 | D1〜D21 は変えずに追記。設計を PROVISIONAL にした | `b79c6f2` |
| Docker の入出力の残りの修正 | 6つの不具合を直し、回帰の試験 17 件 | `865cd22` |
| E-5 の試験の補強と、A1 の実現の可否の試験 | e5 の試験 31 件（D21 の 16 件を名前の確認と分割で置き換え） | `6fa914d` |
| E-5 の CI とセットアップ | `sandbox-e5` のジョブ、`setup_host.sh`、判定の台本、定義の試験 | `86a0a29` |
| 報告と STATUS | この文書 | （このコミット） |

全体の試験は 2908 件（2860 − 旧 e5 の 16 ＋ 新 e5 の 31 ＋ 新しい通常の試験 33）。e5 の外の試験は1件も無効にも削除にもしていない。この環境で実行するのは 2877 件、**e5 の 31 件は未実行**。

## 2. DS-05：A1 の実現の可否の確認の計画

`docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` の 5.1。配置は机上で決めず、E-5 の結果で判断する。本番の A1 の配置の変更は、その後の承認。A2 には切り替えない。

| # | 確かめること | 試験（DS の利用者が、`Delegate=yes`、能力なしの一時の service の中で動く） |
|---|---|---|
| 1 | systemd の委任の実際の範囲（unit の cgroup と3つのファイルだけ。親は委任されない） | `test_a1_systemd_delegates_only_the_units_own_subtree` |
| 2 | root、能力（CAP_KILL を含む）がない | `test_a1_the_probe_runs_without_root_or_capabilities` |
| 3 | DS の専用の部分木（葉への移動、`sandboxes/r-<id>`、制御器） | `test_a1_the_supervisor_user_builds_its_own_subtree` |
| 4 | Docker の driver と `CgroupParent` による実際の配置 | `test_a1_docker_places_...`、`test_host_docker_uses_...` |
| 5 | 停止の対象を操作できる（自分の親の `cgroup.kill`、`populated 0`） | `test_a1_the_supervisor_user_kills_...` |
| 6 | 範囲の外を操作できない（root の見張りの cgroup のプロセスが生き残る） | `test_a1_the_supervisor_user_cannot_write_outside_...` |
| 7 | 他のプロセスを移せない | `test_a1_..._cannot_move_a_foreign_process_...` |
| 8 | コンテナ自身の cgroup は root のもので、直接は書けない（判断の材料） | `test_a1_records_the_container_cgroup_owner_...` |
| — | P1・P2・DS の権限の分離、DS に root・CAP_KILL・Docker のソケットがない | `test_os_*`（3件） |

**判定の基準：** FEASIBLE＝8件がすべて成功。NOT_FEASIBLE＝1件でも失敗（失敗した名前を記録）。NOT_DETERMINED＝1件でも未実行。FEASIBLE でも本番の配置の変更は別の承認。

## 3. E-5 の試験の補強

| 区別 | 試験 |
|---|---|
| Fake の契約の試験 | `test_sr01_deadline_supervisor.py`（e5 の中では `test_existing_*` として再実行するだけ。Fake の cgroup） |
| root での cgroup の操作 | `test_root_cgroup_kill_and_populated_work_on_this_kernel_not_a1_evidence`。**A1 の合格に数えない**（名前と説明に書いた） |
| DS の専用の OS 利用者の操作 | `test_e5_a1_feasibility.py` の8件。`setpriv` だけでなく、systemd の委任の下で |
| 実際の Docker と DS の接続 | `test_supervised_docker_the_supervisor_stops_a_container_after_p2_is_gone`。本物の DS の service と本物のコンテナで、P2 が去った後に DS が止める。**今の配置では失敗の見込み**で、失敗なら未達成と報告する |
| 開発のモードの Docker の試験 | `test_existing_dev_mode_and_contract_suites_pass_on_this_host`（Supervisor なし。正式な Supervisor 付きの試験とは別の名前と説明） |

**Supervisor の再起動の4つの区別：**

| 確認 | 試験 | 根拠 |
|---|---|---|
| 異常終了が確認できた | `test_ds_service_abnormal_exit_is_observed` | `NRestarts` が1増え、`MainPID` が変わる |
| 停止中に新しい実行が拒否された | `test_ds_service_refuses_new_work_while_down` | `RestartSec=3` の間、P2 からの接続が `unavailable` |
| 新しいインスタンスが起動した | `test_ds_service_starts_a_new_instance` | `instance_id` が変わり、health が OK |
| 既存の期限が復元された | `test_ds_service_restores_the_existing_deadlines` | 再起動の前の登録を、同じ内容で登録し直すと DUPLICATE で拒否される。`active` が1以上 |

「active と表示された」ことだけでは合格にしない（D21 の試験はそうだった。直した）。

**見つけた不具合：** D21 の e5 の試験は、試験の中のネットワークの遮断のために、Docker のソケットに接続できなかった（適合する環境でも失敗した）。`conftest.py` で、e5 も sandbox と同じく Docker のソケットだけを許した。

## 4. Docker の入出力の残りの修正

`docs/design/phase-2/SG1_AND_SR04_PLAN.md` の 1.7。試験：`tests/unit/test_sr04_docker_io_residual.py`（17 件。Docker なし 14、sandbox 3）。

| 確認した点 | 見つけたこと | 修正 |
|---|---|---|
| 階層のある入力の回収 | **束の入力が消されずに残っていた**（置き場所の名前の不一致）。入れ子のディレクトリで回収が失敗した | 置き場所をコンテナごとに記録し、ラベルにも書く。リンクをたどらない再帰の削除 |
| 異常終了の後の一時データ | 置き場所が残る | P2 の再起動の時に、どのコンテナにも属さない置き場所を消す |
| 回収の失敗 | 扱いが決まっていなかった | 拒否し、REAPED と記録しない（`cleanup_error` を記録）。次の回収でやり直す |
| 出力の大きさの上限、切り詰め | 64 KiB で黙って切り詰め、その内容を解析していた | 切り詰めたログからは何も取らない（`OUTPUT_TRUNCATED`） |
| 完全な成果物の印、欠落と重複 | 印がなく、欠落は見つけられなかった | 形式：ファイルごとの sha256 と、最後の行の件数。切れた、失われた、中で切れた、後に続く宣言は、どれも何も取らない。重複は拒否のまま |
| 取り出しの失敗 | Broker で例外が捕まらなかった | SANDBOX_FAILURE の拒否。P1 は OUTCOME_UNKNOWN と保留（D20 のまま） |
| 入力と `workspace_ref` | 名前のある束が届いていなくても、入力なしで実行していた | 空の入力の参照だけが入力なし。届いていなければ `prepare` を拒否 |
| 作成済みで未開始の孤立のコンテナ | 期限まで「実行中」として残っていた | P2 の再起動の時に、STOPPED（`never-started-before-restart`）と記録してから消し、REAPED にする。開始しない |
| 承認の経路を通した反映 | 変えていない | 既存の試験のまま |

**未検証の項目：** ログの driver の回転で、終わりの行の後にプログラムが大量に書き、宣言と終わりの行の両方が落ちた場合は「宣言なし」と区別できない。

## 5. CI とセットアップの台本

| 部品 | 内容 |
|---|---|
| `.github/workflows/ci.yml` の `sandbox-e5` | 手動の実行で、入力 `e5_sha` と `e5_workflow_sha` がある時だけ動く。自動の起動はない。最初に、実行中の workflow の SHA（`github.workflow_sha`）と入力を照合し、checkout が `e5_sha` と同じことを確かめる。権限は `contents: read` だけ。秘密は使わない。`persist-credentials: false`。**既存の `checks` のジョブは1字も変えていない**（試験でハッシュを照合）。ただし、同じ手動の実行で `checks` のジョブも動く（既存の定義のまま） |
| 固定した Action | `actions/checkout` v6.1.0 `d23441a48e516b6c34aea4fa41551a30e30af803`、`actions/setup-python` v6.3.0 `ece7cb06caefa5fff74198d8649806c4678c61a1`（既存）、**`actions/upload-artifact` v7.0.2 `cf430e030ddbb5b0abf93d22962f4752f3646cd9`**（2026-11-28 に公式のリポジトリから `git ls-remote` で読んだ。軽量のタグなのでコミットの SHA。コミットは 2026-10-07、node24） |
| 依存と供給元 | 既存のまま。uv はハッシュで固定（`tools/ci/uv-requirements.txt`）、`uv sync --locked` の後は `--offline --check`。新しい依存はない |
| `tools/e5/setup_host.sh` | GitHub が用意する使い捨ての runner の中だけ。それ以外では拒否する（試験で確かめた） |
| `tools/e5/check_results.py` | JUnit と出力と、固定の一覧（`tools/e5/expected_e5_tests.txt`、31 件）から判定。すべてが実行され成功した時だけジョブは成功。E5_NOT_RUN、skip、失敗、未実行は失敗。A1 と Supervisor 付きの Docker の試験は別に報告 |
| 試験（通常の区分） | `test_ci_e5_definition.py`（6）、`test_e5_result_checker.py`（10。固定の一覧が、このコミットの e5 の試験と同じであることも確かめる） |

## 6. 追加の機能の設計の更新

`docs/design/core-extensions/ASSET_TEMPLATE_WORKFLOW_DESIGN.md`（PROVISIONAL）。

- 3機能を本体の正式な機能とし、AW.N1〜N7、21 の WP（暫定）、Phase 4〜8 への配置、Phase 7A・7B の分割、Phase 8 の画面を受け入れた（D22）。配布、販売、marketplace は本体の完成の後。
- 11章に追加の要求：
  - モデルの変更の後も資産を再利用できる。
  - `ModelProfile` でモデル固有の設定を分ける。
  - 外部のツールは交換できる接続口で参照する。
  - 資産ごとに独立に評価し、更新する（依存の更新は明示）。
  - `StandingApproval`（期限、予算、権限の範囲、回数、署名）。
  - 失効と取り消しの後は新しい実行を拒否する（Schedule を含む）。
  - n8n との完全な互換は必須としない。
- 不変条件の案 `AW.N8〜N12`（PROPOSED）。WP の数は変えない。
- 製品の実装はしていない。

## 7. 品質の検査

対象は `86a0a29`（最後の製品のコードと試験の変更。その後のコミットは文書だけ）。失敗は0件。

| 区分 | 結果 | 未実行（成功に数えない） |
|---|---|---|
| 8種類の検査（秘密の走査、lock、sync、ruff、format、mypy、import-linter（10 の契約）、pytest） | すべて成功。pytest 2790 passed | sandbox 53、simulation 34、e5 31 は選ばれない |
| A：nobody の clone、特権なし | 2784 passed | 特権の6、sandbox 53、simulation 34、e5 31 |
| B：root、特権の試験 | 6 passed | — |
| C：root、sandbox（実際の Docker、Supervisor なしの開発のモード） | 53 passed | — |
| D：simulation | 34 passed | — |
| E：`unshare -n`（ネットワークの遮断）、既定 | 2790 passed | 同上 |
| F：`unshare -n`、sandbox | 53 passed | — |
| G：全体の1回目 | 2877 passed | **e5 31（E5_NOT_RUN。理由：`AGENTCORE_E5=1` がない、cgroup v2 でない、systemd が PID 1 でない、強制の AppArmor・SELinux がない）** |
| H：全体の2回目 | 2877 passed | 同上 |
| I：Journal v3・v4 の互換 | 103 passed | — |
| J：予算と Recovery | 115 passed | — |

この環境の sandbox の試験の成功は、Supervisor なしの開発のモードの結果で、**Supervisor 付きの Docker の試験の合格ではない**。Fake と cgroup v1 の上の成功は、実環境の安全の根拠にしない。

## 8. 未実行の試験

| 区分 | 件数 | 理由 |
|---|---|---|
| e5 | 31 | この環境は適合しない（`AGENTCORE_E5=1` がない、cgroup v2 でない、systemd が PID 1 でない、強制の MAC がない）。E5_NOT_RUN と表示し、成功に数えない |
| A1 の実現の可否（e5 の中の8件） | 8 | 同上。**判定は NOT_DETERMINED** |
| Supervisor 付きの Docker の試験（e5 の中） | 1 | 同上。**未達成**（今の配置では失敗の見込み） |

## 9. E-5 を1回実行するための提出の事項と承認の文案

| 事項 | 内容 |
|---|---|
| workflow の完全な SHA | この報告のコミットの SHA（最終の報告に書く。`e5_workflow_sha` に入れる。実行の時に分岐の先頭がこの SHA であること） |
| 試験の対象の完全な SHA | 同じ SHA（`e5_sha`）。`setup_host.sh` を含む。`setup_host.sh` を含まない過去の SHA は指定しない（ジョブが拒否する） |
| 要る OS の権限（runner の中だけ） | root（sudo）：3つの利用者と群の作成、`/etc/docker/daemon.json` の書き換えと Docker の再起動、systemd の unit の設置と起動、`systemd-run` の一時の service、`/sys/fs/cgroup` の下の cgroup の作成 |
| runner で行う操作 | `E5_E6_EXECUTION_PLAN.md` の 5.3 |
| 固定した Action の SHA | 5章の3つ |
| リポジトリの公開の状態 | **公開**（2026-11-28、GitHub の検索の API で `visibility: public` を確かめた） |
| 追加の課金がない根拠 | 公開のリポジトリの標準の GitHub-hosted runner（`ubuntu-24.04`）は無料（D7 の時の GitHub の文書の記録。**実行の直前にもう一度確かめる**）。larger runner、self-hosted、有料のサービスは使わない。成果物は小さく、保存は 14 日 |
| 実行する試験 | `pytest -m e5`（31 件、固定の一覧）。同じ実行で既存の `checks` のジョブも動く |
| 実行の回数 | **1回** |
| 失敗の時の停止の条件 | `E5_E6_EXECUTION_PLAN.md` の 5.5。SHA の不一致で何もせず停止。どの手順の失敗でも停止。判定が成功でなければ失敗で終わる。承認なしに再実行しない |
| A1 の判定の基準 | 2章（FEASIBLE、NOT_FEASIBLE、NOT_DETERMINED） |

**承認の文案：**

> E-5 として、`.github/workflows/ci.yml` の `sandbox-e5` のジョブを、ブランチ `impl/phase-2-evaluation` で、`e5_sha` ＝ `e5_workflow_sha` ＝ ________（40 桁）を入力にして、手動で1回だけ実行することを承認する。実行の直前に、リポジトリが公開で、標準の runner に追加の課金がないことを確かめる。結果（A1 の判定、Supervisor 付きの Docker の試験を含む）は成功・失敗・未実行のまま報告し、失敗しても承認なしに再実行しない。本番の A1 の配置の変更は、この結果を見た後の別の承認とする。

## 10. 最新の HEAD

最終の報告に書く（この文書のコミットの後の push の SHA）。
