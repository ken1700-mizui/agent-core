# E-5 の承認の案と、E-6（SG-1）の実行の条件

> 文書の状態：**DRAFT**（次回の承認の案。D20、D21 では実行も CI の設定の変更もしていない）　作成：2026-11-28　更新：2026-11-28（D21：4章、D22：5章。CI の設定は D22 で変えた。**実行はしていない**）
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

### 2.1 正式な受入の判定の理由の一覧（D115 で追加。**DRAFT**）

D114 の判断 5（設計担当の決定）により、正式な受入（`e6_trust.formal_acceptance`）が返す理由の接頭辞を一覧にする。これまで一覧は無く、理由は各 D の文書に散らばっていた。

- 理由はどれも試験の支え（`tests/support/`）の中の判定の理由で、外部の契約（IPC の形、拒否の符号、記録の形式）ではない。
- 理由を変えるのは判定器の変更なので、この一覧の変更もオーナーの承認が要る（AGENTS.md 4 章 5）。

| 理由の接頭辞 | 判定 | いつ | 出どころ |
|---|---|---|---|
| `E6_ANCHOR_REFUSED` | `FAIL` | anchor が、合成の `OwnerAnchor`（旗が `True`）でも、起動器が発行してまだ閉じていない `LauncherAnchor` でもない。ほかの何よりも先に判定する | D114（T17-F4） |
| `E6_NO_TRUSTED_LAUNCHER` | `UNCONFIRMED` | anchor が合成。信頼された起動器が無い | D66-01・D67 |
| `E6_LAUNCHER_NOT_DEPLOYED` | `UNCONFIRMED` | 起動器の anchor だが、配置の分離（アカウント `agentcore-e6-authority`・`agentcore-e6-harness`。D116 で W50 1.1 の名前にそろえた）が一致しない | D114・D116 |
| `E6_NO_PERMIT` | （起動器の拒否） | 起動の許可が無い、型が違う、MAC が合わない。判定ではなく `LaunchRefusedError` の理由 | D114 |

C6 の最小の版（D115）の `E6_C6_*`（D116 で追加。D115 の判断：この一覧に加える）。C6 はまだ受入の経路につないでいない（W-C3 でつなぐ）。どれも `C6RefusedError` の理由で、pipeline の結果は拒否（`REJECTED`）になる。段の番号は `docs/reviews/D115_C6_MINIMAL.md` 2.1 の表のもの。

| 理由の接頭辞 | 段 | いつ |
|---|---|---|
| `E6_C6_LAUNCH` | 1 | anchor が生きている起動器の `LauncherAnchor` でない、または launch がその起動器の受け付けたものでない |
| `E6_C6_BUDGET` | 2・5・12・13 | 会計（C6-A の `Budget`）が承認しない（後始末の予約が無い、上限を超える） |
| `E6_C6_DEADLINE` | 2・5・9・12 | 期限を過ぎた |
| `E6_C6_SOURCE` | 3 | 源の directory の identity が目録と違う、源の claim が取れない、ロックが取れない・目録の lock と違う |
| `E6_C6_PROVENANCE` | 4・6・8 | 来歴が確かめられない。D116 から：起動器の操作の記録（L11）に、この launch の `p1_journal_head` の確定の行が無い・二つある・形が不正・記録の検証に失敗する、または C5 の head が確定の head と違う。ほかに DS の記録・journal の像が目録に無い、付属ファイルがある、WAL の像 |
| `E6_C6_ACQUIRE` | 5 | C2 `read_at` での取得の失敗 |
| `E6_C6_DIGEST` | 6 | 取得した bytes の SHA-256・大きさが目録と違う |
| `E6_C6_INVENTORY` | 7 | 目録と配置・directory の一覧が等しくない（欠け・余り） |
| `E6_C6_VERIFY` | 8 | C1・C4・C5 の照合の失敗、または実行した照合の集合が必要な集合と違う |
| `E6_C6_BUSY` | 10 | 並行の消費（門が取れない。待たない） |
| `E6_C6_CONSUMED` | 10 | 二度目の消費 |
| `E6_C6_NOT_ISSUED` | 10 | 発行されていない証拠の消費 |
| `E6_C6_EVIDENCE` | 10 | 証拠の同一性・bytes・digest・MAC の不一致、別の pipeline の証拠 |
| `E6_C6_USE` | 11 | 使用の関数の失敗 |
| `E6_C6_LEASE_ENDED` | 11・12 | 終わった lease での読み |
| `E6_C6_POST_DIGEST` | 12 | 使用の後の読み直しの digest の不一致、ロック・名前が保たれていない（検出の層） |
| `E6_C6_CLEANUP_INCOMPLETE` | 13 | 処分のどこかが確かめられない（claim は残す。やり直さない） |
| `E6_C6_ABANDONED` | 13 | 発行した証拠が消費されずに捨てられた |
| `E6_C6_STATE` | 全段 | 状態の表に無い遷移、二度目の照合、成功した段 12 の無い `ACCEPTED` |
| `E6_C6_ERROR` | 全段 | 段の中の想定しない例外（型と文を理由に入れる） |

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

