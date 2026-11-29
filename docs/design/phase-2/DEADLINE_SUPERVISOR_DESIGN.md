# Deadline Supervisor（S-R01 の最終設計案。実装しない）

> 文書の状態：**DRAFT**（設計案。D20 で A1 の製品のコード・型・接続口・試験・設定のテンプレートを実装した（11章）。新しい OS の権限は追加していない）　作成：2026-11-28　承認：D19（案 B の基本の方針の受入、最終設計への補強）
> 名前：**Deadline Supervisor**（DS）。Phase 3A の P3 Gateway と重ならないように、「P3」は使わない。
> 実装には別の承認が要る。要るものは、新しい OS の利用者、systemd の単位、cgroup の委任、Docker の設定の変更。

## 1. 目的と、保証の範囲

**目的：** P1 と P2 が両方止まっても、また中のコードが PID 1 の監督を止めても、登録された期限（＋猶予＋DS の周期）の内に、その Sandbox のすべてのプロセスを止める。

**保証しないこと：**
- ホスト、カーネル、systemd の障害。
- root による変更。
- 電源の断。
- cgroup の仕組みそのものの欠陥。

主張しない。

## 2. 権限の境界（最小権限）

| 方式 | 内容 | 権限 | 判定 |
|---|---|---|---|
| **A1（推奨）：委任された cgroup の部分木** | Docker の `--cgroup-parent` で、すべての Sandbox を専用の親（例：`agentcore-sandbox.slice`）の下に置く。systemd の委任（`Delegate=`）で、その部分木だけを DS の利用者（`agentcore-ds`、root でない）に渡す。止めるのは `cgroup.kill`（cgroup v2、カーネル 5.14 以上）への書き込み | シグナルの権限（CAP_KILL）なし。root でない。書けるのは委任された部分木の cgroup のファイルだけ | **推奨。実現の可否は未確認**（下の 2.1） |
| A2（A1 が使えない場合の予備） | DS を uid 0 で動かし、systemd で権限をすべて外す。具体的には `CapabilityBoundingSet=`（空）、`NoNewPrivileges=yes`、`ProtectSystem=strict`、`ReadWritePaths=` を委任の部分木と DS の記録だけにする | 能力なしの uid 0。書けるのは、root が所有する、上の部分木の cgroup のファイルだけ | A1 より広い。オーナーの判断を要する |
| 採らない | CAP_KILL を持つ利用者で、PID にシグナルを送る | userns-remap の uid のどのプロセスにも送れる（広すぎる）。PID の再利用の競合もある | 不採用 |
| 採らない | Docker API での停止 | Docker のソケットの権限（実質 root）が要る | 不採用（P2 だけが持つ） |

DS が持たないもの：
- Docker のソケット。
- P1 の Journal と台帳。
- 鍵の一部。DS 自身の MAC の鍵だけは持つ。
- 承認、Permit、費用の確定、再実行の経路。

この分離は、import の契約と OS の利用者で保つ。

### 2.1 cgroup v2 での実現の可否（確認していない項目）

| 項目 | 状態 |
|---|---|
| `cgroup.kill`（v2、5.14 以上） | カーネルの文書の仕様。**この環境は cgroup v1、cgroupfs の driver で、systemd は PID 1 ではない。確かめられない** |
| systemd の `Delegate=` を、Docker が作る scope の親の slice に適用できるか | **未確認**。版に依る。できなければ、DS の service が所有する部分木を作り、dockerd の `--cgroup-parent` にその部分木を指す方式を確かめる |
| userns-remap のコンテナの cgroup が、委任の部分木の下に入るか | **未確認** |
| `cgroup.events` の `populated 0` で、全プロセスの停止を確かめられるか | 仕様上は可。**未確認** |

確認は E-6（SG-1 の環境）で行う。確かめられなければ A2 か、信頼しないコードを実行しない。

## 3. 対象の識別と、登録の寿命

**登録の内容：** (receipt_id, attempt_id, container_id, cgroup のパス, boot_id, 受け付けた CLOCK_BOOTTIME, deadline_ms, grace_ms, P2 の instance)

- cgroup のパスは、container_id と親から決まる（例：`<親>/docker-<id>.scope`）。

**状態の流れ：**

```
REGISTERED → ATTACHED（cgroup が現れた）
  → (期限) KILLING → KILLED（populated 0 を確かめた）
  | (P2 の回収) RELEASED
  | NOT_STARTED（期限に cgroup がなかった）
  | KILL_UNCONFIRMED
```

- **登録は開始の前。** P2 は、DS の受付の確認（MAC 付き、記録を同期した後）を受けてから、コンテナを start する。
- **終わり：** KILLED、RELEASED、NOT_STARTED。
  - RELEASED：P2 が回収を報告し、DS が cgroup がないことを確かめた。
  - 記録は残し、消さない（保存の期間はオーナーが決める）。
- 登録できるのは委任の部分木の直下の、`agentcore-` で始まる1つのパスの要素だけ（`/`、`..`、ほかの名前は型で拒否）。

### 3.1 操作の対象の範囲（D20 で整合を取った）

