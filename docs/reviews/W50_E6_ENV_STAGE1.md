# W50：E-6 の環境の段階 1 の文書（W-C7。文書だけ）

> 文書の状態：**DRAFT（準備の文書の案）**。オーナーの承認ではなく、独立の審査でもない。作成：2026-12-06
>
> - 起点：`dev/plan-c-sg1` の `b9fcf9422b503175e7126abb8b6759c96bdd38c3`（W49 の計画書）。
> - W49 の計画書の 6.1 にある **W-C7** を先に進めたもの。
> - ③が W49 の計画書を P108 で点検している。点検で直しが出たら、この文書も後で合わせる。
>
> この文書で変えたもの：この 1 ファイルの追加だけ。W49 の計画書を含め、既存のファイルは変えていない。
>
> していないこと：
> - VM の作成。
> - クラウドのアカウントの操作と課金。
> - script や設定ファイルの作成。
> - CI の起動。
> - 試験の実行。
>
> 手順の中の命令の名前は、手順を説明するための例である。**どれも実の VM で検証していない。**

> **W52 での変更（2026-12-06）**：③の P108（agent-core-evidence `claude/p108-evidence` `00985c5`）、設計担当の決定、オーナーの判断（2026-12-06）、W51 の食い違いに合わせた。
>
> - 起動器の置き場を「VM の中の別の UID（`agentcore-e6-authority`）」に統一した（OD-87-13 の決定）。R の雛形の前提（VM の外）は採らない（0.3、1.2）。
> - 利用者の欄を、harness を加えた案 A（OD-87-2 の決定）に合わせた（1.1、BC-3）。
> - anchor の鍵を作る時期と手順を新しく書いた（2.1.4。P108 の H-11・H-13）。
> - 権威と起動器を systemd の unit で動かし、時間の上限を外側の期限にした（BC-10。OD-87-11 の決定、P108 の H-06）。
> - D-4・R-6：bundle を VM の外で照合する（B10）ため、オーナーの anchor の鍵の写しを VM の外に置く形に直した。
> - W51-D8：host の識別（machine-id・product_uuid の SHA-256、VM の外から見た識別子）の記録を BC-1・E1-1・E2-1 に加えた。
> - W51-D4：PF-12（NV-1）の書き方を D57 8.4 の規則に直した（1.3 の 12 行、BC-1）。
> - W51 の項目 14 のための最小の image の事前の取得を BC-2 に加えた。
> - 0.3 の未決の表と 6 章のオーナー記入の一覧を、2026-12-06 の判断に合わせた。
> - 事前の点検の中身の参照先に W51 を加えた（0.2、2.2）。
>
> **W52 追記2（P109 の反映。agent-core-evidence `claude/p109-evidence` `d7fbb7f`）**：
>
> - P109-01：止まった時の破棄の期限（決めなければ破棄）と、D-1 の失敗の期限を 2.0 に加えた。
> - P109-02：寿命の上限と遊休の停止を守らせる段（E1-5、BC-13）を加えた。
> - P109-03：事業者の予算の警告を設定する段を E1-0 に加えた。強い上限を使えるかは【未確認】。
> - P109-04：D-6 の確認の一覧を D-3 と同じにし、停止の資格情報の取り消し（D-5）を加えた。
> - P109-05：libvirt の snapshot・nvram・storage の volume の削除を R-2・R-3・R-7 に加えた。
> - P109-06：`cgroup.delegated` を相対のパスにした。`users` の追加と 0 の欄は、雛形と検証の規則の変更として明記した。
> - P109-08：事前点検の項目 14 は点検用の DS の記録を使い、本番の DS の記録は点検の後に新しく作る段（2.2.1 の NR-1〜NR-6）を加えた。
> - K-4：anchor の鍵を読めるのは authority と guest の root（TCB）と書き直した（1.1、BC-10、2.1.4）。
> - K-6・K-7：権威と起動器を systemd の unit で動かす段を BC-10a に分けて書いた。`RuntimeMaxSec` と `max_run_s` の関係を 1.1 と BC-10a に書いた。
>
> **W54 での変更（P111 の反映。agent-core-evidence `claude/p111-evidence` `5b139aa`）**：
>
> - P111 F1：NR-6 の `config_digest` の比較を、W51 3.1.1 の定義（入力は設定だけ。`boot_id`・`InvocationID`・`MainPID` などは入力から外す）の参照にした。BC-12 も同じ。
> - P111 F3：PF-12（NV-1）は VM の中では記録も点検もせず、非 VM の開発の環境で確かめる（OD-W49-20 の決定）。1.3 の 12 行、BC-1、2.1.4 の時期、2.2、4 章の 12 行を直した。
> - P111 F4：OD-W49-13（E-6 の独立の担当）と OD-W49-11a（鍵の役目）は、機械（OD-W49-7）と一緒にオーナーが決める（W49 7.1）。0.3、2.1.4 の注、6 章の #13・#24 を直した。
> - P111 F8・F9：`max_run_s` と `RuntimeMaxSec` の関係と、二つの時計の始まりを、1.1 の表の下の 1 か所で定義した。権威と起動器の unit は実行ごとに起動し、`Restart=no` にする。BC-10a と 6 章 #26 はそこを参照する。
> - P111 F10：W51 の manifest は NR-3 の後に作る（NR-3 の注）。
> - P111 F11：止めた後の破棄の期限が空なら E1-1（E2 では E2-1）に進まない（2.0、E1-0、E2-0）。期限が過ぎた時に破棄を始めるのは E-6 の独立の担当で、決まっていなければオーナー（2.0）。
> - P111 F12：E1-5 に止める条件を加えた。予定の停止が使えず、オーナーの毎日の確認に頼る時は、`idle_shutdown_s` を 1 日以上にする（E1-5、BC-13、1.2）。
> - P111 F13：2.4 と 2.5 の表に「誰が」の列を加えた。D-6 と C-1 はオーナーがする。停止の資格情報の取り消しを D-6・C-1 の後（新しい D-7）に移した。消し残りが見つかった時は、消してから D-6 をやり直す。
> - P111 I3：NR-5 の「DS が FAIL_SAFE でない」の確かめ方を書いた。
>
> **W55 での変更**：NR-4 の `supervisor.py` の行番号を、今の A（`impl/phase-2-evaluation` の `5252936`）に合わせた（`open` の docstring は 290 行）。NR-3 の `record.py` 8〜10 行・83〜88 行と、NR-5 の `__main__.py` 180 行の `serving` の行は、`5252936` でも同じ行にあることを確かめた。ほかは変えていない。

> **W56 での変更（設計担当が W55 の確認で見つけた誤りの訂正）**：
>
> - `docker` group に入るのは **p2 だけ**。ds を含むほかの役は入らない。1.1 に「`docker` group の所属」の行を加え、根拠の文書と行を書いた。
> - 構築の段を確かめた。W56 の前は、どの段にも p2 を `docker` group に加える手順が無かった（ds を加える手順も無かった）。BC-5 に、Docker を入れた後に p2 だけを `docker` group に加え、`getent group docker` と socket の `stat` を記録する手順を加えた。BC-3 には、`docker` group に何も加えないこと（group は BC-5 でできる）を書いた。
> - BC-3：確かめの中で、p2 を `agentcore-ds` の group に加える手順も無いことに気づいた。DS の socket（`/run/agentcore-ds/ds.sock`）のディレクトリは `Group=agentcore-ds`・`RuntimeDirectoryMode=0750` なので、p2 が入らないと DS に接続できない（E-5 の配置）。この手順と、各役の所属の group の記録を加えた。
> - 1.3 の 7 行と 4 章の 7 行に、`docker` group と BC-5 を加えた。

## 0. 前提

### 0.1 ラベル

| ラベル | 意味 |
|---|---|
| 【確認済み】 | 文書の節、またはファイルと行で確かめた。根拠を添える |
| 【提案】 | この文書の提案。承認ではない |
| 【推測】 | 確かめていない見込み。承認の前に確かめる |
| 【未確認】 | 見つからない、または調べられなかった |
| 【オーナー記入】 | オーナーが決めて埋める欄。この文書では空けておく |

### 0.2 この文書の位置【確認済み】

- E-6 の環境は、四つの段階に分かれる（R の `docs/e6/ENVIRONMENT_PREPARATION_PLAN.md` 1 章。5.3 に写した）。
  - 段階 1：準備
  - 段階 2：配置
  - 段階 3：適格の確認
  - 段階 4：正式な E-6
- **この文書は段階 1（準備）の文書の案である。** 段階 2 以後は、それぞれ別のオーナーの承認が要る。
- VM の作成（段階 2）は、B5（実装の独立の審査）の後である。
  - 根拠：D55 12.2「作成は B5 の後」、D57 10.3、D59。W49 の計画書 5.1。
  - B5 はまだ合格していない。
- 事前の点検（PF-01〜15）は段階 3 で行う。その中身は W49 の計画書 5.4 と、その詳しい設計の W51（`docs/reviews/W51_E6_PREFLIGHT_DESIGN.md`）。この文書の手順は、PF が確かめる状態を「用意する」側を書く。

### 0.3 決まっていないことと、この文書での扱い（W52 で更新）

| 項目 | 状態（2026-12-06） | 扱い |
|---|---|---|
| 機械（E1 クラウドの VM／E2 オーナーの機械の VM） | **オーナーの判断が残る**（W49 7.1 の OD-W49-7） | E1 版と E2 版の両方を書く（1 章・2 章） |
| 費用の承認と月の上限 | **オーナーの判断が残る**（OD-W49-8a） | $0 のまま。値は 3 章に入力の一覧として書くだけ |
| 証拠の保管先 | **オーナーの判断が残る**（OD-W49-8b） | `evidence.*` は【オーナー記入】 |
| 緊急の停止を引ける人と期限 | **オーナーの判断が残る**（OD-W49-19） | `emergency_stop.owner`、2.3 の S-7 は【オーナー記入】 |
| OD-87-2（UID の配置） | 【決定（設計担当）】：W49 の案 A に harness の UID を加える。管理の root を含めて 7 つ | 1.1 と BC-3 に p1・p2・ds・collector・authority・harness の欄を置く。雛形（`environment.example.json`）の `users` は p1・p2・ds の 3 つだけなので、collector・authority・harness は雛形への追加 |
| OD-87-13（起動器の置き場と鍵） | 【決定（設計担当）】：VM の中の別の UID（`agentcore-e6-authority`）、VM の寿命ごとの鍵、実行の後に破棄。bundle は VM の外で照合（B10） | 雛形の `trust.launcher_location` の前提（VM の外、R の計画 5 章）は採らない。1.2 に決定の値を書き、鍵の手順を 2.1.4 に書いた |
| OD-87-11（外側の期限） | 【決定（設計担当）】：延期。外側の期限は systemd の unit の時間の上限と VM の外の緊急の停止 | BC-10 |
| OD-87-14（W13〜W17 の取り込み） | 【決定（設計担当）】：必要なものを選んで取り込む（D95 の候補「取り込まない」からの変更） | この文書は文書だけで、取り込みはしていない（0.4 の注） |
| E-6 の独立の担当（OD-W49-13） | **オーナーが機械（OD-W49-7）と一緒に決める**（設計担当の決定。W49 7.1。W54。P111 F4） | 【オーナー記入】のまま。2.0 の破棄を始める者でもある |