## 5. D22：E-5 の準備の完了（CI の設定と、セットアップの台本。実行は別の承認）

> 4章の案を、D22 の承認のとおり実装した。**GitHub Actions は実行していない。** この開発の環境では、OS の利用者の追加、systemd の設定、cgroup の委任をしていない（`setup_host.sh` は GitHub が用意する使い捨ての runner の外では拒否する）。

### 5.1 DS-05：A1 の実現の可否を確かめる計画

配置は机上では決めない。E-5 の結果だけで判断する。本番の A1 の配置の変更は、その結果の後の承認とする（D22）。A2（root）には切り替えない。

| # | 確かめること | 試験（`test_e5_a1_feasibility.py`。DS の利用者で動く） |
|---|---|---|
| 1 | systemd の委任の実際の範囲：unit の cgroup と、その `cgroup.procs`、`cgroup.subtree_control`、`cgroup.threads` が DS の利用者のもので、親は違う | `test_a1_systemd_delegates_only_the_units_own_subtree` |
| 2 | root でなく、能力（CAP_KILL を含む）がなく、NoNewPrivs | `test_a1_the_probe_runs_without_root_or_capabilities` |
| 3 | DS の専用の部分木：自分を葉に移し、`sandboxes/r-<id>` を作り、制御器を有効にできる | `test_a1_the_supervisor_user_builds_its_own_subtree` |
| 4 | Docker の cgroup の driver と `CgroupParent`：コンテナの cgroup が DS の親の下にできる（`/proc/<pid>/cgroup` で確かめる） | `test_a1_docker_places_the_container_under_the_supervisor_subtree`、`test_host_docker_uses_cgroup_v2_and_the_configured_driver` |
| 5 | DS の利用者が、**自分が持つ親**の `cgroup.kill` でコンテナを止め、`populated 0` を確かめられる | `test_a1_the_supervisor_user_kills_the_container_through_its_parent` |
| 6 | 範囲の外を操作できない：unit の親、根の `subtree_control`、root が持つ見張りの cgroup（中のプロセスが生き残る） | `test_a1_the_supervisor_user_cannot_write_outside_its_subtree` |
| 7 | 他のプロセスを自分の部分木に移せない | `test_a1_the_supervisor_user_cannot_move_a_foreign_process_into_its_subtree` |
| 8 | （判断の材料）コンテナ自身の cgroup は root のもので、DS はその `cgroup.kill` を直接は書けない | `test_a1_records_the_container_cgroup_owner_and_its_direct_kill` |

確かめる手段：試験（root）は `systemd-run --uid=agentcore-ds -p Delegate=yes -p NoNewPrivileges=yes -p CapabilityBoundingSet=` で一時の service を作り、その中で `tests/support/e5_probe.py a1-hold` を動かす（DS の unit と同じ仕組み）。**root での cgroup の操作は、A1 の根拠に数えない**（`test_root_cgroup_*` は、核の機能が動くことの確認だけ）。

**仮説（E-5 で確かめる）：** Docker の driver を cgroupfs にし、`HostConfig.CgroupParent` で DS の部分木の下にコンテナを作らせ、DS は自分が作った親の `cgroup.kill` を書く。systemd の driver では `CgroupParent` は slice でなければならず、service の委任の部分木には置けない（Docker の仕様。**未検証**）。

**A1 の判定の基準（`tools/e5/check_results.py`）：**
- `FEASIBLE`：上の8つの試験がすべて成功。
- `NOT_FEASIBLE`：どれか1つでも失敗。失敗した試験の名前を記録する。
- `NOT_DETERMINED`：どれかが実行されなかった。
- **FEASIBLE でも、本番の配置の変更は別の承認の後。** FEASIBLE は「この仮説の配置が、この runner で成り立った」ことだけを意味する（SG-1 ではない）。