| 状態 | 触れてよい対象 | 理由 |
|---|---|---|
| 通常（OK、UNCONFIRMED_STOP） | **登録された対象だけ**。登録されていない cgroup には、部分木の下にあっても何もしない | 未登録の対象への操作の禁止 |
| FAIL_SAFE（記録を信頼できない） | 委任の部分木の**直下**の、Sandbox の名前（`agentcore-...`）の cgroup **すべて**。部分木の外と、ほかの名前には触れない | 記録がないので、どれが登録済みかを確かめられない。部分木は Agent Core の Sandbox だけを置く専用の場所（設定の時に確かめる、E-6）なので、そのすべてを、使い捨ての Sandbox として止める。未登録の対象の禁止の、ただ1つの例外として、範囲をこれに限る |

### 3.2 開始の窓と、状態の不一致（D20）

- 期限は**登録の時点**から数える。開始が遅れても、期限は延びない。
- 開始の確認（`confirm_start`）は、登録から `start_window_ms`（10 秒）以内だけ。過ぎたら `EXPIRED_BEFORE_START` で拒否し、NOT_RUNNING にする。期限を過ぎていても同じ。
- 開始の前に対象がすでに存在すれば、`STATE_MISMATCH` で拒否する（登録の時と、確認の時の両方）。
- 確認なしに対象が現れた場合（REGISTERED のまま cgroup がある）：不一致として**直ちに止める**。登録された対象なので、範囲の内。

## 4. 開始の前の確認と、新しい実行の拒否の条件

P2 の `prepare` と `start` は、次のどれかなら**開始の前に拒否**する（`DEADLINE_UNAVAILABLE`、P1 の側では実行されていない）。
1. DS の生存の応答がない。古い、MAC が合わない、別の DS の実行（instance）である場合も含む。
2. DS が登録を同期して記録したという確認がない。
3. DS が FAIL_SAFE か、KILL_UNCONFIRMED を1件でも持っている。
4. boot の時計か boot ID が読めない（S-R02 のまま）。
5. 委任の部分木が見つからない、または cgroup v2 でない。
6. systemd の管理の下にない（7章）。

P1 の側の確認（S-R03 の admission。D19 で省略できない）は、これに加えて残す。

## 5. 異常終了の扱い

| 地点 | 扱い |
|---|---|
| P2 が登録の前に止まる | 開始されない |
| P2 が登録の後、start の前に止まる | 期限に cgroup がなければ NOT_STARTED。P2 は再起動の後に、作ったコンテナを回収する |
| P2 が start の直後に止まる | DS が期限で止める（P2 に頼らない） |
| P1 と P2 の両方が止まる | 同上 |
| 中のコードが PID 1 の監督を止める | 同上。cgroup の全体を止める |
| DS が止まる | systemd の `Restart=always`。止まっている間、新しい開始は4章で拒否される。再起動の後、記録から期限を戻す。boot ID が違う、または期限を過ぎていれば、直ちに止める |
| DS の記録の破損 | 起動の時に MAC、連鎖、解析、末尾の行の切れのどれかが失敗した場合：**FAIL_SAFE**（範囲は 3.1）。オーナーが確かめて記録を戻すまで、登録を拒否する |
| 停止を確かめられない | 書き込みが失敗した、または一定の時間の後も populated が 1 の場合：KILL_UNCONFIRMED として記録し、警告する。新しい開始は拒否する。P1 の側は OUTCOME_UNKNOWN と保留のまま（Phase 1 の規則）。DS は周期ごとに止め直す |

## 6. 記録

DS の利用者だけが読み書きできるディレクトリ（0700）に置く。中身は、追記だけで MAC とハッシュの連鎖を持つ記録（B1A の実行の記録と同じ方式。head のファイル、fsync、ディレクトリの fsync）。

## 7. systemd が使えない環境

- `Restart=`、`WatchdogSec=`、委任が保証されない。そのため **DS は使えないものとして扱い、信頼しないコードの Sandbox は開始しない**（4章の6）。
- 手動で起動する DS は、保証の根拠にしない。
- 開発の環境（この環境）では、DS なしで、固定の診断のプログラムだけを扱う（D17 のまま）。

## 8. 受入の条件（実装の前に固定する案）

1. P1 と P2 を SIGKILL しても、期限＋猶予＋DS の周期の内に、cgroup の populated が 0 になる。
   - 中のコードが PID 1 の監督を止めた場合を含む。
   - fork を繰り返すプロセスの場合を含む。
2. DS を SIGKILL すると、新しい開始は拒否される。再起動の後、期限を過ぎたものは止まる。
3. 壁時計を戻しても、期限は延びない。boot ID の違い、記録の破損では、直ちに止める（FAIL_SAFE）。
4. DS は、委任の部分木の外と、登録されていない cgroup には触れない。Journal、台帳、Docker のソケットに届かない（OS の権限の試験）。
5. 停止を確かめられない場合は、KILL_UNCONFIRMED になり、新しい開始が拒否される。P1 の側は OUTCOME_UNKNOWN と保留のまま。
6. systemd の管理の下にない、または cgroup v2 でない場合、開始は拒否される。

## 9. Phase 3A への引き継ぎ

