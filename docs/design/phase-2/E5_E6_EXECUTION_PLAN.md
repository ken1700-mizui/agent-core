# E-5 の承認の案と、E-6（SG-1）の実行の条件

> 文書の状態：**DRAFT**（次回の承認の案。D20、D21 では実行も CI の設定の変更もしていない）　作成：2026-11-28　更新：2026-11-28（D21：4章）
> **E-5 は SG-1 ではない。** 開発者が、適合しうる環境での動作を確かめるだけである。SG-1 は E-6（開発者から独立した担当、適合する環境）で行う。

## 1. E-5：GitHub Actions の標準の runner での確認（承認の案）

### 1.1 確かめる条件（runner の上で、実行の始めに確かめる。満たさなければ不合格または未検証として記録する）

| # | 条件 | 確かめ方 | 満たさない場合 |
|---|---|---|---|
| 1 | cgroup v2 | `stat -fc %T /sys/fs/cgroup` が `cgroup2fs` | E-5 は未検証。DS の試験はしない |
| 2 | systemd が PID 1 | `ps -p 1 -o comm=` が `systemd` | 同上 |
| 3 | AppArmor か SELinux の強制のモード | `aa-status --enabled`、docker の SecurityOptions に `apparmor` | MAC の項目は未検証 |
| 4 | Docker | `docker info`。userns-remap を設定して再起動した後の SecurityOptions | Sandbox の試験は未検証 |
| 5 | 最小権限の方式（A1） | 次の4つ。<br>- DS の利用者（`agentcore-ds`、root でない、能力なし）<br>- `Delegate=yes` の service<br>- Docker の `cgroup-parent`<br>- DS の利用者が委任の部分木の外に書けないことの試験 | A1 は不合格。A2 には切り替えない |
| 6 | 別の OS 利用者 | `agentcore-p1`、`agentcore-p2`、`agentcore-ds`。それぞれの到達の試験（既存の `test_wp2_02_os_users` と DS の版） | 不合格 |
| 7 | ネットワークの隔離 | Sandbox の `network=none`。DS の `PrivateNetwork=yes`。コンテナから外へ届かない試験 | 不合格 |
| 8 | Deadline Supervisor の動作 | `DEADLINE_SUPERVISOR_DESIGN.md` の8章の6項目を、本物の cgroup v2 で。<br>- P1・P2 の SIGKILL の後の停止<br>- DS の SIGKILL と再起動<br>- 時計<br>- 範囲<br>- 記録の破損<br>- 停止を確かめられない場合 | 項目ごとに不合格か未検証 |

GitHub の runner の環境の事実（cgroup v2、systemd、AppArmor）は、**確かめていない**。E-5 の実行の結果として記録する。

### 1.2 承認をお願いしたいこと（次回）

| 項目 | 案 |
|---|---|
| 対象の SHA | この Batch の最後の HEAD（報告に書く）。承認の時に、オーナーが SHA を固定する |
| workflow の変更 | `.github/workflows/ci.yml` に、手動の実行（`workflow_dispatch`、入力は対象の SHA）だけの別のジョブ `sandbox-e5` を加える。次のことを行う。<br>- Action は SHA で固定し、`permissions: contents: read`、`persist-credentials: false` とする。<br>- 1.1 の確かめ。<br>- 利用者の作成、`daemon.json`、DS の単位（`deploy/deadline-supervisor` のテンプレートから）の設置と起動。<br>- イメージをダイジェストで取得。<br>- `pytest -m "sandbox or e5"` と自己診断。<br>- 結果は記録の成果物として残す。<br>既存のジョブは変えない |
| 新しい試験 | `e5` の印の試験（本物の cgroup v2 と systemd の DS）。この印は、条件を満たさない環境では実行されず、**未実行と表示**する（成功に数えない）。E-5 の承認の前に、別の作業として作る |
| Docker と DS の接続 | 作成と開始を分け、その間で登録する。Docker の cgroup のパスの決まり（`docker-<id>.scope`）を DS の対象の名前に対応させる。取り出しと、入力の束の展開。**D21 で実装と試験をした**（DS-04、S-R04。この環境の cgroup v1 の上で。cgroup v2 の上では E-5 で確かめる） |
| 費用 | 公開のリポジトリの標準の runner は $0（D7 の方式）。**リポジトリが公開か、無料の枠かは、実行の前に確かめる**（非公開なら分の枠の消費。追加の課金はしない設定を確かめる） |
| 実行の条件 | 手動で1回。秘密は使わない。結果は公開される |
| 位置づけ | 開発の確認。**SG-1 ではない** |