**Supervisor 付きの Docker の試験**（`test_supervised_docker_the_supervisor_stops_a_container_after_p2_is_gone`）は、**今の製品の配置**（DS はコンテナ自身の cgroup を止める。`--cgroup-layout cgroupfs`、根は `/sys/fs/cgroup/agentcore-sandboxes`）で、本物の DS と本物のコンテナを使う。DS-05 の見立てでは、DS はコンテナの cgroup（root のもの）に書けないので**失敗する見込み**。失敗なら「未達成」（`supervised_docker: NOT_ACHIEVED`）と報告する。開発のモード（Supervisor なし）の Docker の試験と混同しない。

### 5.2 E-5 の試験（31 件。`tools/e5/expected_e5_tests.txt` に固定）

| 種類 | 試験 | 件数 |
|---|---|---|
| ホストの事実 | `test_host_*`（cgroup v2 と systemd、MAC の強制、Docker の cgroup v2 と driver） | 3 |
| 本物のコンテナ（Supervisor なし） | `test_container_*`（実際のプロセスの MAC のプロファイル、自己診断の9項目、ネットワークなし） | 3 |
| OS の分離 | `test_os_*`（3つの利用者、DS の service に root・能力・Docker がない、P1 は Docker にも DS にも届かない） | 3 |
| root の cgroup の操作（A1 の根拠にしない） | `test_root_cgroup_kill_and_populated_work_on_this_kernel_not_a1_evidence` | 1 |
| DS の専用の利用者の操作（A1） | `test_e5_a1_feasibility.py` | 8 |
| DS の service の再起動（4つに分けた） | `test_ds_service_abnormal_exit_is_observed`（NRestarts と MainPID）、`..._refuses_new_work_while_down`、`..._starts_a_new_instance`（instance_id が変わる）、`..._restores_the_existing_deadlines`（同じ登録が DUPLICATE で拒否される） | 4 |
| 本物の Docker と DS の接続 | `test_supervised_docker_*` | 1 |
| 既存の試験の再実行（開発のモード、Supervisor なし） | `test_existing_dev_mode_and_contract_suites_pass_on_this_host`（8つの file） | 8 |

D21 の 16 件との対応：名前を確認内容に合わせて変え、分けた。D21 の `test_a_real_cgroup_kill_is_confirmed_by_populated_zero`（root で動いていた）は `test_root_cgroup_..._not_a1_evidence` になった。`test_a1_the_supervisor_writes_only_inside_its_delegated_subtree`（`setpriv` で、systemd の委任なし）は `test_e5_a1_feasibility.py` の8件に置き換えた。`test_the_supervisor_service_restarts_...`（active の表示だけ）は4件に分けた。D21 の e5 の試験は、試験の中のネットワークの遮断のために Docker のソケットに届かなかった（`conftest.py` を直した）。

### 5.3 runner の中で行う操作（`tools/e5/setup_host.sh`）

| 操作 | 内容 |
|---|---|
| 拒否の条件 | `GITHUB_ACTIONS=true`、`RUNNER_ENVIRONMENT=github-hosted`、root、checkout が承認の SHA と同じ、のどれかが違えば何もせず終了 |
| 事実の記録 | カーネル、cgroup の種類、PID 1、AppArmor、SELinux、systemd、Docker |
| OS の利用者 | `agentcore-p1`、`agentcore-p2`、`agentcore-ds`（system の利用者、login なし、home なし）。`agentcore-p2` だけ `docker` の群。`agentcore-p2` は DS のソケットのために `agentcore-ds` の群にも入る（DS-05 の5の決定。E-5 の選択） |
| コード | checkout と固定の `.venv` を `/opt/agent-core` に写し、root の所有、他の利用者は読みだけ。`.pth` で `src` を読む |
| Docker | `/etc/docker/daemon.json`：承認済みの E-1 の設定に、cgroupfs の driver と `cgroup-parent: /agentcore-sandboxes` を加える。再起動。固定のイメージをダイジェストで取得し、イメージの ID を確かめる |
| DS | 鍵を runner の中で作る（表示しない、記録に残さない。DS と P2 の写しは各利用者の 0600）。`deploy/deadline-supervisor` のテンプレートから unit を作る（P2 の uid、cgroup の根、`--cgroup-layout cgroupfs`、`RestartSec=3`）。記録を `init`。起動 |
| 試験 | root で `pytest -m e5`。DS と P2 の操作は `setpriv` で各利用者として行う |
| 結果 | JUnit、pytest の出力、`verdict.json`、ホストの事実、unit を、成果物（14日）に残す |

