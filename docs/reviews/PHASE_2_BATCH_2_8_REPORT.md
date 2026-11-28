# Phase 2 Batch 2.8 の報告（A1 の正式な実装と E-5 の残りの修正）

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-28　承認：D24
> **GitHub Actions は実行していない。** この開発の環境には cgroup v2、systemd（PID 1）、MAC がなく、ここで実際の systemd の設定や OS の権限は適用していない。そのため、**A1 の製品の動作、Supervisor 付きの Docker、独立の停止、DS と P-5 の安全の条件は未達成（E-5 で未実行）**。SG-1 の合格、Phase 2 の正式な完了は宣言しない。D23 の run の GitHub の success の表示は、正式な合格として扱わない（D24）。

## 1. 結果の一覧

| 項目 | 結果 | コミット |
|---|---|---|
| 開始の確認 | HEAD `6a5ddbf`、main `d0b8635`、Phase 1 `cfb31bf` がリモートと一致。`a38a4ec` は履歴にある | — |
| D24 の記録、AW.N8〜N12 の基本の方針 | D1〜D23 は変えずに追記。既存の安全の設計との整合の確認（`StandingApproval` は D5 を代わりにしない） | `7b96680` |
| E5-R02 cgroup の所属の判定 | 試験を先に（16）。mountinfo の root の欄、確かめられなければ拒否、pidfd | `26b46b3` |
| E5-R03 A1 の正式な製品の実装 | 試験を先に（14 ＋ sandbox 3）。登録ごとの親、`CgroupParent`、テンプレート | `a54dc17` |
| E5-R04・R05 試験の環境と MAC | 配置の1か所の定義、MAC と閉じ込めの確認の両方 | `ac72d24` |
| E5-R01・R06 CI の判定と証拠、Supervisor 付きの e5 試験 | 終了の状態を失わない、証拠の収集、製品の A1 の経路の e5 試験（6） | `6d72983` |
| 報告と STATUS | この文書 | （このコミット） |

全体の試験は **2970 件**（2908 ＋ 62）。既存の試験は1件も削除・無効化していない。変更した既存の試験は、`test_wp2_03_docker.py` の1件（MAC がないことを前提にした assert を、MAC の有無に依らない形にした。基準は緩めていない）と、`test_sr01_deadline_supervisor.py` の1件（所属の判定の注入の口を mountinfo に替えた。assert は同じ）。e5 の旧の試験の1件は、6件で置き換えた（6章）。

## 2. E5-R01〜R06 の修正の結果

| # | 結果 |
|---|---|
| E5-R01 | 判定の手順は `check_results.py` の終了の状態を `rc` に取り、最後に `exit "$rc"` で返す（`tee` への管をやめた）。**GitHub の既定の `bash -e`（pipefail なし）で、判定の手順の台本そのものを動かし、0・1・2 の終了の状態がそのまま返る試験**を加えた。pytest の終了の状態を記録して必須にした（欠け、2〜5、JUnit との矛盾は失敗）。JUnit の欠け、終了の状態の file の欠け、判定の台本の異常終了（Traceback）も失敗。証拠と成果物は失敗の時も残す。`checks` のジョブは変えていない（ハッシュの試験）。D23 の誤った success の記録は残した |
| E5-R02 | 前回の原因は推定のまま（確定していない）。既知の入力の試験を先に作った：通常の mount、bind mount（`ReadWritePaths`）、別の場所の bind mount、root の欄と mount の点の違い、複数の mount、escape、無関係な cgroup、接頭辞の同じ兄弟、根そのもの、名前空間の外（`/..`）、mountinfo がない・壊れている・cgroup2 でない（すべて**所属しない**）、プロセスの消失（None）、pin と読みの間の pid の死と再利用（None）。旧の計算は bind mount の下で部分木を二重にすることを試験で示した |
| E5-R03 | 3章 |
| E5-R04 | `tests/support/os_layout.py` に E-2 の配置（各利用者の 0700 の state の directory、P2 の socket の directory と `agentcore-ipc` の群、setgid）を1か所で定義。`os_world` は違いを名指して拒否。`setup_host.sh` は runner の中でだけ同じ配置を作る（`apply` は GitHub Actions の外と root でない時に拒否）。`agentcore-ipc` は P1 と P2 だけ（DS は入れない）。広い権限は加えていない |
| E5-R05 | `untrusted_allowed` は、9項目のすべてと、`verify_confinement`（実際のコンテナの init の `/proc/<pid>/attr/current` が `docker-default (enforce)` か SELinux の `container_t`）の両方が要る。MAC が有効なだけ、または読めない時は許さない。信頼しないコードはどこでも動かさない（報告だけ）。9項目と P-5 の要求は弱めていない |
| E5-R06 | `tools/e5/collect_evidence.sh`（runner の中だけ、判定の前に `if: always()`）：A1 の probe の事実、実際の cgroup の配置（木、所有者、mode、制御器）、DS の能力と実行の利用者、期限と停止の確認の時刻（DS の記録の事象。MAC の欄は除く）、再起動の前後の状態（試験ごとの証拠の JSON）、JUnit、判定、runner の環境。鍵の directory は読まない。秘密に似た内容があれば保存しない |