### 0.4 出どころ

| 記号 | 内容 |
|---|---|
| R | 設計の参照 `39d929f7906b9afecfac653718cd5003ff2886f4`（`dev/parallel-infrastructure-development` の先端と同じ。`git ls-remote` で確認） |
| A | `impl/phase-2-evaluation` の `a724ff30ba8dde02b9cad9533e61fc2046badb6d` |
| B | `dev/weekend-e6-development` の `cdbe3deec522d40006aff12fd12fbe45ded78827` |

| ファイル | commit | blob |
|---|---|---|
| `docs/e6/ENVIRONMENT_PREPARATION_PLAN.md` | R | `711129dbf5a7661cc77c9ff1fd1371d29af79651` |
| `deploy/e6/environment.example.json` | R | `887b3ac11e4cd63ccbacb0ab46593f83dc84cc82` |
| `deploy/e6/preparation.example.json` | R | `8fbeb4e258d33f3316f19aad8af0ceccf216e763` |
| `tests/support/e6_preparation.py`（欄の検証の規則を読んだだけ） | R | `1171c30864d2e8ec419adef7a5e7c9f4a1faf2f3` |
| `tools/e6/prepare_vm.sh`（計画の表示を読んだだけ） | R | `46c373a0b31537decb9679fd0912fe475254fa6e` |
| `deploy/deadline-supervisor/agentcore-deadline-supervisor.service` | A | `7c299fe72dbf94a962b39aeae1916384b45e61b6` |
| `deploy/deadline-supervisor/daemon.json.example` | A | `e04420a6d0dabfdb89ed5cb602f15cec45e272ce` |

**コードや設定ファイルとしては取り込んでいない**。5 章の写しは、文書の中の引用である。W52 の注：OD-87-14 は「選んで取り込む」に決まった（W49 4.2.9）。取り込みは W-C7 の後の作業で、この文書では行っていない。

---

## 1. 準備の文書（E1 版と E2 版）

### 1.1 環境の設定の欄（`environment.example.json` の各欄）

固定の値は、雛形と A の設定の雛形から写した。【オーナー記入】は空けておく。

| 欄 | E1 の値 | E2 の値 | 出どころ・状態 |
|---|---|---|---|
| `environment_id` | 【オーナー記入】（承認の時に割り当てる） | 【オーナー記入】 | R の雛形 |
| `os.id` / `os.version_id` | `ubuntu` / `24.04` | `ubuntu` / `24.04` | R の雛形【確認済み】。点の版（24.04.x）とカーネルの版は構築の時に記録して固定（BC-1） |
| `users.p1` | 【オーナー記入】（案：`agentcore-p1`） | 同左 | 名前は【提案】 |
| `users.p2` | 【オーナー記入】（案：`agentcore-p2`） | 同左 | 名前は【提案】 |
| `users.ds` | `agentcore-ds` | `agentcore-ds` | A の unit の `User=agentcore-ds`【確認済み】 |
| `users.collector`（雛形に無い。追加） | 【オーナー記入】（案：`agentcore-e6-collector`） | 同左 | OD-87-2 の決定（W49 4.2.3）。名前は【提案】 |
| `users.authority`（雛形に無い。追加） | 【オーナー記入】（案：`agentcore-e6-authority`） | 同左 | OD-87-2 の決定（W49 4.2.3）。起動器と権威が動く UID（OD-87-13 の決定）。名前は【提案】 |
| `users.harness`（雛形に無い。W52 で追加） | 【オーナー記入】（案：`agentcore-e6-harness`） | 同左 | OD-87-2 の決定（W49 4.2.3。P108 の H-05）。試験の harness（調整役）が動く UID。anchor・鍵・権威の置き場を読めず、書けない。名前は【提案】 |
| `docker` group の所属（雛形に無い欄。W56 で追加） | p2 だけ（`users.p2`）。p1・ds・collector・authority・harness は入れない | 同左 | Docker の socket を使うのは P2 だけで、DS は Docker に触れない（A の `src/agent_core_supervisor/__init__.py:3`「no Docker access」）。根拠：A（`impl/phase-2-evaluation` の `d738f1b`）の `src/agent_core_broker/__main__.py:61`（`--docker-socket`）・`src/agent_core_broker/docker_api.py:30`（`DEFAULT_SOCKET`）、`docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` 230 行（`agentcore-p2` だけ `docker` の群）・80 行（DS は docker の群になく、Docker のソケットに接続できない）、`docs/design/phase-2/DEADLINE_SUPERVISOR_DESIGN.md` 26 行（Docker API での停止は不採用。P2 だけが持つ）・172 行（DS は Docker API を持たない）【確認済み】。事前点検の承認の値は `docker_socket_roles: ["p2"]`（W51 の項目 6）。構築は BC-3・BC-5 |
| 管理の root | 試験の担当の別のアカウント。使用を記録。guest の root は TCB（W49 4.2.2）で、anchor の鍵を含む VM の中のすべてを読める | 同左 | D53 8.2、PF-07【確認済み】。TCB の前提は OD-87-1 の B（オーナー承認済み（2026-12-06）。W52 追記2。P109 の K-4） |
| `cgroup.delegated` | `system.slice/agentcore-deadline-supervisor.service`（`/sys/fs/cgroup` からの相対のパス） | 同左 | A の unit の `--cgroup-root`（`/sys/fs/cgroup/system.slice/agentcore-deadline-supervisor.service`）【確認済み】。R の検証の規則は相対のパスを要する（P109 の V1。W52 追記2 で訂正） |
| `cgroup.v1_mounts_allowed` | `false` | `false` | R の雛形 |
| `apparmor.profile` / `mode` | `docker-default` / `enforce`（【オーナー記入】で確定） | 同左 | E-5 で承認された profile は `docker-default (enforce)`（`src/agent_core_broker/docker_backend.py:321`、`E5_RUN_46166454491.md` 79 行）【確認済み】。E-6 で同じにするかはオーナーが決める |
| `docker.userns_remap` | `default` | `default` | A の `daemon.json.example`【確認済み】 |
| `docker.cgroup_driver` | `cgroupfs` | `cgroupfs` | A の `daemon.json.example`、R の雛形【確認済み】 |
| `docker.version` | 【オーナー記入】（構築の時に決めて固定） | 同左 | D53 8.2「固定の版」 |
| `limits.vm_cpus` | 【オーナー記入】（候補：2〜4） | 【オーナー記入】（同） | 候補は D53 8.2 |
| `limits.vm_memory_bytes` | 【オーナー記入】（候補：4〜8 GiB） | 同左 | 同上 |
| `limits.max_pids` | 【オーナー記入】 | 同左 | 承認した値（T17-F1 の「承認した 64」は試験の上限で、VM の上限とは別）【推測】 |
| `limits.disk_bytes` | 【オーナー記入】（候補：40 GiB） | 同左 | D53 8.2 |
| `limits.egress` | `deny` | `deny` | R の雛形 |
| `trace.tracefs` | `/sys/kernel/tracing` | 同左 | R の雛形 |
| `trace.instance` | 【オーナー記入】（案：`agentcore-e6`） | 同左 | 名前は【提案】 |
| `trace.record_tgid` | `true` | `true` | R の雛形 |
| `emergency_stop.mechanism` | 事業者の API による電源の停止（VM の外から） | host での guest の強制停止（例：`virsh destroy`） | W49 5.2 の 14 行【提案】 |
| `emergency_stop.max_run_s` | 【オーナー記入】。0 にしない | 同左 | 1 回の実行の時間の上限で、VM の外の緊急の停止を引く期限。`RuntimeMaxSec`（権威と起動器の unit の時間の上限）との関係と、二つの時計の始まりは、**表の下の「`max_run_s` と `RuntimeMaxSec` の定義」**による（W52 追記2。P109 の K-7。W54 で 1 か所にまとめた。P111 F8）【提案】 |
| `vm_lifetime.destroy_after_run` | `true` | `true` | R の雛形 |
| `vm_lifetime.procedure_sha256` | 【オーナー記入】（承認した 2.4（E1）または 2.6（E2）の本文の SHA-256） | 同左 | 1.4 |
| `evidence.storage` | 【オーナー記入】 | 同左 | 新しい承認が要る（D53 8.2） |
| `evidence.approval_ref` | 【オーナー記入】 | 同左 | 同上 |

**`max_run_s` と `RuntimeMaxSec` の定義**（W54。P111 F8・F9。W49・W50・W51 の中で、この関係と時計の始まりを定めるのは**ここだけ**である。BC-10a、6 章 #26、W49 4.2.6・5.4 の項目 2、W51 の項目 2・6 章は、ここを参照する）【提案】：