**要る OS の権限（runner の中だけ）：** root（sudo）。利用者と群の作成、`/etc/docker/daemon.json` の書き換えと Docker の再起動、`/etc/systemd/system` への unit の設置と起動、`systemd-run` による一時の service、`/sys/fs/cgroup` の下の cgroup の作成。**開発の環境では、どれも行わない。**

### 5.4 未検証の項目（実行の前に、または結果で確かめる）

1. GitHub の標準の runner（ubuntu-24.04）が cgroup v2、systemd、AppArmor の強制であること（最初の手順で記録する。満たさなければ全体が失敗）。
2. 分岐の ref への `workflow_dispatch` で、その ref の `ci.yml` の `inputs` が使えること。
3. `github.workflow_sha` が、分岐の先頭のコミットを指すこと。
4. Docker の cgroupfs の driver で、`CgroupParent` が service の委任の部分木の中に作られること。systemd が、委任の部分木の中の root の cgroup に手を出さないこと。
5. `cgroup.kill` が、DS が持つ親から、root が持つ子の cgroup のプロセスまで止めること。
6. setup-python の Python（hosted toolcache）を、他の利用者が実行できること。
7. 標準の runner の利用が、公開のリポジトリで無料であること（実行の直前に確かめる）。

### 5.5 失敗の時の停止の条件

- どの手順でも失敗すれば、その時点でジョブは止まる（`set -e`、手順ごとの検査）。成果物は残す。
- 承認の SHA、workflow の SHA、checkout のどれかが違えば、何もせずに止まる。
- `check_results.py` が成功と判定しなければ、ジョブは失敗で終わる。E5_NOT_RUN、skip、失敗、未実行は、どれも成功にしない。
- 失敗しても、承認なしに再実行しない。結果を報告して止まる。

## 6. D24：次の E-5 の準備（CI と製品のコードの修正。実行は別の承認）

> GitHub Actions は実行していない。前回の run `46166454491` の記録（success の誤った表示を含む）は `docs/reviews/E5_RUN_46166454491.md` のまま残す。

### 6.1 修正（E5-R01〜R06）

| # | 修正 | 試験 |
|---|---|---|
| E5-R01 | 判定の手順は `check_results.py` の終了の状態を変数に取り、最後に `exit "$rc"` で返す（`tee` への管をやめた）。pytest の終了の状態を file に記録し、判定に必須とした（欠け、2〜5、JUnit との矛盾は失敗）。JUnit の欠け、終了の状態の file の欠け、判定の台本の異常終了も失敗。失敗の時も証拠と成果物は残す（`if: always()`）。`checks` のジョブは変えていない | `test_e5_result_checker.py`（GitHub の既定の `bash -e` で、判定の手順の台本そのものを 0・1・2 の終了の状態で動かす試験を含む）、`test_ci_e5_definition.py` |
| E5-R02 | 所属の判定を mountinfo の root の欄から求める。確かめられなければ所属しない。pidfd で pid を固定 | `test_e5_r02_cgroup_membership.py`（16） |
| E5-R03 | A1 の正式な製品の実装（`DEADLINE_SUPERVISOR_DESIGN.md` の13章） | `test_e5_r03_a1_parent.py`（14）、`test_e5_r03_docker_parent.py`（3、sandbox） |
| E5-R04 | OS の利用者の試験の配置を `tests/support/os_layout.py` に1か所で定義。`os_world` は違いを名指して拒否。`setup_host.sh` が runner の中でだけ同じ配置を作る（`agentcore-ipc` の群は P1 と P2 だけ） | `test_e5_r04_os_layout.py` |
| E5-R05 | 信頼しないコードの許可は、9項目と、**実際のコンテナの閉じ込めの確認**（`verify_confinement`）の両方が要る。MAC が有効なだけでは許さない | `test_wp2_03_docker.py`（環境に依らない形に直した）、`test_e5_r04_os_layout.py`、e5 の `test_container_confinement_is_verified_...` |
| E5-R06 | `tools/e5/collect_evidence.sh`：runner の事実、DS の unit とプロセス（利用者、能力）、cgroup の木（所有者、mode、制御器）、DS の journal、DS の記録の事象（MAC の欄を除く）、A1 の probe の事実、試験ごとの証拠（期限と停止の確認の時刻、再起動の前後）、残ったコンテナ。鍵の directory は読まない | `test_ci_e5_definition.py` |