承認の文案：

> E-5 として、`ci.yml` への `sandbox-e5` の手動のジョブの追加と、SHA ____ での1回の実行を承認する。追加の課金がないことを実行の前に確かめる。

## 2. E-6（SG-1）の実行の条件

| 条件 | 内容 |
|---|---|
| 担当 | 開発者（Claude Code）でない者。オーナーが選ぶ |
| 環境 | 開発の環境から独立した Linux の VM。次の条件をすべて満たす。<br>- cgroup v2<br>- systemd が PID 1<br>- AppArmor か SELinux が強制のモード<br>- Docker（userns-remap、固定の版）<br>- ホストの側での外への通信の遮断<br>- 秘密、実データ、validation、holdout を置かない |
| 確認の一覧（開始の前に固定する。開発者は変えない） | 次の6つ。<br>- P-5 の 18 項目<br>- 自己診断の9項目<br>- 逃げ道の探索<br>- DS の受入の条件の6項目<br>- S-R04 の受入の条件<br>- E-5 で未検証だった項目 |
| 合格の基準 | すべての項目を満たす。結果を見た後に基準を変えない |
| 記録 | 担当がオーナーに直接返す |
| 前提（E-6 の前に満たす） | 次の5つ。<br>- Docker と DS の接続<br>- 取り出しと入力の展開の実装<br>- E-5 の結果の確認<br>- 審査の合格<br>- オーナーの承認 |

## 3. 試験の成功と、安全の条件の達成の区別（D20）

| 項目 | 今の試験の結果 | 安全の条件の判定 |
|---|---|---|
| P-5 の 18 項目 | 開発の環境の試験は成功（`WP2-04_P5.md`、S-R05） | **未達成**。P1 と P2 の両方が止まった時の時間の上限（3、8、H、A）は、DS を適合する環境で確かめるまで満たさない。項目 6 は同じ boot の中だけ。B は「止められる」ことの確認だけ。E の時間の上限は P2 が動いている間だけ |
| DS の受入の条件の6項目 | Fake の cgroup での契約の試験は成功（`test_sr01_deadline_supervisor.py`） | **未達成**。本物の cgroup v2、systemd、別の OS 利用者で確かめていない（E-5 で開発の確認、E-6 で SG-1） |

## 4. D21：E-5 の試験の区分と、workflow の変更の案（文書だけ）

> **CI の設定は変えていない。実行もしていない。** 以下は承認のための案である。

### 4.1 `e5` の試験の区分

| 項目 | 内容 |
|---|---|
| 印 | `e5`（`pyproject.toml`）。試験は `tests/unit/test_e5_conforming_host.py` |
| 実行の条件 | 次の5つを**すべて**満たす時だけ実行する（`tests/support/e5_env.py`）。<br>- `AGENTCORE_E5=1`（承認された E-5 の実行だけが設定する）<br>- cgroup v2（`cgroup2fs`）<br>- systemd が PID 1<br>- AppArmor か SELinux が強制のモード<br>- `docker` がある |
| 満たさない場合 | 試験は**選ばれず**、`E5_NOT_RUN: N e5 tests were not run (not a conforming host: <理由>)` と表示する。成功にも skip にも数えない |
| `-m e5` を指定しない場合 | 他の区分（sandbox、simulation）と同じく選ばれず、未実行と表示する |
| この環境の結果 | `E5_NOT_RUN: 16`。理由は4つ（`AGENTCORE_E5` がない、cgroup v1、systemd が PID 1 でない、MAC がない） |