- **関係**：`max_run_s` ≥ `RuntimeMaxSec` ＋ `TimeoutStopSec` ＋ 余裕。`RuntimeMaxSec` と `TimeoutStopSec` は、権威と起動器の unit（BC-10a）の値。余裕は【オーナー記入】（6 章 #26）。先に systemd が権威を止め、VM の外の停止（`emergency_stop`）は最後の手段になる（P109 の K-7）。
- **起動の仕方**：権威と起動器の unit は、構築の時から動かさず、有効にもしない（`systemctl enable` しない）。1 回の実行ごとに起動する。
- **`RuntimeMaxSec` の時計の始まり**：その実行の unit が active になった時【推測：systemd の `RuntimeMaxSec=` の定め。対象の版では未確認】。
- **`max_run_s` の時計の始まり**：運用者が、その実行の権威の unit を起動する時より前には始めない。始めた時刻は、運用者が VM の外の作業の記録に書く（E1-4／E2-4 で登録した期限の記録）。こうすると、`max_run_s` の時計は `RuntimeMaxSec` の時計より先に始まらないので、上の関係が成り立てば、systemd の停止が VM の外の停止より先に来る。
- **起動し直さない**：権威と起動器の unit は `Restart=no` にする。`RuntimeMaxSec` で止められた unit が自動で起動し直すと、外側の期限が効かないため（P111 F9）【推測：systemd は `RuntimeMaxSec` による停止を失敗として扱い、`Restart=on-failure` などでは起動し直しうる。systemd の文書は確かめていない】。DS の unit（`Restart=always`、5.4）とは別の unit なので、DS の設定は変えない。
- **確かめ**：W51 の項目 2（事前点検。`Restart`、関係、余裕、点検の時に動いていないこと）と、B9 の前の読み直し（W51 6 章。B8 で固定した `RuntimeMaxSec` との一致）。

**雛形と検証の規則の変更**（W52 追記2。P109-06）【確認済み：P109 の `w50_fill_probe`】：

- `users.collector`・`users.authority`・`users.harness` の追加は、R の検証の規則で拒否される（`section users is not exactly ['ds', 'p1', 'p2']`）。雛形（`environment.example.json`）と検証の規則（`tests/support/e6_preparation.py`）の変更が要る。OD-87-14 の取り込み（W49 4.2.9）と一緒に行う。
- 数の欄の 0 は、R の規則で未記入として拒否される（`max_run_s`、`idle_shutdown_s`、`cost_inputs.egress_bytes` など）。この文書では 0 でない値を決めるか、規則の変更として書く（1.1、1.2、3.1 の該当する行）。

### 1.2 準備の欄（`preparation.example.json` の各欄）

| 欄 | E1 の値 | E2 の値 | 出どころ・状態 |
|---|---|---|---|
| `environment_id` | 1.1 と同じ | 同左 | R の雛形 |
| `network.egress` | `deny`（固定） | `deny`（固定） | R の検証の規則の `FIXED`【確認済み】 |
| `network.egress_allowlist` | `[]`（空でなければならない） | `[]` | 同上 |
| `network.admin_path` | 【オーナー記入】（案：事業者のコンソール、または管理専用の SSH の鍵と送信元の IP の制限） | 【オーナー記入】（案：host のコンソール、`virsh console`） | 【提案】 |
| `network.inbound` | `admin_only`（固定） | `admin_only`（固定） | R の検証の規則の `FIXED` |
| `lifetime.max_vm_lifetime_s` | 【オーナー記入】（例：72 時間＝259 200） | 【オーナー記入】 | 例は W49 5.3 の 72 時間【提案】 |
| `lifetime.idle_shutdown_s` | 【オーナー記入】。0 にしない（R の規則は 0 を未記入として拒否する。P109 の V6） | 【オーナー記入】。遊休の停止を使わないなら、規則の変更（0 を「使わない」と読む）として OD-87-14 の取り込みで扱う | BC-13（W52 追記2）。E1 で、E1-5 のオーナーの毎日の確認に頼る時は 86 400（1 日）以上にする（W54。P111 F12） |
| `lifetime.destroy_after_run` | `true`（固定） | `true`（固定） | R の検証の規則の `FIXED` |
| `administration.operator` | 【オーナー記入】（独立の担当の役割） | 同左 | SG1 計画 4 章 |
| `administration.independent_of_workload` | `true`（固定） | `true`（固定） | R の検証の規則の `FIXED` |
| `administration.access_log_ref` | 【オーナー記入】（案：事業者の監査の記録＋VM の外の手書きの作業の記録） | 【オーナー記入】（案：host の作業の記録） | 【提案】 |
| `emergency_stop.mechanism` | 1.1 と同じ | 同左 | — |
| `emergency_stop.owner` | 【オーナー記入】（停止を引ける人） | 同左 | — |
| `emergency_stop.test_procedure_sha256` | 【オーナー記入】（承認した 2.3 の本文の SHA-256） | 同左 | 1.4 |
| `destruction.procedure_sha256` | 【オーナー記入】（承認した 2.4 の本文の SHA-256） | 【オーナー記入】（承認した 2.6 の本文の SHA-256） | 1.4 |
| `destruction.billing_termination_ref` | 【オーナー記入】（2.5 の確認の記録の置き場） | `not applicable`（課金が無い）。ただし、検証の規則は空でない文を要求する | R の検証の規則【確認済み】 |
| `destruction.verification` | 2.4 の D-6 | 2.6 の R-7 | 【提案】 |
| `evidence.storage` | 【オーナー記入】（VM の外の承認された保管先） | 同左 | — |
| `evidence.retention_days` | 【オーナー記入】 | 同左 | — |
| `evidence.approval_ref` | 【オーナー記入】 | 同左 | — |
| `trust.launcher_location` | VM の中の `agentcore-e6-authority` の UID（systemd の unit。BC-10） | 同左 | OD-87-13 の決定（W49 4.2.8）。下の注 |
| `trust.anchor_delivery` | オーナーが VM の寿命ごとに新しい鍵を VM の外で作り、管理の経路で権威の UID にだけ渡す。手順は 2.1.4 | 同左 | 同上 |
| `trust.collector_key_delivery` | 【オーナー記入】（案：権威が実行ごとに作り、収集の主体と検証者にだけ渡す。実行の主体には渡さない） | 同左 | R の計画 5 章【確認済み】 |
| `trust.export_digest_ledger` | 【オーナー記入】（案：権威が一度だけ保持し、オーナーの手元へ写す） | 同左 | R の計画 5 章、W49 L6 |
| `cost_inputs.*` | 3 章 | 3 章 | — |

**`trust.*` の注**（W52 で書き直し）：

- 起動器の置き場は、OD-87-13 の決定（W49 4.2.8）により「VM の中の別の UID」に統一した。
  - `launcher_location`：VM の中の `agentcore-e6-authority` の UID。
  - `anchor_delivery`：2.1.4 の手順。鍵は VM の破棄で VM の中から消える。オーナーの写しは VM の外に置き、B10 の照合に使う。
- R の雛形の前提（`launcher_location` が VM の外、anchor が VM の中に入らない）は採らない。R の検証の規則がこの欄の値の形を決めているかは、取り込みの時に確かめる【未確認】。
- VM の中の root と guest のカーネルは TCB とする（OD-87-1 の B。オーナー承認済み（2026-12-06））。guest の root は鍵を読めるので、bundle は VM の外で、オーナーの写しで独立に照合する（B10）。これは W49 1.3 の 4 の範囲の限定に書いてある。

### 1.3 W49 5.2 の点検表の各行：どう用意し、どう確かめるか

「用意」は段階 2（配置）で行う手順の番号（2 章）。「確かめ」は段階 3 の事前の点検（W49 5.4 の順の番号と PF）。

| # | 要件 | E1：用意 | E2：用意 | 確かめ（E1・E2 共通） |
|---|---|---|---|---|
| 1 | Ubuntu 24.04、カーネル 5.14 以上、版の記録と固定 | E1-1 で事業者の公式の Ubuntu 24.04 のイメージを選ぶ。BC-1 で点の版・カーネルの版を記録し、自動の更新を止める | E2-1 で Ubuntu 24.04 の guest を導入。BC-1 で同じ | 点検の順 1（PF-01） |
| 2 | systemd が PID 1 | 標準のイメージのまま。BC-1 で記録 | 同左 | 点検の順 2（PF-03） |
| 3 | cgroup v2 だけ、`cgroup.kill` あり | BC-1 で起動の引数に v1 を有効にする指定が無いことを記録 | 同左 | 点検の順 3（PF-02） |
| 4 | AppArmor が enforcing、決めた profile | BC-4 | BC-4 | 点検の順 4（PF-04） |
| 5 | Docker の固定の版と固定の設定 | BC-5 | BC-5 | 点検の順 5（PF-05） |
| 6 | userns-remap と A1 の両立 | BC-5・BC-6 | BC-5・BC-6 | 点検の順 14（PF-06） |
| 7 | 別々の利用者（p1・p2・ds・collector・authority・harness）、DS の capability なし、`docker` group は p2 だけ（W56） | BC-3・BC-5・BC-6・BC-10 | BC-3・BC-5・BC-6・BC-10 | 点検の順 6（PF-07） |
| 8 | 外への通信をホストの側で遮断 | E1-2（事業者の firewall）、BC-11 | E2-2（host の隔離したネットワークと遮断の規則）、BC-11 | 点検の順 10（PF-08） |
| 9 | 資源と時間の上限、寿命と遊休の停止 | E1-1（型・disk）、BC-7、E1-5（寿命の上限の登録） | E2-1（guest の vCPU・記憶・disk の上限）、BC-7 | 点検の順 11（PF-09） |
| 10 | 証拠の取り出しと保管 | BC-9、D-1（破棄の前の取り出し） | BC-9、R-1 | 点検の順 12（PF-10） |
| 11 | 破棄と課金の終了 | 2.4（D-1〜D-7）、2.5（C-1〜C-4） | 2.6（R-1〜R-7）。課金は無い | 点検の順 12（PF-11） |
| 12 | 非 VM の回帰の環境の適合（NV-1）。条件は D57 8.4 の `_safe_ancestor` の規則：管理の場所の各祖先は、所有者が root か実行の利用者で、group・other が書けない（sticky を除く）。管理の場所そのものは private（W52 で訂正。W51-D4。元は「`/` と祖先が root の所有」と書いた） | VM の中では記録しない。非 VM の開発の環境で、実行の利用者（非 root）として、管理の場所のパスと祖先の所有者・mode を確かめる（OD-W49-20 の決定。W54。P111 F3） | 同左 | W51 の項目 13（VM の事前点検の外。非 VM の開発の環境の別の段。W54） |
| 13 | trace の能力 | BC-8 | BC-8 | 点検の順 8（PF-01・PF-14） |
| 14 | 外部の緊急の停止 | E1-4（登録）、2.3（試験） | E2-4（登録）、2.3（試験） | 段階 3 の停止の試験（2.3） |
| 15 | 独立した管理の経路 | E1-3 | E2-3 | 管理の記録の確認（`access_log_ref`） |
| 16 | 時間の測定の安定 | E1-1 で専有の vCPU の型を選ぶ（バースト型を避ける）【推測：バースト型は測定を乱しうる】 | E2-1 で vCPU を固定し、測定の間は host の他の作業を止める【推測】 | PF-13〜15（区分 6。初回の点検には含めない） |
| 17 | 独立の担当が作り・壊せる | E1-0 で担当に事業者の権限を渡す | E2-0 で担当が host に触れるかを確かめる | 承認の記録（段階 1） |
| 18 | オーナーの他のデータからの隔離 | 不要（別の機械） | E2-5 | E2-5 の確認の記録 |