## 3. A1 の正式な製品の構成

`docs/design/phase-2/DEADLINE_SUPERVISOR_DESIGN.md` の13章、`deploy/deadline-supervisor/README.md`。

```
/sys/fs/cgroup/system.slice/agentcore-deadline-supervisor.service   (agentcore-ds が所有。systemd が委任)
├── supervisor/            DS 自身（起動の時に移る）
└── sandboxes/             DS の根
    └── r-<32桁>/          登録ごとの親（reserve。DS の所有）
        └── <container id>/   Docker のコンテナの cgroup（root の所有）
```

| 必須の条件（D24） | 実装 | この環境での確認 |
|---|---|---|
| 実行の対象と Receipt の一意な対応 | 親の名前は Receipt の hash。1つの Receipt に1つの予約（重複は DUPLICATE）、1つのコンテナ | 契約の試験 |
| 開始の前の監督の責任の成立 | 予約 → 作成（`CgroupParent`、読み返して比べる）→ 登録（予約と空の親）→ 確認（空の親）→ 開始。どこかで拒否されれば DEADLINE_UNAVAILABLE で開始しない | 契約の試験、Docker の sandbox の試験 |
| 承認された親への所属 | `started(pid)` はプロセスが `<親>/<container id>` にあること（mountinfo、pidfd） | 契約の試験（Fake）、E5-R02 の試験 |
| 登録の外の操作の拒否 | 予約と登録の親だけ。FAIL_SAFE の時も根の直下の対象の名前だけ | 契約の試験 |
| P1・P2 の異常終了の後も期限 | DS が親の `cgroup.kill` | 契約の試験。**実環境は E-5** |
| 停止の要求と停止の確認の区別 | KILL_REQUESTED（`kill_at_ms`）と KILLED（`populated 0`、`closed_at_ms`） | 契約の試験 |
| 結果不明の費用の保留 | 変えていない（P1 の OUTCOME_UNKNOWN と保留） | 既存の試験 |
| 停止を確かめられない時の新しい実行の拒否 | KILL_UNCONFIRMED、親が DS のものでない時も同じ | 契約の試験 |
| 一時の領域の安全な回収 | 解放の後と、使われなかった予約の親を消す（Docker の空の子も）。失敗は `cleanup_pending` に数えて毎 tick やり直す | 契約の試験、実の file の試験 |
| 最小の権限 | DS：root でない、能力なし、Docker のソケット・Journal・台帳・承認・Permit・再実行の経路なし。A2 は使わない。Docker の設定は cgroupfs の driver だけ | 既存の import の試験、E-5（前回の成功）。**この環境では何も適用していない** |

## 4. DS の再起動の時の保証の範囲

| 事象 | 扱い | 確認 |
|---|---|---|
| DS の SIGKILL | `KillMode=control-group`：systemd が unit の cgroup の残りのプロセスを止める（委任の親の下のコンテナを含む見込み）。委任の部分木が消されるかは未確認 | **E-5**（`test_supervised_docker_a_supervisor_crash_never_leaves_it_unsupervised` が事実を記録） |
| 停止の間の新しい作業 | P2 から DS に届かず、開始しない | 前回の E-5 で成功 |
| 再起動の後 | 記録から戻すが、**記録が戻ることを対象と期限が戻ることとは扱わない**。毎 tick、実際の cgroup（存在、所有者、プロセス）で判断する | 契約の試験 |
| 親が消えていた | プロセスなしとして扱い、監視を続ける | 契約の試験 |
| 遅れて完了した Docker の開始（DS-03） | 親が root に作り直されていれば止められないので KILL_UNCONFIRMED、新しい作業を拒否。DS の親なら止める | 契約の試験（Fake）。実環境は E-5 |
| 保証しないこと | DS の停止の間のコンテナの実行（E-5 で確かめるまで主張しない）。記録の一貫した巻き戻しと root の変更 | — |

## 5. P-5 の残りの項目

| 項目 | 状態 | 次の E-5 の試験 |
|---|---|---|
| 3（猶予の後に必ず止まる、SIGTERM の無視を含む） | **未達成**（実環境で未実行） | `test_supervised_docker_the_supervisor_stops_it_alone_p1_and_p2_gone` |
| 8（P1 の SIGKILL の後もコンテナの側で止まる） | 未達成 | 同上（P1・P2 なし） |
| H（P1 の SIGKILL の後も期限で止まる） | 未達成 | 同上 |
| A（P2 の外からの期限の停止が P1 の監視なしで働く） | 未達成 | 同上と `test_ds_service_*` |

独立の停止は、自然な終了、コンテナの中の時間切れ、P2 の停止、DS の独立の停止の4つを別々の試験で区別する。DS の記録の KILL_REQUESTED と KILLED、コンテナの中の時間切れより前の終了、P2 の不在がなければ合格にしない。

## 6. E-5 の試験の追加と変更（旧と新の対応）