- DS の記録と、P1 の停止の状態（Phase 3A の停止のファイルと署名）を、独立の証人に結び付ける。
- 外部の通信の Gateway（P3 Gateway）とは別のプロセスのまま。権限の境界を混ぜない。
- 複数のホスト、遠隔の停止は、Phase 4 以後。

## 10. 必要な承認（実装の前）

1. 新しい OS の利用者 `agentcore-ds`。
2. systemd の単位：DS の service と、Sandbox の slice（委任）。
3. dockerd の `--cgroup-parent` の設定。
4. cgroup v2 の環境（E-6）。
5. A1 が確かめられない場合の、A2 の採否。

## 11. D20 の実装（環境に依存しない部分と、Fake による契約の試験）

| 部品 | 場所 |
|---|---|
| 型（登録、状態、拒否の理由、健康の状態） | `src/agent_core/types/supervisor.py` |
| 規則（登録、開始の確認、開始の報告、回収、期限の強制、停止の要求と確認の区別、再起動の後の期限、FAIL_SAFE） | `src/agent_core_supervisor/supervisor.py` |
| 記録（追記だけ、ハッシュの連鎖、HMAC、行ごとの fsync、0600） | `src/agent_core_supervisor/record.py` |
| cgroup v2 の接続口（`cgroup.kill`、`cgroup.events`、名前と種類の検査、cgroup2 の mount の検査） | `src/agent_core_supervisor/cgroups.py` |
| IPC（P2 の OS 利用者だけ、方向ごとの MAC）、クライアント | `src/agent_core_supervisor/server.py`、`client.py`、`ipc.py` |
| サービス（systemd の下で、cgroup v2 のときだけ動く。ほかは終了の状態 2 で拒否） | `src/agent_core_supervisor/__main__.py` |
| P2 の統合 | `Broker(supervisor=...)` は既定の値なし。開始の前に「健康の確認 → 登録 → 開始の確認」を行い、拒否はどれも `DEADLINE_UNAVAILABLE`（実行されていない）。開始の後は報告し、回収の後は解放する |
| 設定のテンプレート | `deploy/deadline-supervisor/`（適用していない） |
| import の契約 | DS は runtime、adapters、safety、cost、identity、tool、P2、CLI を import しない。P1 は DS を import しない |

**開発の環境の扱い：**
- この環境には cgroup v2 と systemd がないので、DS は動かない（サービスは拒否する）。
- Docker のコンテナを DS の対象にするには、cgroup のパスがコンテナの ID で決まる。そのため、作成と開始を分けて、作成と開始の間で登録する必要がある。これは未実装で、E-5 の前の作業とする。
- そのため Docker の試験だけは、明示の `diagnostics_without_supervisor`（D17 の固定の診断のプログラムだけ）で動かす。これは正式な経路ではなく、SG-1 でも使わない。
- DS なしの Broker は、この指定がなければ、すべての開始を拒否する。

**試験：** `tests/unit/test_sr01_deadline_supervisor.py`（22 件）。8章の6項目を、Fake で契約として確かめた。**試験の成功は、安全の条件を満たしたことではない**（E-6 で確かめるまで未達成）。

## 12. D21 の修正（DS-01〜DS-05）

| # | 対応 | 試験（`test_sr01_deadline_supervisor.py`） |
|---|---|---|
| DS-01 記録の欠損 | 初期化は明示の `init`（`Supervisor.initialize`）だけ。`open` は何も作らない。<br>次の場合は FAIL_SAFE にする。委任の部分木の Sandbox を止め、すべてを拒否する。<br>- 記録の消失<br>- 空のファイルへの置き換え（genesis なし）<br>- 完全な行の末尾の欠損（head が後の行を名指す）<br>- head の消失<br>- 内容の変更<br>- 別の本物の記録への差し替え（`record_id`） | 6つの損傷、初期化は1回だけ |
| DS-02 耐久性と排他 | Broker の実行の記録と同じ方式にした。<br>- 独立の head（MAC、原子的な置き換え、ディレクトリの fsync）<br>- 読む前の `flock`<br>- 通常のファイル、リンクでない、所有者、0600 の検査<br>- 部分的な書き込み・fsync の失敗は「壊れた」扱い<br>- 確認されなかった途中の行は切って報告<br>- head が1行遅れなら進める<br><br>**書き込みの失敗の後も、すでに持つ期限は記憶から強制し続ける**（新しい作業だけ拒否）。保存の領域の全体の一貫した巻き戻しや root の改ざんは見つけられない（主張しない） | 排他、権限、リンク、write・fsync・部分的な書き込みの失敗の後も期限を強制、途中の行、head の遅れ |
| DS-03 開始と期限の競合 | 開始していないことを証明できないものは、監視から外さない。<br>- 窓や期限を過ぎて未確認のものは `EXPIRED_UNSEEN` として監視を続ける。<br>- 回収された（RELEASED）もの、止めた（KILLED）ものも監視する。<br>- 許されない所にプロセスが現れたら、直ちに止める（確認のない開始、遅れた開始、止めた後、回収の後） | 登録の後の確認のない開始、窓を過ぎた開始の拒否と遅れた開始、確認の後の遅れた開始（3つの時点）、開始の報告の消失、再起動の後の EXPIRED_UNSEEN、回収の後の再出現、登録の失敗のときの作ったコンテナの破棄 |
| DS-04 Docker との接続 | コンテナの作成と開始を分けた（`create`、`start_created`、`discard`、`pid_of`）。作成の後に、Receipt のラベルを確かめる。P2 はコンテナの ID（64 桁の16進）で登録する。DS は ID と配置から cgroup の名前を導く。<br>開始の後、**init プロセスの cgroup（/proc、カーネルの値）が登録した cgroup と同じか**を確かめる。<br>- 別の cgroup にいる：NOT_A_MEMBER。P2 が直ちに止め、結果は不明として扱う<br>- すでに終わっている：監視を続ける<br><br>名前の文字列だけでは信頼しない。DS は Docker API を持たない | 所属の確認、所属しないコンテナの P2 による停止、同じコンテナの二重の登録。`test_ds04_docker_identity.py`（sandbox）：作成と開始、ラベル、`/proc/<pid>/cgroup` がコンテナの ID を含む（この環境は cgroup v1） |
| DS-05 systemd との接続 | 5.1 のとおり。実環境でしか確かめられないものは E-5 の対象 | — |