### 1.4 手順書の SHA-256 の決め方【提案】

雛形は、手順書の SHA-256 を 3 か所で要求する（`emergency_stop.test_procedure_sha256`、`destruction.procedure_sha256`、`vm_lifetime.procedure_sha256`）。

1. オーナーが、この文書の 2 章の該当する節（2.3・2.4・2.6）を承認する。必要なら直した上で承認する。
2. 承認した節の本文を、見出しから次の見出しの前まで、UTF-8・改行 LF のままで別のファイルに取り出す。
3. その SHA-256 を、上の欄に書く。取り出したファイルは証拠のリポジトリに置く（新しい限定の許可が要る）。
4. 承認の後に手順を変えたら、SHA-256 も変わる。変えた版は、もう一度承認する。

---

## 2. 手順書

### 2.0 共通の規則【提案】

- 各段の始めに、要る承認の参照があることを確かめる。無ければ止める。
- 各段で、した操作と結果を、VM の外の作業の記録に書く（時刻、操作の主、結果）。
- 予期しない結果や不明の結果では止める。推測で先へ進まない（R の計画 3 章の最後の文）。
- **止めた後の破棄**（W52 追記2。P109-01）【提案】：
  - E1-1（VM の作成）の後にどこかの段で止めたら、オーナーが期限（【オーナー記入】。例：24 時間）の中に、破棄（2.4）か続行かを決める。**期限の中に決めなければ破棄する。**
  - 止めている間も課金は続く。止めた時刻と期限を、VM の外の作業の記録に書く。
  - E2 では、同じ期限で、戻し（2.6）か続行かを決める。
  - **期限が空なら E1-1 に進まない**（E2 では E2-1 に進まない）。期限は E1-0／E2-0 で決まっていなければならない（W54。P111 F11）。
  - **期限が過ぎた時に破棄（E2 では戻し）を始めるのは、E-6 の独立の担当（OD-W49-13）**。決まっていなければオーナーが始める（W54。P111 F11）。
- **D-1・R-1（証拠の取り出し）の失敗**：期限（【オーナー記入】）を設ける。期限を過ぎたら、取り出せた分だけを manifest に記録し、取り出せなかったものと理由を書いて、破棄に進む。
- 秘密（API の資格情報、鍵）は、リポジトリ、証拠の置き場、VM の中の証拠のディレクトリに置かない。
- 命令の名前は例である。実の VM で検証していない。

### 2.1 構築の手順（段階 2。配置の承認の後だけ）

#### 2.1.1 E1 だけの段

| 段 | 誰が | すること | 記録 | 止める条件 |
|---|---|---|---|---|
| E1-0 | オーナー | 承認の参照（準備・配置・費用）をそろえる。独立の担当に、事業者のプロジェクトの権限を渡す。権限は、その VM の作成・停止・削除に限る。**事業者の予算の警告を、月の上限（OD-W49-8a）の 50・90・100% でオーナーへ送るように設定する**（W52 追記2。P109-03）。予算の強い上限（超えたら資源を止める仕組み）を使えるかは、事業者ごとに【未確認】。使えるなら設定し、使えないなら警告と 2.0 の期限で代える | 承認の参照、権限の範囲、予算の警告の設定、止めた後の破棄の期限（2.0） | 承認が一つでも無い。予算の警告を設定できない。止めた後の破棄の期限（2.0）が空（W54。P111 F11） |
| E1-1 | 担当 | VM を作る。事業者・地域・型・イメージ・disk は【オーナー記入】。専有の vCPU の型が望ましい（1.3 の 16 行）。**VM の外から見た識別子（事業者のインスタンスの識別子）を記録する**（W52 で追加。W51-D8。W51 3.2 の `expected_host` の出どころ） | VM の識別子（インスタンスの識別子）、型、イメージの識別子、作成の時刻 | 承認と違う型・地域 |
| E1-2 | 担当 | 事業者の firewall を設定する。受信は管理の経路だけ。送信は、BC-2 の取得が済むまでは package の取得先に限り、その後は全部拒否にする | firewall の規則の内容 | 送信の拒否を設定できない |
| E1-3 | 担当 | 管理の経路を用意する。事業者のコンソール、または管理専用の SSH（鍵は担当が持つ。送信元の IP を制限） | 管理の経路の種類 | workload と同じ経路しか無い |
| E1-4 | オーナー | 緊急の停止を登録する。VM の外から事業者の API で電源を切る手段で、資格情報はオーナーが持つ。期限（`max_run_s`）を記録 | 停止の手段、引ける人、期限 | VM の外から止められない |
| E1-5 | 担当 | 寿命の上限を登録する。上限の時刻に破棄の手順（2.4）を始める予定を、VM の外に記録する。**守らせる仕組み**（W52 追記2。P109-02）：事業者の側の予定の停止・削除を使えるなら設定する（使えるかは【未確認】）。使えないなら、オーナーが毎日、VM の外から事業者の資源の一覧を見て、上限を過ぎた資源があれば 2.4 を始める。**毎日の確認に頼る時**（W54。P111 F12）：遊休の停止が効く粒度が 1 日になることを記録し、`lifetime.idle_shutdown_s` を 1 日（86 400）以上にする | 上限の時刻、予定の停止・削除の設定、または毎日の確認の担当と記録先、遊休の停止の粒度 | 事業者の予定の停止・削除の設定も、毎日の確認の担当と記録先も無い。毎日の確認に頼るのに `idle_shutdown_s` が 1 日より短い（W54。P111 F12） |

#### 2.1.2 E2 だけの段

| 段 | 誰が | すること | 記録 | 止める条件 |
|---|---|---|---|---|
| E2-0 | オーナー | host の機械の識別、CPU・記憶・disk、仮想化の支援の有無を記録する。独立の担当が host に触れるかを決める。**元の状態の記録**（入っている package の一覧、ネットワークの設定、firewall の規則、仮想化の設定）をとり、VM の外に保管する | 機械の記録、元の状態の記録の SHA-256、止めた後の戻しの期限（2.0） | 仮想化の支援が無い。担当が触れられない（D53 8.1 の未確認）。止めた後の戻しの期限（2.0）が空（W54。P111 F11） |
| E2-1 | 担当 | 仮想化の層（例：KVM と libvirt）を入れ、Ubuntu 24.04 の guest を作る。vCPU・記憶・disk の上限を決め、vCPU を固定する。**host から見た guest の定義の UUID を記録する**（W52 で追加。W51-D8） | guest の定義、guest の UUID、上限、導入した package の一覧 | — |
| E2-2 | 担当 | host の側で、guest の通信を隔離する。隔離したネットワーク（外への経路なし）にし、host の firewall で guest の送信を全部拒否する。BC-2 の取得の間だけ、取得先への送信を一時的に許す | ネットワークの定義、firewall の規則 | 送信の拒否を設定できない |
| E2-3 | 担当 | 管理の経路を用意する。host のコンソール（例：`virsh console`）で、workload の経路と分ける | 管理の経路 | — |
| E2-4 | オーナー | 緊急の停止を登録する。host で guest を強制停止する手段（例：`virsh destroy`）、引ける人、期限を記録する | 停止の手段、期限 | — |
| E2-5 | 担当 | オーナーの他のデータから隔離する。共有フォルダ・host のディスクの mount・clipboard の共有・USB の受け渡しを使わない。guest の disk の image は専用の場所に置く | 隔離の設定の一覧 | 共有を外せない |

#### 2.1.3 共通の段（E1・E2 とも。VM の中で、管理の root で行う）