**試験の一覧（16件）：**

| 試験 | 確かめること | 対応する条件（1.1） |
|---|---|---|
| `test_cgroup_v2_and_systemd` | cgroup2fs と systemd が PID 1 | 1、2 |
| `test_the_host_mac_is_enforcing` | ホストの MAC が強制のモード | 3（ホスト） |
| `test_the_container_is_confined_by_the_approved_profile` | **実際のコンテナのプロセス**の `/proc/<pid>/attr/current` が `docker-default (enforce)`（SELinux なら `container_t`）。「MAC が有効」とは別に確かめる | 3（コンテナ） |
| `test_the_fixed_profile_passes_all_nine_self_diagnosis_checks` | 固定のプロファイルの自己診断が9項目以上すべて真 | 4 |
| `test_the_network_is_isolated` | コンテナから外へ届かない（`diag.network` が `no-network`） | 7 |
| `test_p1_p2_and_the_supervisor_are_separate_users` | 3つの別の利用者、root でない、DS は docker の群になく、Docker のソケットに接続できない | 6 |
| `test_a1_the_supervisor_writes_only_inside_its_delegated_subtree` | DS の利用者が委任の部分木の中に子を作って `cgroup.kill` を書ける。外（根の `cgroup.subtree_control`）には書けない | 5 |
| `test_a_real_cgroup_kill_is_confirmed_by_populated_zero` | 本物の cgroup v2 の `CgroupV2`：所属の確認、`cgroup.kill`、`populated 0` での停止の確認 | 8 |
| `test_the_supervisor_service_restarts_and_keeps_refusing_while_down` | 設置した DS の単位を SIGKILL し、systemd が再起動する | 8 |
| `test_the_existing_checks_pass_on_this_host`（7件） | 既存の試験を、適合する環境でもう一度：P-5（2つ）、Docker（WP2-03）、OS 利用者（WP2-02）、S-R04 の Docker の入出力、DS-04、DS の契約の試験 | 4、6、8、S-R04 |

**この区分の限界（成功に数えないこと）：**
- E-5 で全部が成功しても、**SG-1 の合格ではない**（開発者が行う確認で、独立ではない）。
- `Fake` や `cgroup v1` での成功は、適合する環境での安全の根拠にしない（3章）。
- DS-05 の A1 の配置（`HostConfig.CgroupParent` で DS の部分木の下にコンテナを作る）は**未実装**である。`test_a1_...` は DS の利用者の書き込みの範囲だけを確かめる。コンテナを DS の部分木の下に置く配置は、E-5 の結果を見て別に承認を得てから実装する（`DEADLINE_SUPERVISOR_DESIGN.md` 12.1）。

### 4.2 workflow の変更の案（`.github/workflows/ci.yml` に別のジョブを加える）

既存のジョブ `checks` は変えない。新しいジョブは、手動の実行の入力 `e5_sha` があるときだけ動く。