### 12.1 DS-05：systemd と cgroup の委任の確認の結果（未解決の設計の問題を含む）

1. **`Delegate=yes` が与えるもの。** systemd がその unit の cgroup の部分木を unit の利用者に渡すだけである。**別の slice の所有権や書き込みの権限は得られない。** テンプレートの `agentcore-sandbox.slice` を DS の service の外に置く形は、A1 を満たさない（直した）。
2. **Docker が作る cgroup の所有者は root。** dockerd が作るコンテナの cgroup は root が所有する。そのため、委任の部分木の中であっても、DS の利用者はその `cgroup.kill` を書けない見込みが高い。**今の実装の「委任の根の直下のコンテナの cgroup に `cgroup.kill` を書く」配置は、A1 では満たせない可能性が高い。**
3. **案（E-5 で確かめる）：** DS が、登録ごとに**自分の所有の親の cgroup**（委任の部分木の中）を作る。P2 はコンテナの作成のときに `HostConfig.CgroupParent` でそこを指す。
   - Docker は、その下にコンテナの cgroup を作る（cgroupfs の driver）。
   - DS は、自分が所有する親の `cgroup.kill` を書く。cgroup.kill は部分木の全体を止める。
   - 必要なら、DS が親の `cgroup.subtree_control` で、memory と pids の制御を有効にする。
   - 順序は次のとおり。DS の予約（親を作る）→ 作成 → 登録（ID）→ 確認 → 開始。

   **実装していない**（この環境で確かめられないため）。E-5 で、案の成立と systemd の挙動（委任の部分木の中で別の root のプロセスが cgroup を作ること）を確かめてから実装する。
4. **Watchdog と再起動。** `Type=notify`、`WatchdogSec=5`、`Restart=always`。DS は 1 秒ごとに `WATCHDOG=1` を送る。止まれば systemd が再起動し、再起動の後は記録から期限を戻す。**この環境では動かせない**（E-5）。
5. **IPC の権限。** ソケットの置き場所は `RuntimeDirectory`（0750）。ソケットは 0660。P2 の利用者が届くには、群（`agentcore-ipc`）に入れるか、ソケットの群を設定する必要がある。テンプレートはまだ群を決めていない（E-5 の前に決める）。SO_PEERCRED で P2 の uid を確かめる。
6. **systemd がない環境。** サービスは動かない（終了の状態 2）。P2 は DS なしでは開始しない。

## 13. D24：A1 の正式な製品の実装（E5-R02、E5-R03）

> 状態：**実装と、この環境での契約の試験**（Fake の cgroup、一時の directory の cgroup の file、この host の Docker）。cgroup v2 と systemd の委任の下での動作は、次の E-5 で確かめる（未実行）。

### 13.1 構成

| 部品 | 内容 |
|---|---|
| DS | root でない `agentcore-ds`。能力なし、`NoNewPrivileges`。Docker のソケット、Journal、台帳、承認、Permit、再実行の経路を持たない（import の試験と OS の利用者の試験） |
| 委任 | systemd の `Delegate=yes` で、DS の unit 自身の cgroup。DS は起動の時に `supervisor/` の葉に移り、制御器（cpu、memory、pids）を有効にし、`sandboxes/` を根にする（`prepare_a1_subtree`）。`--cgroup-root` が自分の cgroup でなければ起動しない |
| 登録ごとの親 | `reserve(receipt)`：`r-<Receipt の hash の 32 桁>` を作り（DS が所有）、記録に durable に書き、`HostConfig.CgroupParent` のための path を返す。1つの Receipt に1つの親（`DUPLICATE`） |
| Docker | cgroupfs の driver。P2 は返された path で `CgroupParent` を指定してコンテナを作る。作成の後に読み返して比べ、違えば消して開始しない |
| 登録 | 予約があり、親が空（子なし、プロセスなし、DS の所有）でなければ拒否 |
| 開始の確認 | 同上（開始の前に監督の責任が成立している） |
| 所属 | `started(pid)`：プロセスが `<親>/<container id>`（またはその下）にあること。mountinfo の root の欄から求める（E5-R02）。求められなければ所属しない（False）。pidfd で pid を固定し、読む間の再利用を見つける |
| 期限 | 親の `cgroup.kill`（停止の要求、KILL_REQUESTED、`kill_at_ms`）と、親の `populated 0`（停止の確認、KILLED、`closed_at_ms`）を分ける。確かめられなければ KILL_UNCONFIRMED、新しい作業は拒否 |
| 範囲 | 予約と登録の親だけを触る。FAIL_SAFE の時は根の直下の `r-*` などの対象の名前だけ |
| 回収 | release の後と、使われなかった予約（開始の窓の後）の親を消す。中の Docker の空の子も消す。失敗は `cleanup_pending` に数え、毎 tick やり直す。予約の中にプロセスが現れれば殺す |
| 費用の保留 | 変えていない。開始の後の不明は P1 で OUTCOME_UNKNOWN と保留（既存） |