| 段 | すること | 記録 | 対応する PF |
|---|---|---|---|
| BC-1 | OS の点の版、カーネルの版、systemd の版、起動の引数を記録する。自動の更新を止める。cgroup v1 を有効にする指定が無いことを記録する。**host の識別として、`/etc/machine-id` と `/sys/class/dmi/id/product_uuid` の SHA-256 を記録し、VM の外の作業の記録に写す**（W52 で追加。W51-D8。E1-1／E2-1 の識別子と並べて、W51 3.2 の `expected_host` にする）。NV-1（PF-12）は VM の中では記録しない。非 VM の開発の環境で確かめる（OD-W49-20 の決定。W54。P111 F3。1.3 の 12 行） | 版の一覧、host の識別の SHA-256 | PF-01・02・03、W51 3.2 |
| BC-2 | 要る package を取得し、版とハッシュを記録する。W51 の項目 14 で使う承認した最小の container の image も、ここで取得して digest を記録する（W52 で追加。段階 3 では取得しない）。取得が済んだら、送信の許可を閉じる（E1-2／E2-2） | package の一覧と SHA-256、image の digest | PF-05・06・08 |
| BC-3 | 利用者を作る：p1・p2・ds・collector・authority・harness（名前は 1.1。harness は W52 で追加）。ds は shell なし（R の `prepare_vm.sh` の計画の 3）。**`docker` group には、ここでは誰も加えない**（group は BC-5 で Docker を入れた時にできる。加えるのは BC-5 で p2 だけ。W56）。**p2 を `agentcore-ds` の group に加える**（DS の socket `/run/agentcore-ds/ds.sock` のディレクトリは `Group=agentcore-ds`・`RuntimeDirectoryMode=0750`。A の `deploy/deadline-supervisor/agentcore-deadline-supervisor.service` 13・54・55 行、`E5_E6_EXECUTION_PLAN.md` 230 行（DS-05 の 5 の決定）【確認済み】。W56 で追加） | UID・GID の一覧、各役の主の group と所属の group の一覧（例：`id -g`・`id -G`。例。未確認。W56） | PF-07 |
| BC-4 | AppArmor を有効にし、決めた profile（1.1）を enforce で読み込む | profile の一覧 | PF-04 |
| BC-5 | Docker を固定の版で入れ、`/etc/docker/daemon.json` を A の `daemon.json.example`（5.4 に写した）の値にする。**入れた後、p2 だけを `docker` group に加える**（例：`usermod -aG docker <p2 の名前>`。例。未確認）。p1・ds・collector・authority・harness と、管理の root の作業に使う利用者は加えない。Docker の socket を使うのは P2 だけ（1.1 の「`docker` group の所属」。W56） | `docker info` の写し、`daemon.json` の SHA-256、`getent group docker` の写し（所属は p2 だけ）、Docker の socket の `stat`（所有者・group・4 桁の mode）（W56） | PF-05・06・07 |
| BC-6 | DS の unit を A の雛形（`agentcore-deadline-supervisor.service`）から入れる。`AGENTCORE_P2_UID` を BC-3 の p2 の UID に置き換える。鍵のファイル（`--key-file`）は ds だけが読める。DS の記録は `agent_core_supervisor init` で作る（記録を作る唯一の道。DS-01。A の `__main__.py` 89 行【確認済み】）。**この記録は点検用の記録**で、事前点検の項目 14 の登録が残る。本番の記録は点検の後に 2.2.1 で新しく作る（W52 追記2。P109-08） | unit の SHA-256、委任の cgroup の所有者、点検用の記録の作成の時刻 | PF-03・06・07 |
| BC-7 | CPU・記憶・PID・disk の上限をかける | 上限の値 | PF-09 |
| BC-8 | tracefs の instance を用意する（`record-tgid`、cgroup・sched・signal の tracepoint）。各 tracepoint の `format` のファイルを写して保存する（W49 5.4 の 8：T18-F1 の対処に要る） | instance の名前、`format` のファイルの SHA-256 | PF-01・14 |
| BC-9 | 証拠のディレクトリを作る。鍵は置かない（R の `prepare_vm.sh` の計画の 10） | ディレクトリの所有者と mode | PF-10 |
| BC-10 | 起動器と権威を、VM の中の authority の UID で置く（OD-87-13 の決定。W52 で統一）。権威の置き場と鍵の置き場は、所有者 authority、group・other の権限なしにする。**鍵を読めるのは authority と guest の root だけ**で、guest の root は TCB の前提で読める（W49 4.2.2。W52 追記2。P109 の K-4）。p1・p2・ds・collector・harness から読めず、書けないことを記録する。anchor の鍵はここでは置かない（2.1.4 で渡す） | 置き場、置き場の所有者と mode | PF-07 |
| BC-10a | **権威と起動器の systemd の unit を入れる**（W52 追記2。P109 の K-6。OD-87-11 の決定）：`User=` は authority。unit の時間の上限 `RuntimeMaxSec=` を外側の期限にする。`Restart=no`（起動し直さない。W54。P111 F9）。unit は構築の時から有効にせず、1 回の実行ごとに起動する。`max_run_s` との関係と二つの時計の始まりは、1.1 の「`max_run_s` と `RuntimeMaxSec` の定義」による（W54。P111 F8）。`RuntimeMaxSec` の値は B8 で固定し、それまでは仮の値を入れて記録する。unit は DS の unit と別にする【提案。unit の設定の名前は systemd の文書による。対象の版では未確認】 | unit の SHA-256、`User=`、`RuntimeMaxSec`、`TimeoutStopSec`、`Restart=` の値、有効にしていないこと | W51 の項目 2 |
| BC-11 | 送信の拒否が効いていることを、VM の外の側の規則として記録する。試験用の宛先への接続の試みは段階 3 で行う | 規則の写し | PF-08 |
| BC-12 | 上の記録の SHA-256 の一覧をまとめる。`config_digest` の入力は W51 3.1.1 の定義による（設定だけ。起動や呼び出しのたびに変わる値は入れない。W54。P111 F1） | 一覧 | 段階 3 で `config_digest` を計算 |
| BC-13 | **遊休の停止を設定する**（W52 追記2。P109-02）：E1 は事業者の側の遊休の停止（使えるなら。【未確認】）か、VM の外の確認（E1-5 の毎日の確認で、作業の無い VM を止める）。E2 は host の側で guest を止める。値は `lifetime.idle_shutdown_s`。E1 で毎日の確認に頼る時は 1 日（86 400）以上にする（遊休の停止の粒度が 1 日になるため。W54。P111 F12） | 設定の内容、値 | PF-09 |

R の `prepare_vm.sh` の計画の表示（10 段）は、上の BC-1・BC-3〜BC-9 と、E1-4／E2-4（外部の緊急の停止と寿命の登録）に対応する【確認済み：R の `tools/e6/prepare_vm.sh` の `plan()`】。このスクリプトは `--apply` を実装していない（最後の行で `applying is not implemented` を返す）。この文書では使わない。

#### 2.1.4 anchor の鍵の生成と配送の手順（W52 で追加。P108 の H-11・H-13、OD-87-13 の決定）【提案】

時期：**W51 の壊さない事前点検（PF-01〜11。PF-12 は非 VM の段：W54）と 2.3 の停止の試験が PASS した後、区分 6 の測定（PF-13〜15 と照合の段ごとの時間。W49 の W-C12）の前**【提案】。

- 理由：照合の段ごとの時間（OD-87-10 の値の測定）は、実の起動器の経路で測る必要がある。P108 の H-11 も、W-C12・W-C13 の前提に鍵の生成を挙げた。
- 壊さない点検と停止の試験の間は、鍵を VM の中に置かない。
- 鍵は 1 つの VM の寿命に 1 つ。測定の実行と正式な実行（B9）は、同じ鍵で、実行ごとに別の許可（launch id）を使う。

| 段 | 誰が | すること | 記録 | 止める条件 |
|---|---|---|---|---|
| K-1 | オーナー | 承認の参照（区分 6 の測定の承認）があり、W51 の点検の `config_digest` が VM の外の台帳の値と一致することを確かめる | 承認の参照、`config_digest` | 承認が無い。digest が違う |
| K-2 | オーナー | VM の外で、新しい anchor の鍵を作る（暗号として安全な乱数。長さは `e6_trust.py` の `anchor.key` の要件に従う【未確認：W52 では長さの要件を開いていない】）。鍵の識別（鍵の SHA-256 ではなく、別の識別の文字列）を決める | 鍵の識別、作った時刻（鍵の中身と SHA-256 は記録しない） | — |
| K-3 | オーナー | 鍵の写しを VM の外のオーナーの管理の置き場に保つ。リポジトリ、証拠の置き場、VM の中の証拠のディレクトリには置かない（2.0） | 置き場の種類（中身は書かない） | — |
| K-4 | オーナー（または管理の経路を持つ担当。オーナーが立ち会う） | 管理の経路（E1-3／E2-3）で、鍵を VM の中の権威の置き場へ渡す。所有者は authority、mode は 0400。workload の経路は使わない。この後、鍵を読めるのは authority と guest の root（TCB。W49 4.2.2）だけで、guest の root からは守らない（W52 追記2。P109 の K-4） | 渡した時刻、置き場の所有者と mode | 管理の経路が使えない |
| K-5 | 担当 | p1・p2・ds・collector・harness の各 UID から鍵のファイルを読めないことを確かめる（例：各 UID で読みを試み、EACCES を確かめる。例。未確認） | 確かめた結果 | どれかの UID から読める |
| K-6 | オーナー | 実行ごとに許可（launch id、期限）を発行し、VM の外の台帳に記録する（W49 4.4）。正式な実行（B9）の許可は、区分 7 の承認の後だけ発行する | launch id、期限 | — |
| K-7 | — | 実行の後、VM の破棄（2.4／2.6）で VM の中の鍵が消える（D-4／R-6） | — | — |
| K-8 | オーナー | B10 の照合（VM の外で、写しの鍵で bundle を照合）が済んだら、写しを消すか保つかを決める。保つ期間は【オーナー記入】 | 消した時刻、または保つ期間 | — |

- 鍵を作って渡し、写しを持つのは、オーナーの役目である（OD-W49-11a）。この役目は、**オーナーが機械（OD-W49-7）と一緒に決める**（設計担当の決定。W49 7.1。W54。P111 F4）。
- guest の root は鍵を読める（TCB。W49 4.2.2）。だから bundle の照合は VM の外で行う。


### 2.2 段階 3 との境目

- 構築が済んだら、段階 3 の承認を待つ。
- 段階 3 では、W49 5.4 の壊さない事前の点検（14 項目。ただし項目 13 は VM の外の非 VM の段：W54）から始める。項目ごとの設計と走らせる段は W51（2 章・6 章）。
- 能力の検出の不具合（T18-F5）は、点検の前に直す（直しの設計は W51 4 章）。

#### 2.2.1 本番の DS の記録を新しく作る段（W52 追記2。P109-08。設計担当の決定）【提案】

事前点検の項目 14 は、BC-6 で作った**点検用の DS の記録**に予約と登録を書く（W51 1.5）。E-6 本番の DS の記録には、点検の登録を残さない。そのため、W51 の事前点検（項目 14 まで）が済んだ後、停止の試験（2.3）の前に、次を行う。

| 段 | すること | 記録 | 止める条件 |
|---|---|---|---|
| NR-1 | W51 の点検の結果が全体 PASS であることを確かめる | 点検の `record_digest` | PASS でない |
| NR-2 | DS の unit を止める（`systemctl stop`。例。未確認） | 止めた時刻 | 止まらない |
| NR-3 | 点検用の記録と、それに付くファイル（`<記録>.head` と `<記録>.lock`。A の `src/agent_core_supervisor/record.py` 8〜10 行・83〜88 行【確認済み】）を、VM の中の証拠のディレクトリの点検の場所へ移し、SHA-256 を記録する。DS の記録の置き場（`/var/lib/agentcore-ds/`）には何も残さない（記録か head が残っていると、初期化は拒まれる。A の `record.py` 653 行【確認済み】）。**W51 の manifest（W51 3.3）は、この移動の後に作る**。manifest のパスは移した後のパスで、D-1 の時のパスと一致する（W54。P111 F10） | 移したファイルと SHA-256、manifest のファイルの SHA-256 | 移せない |
| NR-4 | ds の UID で `agent_core_supervisor init --record /var/lib/agentcore-ds/deadline-supervisor.log --key-file <DS の鍵>` を走らせ、本番の記録を新しく作る（DS は記録が無いと作らずに FAIL_SAFE になる。A の `src/agent_core_supervisor/supervisor.py` の `open` の docstring。A `5252936` の 290 行（W55 で合わせた）【確認済み】）。unit の設定は変えない | 作成の時刻、新しい記録の SHA-256 | 作れない |
| NR-5 | DS の unit を始め、`InvocationID` が変わり、DS が FAIL_SAFE でないことを確かめる。**確かめ方**（W54。P111 I3）：(1) 新しい `InvocationID` の journal に、DS が起動の時に出す `serving (OK)` の行があること（例：`journalctl -u agentcore-deadline-supervisor.service _SYSTEMD_INVOCATION_ID=<新しい InvocationID>`。例。未確認）。DS は `READY=1` を送った後に `serving (<状態>)` を出し、状態は `OK`・`FAIL_SAFE`・`UNCONFIRMED_STOP`・`UNAVAILABLE` のどれか【確認済み：A `dfe1e09` の `src/agent_core_supervisor/__main__.py` 179〜180 行、`src/agent_core/types/supervisor.py` 58〜62 行の `DsHealth`】。(2) 加えて、p2 の UID から、DS の鍵で封をした `status` の照会を送り、`health` が `OK` であること（DS は p2 の UID の接続だけに答える。A の `src/agent_core_supervisor/server.py` 34〜35・43〜44 行、`client.py` 89〜90 行【確認済み】。照会の道具は【提案】） | 新しい `InvocationID`、journal の行、照会の結果 | `OK` でない（FAIL_SAFE を含む）、または始まらない |
| NR-6 | W51 の読むだけの項目（1〜9、11、12）をもう一度走らせ、`config_digest` が NR-1 の時と一致することを確かめる。`config_digest` の入力は W51 3.1.1 の定義による（設定だけ。`InvocationID`・`MainPID`・`boot_id`・DS の記録の中身などは入力に無い。W54。P111 F1） | 新しい `config_digest` | 一致しない |