```yaml
on:
  workflow_dispatch:
    inputs:
      e5_sha:
        description: "E-5 only: the owner-approved commit SHA (empty = do not run E-5)"
        required: false
        default: ""

jobs:
  # checks: unchanged
  sandbox-e5:
    if: ${{ inputs.e5_sha != '' }}
    runs-on: ubuntu-24.04
    timeout-minutes: 30
    permissions:
      contents: read
    env:
      AGENTCORE_E5: "1"
      AGENTCORE_E5_DS_ROOT: /sys/fs/cgroup/agentcore.slice/agentcore-ds.service/sandboxes
      AGENTCORE_E5_DS_UNIT: agentcore-deadline-supervisor.service
      AGENTCORE_E5_WORKDIR: /var/lib/agentcore-e5
      UV_VERSION: "0.11.32"
      UV_PYTHON_DOWNLOADS: never
    steps:
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6.1.0
        with:
          ref: ${{ inputs.e5_sha }}
          persist-credentials: false
      - uses: actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1 # v6.3.0
        with:
          python-version: "3.12"
      - name: Record the host (facts, not assumptions)
        run: |
          stat -fc %T /sys/fs/cgroup; ps -p 1 -o comm=; uname -r
          sudo aa-status --enabled && echo apparmor-enabled || echo apparmor-absent
          docker info --format '{{json .SecurityOptions}} {{.CgroupVersion}} {{.CgroupDriver}}'
      - name: Install uv and the locked dependencies
        run: |
          python -m pip install --require-hashes -r tools/ci/uv-requirements.txt
          uv sync --locked
      - name: Users, dockerd and the supervisor unit (from deploy/deadline-supervisor)
        run: sudo bash tools/e5/setup_host.sh   # to be written; see 4.3
      - name: E-5 tests
        run: |
          sudo -E env "PATH=$PATH" uv run --locked --offline python -m pytest -q \
            -m "e5 or sandbox" -p no:cacheprovider --junitxml=e5-results.xml
      - name: Keep the results
        if: always()
        uses: actions/upload-artifact@<SHA to be pinned at approval> # v4 or later
        with:
          name: e5-results
          path: e5-results.xml
```

### 4.3 案の中で、まだ決まっていないこと（承認の前に作る、または確かめる）

| 項目 | 状態 |
|---|---|
| `tools/e5/setup_host.sh`（利用者 `agentcore-p1`・`agentcore-p2`・`agentcore-ds` の作成、承認済みの `daemon.json` の設置と dockerd の再起動、DS の鍵の生成（runner の中だけ、記録に残さない）、DS の単位の設置と `init` と起動、`AGENTCORE_E5_DS_ROOT` の作成） | **未作成**。CI の変更と同じ承認で作る。OS の利用者と systemd の変更を含むので、runner の中だけで行う。この開発の環境では行わない |
| `actions/upload-artifact` の SHA | 未確認。承認の時に公式のリポジトリから読んで固定する |
| runner の事実（cgroup v2、systemd、AppArmor） | **確かめていない**。最初の手順で記録する。満たさなければ、e5 は `E5_NOT_RUN` になり、ジョブは失敗として報告する（成功に数えない） |
| A1 の配置（DS-05） | `Delegate=yes` は別の slice を渡さない。DS の service の部分木の下に `sandboxes` を作る案で `AGENTCORE_E5_DS_ROOT` を置いた。Docker の `CgroupParent` との組み合わせは未実装 |
| 試験を root で動かすこと | `setpriv` による利用者の切り替えと systemd の操作に root が要る。runner の中だけ。開発の環境では行わない |

### 4.4 対象の SHA、費用、条件

| 項目 | 案 |
|---|---|
| 対象の SHA | `________`（承認の時にオーナーが固定する。この Batch の最後の HEAD を候補として報告する） |
| 費用 | 公開のリポジトリの標準の runner なら $0（D7 の方式）。**リポジトリの公開・非公開と、追加の課金がない設定かは、実行の前に確かめる**。追加の課金が起こりうるなら実行しない |
| 回数 | 手動で1回。失敗しても、承認なしに再実行しない |
| 秘密 | 使わない。DS の鍵は runner の中で作って捨てる |
| データ | 合成のデータと、固定の診断のプログラムだけ。実データ、validation、holdout は使わない |
| 結果の扱い | 成功、失敗、`E5_NOT_RUN` をそのまま記録する。E-5 は開発の確認で、SG-1 ではない |

**要る承認（E-5 を実行するため）：**
1. `ci.yml` への `sandbox-e5` のジョブの追加（4.2 の案）。
2. `tools/e5/setup_host.sh` の作成（runner の中での OS の利用者、dockerd の設定、systemd の単位の変更を含む）。
3. `actions/upload-artifact` の追加（固定の SHA）。
4. 対象の SHA を固定した、1回の実行。
5. 追加の課金がないことの確認の結果。