### 13.2 DS の異常終了と再起動の保証の範囲

| 事象 | 扱い | 確かめたところ |
|---|---|---|
| DS の SIGKILL | `KillMode=control-group` により、systemd が unit の cgroup の中の残りのプロセスを止める。委任の親の下のコンテナも含む（**見込み**）。委任の部分木が消されるかは未確認 | **E-5 で確かめる**（未実行） |
| 停止の間の新しい作業 | P2 から DS に届かないので、予約も登録もできず、開始しない（DS なしでは開始しない：D20） | E-5（run 46166454491）で成功 |
| 再起動の後の記録 | 記録から予約と登録を戻す。**記録が戻ることは、対象と期限が戻ることを意味しない**：毎 tick、実際の cgroup（存在、所有者、プロセス）を見て判断する | 契約の試験（`test_a_restart_restores_the_record_but_trusts_only_what_the_cgroups_show`） |
| 親が消えていた | プロセスがないものとして扱う。期限の前の ATTACHED はそのまま、期限の後は EXPIRED_UNSEEN（監視を続ける） | 同上 |
| 遅れて完了した Docker の開始（DS-03） | 親が root に作り直されていれば、DS は止められないので KILL_UNCONFIRMED とし、新しい作業を拒否する。親が DS のものなら、許されない所のプロセスとして止める（DS-03 のまま） | 同上（Fake）。実環境は E-5 |
| 別の boot | 直ちに止める（既存） | 既存の試験 |

**保証しないこと：** DS の停止の間（`RestartSec`）のコンテナの実行（systemd が止める見込みだが、E-5 で確かめるまで主張しない）。記録と head の一貫した巻き戻し、root による変更。

### 13.3 P-5 の残りの項目と DS の受入の条件の対応

| P-5 の項目 | 内容 | 対応する DS の受入の条件（8章） | 確かめる試験 |
|---|---|---|---|
| 3 | 上限を過ぎた処理が、猶予の後に必ず止まる（SIGTERM の無視を含む） | 1（P1・P2 の停止の後の停止）、6（停止を確かめられない場合） | e5：`test_supervised_docker_the_supervisor_stops_a_container_after_p2_is_gone`（SIGTERM を無視するプログラム）。契約：`test_with_p1_and_p2_gone_...`（stubborn） |
| 8 | P1 を SIGKILL しても、コンテナの側で止まる | 1 | e5：同上（P1 も P2 も動いていない状態） |
| H | P1 を SIGKILL した後も期限で止まる | 1、3（時計） | e5：同上 |
| A | P2 の外からの期限の停止が P1 の監視なしで働く | 1、2（DS の SIGKILL と再起動） | e5：同上と `test_ds_service_*` |

独立の停止の判定（e5）は、4つを区別する：自然な終了（DS の記録に KILL_REQUESTED がなく、終了の code 0）、コンテナの中の時間切れ（DS の記録に KILL_REQUESTED がない、`timeout` の後の時刻）、P2 の停止（P2 はいない：probe は開始の後に終わる）、**DS の独立の停止**（DS の記録に、その Receipt の KILL_REQUESTED（`kill_at_ms`）と KILLED（`closed_at_ms`）があり、コンテナの実行の時間がコンテナの中の時間切れより短い）。最後にコンテナが止まっていることだけでは合格にしない。

## 14. D31：予約の段階の停止の管理（D30-01 の修正）

> 状態：**DRAFT**（実装と開発の環境の試験だけ。修正の後の E-5 は未実行。Codex による再審査の対象）