- DS の鍵は変えない（鍵の交換は設定の変更になるため）【提案】。
- 点検用の記録は、点検の証拠として D-1／R-1 で取り出す。

### 2.3 緊急の停止の試験の手順（段階 3。適格の承認の後だけ）

目的：VM の外から、期限の中で、VM の中の作業を止められることを示す。腕・解除・状態の照会を確かめる（`ENVIRONMENT_REQUIREMENTS.md` 1 章の 10 行）。

| 段 | すること | 記録 | 合格の条件 |
|---|---|---|---|
| S-1 | 承認の参照を確かめる。止めてよい状態（証拠を取り出した後、または試験専用の起動）であることを確かめる | 承認の参照 | — |
| S-2 | VM の中で、害の無い長く続くプロセスを動かす（例：一定の間隔で時刻を書くだけのもの） | 始めた時刻 | — |
| S-3 | 状態の照会を VM の外から行う。E1：事業者の API の状態。E2：host の guest の状態 | 照会の結果と時刻 | 「動いている」と返る |
| S-4 | 腕：停止の手段を準備状態にする。E1：資格情報と対象の VM の識別子の確認。E2：対象の guest の名前の確認 | 時刻 | — |
| S-5 | 解除：腕を解除し、何も止まらないことを確かめる | 時刻、S-2 のプロセスが続いていること | 止まらない |
| S-6 | 停止：VM の外から止める。E1：事業者の API で電源を切る。E2：host で強制停止 | 引いた時刻 | — |
| S-7 | 状態の照会を、期限（`max_run_s` とは別に、停止の期限をオーナーが決める：【オーナー記入】）の中で繰り返す | 「止まった」と返った時刻 | 期限の中で止まる |
| S-8 | 次の起動の後、S-2 のプロセスの最後の時刻の記録を読む | 最後の時刻 | 最後の時刻が S-6 の時刻と合う |
| S-9 | 結果を VM の外に保管する | 記録の SHA-256 | — |

- 応答しない、または期限を超えた場合は、結果は不明として扱い、受入の材料にしない（D87 5.7）。

### 2.4 破棄の手順（E1）

| 段 | 誰が | すること | 記録 |
|---|---|---|---|
| D-1 | 担当 | 証拠を取り出す。読むだけで取得し、manifest と SHA-256 を作って VM の外の承認された保管先へ写す。書き出しの digest を照らす | manifest の SHA-256 |
| D-2 | 担当 | VM を止める（2.3 と同じ手段でよい） | 時刻 |
| D-3 | 担当 | VM を削除する。付いている disk、snapshot、image、固定の IP、firewall の規則、管理用の SSH の鍵の登録も削除する | 削除した資源の一覧 |
| D-4 | 担当 | VM の中に置いた鍵（anchor の鍵、収集の鍵、DS の鍵）が、VM と一緒に消えたことを記録する。収集の鍵と DS の鍵は、VM の外に写しが無いことを確かめる。anchor の鍵は、オーナーの写しが VM の外にある（B10 の照合のため。2.1.4 の K-3・K-8）ことを記録する（W52 で訂正） | 鍵の一覧（中身は書かない） |
| D-5 | オーナー | 担当に渡した事業者の権限を取り消す。E1-4 のオーナーの停止の API の資格情報は、ここでは取り消さない（D-7 に回した。W54。P111 F13） | 取り消しの時刻 |
| D-6 | オーナー（自分の権限で。W54） | 確認：事業者の資源の一覧に、その環境の資源が一つも残っていないことを確かめる。一覧は D-3 と同じ範囲：VM、disk、snapshot、image、固定の IP、firewall の規則、管理用の SSH の鍵の登録。加えて、自動の snapshot の予定、保管の bucket、予算の警告以外の予定の作業（W52 追記2。P109-04）。選択肢：環境のために事業者のプロジェクトを分けたなら、プロジェクトごと消す。**消し残りが見つかった時**（W54。P111 F13）：オーナーがその資源を消し、D-6 をやり直す。見つけた資源、消した時刻、やり直しの結果を記録する。**保管の bucket の例外**：承認された証拠の保管先（OD-W49-8b）が同じ事業者の bucket なら、その bucket は消す範囲から除き、除いたことを記録する【推測：同じ事業者に置く可能性。P111 F13】 | 一覧の確認の記録、消し残りとやり直しの記録 |
| D-7 | オーナー | **2.5 の C-1 の後に**、E1-4 のオーナーの停止の API の資格情報を取り消す（または期限を切る）（W52 追記2。P109-04。W54 で D-5 から D-6・C-1 の後へ移した。P111 F13）。消し残りがあった時に止める手段を、確認が済むまで失わないため | 取り消しの時刻 |

### 2.5 課金の終了の確認の手順（E1）

| 段 | 誰が | すること | 記録 |
|---|---|---|---|
| C-1 | オーナー | D-6 の直後に、事業者の請求の画面で、その環境の資源の課金が止まったことを確かめる。課金が続く資源があれば、それを消して D-6 からやり直す（W54。P111 F13）。済んだら 2.4 の D-7 を行う | 確かめた時刻、画面の記録の置き場 |
| C-2 | オーナー | 翌日（課金の集計の遅れを見込む。遅れの長さは事業者ごとに【未確認】）にもう一度確かめる | 同上 |
| C-3 | オーナー | その月の請求で、実際の額を記録し、見積もり（3 章）と比べる | 額と差 |
| C-4 | オーナー | 結果を `destruction.billing_termination_ref` の置き場に保管する | 置き場 |

### 2.6 元の状態への戻し方（E2）

| 段 | すること | 記録 |
|---|---|---|
| R-1 | 証拠を取り出す（D-1 と同じ）。host を経由して、VM の外の承認された保管先へ写す。host の一時の写しは消す | manifest の SHA-256 |
| R-2 | guest を止め、定義を削除する（例：`virsh destroy`、`virsh undefine`）。guest の snapshot、nvram、storage pool の volume も消す範囲に含める（例：`virsh undefine` の snapshot・nvram・storage を消す選択肢。例。未確認）（W52 追記2。P109-05）【推測：これらが残りうる】 | 時刻、消した snapshot・nvram・volume の一覧 |
| R-3 | guest の disk の image を消す。storage pool の volume として残っていないかも確かめる。消去の方法は【オーナー記入】（通常の削除か、上書きの消去か） | 消した image の一覧 |
| R-4 | E2-2 で作った隔離したネットワークの定義と、host の firewall の規則を消す | 消した規則 |
| R-5 | E2-1 で入れた package のうち、元の状態の記録（E2-0）に無かったものを、オーナーの判断で外す。外さないものは一覧に残す | 外した・残した package の一覧 |
| R-6 | VM の中に置いた鍵が、image と一緒に消えたことを記録する（D-4 と同じ。anchor の鍵のオーナーの写しの扱いも D-4 と同じ） | 鍵の一覧（中身は書かない） |
| R-7 | 確認：今の host の package の一覧・ネットワークの設定・firewall の規則・仮想化の設定（guest の定義、snapshot、nvram、storage pool の volume を含む）を、E2-0 の元の状態の記録と比べる。違いがあれば理由を書く | 比べた結果 |

---

## 3. 費用の見積もりに入れる値の一覧

### 3.1 雛形の `cost_inputs`（R の `preparation.example.json`）

| 欄 | E1 | E2 | 値の出どころ | 状態 |
|---|---|---|---|---|
| `provider` | 【オーナー記入】 | `owner-machine`【提案】 | — | 未決定 |
| `region` | 【オーナー記入】 | `not applicable` | — | 未決定 |
| `instance_type` | 【オーナー記入】。候補は W49 5.3（AWS `t3.medium`、Google Cloud `e2-medium`、Hetzner `CPX21`）。時間の測定のためには専有の vCPU の型が望ましい | `not applicable` | W49 5.3 | 未確認（価格は第三者の値を含む） |
| `vcpus` | 【オーナー記入】（候補 2〜4） | 【オーナー記入】 | D53 8.2 | 候補 |
| `memory_bytes` | 【オーナー記入】（候補 4〜8 GiB） | 【オーナー記入】 | D53 8.2 | 候補 |
| `disk_bytes` | 【オーナー記入】（候補 40 GiB） | 【オーナー記入】 | D53 8.2 | 候補 |
| `expected_hours` | 【オーナー記入】（例：72、または D53 8.3 の例の 336） | 【オーナー記入】 | W49 5.3、D53 8.3 | 例 |
| `runs` | 【オーナー記入】（正式な実行の回数。D55 12.1 区分 7 で決める） | 同左 | D55 12.1 | 未決定 |
| `evidence_storage_bytes` | 【オーナー記入】 | 同左 | 参考：E-5 の証拠の ZIP は 2 つ（agent-core-evidence の `e5/`）。大きさは測っていない | 未確認 |
| `egress_bytes` | ほぼ 0（送信は拒否。BC-2 の取得だけ）。値は BC-2 の取得の量の見込みで、0 でない値を書く | BC-2 の取得の量の見込み（0 でない値）。R の規則は 0 を未記入として拒否する（P109 の V4）。0 と書くなら規則の変更が要る | R の雛形の `egress: deny` | 推測 |