### 6.2 E-5 の試験の旧と新の対応（31 件 → 39 件）

| D22 の試験（31） | D24 |
|---|---|
| `test_e5_a1_feasibility.py` の8件 | 変えない（A1 の実現の可否。一時の service） |
| `test_host_*`（3）、`test_container_*`（3）、`test_os_*`（3）、`test_root_cgroup_*`（1）、`test_ds_service_*`（4） | 変えない |
| — | **追加**：`test_container_confinement_is_verified_and_only_then_untrusted_could_be_allowed`（E5-R05） |
| `test_supervised_docker_the_supervisor_stops_a_container_after_p2_is_gone`（旧の配置、D23 で失敗） | **置き換え**：`test_e5_supervised_docker.py` の6件（製品の A1 の経路）：`..._the_container_runs_under_its_reserved_parent`、`..._the_supervisor_stops_it_alone_p1_and_p2_gone`（独立の停止。P-5 の 3、8、H、A）、`..._a_natural_exit_is_not_a_stop`、`..._the_in_container_timeout_is_told_apart`、`..._p2_stops_it_at_its_own_deadline_when_alive`、`..._a_supervisor_crash_never_leaves_it_unsupervised` |
| `test_existing_..._on_this_host`（8） | 変えない。**追加**2件：`test_e5_r03_a1_parent.py`、`test_e5_r03_docker_parent.py` |

新しい固定の一覧：`tools/e5/expected_e5_tests.txt`（39 件）。D22 の 31 件のうち 30 件はそのまま、1件を6件で置き換え、3件を加えた（30 ＋ 6 ＋ 3 ＝ 39）。

### 6.3 判定の基準（次の E-5。結果を見た後に変えない）

| 判定 | 基準 |
|---|---|
| E-5 の全体 | 39 件がすべて実行され成功し、pytest の終了の状態が 0。どれか1つでも違えばジョブは失敗 |
| A1 の実現の可否（`a1`） | `test_e5_a1_feasibility.py` の8件（前回と同じ） |
| **A1 の正式な製品の実装**（`supervised_docker`） | `test_e5_supervised_docker.py` の6件がすべて成功。加えて、配置の試験で、親が DS の所有、子が Docker（root）の所有、`/proc` の cgroup が `<unit>/sandboxes/r-<hash>/<container id>` |
| **P-5 と独立の停止**（`independent_stop`） | `test_supervised_docker_the_supervisor_stops_it_alone_p1_and_p2_gone`：P2 がいない状態で、SIGTERM を無視するプログラムが、DS の記録の KILL_REQUESTED（期限 ＋ 猶予 ＋ 余裕の後、3秒以内）と KILLED で止まり、コンテナの中の時間切れより前に終わり、終了の code 137。自然な終了・コンテナの中の時間切れ・P2 の停止は、それぞれ別の試験で DS の KILL_REQUESTED がないことを確かめる |
| DS の再起動 | `test_ds_service_*` の4件と、`test_supervised_docker_a_supervisor_crash_never_leaves_it_unsupervised`（systemd の扱いを証拠に記録し、どちらの場合もコンテナが期限を越えて動かず、DS が OK か UNCONFIRMED_STOP で戻る） |

### 6.4 runner で要る設定（D22 から変わった点）

- `agentcore-ipc` の群（P1・P2）と、`os_layout` の配置。
- Docker：`deploy/deadline-supervisor/daemon.json.example`（cgroupfs の driver。`cgroup-parent` の既定は使わない）。
- DS：`deploy/deadline-supervisor` の unit をそのまま（`--cgroup-root` は unit 自身の cgroup、`--cgroup-layout a1-parent`、`KillMode=control-group`、cgroup の `ReadWritePaths` なし）。`RestartSec=3` だけ E-5 用に変える。
- 証拠の収集（`collect_evidence.sh`）。

### 6.5 追加の課金がないことの確かめ方（実行の直前）