| 規則 | 内容 |
|---|---|
| 停止の要求 | 予約の親（登録の前）にプロセスがある、または populated を読めない場合、`cgroup.kill` を書き、`reserve_state` の KILL_REQUESTED（`kill_at_ms`、`written`）を記録する。**書けたことは停止の確認ではない** |
| 停止の確認 | 読み取りに成功し、プロセスがないことが分かった時だけ KILLED（`closed_at_ms`） |
| 停止の未確認 | 要求から `confirm_ms`（2 000、変えない）を過ぎても、プロセスが残る、読めない、または boot が変わった場合は KILL_UNCONFIRMED（`unconfirmed_at_ms`）。health は UNCONFIRMED_STOP。新しい reserve・register・confirm_start は拒否。`status.unconfirmed` に数える |
| 未確認の解消の条件 | **読み取りに成功し、その親にプロセスがないと分かった時だけ**（KILLED）。再起動、エラーが消えたこと、cgroup の名前の変化では解消しない。要求の時刻は動かさない（期限の再設定・延長なし） |
| 記録 | `reserve_state` の事象を永続の記録に書く。再起動で復元する。古い記録（この事象がない）はそのまま復元できる。未知の予約への事象など、再生できない記録は信頼しない（FAIL_SAFE） |
| 再起動の直後 | 開く時に、復元した対象と予約の状態を読む（読むだけ）。すべて読めて、許されない所にプロセスがない時だけ、すぐに新しい作業を受ける。そうでなければ、すべての読み取りが成功した監視の周期が完了するまで受けない（UNAVAILABLE） |
| 記録の書き込みの失敗 | 新しい作業を拒否する（FAIL_SAFE）。すでに持つ予約と期限の監視は記憶から続ける |
| 停止の後の扱い | プロセスがあった親は登録しない（STATE_MISMATCH）。監視は続け（再び現れれば新しい要求）、開始の窓の後に空なら取り除く（`unreserve`） |
| 空の親の削除の失敗 | 片付けの待ち（`cleanup_pending`）だけ。停止の未確認ではない（health は OK のまま） |

回帰の試験：`tests/unit/test_d30_01_reservation_kill.py`（14 件）。既存の契約の試験（`test_sr01_deadline_supervisor.py`、`test_e5_r03_a1_parent.py`）は変えずに成功。

### 14.1 D32：停止の確認の期間の受付（D30-01 の残る条件）

> 状態：**DRAFT**（実装と開発の環境の試験だけ。修正の後の E-5 は未実行）

| 項目 | D31（変更の前） | D32（変更の後） |
|---|---|---|
| 予約の親の KILL_REQUESTED（kill の失敗、kill は書けたがプロセスが残る、populated を読めない） | health OK。新しい作業を受け付けた（`confirm_ms` の 2 000 ms の間） | health UNCONFIRMED_STOP。最初の周期から、新しい reserve・register・confirm_start を拒否 |
| 登録済みの対象の KILL_REQUESTED（期限の停止の要求の後、確認の前） | health OK | 同じく UNCONFIRMED_STOP で拒否（整合） |
| KILL_UNCONFIRMED | UNCONFIRMED_STOP で拒否 | 変えない（状態の区別を保つ。`status.unconfirmed` は KILL_UNCONFIRMED だけを数える） |
| `confirm_ms`（2 000 ms） | 停止の確認の期限。その間は受付も許していた | 停止の確認の期限だけ。受付の猶予ではない |
| 拒否の解除 | KILL_UNCONFIRMED の解消（確認）の時 | 停止の確認（KILLED：読み取りに成功し、プロセスがない）の時だけ。再起動や正常な周期だけでは解除しない |
| 空の親の削除待ち | `cleanup_pending`、受付は続ける | 変えない |

変更の理由：停止の要求の後、確認の前の 2 000 ms の間に新しい作業を受けると、停止できていないプロセスがある間に新しい実行が始まりうる（D32 のオーナーの判定）。

期待値を変えた既存の試験：`test_d30_01_reservation_kill.py::test_1_a_kill_that_cannot_be_written_becomes_unconfirmed`。最初の周期の後の health を、OK から UNCONFIRMED_STOP に変えた（D32 で承認）。ほかの既存の試験は変えずに成功した。回帰の試験は `tests/unit/test_d32_stop_window.py`（7 件）。

## 15. D34：異常終了の時の停止の保証（D33-R01）

> 状態：**DRAFT**（設定の変更と静的な試験だけ。実際の systemd の環境の動きは未確認。E-5 で確かめる）

| 項目 | D33 まで | D34 |
|---|---|---|
| `KillMode` | `control-group` | 変えない |
| `KillSignal` | 既定（SIGTERM） | **`SIGKILL`** |
| `TimeoutStopSec` | 既定（多くの環境で 90 秒） | **`2s`**（DS の停止の確認の時間 `confirm_ms` の 2 000 ms と同じ） |
| `SendSIGKILL`、`FinalKillSignal` | 既定（yes、SIGKILL） | 変えない（明示の設定なし） |

**想定される動き（systemd の文書の既定の動きからの推定。実環境は未確認）：**

- **主プロセスの異常終了：** systemd は unit を止める段階で、cgroup に残るすべてのプロセス（委任の親の下のコンテナを含む）に、直ちに SIGKILL を送ります。cgroup が空になれば、`RestartSec` の後に再起動します。
  - 空にならない場合（止められないプロセス）は、最大 2 秒で FinalKillSignal を送ります。さらに最大 2 秒の後に止めることを諦め、再起動します。
  - 再起動した DS は、残るものに復元した期限を適用します。止めたことを確かめられなければ KILL_UNCONFIRMED にし、確認までは新しい作業を拒否します（D32）。