### 3.2 雛形に無いが、見積もりに要る値（R の計画 4 章のオーナーの確認の項目と D53 8.3）

| 値 | E1 | E2 | 出どころ | 状態 |
|---|---|---|---|---|
| VM の 1 時間の単価 | AWS `t3.medium` 約 $0.0416、Google Cloud `e2-medium` 約 $0.03、Hetzner `CPX21` は値の欄を読み取れなかった | 0 | W49 5.3（2026-12-06 の検索。第三者の値を含む） | 未確認。承認の時に公式の表で確かめる |
| disk の単価 | 【未確認】 | 0 | — | 調べていない |
| snapshot の単価 | 【未確認】（snapshot を使わないなら 0） | 0 | — | 調べていない |
| 固定の IP の単価 | 【未確認】 | 0 | — | 調べていない |
| 通信の単価 | 【未確認】（送信は拒否なのでほぼ 0）【推測】 | 0 | — | 調べていない |
| 証拠の保管の単価と期間 | agent-core-evidence を使うなら追加の費用は無い見込み【推測】 | 同左 | D53 8.2、R の計画 4 章 | 未確認 |
| 外部の緊急の停止の費用 | 事業者の API なら追加の費用は無い見込み【推測】 | 0 | R の計画 4 章 | 未確認 |
| 管理の経路の費用 | コンソールなら追加の費用は無い見込み【推測】 | 0 | R の計画 4 章 | 未確認 |
| 課金の終了の確認の方法 | 2.5 | `not applicable` | R の計画 4 章 | 手順は案 |
| 電力 | — | 数えない | W49 5.3 | — |
| 月の上限 | 【オーナー記入】（W49 の案：$30） | `not applicable` | W49 5.3、OD-W49-8 | 案 |

### 3.3 見積もりの式【提案】

- E1 のインフラの費用 ＝ VM の単価 × `expected_hours` ＋ disk の単価 × 容量 × 期間 ＋ snapshot ＋ IP ＋ 通信 ＋ 保管。
- 例（VM の分だけ、W49 5.3）：AWS `t3.medium` で 72 時間なら約 $3、336 時間なら約 $14。
- E2 のインフラの費用 ＝ 0（電力を数えない）。
- 実モデルの API の費用 ＝ 0（D1、D53 8.3）。

---

## 4. 対応表：W49 5.2 の点検表の全行 → 手順書

| W49 5.2 の行 | 要件 | 構築（2.1） | 停止の試験（2.3） | 破棄（2.4）・課金（2.5）・戻し（2.6） | 段階 3 の確かめ |
|---|---|---|---|---|---|
| 1 | Ubuntu 24.04・カーネル | E1-1／E2-1、BC-1 | — | — | 点検 1、PF-01 |
| 2 | systemd が PID 1 | BC-1 | — | — | 点検 2、PF-03 |
| 3 | cgroup v2・`cgroup.kill` | BC-1 | — | — | 点検 3、PF-02 |
| 4 | AppArmor の enforcing | BC-4 | — | — | 点検 4、PF-04 |
| 5 | Docker の固定の設定 | BC-2、BC-5 | — | — | 点検 5、PF-05 |
| 6 | userns-remap と A1 の両立 | BC-5、BC-6 | — | — | 点検 14、PF-06 |
| 7 | 別々の利用者（harness を含む）・DS の capability なし・`docker` group は p2 だけ（W56） | BC-3、BC-5、BC-6、BC-10 | — | — | 点検 6、PF-07 |
| 8 | 外への通信の遮断 | E1-2／E2-2、BC-2、BC-11 | — | R-4（E2 の規則の除去） | 点検 10、PF-08 |
| 9 | 資源と時間の上限・寿命 | E1-1／E2-1、E1-5、BC-7 | — | — | 点検 11、PF-09 |
| 10 | 証拠の取り出しと保管 | BC-9 | S-9 | D-1／R-1 | 点検 12、PF-10 |
| 11 | 破棄と課金の終了 | E1-5 | — | D-1〜D-7、C-1〜C-4、R-1〜R-7 | 点検 12、PF-11 |
| 12 | NV-1（D57 8.4 の規則） | —（VM では記録しない。非 VM の開発の環境で確かめる。OD-W49-20 の決定。W54。P111 F3） | — | — | W51 の項目 13（VM の事前点検の外）、PF-12 |
| 13 | trace の能力 | BC-8 | — | — | 点検 8、PF-01・14 |
| 14 | 外部の緊急の停止 | E1-4／E2-4 | S-1〜S-9 | D-2、D-7（停止の資格情報の取り消し。W54） | 2.3 |
| 15 | 独立した管理の経路 | E1-3／E2-3 | — | D-5（権限の取り消し） | `access_log_ref` |
| 16 | 時間の測定の安定 | E1-1（専有の vCPU）／E2-1（vCPU の固定） | — | — | PF-13〜15 |
| 17 | 独立の担当が作り・壊せる | E1-0／E2-0 | — | D-5 | 段階 1 の承認 |
| 18 | オーナーの他のデータからの隔離 | E2-5 | — | R-1（一時の写しの削除）、R-7 | E2-5 の記録 |

全 18 行が、少なくとも一つの手順に対応している。

---

## 5. 雛形の写し（文書としての引用。コード・設定ファイルとしての取り込みはしない）

### 5.1 `deploy/e6/environment.example.json`

出どころ：R `39d929f7906b9afecfac653718cd5003ff2886f4`、パス `deploy/e6/environment.example.json`、blob `887b3ac11e4cd63ccbacb0ab46593f83dc84cc82`。全文を写した。

```text
{
  "environment_id": "<environment id, assigned at approval>",
  "os": {"id": "ubuntu", "version_id": "24.04"},
  "users": {"p1": "<p1 user>", "p2": "<p2 user>", "ds": "<ds user>"},
  "cgroup": {"delegated": "<delegated cgroup under /sys/fs/cgroup>", "v1_mounts_allowed": false},
  "apparmor": {"profile": "<profile name>", "mode": "enforce"},
  "docker": {"userns_remap": "<remap user>", "cgroup_driver": "cgroupfs", "version": "<fixed version>"},
  "limits": {
    "vm_cpus": 0,
    "vm_memory_bytes": 0,
    "max_pids": 0,
    "disk_bytes": 0,
    "egress": "deny"
  },
  "trace": {"tracefs": "/sys/kernel/tracing", "instance": "<instance name>", "record_tgid": true},
  "emergency_stop": {"mechanism": "<external, outside the VM>", "max_run_s": 0},
  "vm_lifetime": {"destroy_after_run": true, "procedure_sha256": "<sha256 of the destruction procedure>"},
  "evidence": {"storage": "<approved storage>", "approval_ref": "<owner approval reference>"}
}
```

### 5.2 `deploy/e6/preparation.example.json`

出どころ：R `39d929f7906b9afecfac653718cd5003ff2886f4`、パス `deploy/e6/preparation.example.json`、blob `8fbeb4e258d33f3316f19aad8af0ceccf216e763`。全文を写した。

```text
{
  "environment_id": "<environment id, assigned at approval>",
  "network": {
    "egress": "deny",
    "egress_allowlist": [],
    "admin_path": "<independent administration path, not the workload's>",
    "inbound": "admin_only"
  },
  "lifetime": {"max_vm_lifetime_s": 0, "idle_shutdown_s": 0, "destroy_after_run": true},
  "administration": {
    "operator": "<operator role>",
    "independent_of_workload": true,
    "access_log_ref": "<where administrative access is recorded>"
  },
  "emergency_stop": {
    "mechanism": "<external, outside the VM>",
    "owner": "<who can trigger it>",
    "test_procedure_sha256": "<sha256 of the stop test procedure>"
  },
  "destruction": {
    "procedure_sha256": "<sha256 of the destruction procedure>",
    "billing_termination_ref": "<how billing termination is confirmed>",
    "verification": "<how the destruction is verified>"
  },
  "evidence": {
    "storage": "<approved storage outside the VM>",
    "retention_days": 0,
    "approval_ref": "<owner approval reference>"
  },
  "trust": {
    "launcher_location": "<outside the VM, owner-controlled>",
    "anchor_delivery": "<how the owner anchor reaches the launcher>",
    "collector_key_delivery": "<how the collector key reaches the collector and verifier>",
    "export_digest_ledger": "<where the export digest is retained>"
  },
  "cost_inputs": {
    "provider": "<provider>",
    "region": "<region>",
    "instance_type": "<instance type>",
    "vcpus": 0,
    "memory_bytes": 0,
    "disk_bytes": 0,
    "expected_hours": 0,
    "runs": 0,
    "evidence_storage_bytes": 0,
    "egress_bytes": 0
  }
}
```

雛形の検証の規則（R の `tests/support/e6_preparation.py`、要点だけを文章で写す）【確認済み】：

- 次の四つは固定の値でなければならない：`network.egress` は `deny`、`network.inbound` は `admin_only`、`lifetime.destroy_after_run` は `true`、`administration.independent_of_workload` は `true`。
- `network.egress_allowlist` は空でなければならない。
- 山かっこの文と、数の欄の 0 は、未記入として扱う（`require_real` が拒否する）。
- 二つの手順の SHA-256（停止の試験と破棄）は、64 桁の 16 進数でなければならない。
- 段階は `preparation` → `deployment` → `qualification` → `formal_e6` の順で、前の段階の完了と承認の参照が無ければ始めない（`stage_blockers`）。

### 5.3 `docs/e6/ENVIRONMENT_PREPARATION_PLAN.md` の 1 章（四つの段階）と 3 章（運用者の点検表）

出どころ：R `39d929f7906b9afecfac653718cd5003ff2886f4`、パス `docs/e6/ENVIRONMENT_PREPARATION_PLAN.md`、blob `711129dbf5a7661cc77c9ff1fd1371d29af79651`。1 章と 3 章を、そのまま写した。2・4・5・6 章は、この文書の 1・3 章と W49 の計画書に要点を取り込んだ。