1. GitHub の検索の API でリポジトリが公開（`visibility: public`）であることを確かめる。
2. GitHub の Actions の課金の文書で、公開のリポジトリの標準の runner が無料であることをもう一度読む。
3. workflow の `runs-on` が `ubuntu-24.04`（標準）だけであることを確かめる（larger runner、self-hosted なし）。
4. 成果物は1つ（14日）で、それまでの成果物は前回の 10 447 バイトだけ。
5. 実行の後、`get_workflow_run_usage` の billable を記録する。請求の画面はオーナーが確かめる。

### 6.6 失敗の時の停止の条件

- SHA（workflow、対象、checkout）が違えば、何もせず止まる。
- 手順の失敗はその場で止まる。判定が成功でなければジョブは失敗で終わる（E5-R01）。
- 失敗しても再実行しない。結果を記録して報告し、止まる。

## 7. D25：E-5 の再実行の前の最終の修正（実行は別の承認）

### 7.1 成果物の公開の前の検査

| 段階 | 内容 |
|---|---|
| 書く場所 | 試験、判定、証拠は `$RUNNER_TEMP/e5-raw` に書く。**この directory は upload しない** |
| 検査と写し | `tools/e5/stage_artifacts.py`（`if: always()`）：許可した種類（txt、json、jsonl、tsv、xml、log、service、`pytest-exit-code`）の通常のファイル（link や特殊なファイルは拒否）、5 MiB まで、UTF-8 で NUL なし、`tools/secret_scan.py` の規則に当たらない、DS と P2 の鍵の file の内容を含まない、を確かめたものだけを `$RUNNER_TEMP/e5-publish` に写す。許可しない種類は写さず `left_out` に名指す |
| 公開しない場合 | 秘密に似た内容、鍵の内容、走査できないファイル、link、検査の処理そのものの失敗。どれでも `e5-publish` を消し、0 でない終了の状態で終わる。所見はファイルと規則の名前だけで、内容は出さない |
| upload | `if: always() && steps.stage.outcome == 'success'` で `e5-publish` だけ |
| 足りない証拠 | `manifest.json` の `missing` に名指す。最後の手順（`--check-complete`、`if: always()`）が、manifest がない時と足りない時にジョブを失敗にする。`collect_evidence.sh` は項目ごとに `collected` か `missing` を `collection-status.tsv` に書く |

試験：`tests/unit/test_e5_d25_artifacts.py`（9）。実際の秘密は使わない（秘密に似た文字列は実行の時に組み立て、鍵は一時の偽の file）。

### 7.2 判定の条件の補足（39 件の一覧は変えない）

- **独立の停止：** 停止の要求（KILL_REQUESTED の `kill_at_ms`）が期限（期限 ＋ 猶予 ＋ 余裕）の後 3 tick 以内であることに加え、**停止の確認（KILLED の `closed_at_ms`）が要求から `confirm_ms`（2 秒）以内**であることを確かめ、`independent_stop.json` の `deadline_check` に記録する。KILL_UNCONFIRMED があれば失敗。
- **Supervisor の異常終了の後の停止の原因：** `supervisor_crash.json` の `stopped_by` に、証拠から判断した原因を記録する：`restarted supervisor`（異常終了の後の記録に、その Receipt の KILL_REQUESTED がある）、`systemd (KillMode=control-group ...)`（DS の停止の記録がなく、異常終了から 2 秒以内に終わった）、`in-container timeout`（DS の停止の記録がなく、実行の時間がコンテナの中の時間切れと 1.5 秒以内で一致）、どれでもなければ `unconfirmed`（推測しない）。この区別は報告で、試験の合否は「期限を越えて動かない」と「DS が戻る」のまま。
- **E-5 の成功は SG-1 の合格ではない。**

## 8. D26：公開のログと証拠の判定

`docs/reviews/D26_E5_FINAL_FIXES.md`。公開のログと Job Summary は、固定の文、手順の名前、終了の状態、件数、固定の符号だけ。証拠は命令の成功、空でない、形式と内容の検証の後だけ収集済み（`evidence_lib.sh`、`stage_artifacts.py` の `VALIDATORS`）。publishable（検査済みで公開できる）、evidence_complete（必須の証拠がそろい正しい）、E-5 の合格（`check_results.py`）を区別する。39 件と合格の基準は変えていない。