- **unit 全体への明示の停止の要求（`systemctl kill --kill-whom=all`）：** 変わりません（要求された信号が送られる）。
- **通常の停止（`systemctl stop`）と再起動：** DS とコンテナは、SIGTERM の代わりに SIGKILL で止まります。DS には SIGTERM の処理がないため、以前から終了の処理はありませんでした。省かれる処理はありません。実行中のコンテナは、停止の時に直ちに止まります（監督のないコンテナを残さない）。
- **Watchdog：** 主プロセスへの信号（`WatchdogSignal`、既定は SIGABRT）は変わりません。その後の残るプロセスの停止は SIGKILL です。`TimeoutAbortSec` の既定は `TimeoutStopSec` なので、2 秒で打ち切ります。
- **永続の記録：** 書き込みの途中の SIGKILL でも、確認済みの行は失われません。途中の行は開く時に切り、頭の 1 行の遅れは進めます（DS-01・02。D34 で、実際の SIGKILL の試験を加えた）。開けない記録は FAIL_SAFE のままです。
- **委任の領域の外：** `KillMode=control-group` は、この unit の cgroup の中だけが対象です。Docker の daemon と containerd-shim は別の cgroup にあり、対象になりません。

**D33 の判定との関係（矛盾の可能性。判定は変えていない）：**

- systemd は、主プロセスの終了の後の最初の停止の信号を、ログに残さないことがあります。版により、`KillSignal` で送る最初の停止を「記録する価値のある停止」としない場合があるためです。
- その場合、journal に「Killing process … with signal SIGKILL」が出ず、試験 A の停止の原因は unknown になり、失敗します。
- 実環境で確かめるまで判定は変えません。D34 の報告書（`docs/reviews/D34_D33_R01_FIX.md`）に、根拠と修正の案を示しました。

## 16. D36：停止の主体の証拠（D35-R01、E-5 の試験だけ）

> 状態：**DRAFT**（試験の側の観測。製品の Supervisor と設定は変えていない。runner での利用の可否は未確認）

D35 の試験 A では、systemd が最初の停止を journal に記録しないため、停止の主体が unknown でした。D36 では、E-5 の試験のプロセス（runner の中の root）がカーネルの `signal_generate` の tracepoint を、専用の tracefs のインスタンスで短く観測します。対象はコンテナの init と DS の主プロセスです。この観測から、そのコンテナの init への SIGKILL の送り手を、停止の主体の証拠に加えます（`tests/support/e5_signal_trace.py`）。

- DS には新しい権限を与えません。観測は試験の側だけです。
- 送り手とするのは SI_USER・SI_TKILL の信号の current のタスクだけです。カーネルが生成した信号は送り手を名指ししません。
- PID の同一性（開始の時刻、再利用なし）、終了の 1 回の観測、取りこぼし 0、送り手が 1 つであることを要します。満たさなければ unknown です。
- D33 の 14 の条件と、停止の主体の証明の要求は変えていません。

### 16.1 D37：証拠の信頼性

> 状態：**DRAFT**

- **取りこぼし：** 完全性が示された時だけ 0 件とします。条件は、trace の見出しの件数が 1 つあり、オンラインのすべての CPU の `stats` に損失の 4 つの指標と `entries` があり、件数が互いに、また事象の数と一致することです。欠けや矛盾があれば unusable です。
- **送り手：** 実際の識別（TID・comm）で比べ、同じ種類でも別の送り手なら矛盾とします。
- **最初の SIGKILL：** `res` 0 の SIGKILL だけから決めます。ALREADY_PENDING や IGNORED では決めません。
- **TID の再利用：**
  - 古い DS の TID は、終了と再利用を観測します。
  - 新しい DS のスレッドは、開始の時刻が信号より前で、異常終了より後であることを求めます。
- **他の証拠との対応：**
  - trace を Receipt・コンテナ・PID・cgroup に結び付けます。
  - 試験 A の systemd の送信は、古い主プロセスの終了の後であることを求めます。
  - 新しい DS の送信は、その記録（KILL_REQUESTED・KILLED）と照合します。
- **後処理：** 専用のインスタンスの後処理を、すべての経路で行います。残ったインスタンスは、正常な完了としません。

## 17. D39-R02：消えた cgroup は停止した cgroup ではない（D40）

> 状態：**DRAFT**（合成の試験で確認。実環境は未確認）

- **カーネルの条件：** cgroup v2 は rename(2) を許さず、rmdir はタスクか生きている子があれば EBUSY です。パスの消失からは「消える時点で空だった」ことしか言えず、プロセスが終わったのか外へ移されたのかは分かりません。
- **1 回の読み取り（`observe`）：** `absent`・`empty`・`populated`・`unreadable` の 4 つです。記録した識別（inode）と比べて、`replaced` と `foreign` を区別します。識別は予約の時（A1）か開始の報告の時に記録します。
- **停止、または ATTACHED の対象の終了を確認できる証拠：** 次の 3 つだけです。
  1. 同じ cgroup の `empty` の読み取り。
  2. 記録したすべてのプロセスの終了。開始の報告の init と、停止の要求中に見えたプロセス（`members`）です。
  3. 新しい boot。