`E5_E6_EXECUTION_PLAN.md` の 6.2。D22 の 31 件のうち 30 件はそのまま。1件（`test_supervised_docker_the_supervisor_stops_a_container_after_p2_is_gone`、旧の配置）を製品の経路の6件で置き換えた。加えたのは3件（閉じ込めの確認、既存の試験の再実行の2つの file）。**新しい固定の一覧：`tools/e5/expected_e5_tests.txt`、39 件。**

## 7. 品質の検査

対象は `6d72983`（最後の製品のコードと試験の変更。その後のコミットは文書だけ。8種類の検査は文書の後の HEAD でも同じ結果）。失敗は0件。

| 区分 | 結果 | 未実行（成功に数えない） |
|---|---|---|
| 8種類の検査（秘密の走査、lock、sync、ruff、format、mypy、import-linter（10 の契約）、pytest） | すべて成功。pytest 2841 passed | sandbox 56、simulation 34、e5 39 は選ばれない |
| A：nobody の clone、特権なし | 2835 passed | 特権の6、sandbox 56、simulation 34、e5 39 |
| B：root、特権の試験 | 6 passed | — |
| C：root、sandbox（実際の Docker、Supervisor なしの開発のモードと、CgroupParent の読み返し） | 56 passed | — |
| D：simulation | 34 passed | — |
| E：`unshare -n`（ネットワークの遮断）、既定 | 2841 passed | 同上 |
| F：`unshare -n`、sandbox | 56 passed | — |
| G：全体の1回目 | 2931 passed | **e5 39（E5_NOT_RUN。理由：`AGENTCORE_E5=1` がない、cgroup v2 でない、systemd が PID 1 でない、強制の AppArmor・SELinux がない）** |
| H：全体の2回目 | 2931 passed | 同上 |
| I：Journal v3・v4 の互換 | 103 passed | — |
| J：予算と Recovery | 115 passed | — |

**未実行の試験：** e5 の 39 件（A1 の実現の可否 8、A1 の製品の経路と独立の停止 6、DS の再起動 4、ホスト・コンテナ・OS・閉じ込め 11、root の cgroup 1、既存の試験の再実行 10。前回の run の後に加えた試験は、適合する実環境で一度も実行していない）。この環境の成功は、Fake の cgroup、一時の directory、cgroup v1 の Docker の上の結果で、**A1 の製品の動作、独立の停止、DS の再起動の扱いの合格ではない**。

## 8. 次の E-5 の再実行の承認の案

| 事項 | 内容 |
|---|---|
| 新しい workflow の SHA | 最終の報告に書く（この報告のコミットの後の HEAD。`e5_workflow_sha`） |
| 新しい試験の対象の SHA | 同じ SHA（`e5_sha`）。`setup_host.sh`、`collect_evidence.sh`、A1 の製品の実装を含む |
| 試験の一覧と件数 | `tools/e5/expected_e5_tests.txt` の 39 件 |
| 前回の 31 件との対応 | 6章 |
| 追加の課金がないことの確かめ方 | `E5_E6_EXECUTION_PLAN.md` の 6.5（公開、標準の runner、成果物、実行の後の billable、請求の画面はオーナー） |
| runner で要る設定 | 6.4（D22 からの変更：`agentcore-ipc` と `os_layout`、cgroupfs の Docker の設定、A1 の unit をそのまま、証拠の収集） |
| A1 の正式な製品の実装の判定の基準 | 6.3 の `supervised_docker`（6件すべて） |
| P-5 と独立の停止の判定の基準 | 6.3 の `independent_stop` |
| 失敗の時の停止の条件 | 6.6 |
| 実行の回数 | **1回** |

**承認の文案：**

> E-5 の2回目として、`.github/workflows/ci.yml` の `sandbox-e5` のジョブを、ブランチ `impl/phase-2-evaluation` で、`e5_sha` ＝ `e5_workflow_sha` ＝ ________（40 桁）を入力にして、手動で1回だけ実行することを承認する。同じ実行での `checks` のジョブを承認する。runner の中に限り、D24 で提出した OS の利用者と群、Docker（cgroupfs の driver）、systemd（A1 の unit）、cgroup の設定を承認する。実行の直前に、SHA がリモートの HEAD と一致し、リポジトリが公開で、標準の runner に追加の課金がないことを確かめる。結果は、判定（39 件、A1、Supervisor 付きの Docker、独立の停止）を成功・失敗・未実行のまま報告し、失敗しても承認なしに再実行しない。

## 9. SG-1 に要る残りの作業

1. 次の E-5 で、A1 の製品の動作、Supervisor 付きの Docker、独立の停止（P-5 の 3、8、H、A）、DS の再起動の扱いを確かめる。
2. 失敗があれば、原因の修正（別の承認）。
3. E-6：開発者から独立した担当、独立の VM、開始の前に固定する確認の一覧（P-5、自己診断の9項目、閉じ込めの確認、逃げ道の探索、DS の6項目、S-R04、E-5 の未検証の項目）。
4. WP2-01〜08・11 の審査の合格と、オーナーの受け入れ。
5. 信頼しないコードの実行は、SG-1 の合格の後の別の承認。

## 10. 最新の HEAD

最終の報告に書く（この報告のコミットの後の push の SHA）。