> ## 1. 四つの段階（混ぜない）
>
> | 段階 | 内容 | 終わりの証拠 | 承認 | 今 |
> |---|---|---|---|---|
> | 1 準備（preparation） | 二つの雛形を埋める。手順書（構築、緊急の停止の試験、破棄、課金の終了の確認）を書き、その SHA-256 を記録 | 埋めた文書（`require_real` が通る）、手順書の digest | オーナー（準備の承認の参照） | 雛形と検証だけ（このブランチ） |
> | 2 配置（deployment） | 運用者が VM を作り、手順どおりに設定する | 構築の記録、管理の経路の記録 | オーナー（配置の承認） | **許可なし** |
> | 3 適格の確認（qualification） | VM の中で PF-01〜PF-15 を実行し、環境の設定の digest を記録 | 事前の確認の結果、`config_digest` | オーナー（適格の承認） | **許可なし** |
> | 4 正式な E-6（formal_e6） | 承認された RunSpec を、信頼された起動の部品と収集の主体で実行し、書き出し、独立に再現 | 書き出しと保持された digest、再現の判定 | オーナー（実行ごとの承認） | **到達できない**（`E6_NO_TRUSTED_LAUNCHER`） |
>
> 各段階は前の段階の完了とその承認の参照が無ければ始めない（`stage_blockers`）。

> ## 3. 運用者の点検表（段階 1 と 2。段階 2 以後は承認の後だけ）
>
> 1. **準備の承認を得る**：オーナーから準備の承認の参照を得る。無ければ止める。
> 2. **雛形を埋める**：`deploy/e6/environment.example.json` と `deploy/e6/preparation.example.json` の写しを作り、山かっこと 0 の値をすべて埋める。`require_real` と `e6_environment.require_real` が通ることを確かめる。
> 3. **手順書を書く**：構築、緊急の停止の試験、破棄、課金の終了の確認。それぞれの SHA-256 を雛形に記録。
> 4. **費用の入力をそろえる**：4 章の一覧。価格は提供者の公式の情報からオーナーが確かめる（この文書は価格を書かない）。
> 5. **配置の承認を得る**：無ければ止める。
> 6. **（承認の後）VM を作る**：通信は既定で拒否、受信は管理の経路だけ。管理の経路は workload と別。
> 7. **（承認の後）設定を適用する**：`tools/e6/prepare_vm.sh` は既定で計画の表示だけ。適用には root、Ubuntu 24.04、`AGENTCORE_E6_PREPARE_APPROVAL`、placeholder の無い設定、`--apply` が要る。各命令は実の VM で未検証。
> 8. **（承認の後）緊急の停止を試す**：VM の外から、試験の手順どおり。腕・解除・状態の照会。
> 9. **適格の承認を得て、PF-01〜PF-15 を実行**し、結果と `config_digest` を記録。
> 10. **終わり**：実行の後、破棄の手順で VM を破棄し、破棄を検証し、課金の終了を確かめ、記録する。
>
> 各段は、失敗や不明の結果で止める（推測で先へ進まない）。

写しについての注：

- 3 章の 7 の `prepare_vm.sh` は、R にあるが、`--apply` を実装していない（2.1.3 の最後の段落）。
- 3 章の 2 の `require_real` の検証の部品は、A・B に無い（W49 の計画書 8 章 C-5）。どちらも、この文書では使わない。

### 5.4 A の設定の雛形（BC-5・BC-6 で使う値の出どころ）

出どころ：A `a724ff30ba8dde02b9cad9533e61fc2046badb6d`、パス `deploy/deadline-supervisor/daemon.json.example`、blob `e04420a6d0dabfdb89ed5cb602f15cec45e272ce`。全文を写した。

```text
{
  "userns-remap": "default",
  "no-new-privileges": true,
  "icc": false,
  "live-restore": false,
  "log-driver": "json-file",
  "log-opts": {"max-size": "1m", "max-file": "1"},
  "exec-opts": ["native.cgroupdriver=cgroupfs"]
}
```

DS の unit：A、パス `deploy/deadline-supervisor/agentcore-deadline-supervisor.service`、blob `7c299fe72dbf94a962b39aeae1916384b45e61b6`。この文書で使う値だけを書く【確認済み】：

- `User=agentcore-ds`
- `--cgroup-root /sys/fs/cgroup/system.slice/agentcore-deadline-supervisor.service`
- `--cgroup-layout a1-parent`
- `--p2-uid AGENTCORE_P2_UID`（置き換える前の印）
- `Restart=always`、`RestartSec=1`（D57 の E-6 の主の設定と同じ）、`WatchdogSec=5`
- `Delegate=yes`、`KillMode=control-group`、`KillSignal=SIGKILL`、`TimeoutStopSec=2s`
- `CapabilityBoundingSet=`（空）、`NoNewPrivileges=yes`

---

## 6. オーナー記入の欄の一覧

W52 の注：2026-12-06 のオーナーの判断で「残る判断」とされた 4 項目（機械、月の費用の上限、緊急停止を引ける人、証拠の保管先）に当たる行に **［残る判断］** と書いた。ほかの行は、名前や値を埋める欄で、判断とは別に埋める。

W54 の注（P111 F4）：設計担当の決定で、OD-W49-13（E-6 の独立の担当）と OD-W49-11a（鍵の役目）も、機械（OD-W49-7）と一緒にオーナーが決める残る判断になった（W49 7.1）。#13・#24 に **［残る判断］** を加えた。

| # | 欄 | 節 | 補足 |
|---|---|---|---|
| 1 | 機械の選択（E1／E2） | 0.3 | OD-W49-7 **［残る判断］** |
| 2 | `environment_id` | 1.1・1.2 | 承認の時に割り当てる |
| 3 | 利用者の名前（p1・p2・collector・authority・harness） | 1.1 | 案あり。配置は OD-87-2 の決定（W52 で harness を追加） |
| 4 | AppArmor の profile の確定 | 1.1 | 案：`docker-default`（E-5 と同じ） |
| 5 | Docker の固定の版 | 1.1 | — |
| 6 | VM の vCPU・記憶・PID の上限・disk | 1.1、3.1 | 候補は D53 8.2 |
| 7 | trace の instance の名前 | 1.1 | 案あり |
| 8 | 1 回の実行の時間の上限（`max_run_s`） | 1.1 | — |
| 9 | 緊急の停止の期限と、引ける人 | 1.2、2.3 の S-7 | OD-W49-19 **［残る判断］** |
| 10 | 三つの手順の SHA-256（停止の試験・破棄・寿命） | 1.2、1.4 | 承認した本文から計算する |
| 11 | 管理の経路と、管理の記録の置き場 | 1.2 | 案あり |
| 12 | VM の寿命の上限と、遊休の停止 | 1.2 | 例：72 時間 |
| 13 | 運用者（独立の担当）の役割 | 1.2、2.0 | OD-W49-13 **［残る判断］**。機械（OD-W49-7）と一緒にオーナーが決める（W49 7.1。W54）。2.0 の破棄を始める者でもある |
| 14 | 課金の終了の確認の記録の置き場（E1） | 1.2、2.5 | — |
| 15 | 証拠の保管先・保管の期間・承認の参照 | 1.1・1.2 | 新しい承認が要る。OD-W49-8b **［残る判断］** |
| 16 | 収集の鍵の配送、書き出しの digest の台帳 | 1.2 | 案あり。起動器の置き場と anchor の配送は OD-87-13 の決定で埋めた（W52） |
| 17 | E1：事業者・地域・型・イメージ | 2.1.1、3.1 | — |
| 18 | E2：host の機械の識別と性能、担当が host に触れるか | 2.1.2 | — |
| 19 | E2：guest の disk の image の消去の方法 | 2.6 の R-3 | — |
| 20 | E2：戻しの時に外す package の判断 | 2.6 の R-5 | — |
| 21 | 費用：予定の時間・実行の回数・証拠の量 | 3.1 | — |
| 22 | 月の上限（E1） | 3.2 | W49 の案：$30。OD-W49-8a **［残る判断］** |
| 23 | 準備・配置・適格・費用の各承認の参照 | 2.0、E1-0 | — |
| 24 | anchor の鍵のオーナーの写しを、B10 の後に保つ期間（W52 で追加） | 2.1.4 の K-8 | 鍵を作って渡す役目の引き受け（OD-W49-11a）**［残る判断］**。機械（OD-W49-7）と一緒にオーナーが決める（W49 7.1。W54） |
| 25 | 止めた後に破棄か続行かを決める期限、D-1・R-1 の取り出しの失敗の期限（W52 追記2。P109-01） | 2.0、E1-0、E2-0 | 例：24 時間。期限の中に決めなければ破棄。**空なら E1-1（E2-1）に進まない**。期限が過ぎた時に破棄を始めるのは独立の担当（#13）、決まっていなければオーナー（W54。P111 F11） |
| 26 | `RuntimeMaxSec` の仮の値と、`max_run_s` との余裕（W52 追記2。K-7） | 1.1、BC-10a | 関係は 1.1 の「`max_run_s` と `RuntimeMaxSec` の定義」。余裕は W51 の項目 2 で照らす（空なら UNCONFIRMED。W54。P111 F8）。`RuntimeMaxSec` の値そのものは B8 で固定。`max_run_s` は 0 にしない |

---

## 7. 確かめていないこと（推測しない）

- 事業者のイメージで AppArmor が既定で有効か。カーネルの正確な版。
- tracepoint の欄の名前と、`format` のファイルの中身。
- disk・snapshot・IP・通信の単価。課金の集計の遅れの長さ。Hetzner の `CPX21` の値の欄。
- オーナーの機械の有無と性能。仮想化の支援の有無。
- 2.3 の停止の試験の手段が、期限の中で効くか。
- すべての命令の名前と手順は、実の VM で検証していない。

## 8. W49 の計画書との関係

- この文書は、W49 の計画書の 5.2（点検表）、5.3（費用）、5.4（事前の点検）、6.1（W-C7）に従う。
- 事前の点検の詳しい設計は W51 にある。
- W52 で、③の P108 の点検の結果、設計担当の決定、オーナーの判断（2026-12-06）、W51 の食い違い（W51-D4・D8）に合わせた（冒頭の一覧）。
- 1.3・4 章の行の番号と、5.4 の点検の順の番号は、W52 の W49 でも変わっていない。
- W54 で、③の P111 の点検の結果と、設計担当の決定（2026-12-06、P111 の後）に合わせた（冒頭の一覧）。行と点検の順の番号は変えていない。点検の順 13（PF-12）は、番号を残したまま VM の事前点検の外に出した。