- **証拠がない場合：** KILL_UNCONFIRMED とし、受付を拒否します。再起動の後も維持し、記録と予約は残します。`replaced` の cgroup は削除しません。`release()` も、終了が示されなければ拒否します。
- **CONFIRMED（開始が報告されていない）：** 従来の規則のままです。遅れた開始は `foreign` として検出されます。
- **限界：**
  - 周期（1 秒）の間に生まれて外へ移されたプロセスは、記録に残りません（root かこの利用者の権限が要る）。
  - CONFIRMED のまま親が消えた場合の、外への移動は区別できません。

## 18. D41：確認した対象への操作、開始の不明、記録していないプロセス

> 状態：**DRAFT**（合成の試験で確認。実環境は未確認）

### 18.1 確認した対象と操作する対象の結び付け

- **`cgroup.kill`・削除・メンバーの一覧：** 対象のディレクトリを 1 回開き（リンクは辿らない）、その inode（A1 では所有者も）が記録した識別と同じことを確かめ、開いたディレクトリを通して行います（`kill_checked`、`remove_checked`、`members(ino)`）。
- **同じ名前で間に作られた別の cgroup：** 停止も削除も一覧の読み取りもしません。
- **識別がない場合：** 停止しません。古い記録で識別がなければ、同じ周期で観測した inode を使い、それもなければ停止しません。
- **削除の残る競合：** 子はディレクトリの記述子を通して削除します。親自体は、識別を再び確かめた直後に、root の中の名前で削除します。カーネルは空の cgroup しか削除せず、cgroup v2 は rename を許さないので、残る競合で消えうるのは、その間に root かこの利用者が作った**空の** cgroup だけです。
- **FAIL_SAFE（記録を信頼できない時）：** 委任の root 直下の sandbox の名前の cgroup をすべて名前で停止します。これは承認済みの範囲で、変えていません。信頼できる識別がないための、唯一の例外です。

### 18.2 開始が報告されていない CONFIRMED（A1）

| 状況 | 判定 |
|---|---|
| 親（同じ識別）があり、空である | 今は何も動いていない。見張りを続け、期限で EXPIRED_UNSEEN（「動いていない」の証明ではない） |
| 親があり、populated（開始の報告なしで動いている） | 期限までは許す。その時のプロセスを記録する（名前空間の init も）。期限の後は停止する |
| 同じ invocation の間に親が消えた・作り直された・所有者が違う | 動いたかどうか分からない：KILL_UNCONFIRMED（`start-unknown`）。受付を拒否し、再起動の後も維持する |
| 開始の報告の前に Supervisor が異常終了した（親は前の invocation が記録し、この invocation は一度も見ていない） | systemd の unit の停止の証拠で終了とする（18.4） |

開始の報告がないことだけでは、「動いていない」とも「停止した」ともしません。systemd の方式の配置では、scope は開始の後にしか存在しないので、従来の規則のままです（製品は A1）。

### 18.3 記録したプロセスと、すべてのプロセス

- **記録したプロセスの終了がすべての終了を示すのは、** その中に PID の名前空間の init がある時だけです。init は、開始の報告か、一覧の中の `NSpid` の最後が 1 であることで分かります。カーネルは init の終了とともに、その名前空間のプロセスをすべて終わらせます（`kernel/pid_namespace.c` の `zap_pid_ns_processes`、mainline で確認）。記録していない子も含みます。
- **init のない一覧：** その一覧のプロセスの終了しか示しません。証拠になりません。
- **一覧の部分的な失敗：** 記録しません。
- **一度見たプロセスが後で見つからない場合：** 開始の時刻が同じプロセスが残っていれば、生きたまま外へ移されたとみなします（終了ではない）。

### 18.4 脅威のモデルとの関係（変えていない）

1. **強制されている前提（A1、P2 の検査）：** コンテナは、非特権、全 capability の削除、`CgroupnsMode` private、`PidMode` なし（自分の PID の名前空間）で動きます。そのため、委任の木の `cgroup.procs` に書けず、プロセスを移せません。
2. **信頼されている前提（強制されていない）：** root（systemd、Docker）とこの利用者は、sandbox のプロセスを外へ移しません。この Supervisor が `cgroup.procs` に書くのは、自分を leaf に移す時だけです。
3. **カーネル：** 空でない cgroup は削除できず、rename もできません。

この 3 つの下では、空の読み取りも、パスの消失も、「中のプロセスが終わった」ことを示します。ただし D39・D40 の判断により、パスの消失だけでは確認としません。確認とするのは次の 5 つの場合だけです。

1. 同じ識別の空の読み取り。
2. init を含む記録したプロセスの終了。
3. 新しい boot。
4. systemd の unit の停止。条件は次の 4 つです。
   - 対象を記録したのが前の invocation である（`INVOCATION_ID`）。
   - この invocation が一度もその cgroup を見ていない。
   - それより前に消失を記録していない。
   - `KillMode=control-group` の停止が、委任の木を含む cgroup を全部止めてから systemd が削除した（D34、D38 で実環境で確認）。
5. 記録したプロセスのうち 1 つでも生きていれば、上のどれがあっても終了としません。
