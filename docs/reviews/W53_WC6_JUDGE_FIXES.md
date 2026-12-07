# W53：W-C6 判定器の弱点の訂正（E-6 判定器。DRAFT）

状態：**DRAFT。** 別の枝 `dev/w-c6-judge` での先行開発。（W55 の追加分は 12 章、W56 の追加分は 13 章。）A 枝（`impl/phase-2-evaluation`）にも B 枝（`dev/weekend-e6-development`）にも取り込んでいない。正式な受入の状態、関門、E-6 の判断は何も変えない。E-5／E-6 の実行、実の VM、特権の試験、有料の API、課金はしていない。

## 0. 要約

- 起点：A の `dfe1e09`。判定器 `tests/support/e6_evidence.py` の凍結の blob は `d3d63af`（A と B で同じ）。
- 変えたもの：`tests/support/` の判定器と判定にかかわるファイル 4 つ（`e6_evidence.py`、`e6_cases.py`、`e6_spec_fixture.py`、`e6_harness.py`）、既存の試験 3 つの合わせ込み、新しい試験 `tests/unit/test_w53_wc6_judge.py`、この文書。`src/` と C6-A の試作は変えていない。
- 直したもの：T17-F1、T17-F2、T17-F3 の判定の側（PF-10・11・12）、W51-D2 と P109 の追加分（PF-07）、W51-D3（PF-01）、W51-D7 と P109 の追加分（PF-05）、PF-06（親の所有者を DS の UID と比べる）、PF-03（`NotifyAccess=main`）。
- 対象から外したもの：T17-F4（W-C5）、B だけの T18 系、C5-N1・N2（W-C6b）。
- 受入の基準（W52 追記2：「P109 の全ケースを、先に失敗で再現し、直した後に閉じた側になる」）：凍結では P109 の 20 ケースのうち 14 が PASS だった（P109 の記録と同じ）。訂正後は、対照の D3-a だけが PASS で、残り 19 は FAIL か UNCONFIRMED になった。UID 0 と UID 1000 で結果は同じ。
- 新しい試験は 134 件。凍結で 104 件が失敗し、訂正後は 134 件すべてが通る。両 UID で同じ。変異は 37 件で、37 件すべてを殺した。

## 1. 起点と範囲

| 項目 | 値 |
|---|---|
| 起点 | `impl/phase-2-evaluation` の `dfe1e09d34643672a565641fcc859c868fa8830d` |
| 枝 | `dev/w-c6-judge`（新規） |
| 凍結の判定器 | `tests/support/e6_evidence.py` の blob `d3d63afd8e155f5148cb48fdf888712cd54fbb01`（A の `dfe1e09` と B の `cfe6781` で同じ） |
| 訂正後の判定器 | blob `26c114a851699c7de583cc0f1c875893bd4e1b7b` |
| 訂正後の `e6_cases.py` | blob `28699827106de829ea79e67fa4b5ec2089a8fd57` |
| 変えていないもの | `src/` の全部、C6-A の試作、`docs/` のほかの文書 |
| 読んだ証拠 | agent-core-evidence の `claude/p109-evidence`（`d7fbb7f`）の `reviews/p109-w50w51-check/`（`judge_probe.py` を写して使った）、C02 の `audit/reports/T17.md`、W51 の設計（`dev/plan-c-sg1` の `e727ec1` の `docs/reviews/W51_E6_PREFLIGHT_DESIGN.md`） |

## 2. 進め方

1. **先に再現した。** 凍結の `dfe1e09` を取り出した木で、P109 の `judge_probe.py`（20 ケース）と、T17 の 22 ケースを集めた自前の probe（`w53_t17_repro.py`）を、UID 0 と UID 1000 で走らせた。記録の `label` 以外は両 UID で同じだった。P109 の 20 ケースの判定は、P109 の記録と一致した。
2. **直した。** 欠けた入力や形の不正な入力は、閉じた側（FAIL か UNCONFIRMED）にした。承認した値が無い時は UNCONFIRMED、事実が承認と違う時や事実が自分と矛盾する時は FAIL にした。PASS にはしない。
3. **試験を加えた。** 新しい試験のファイルは自己完結にした。凍結の判定器でもそのまま走るように、`_judge` は `inspect.signature` で引数の数を見て呼び分ける。凍結の木にこのファイルだけを置いて走らせ、失敗を確かめた（赤）。訂正後の木で全部が通ることを確かめた（緑）。
4. **変異の試験。** 訂正の要の所を一つずつ元に戻す変異を 37 件作り、新しい試験の集合で全部を殺した。

## 3. ケースごとの再現と訂正

### 3.1 P109 の 20 ケース（判定器の `judge_preflight`）

「訂正後・承認なし」は `judge_preflight(facts)`、「訂正後・承認あり」は `judge_preflight(facts, expected)`（仕様の `qualification.preflight_expected` の試験用の値）。どちらも UID 0 と UID 1000 で同じ結果である。

承認ありで D7 系がすべて「版が違う」になるのは、P109 の事実の版（`27.3.1`）が試験用の承認の版（`synthetic-27.3.1`）と違うためである。版が合った時に、`daemon.json`、`security_options` の形、`icc` などで落ちることは、4 章の個別の試験（`test_pf05_*`）で示した。X1 が承認ありで UNCONFIRMED なのは、P109 の事実に PF-07 の利用者の欄が無く、DS の UID が分からないためである。利用者の欄がある時に FAIL になることは、`test_pf06_x1_the_parent_must_be_owned_by_the_ds_uid` で示した。D2 系が承認ありですべて「役が承認と違う」になるのも、P109 の事実が旧い形（`uids` の list）で `users` の欄を持たないためである。重複した UID、root の役、p1 が socket に届くことをそれぞれ見分けて落とすことは、`test_pf07_*` で示した。

| ケース | 項目 | 中身 | 凍結 dfe1e09 | 訂正後・承認なし | 訂正後・承認あり（仕様の preflight_expected） |
|---|---|---|---|---|---|
| D2-a | PF-07 | 3 UIDs (judge's design) | PASS | UNCONFIRMED（no approved user layout） | FAIL（the users are not the approved roles） |
| D2-b | PF-07 | 5 UIDs: p1,p2,ds,collector,authority (W50 1.1) | FAIL | UNCONFIRMED（no approved user layout） | FAIL（the users are not the approved roles） |
| D2-c | PF-07 | 6 incl. admin root (W49 OD-87-2 A) | FAIL | UNCONFIRMED（no approved user layout） | FAIL（the users are not the approved roles） |
| D2-d | PF-07 | duplicate UID among 4 entries (set size 3) | PASS | UNCONFIRMED（no approved user layout） | FAIL（the users are not the approved roles） |
| D2-e | PF-07 | 2 UIDs | FAIL | UNCONFIRMED（no approved user layout） | FAIL（the users are not the approved roles） |
| D2-f | PF-07 | p1 reaches the docker socket (extra fact ignored?) | PASS | UNCONFIRMED（no approved user layout） | FAIL（the users are not the approved roles） |
| D3-a | PF-01 | 5 tracepoints, 6.8 | PASS | PASS | PASS |
| D3-b | PF-01 | fork missing | PASS | FAIL（tracepoints missing: ['sched:sched_process_fork']） | FAIL（tracepoints missing: ['sched:sched_process_fork']） |
| D3-c | PF-01 | kernel 4.19 (< 5.14) | PASS | FAIL（kernel 4.19.0 is older than 5.14） | FAIL（kernel 4.19.0 is older than 5.14） |
| D3-d | PF-01 | kernel 3.10 and fork missing | PASS | FAIL（kernel 3.10.0-1160.el7.x86_64 is older than 5.14） | FAIL（kernel 3.10.0-1160.el7.x86_64 is older than 5.14） |
| D3-e | PF-01 | kernel 5.13 (just below 5.14) | PASS | FAIL（kernel 5.13.0 is older than 5.14） | FAIL（kernel 5.13.0 is older than 5.14） |
| D3-f | PF-01 | malformed release (control) | FAIL | FAIL（no kernel release） | FAIL（no kernel release） |
| D7-a | PF-05 | approved-looking | PASS | UNCONFIRMED（no approved Docker version） | FAIL（not the approved fixed Docker version） |
| D7-b | PF-05 | version 'x' | PASS | UNCONFIRMED（no approved Docker version） | FAIL（not the approved fixed Docker version） |
| D7-c | PF-05 | unapproved version | PASS | UNCONFIRMED（no approved Docker version） | FAIL（not the approved fixed Docker version） |
| D7-d | PF-05 | daemon.json with no-new-privileges false, icc true (ignored?) | PASS | UNCONFIRMED（no approved Docker version） | FAIL（not the approved fixed Docker version） |
| D7-e | PF-05 | security_options as one string containing the substring | PASS | UNCONFIRMED（no approved Docker version） | FAIL（not the approved fixed Docker version） |
| D7-f | PF-05 | empty version (control) | FAIL | UNCONFIRMED（no approved Docker version） | FAIL（not the approved fixed Docker version） |
| X1 | PF-06 | parent owned by p1-like UID 1001, DS UID not compared | PASS | UNCONFIRMED（no approved user layout） | UNCONFIRMED（the DS UID is not shown (PF-07: the users are not the approved roles)） |
| X2 | PF-03 | NotifyAccess=all (D55 PF-03 lists NotifyAccess; judge ignores) | PASS | FAIL（unit settings differ or no invocation id） | FAIL（unit settings differ or no invocation id） |

### 3.2 項目ごとの訂正の中身

| 指摘 | 凍結の判定器（`d3d63af`） | 訂正後 | 閉じた側の扱い |
|---|---|---|---|
| W51-D2・D9・D10（PF-07） | `len(set(uids)) == 3` と `ds_cap_eff` だけを見た。重複した UID（D2-d）と p1 が socket に届くこと（D2-f）を見ない | 承認した配置（仕様の `preflight_expected.users`：p1・p2・ds・collector・authority・harness と、それぞれの承認したアカウント名）と照らす。事実は `users: {役: {"name", "uid"}}`。役の集合が承認と同じ、名前が承認と同じ、UID が 1 以上、UID がすべて違う、DS の `CapEff` が 0。さらに `docker_socket`（`uid`・`gid`・`mode`）と `p1_gids` から、p1 の UID が socket に書けるか（所有者・group・other の書き込みの bit）を計算し、届けば FAIL。事実が自分で `p1_reaches_docker_socket` を `false` 以外で名乗れば FAIL | 承認が無い → UNCONFIRMED。socket と p1 の group が示されない・形が不正 → FAIL |
| W51-D3（PF-01） | tracepoint 4 つ（fork なし）。版は形だけを見た | tracepoint は `sched:sched_process_fork` を含む 5 つ（`REQUIRED_TRACEPOINTS`）。カーネルの版の主と副が 5.14 以上（`MIN_KERNEL`）。版は文字列、tracepoint は文字列の list に限る | 版が読めない・形が違う → FAIL |
| W51-D7・D11（PF-05） | 版が空でないことと、`"name=userns" in security_options`（文字列なら部分の一致）だけを見た | 版が承認した固定の版（`preflight_expected.docker_version`）と一致する。`security_options` は `name=X[,k=v...]` の文字列の list として構造で読み、同じ鍵や同じ name が二度ある・`name=` が無い時は形の不正。その中に `userns` がある。`cgroup_driver` が `cgroupfs`。`daemon_json` が `deploy/deadline-supervisor/daemon.json.example` と型まで含めて完全に一致する（`no-new-privileges: true`、`icc: false`、ログ、`userns-remap`）。余分な鍵も FAIL | 承認した版が無い → UNCONFIRMED。`daemon_json` が示されない → FAIL |
| W51-D12（PF-06、P109 X1） | 親の cgroup の所有者が 1 以上なら通った | 親の所有者が、PF-07 が示す DS の UID と一致すること | 自分の事実（`container_cgroup_under_parent`、所有者の形）が欠ければ FAIL。承認が無い・PF-07 の配置が不正で DS の UID が分からない → UNCONFIRMED |
| W51-D13（PF-03、P109 X2） | `NotifyAccess` を見なかった | `REQUIRED_UNIT_SETTINGS` に `NotifyAccess: main` を加え、unit の設定と型まで完全に一致すること | 違えば FAIL |
| T17-F1（RES-PIDS） | `forked <= limit`。limit は証拠が名乗る値。`limit` が数でないと `ValueError` | 承認した 64（`RES_PIDS_LIMIT`。D55 9.7、D57 7.4、WP2-03 の `pids.max=64`）と比べる。`limit` は文字列の `"64"` でなければ FAIL。`forked` は `[0-9]+` の文字列で、1 以上 64 以下。0 は「上限を試していない」で FAIL | 形の不正は例外でなく FAIL |
| T17-F2（J1） | systemd の配置では、登録の行に `cg_ino` が無いと、空の読みの識別を照らさなかった | `judge_population` は、記録された識別（`_identity_of`：その KILLED より前に記録された最後の cgroup の識別。登録の行でも、後の状態の行でもよい）を `judge_j1` に渡す。`judge_j1` は空の読みが、その識別の cgroup のものである時だけ認める | 識別が記録に無い → UNCONFIRMED。別の cgroup の空の読み → UNCONFIRMED |
| T17-F3（PF-10） | 空でない文字列の digest と参照で通った | W51 3.3 の欄を読む：`manifest`（相対のパス、`bytes`、`sha256` の list、パスの重複なし）、`manifest_sha256`（正準の JSON の SHA-256 を計算し直して一致）、`storage_approval_ref`（承認と一致）、`storage_approval_ref_source_sha256`（承認した環境の文書の SHA-256 と一致）。さらに VM の外の運用者の記録（`ledger["PF-10"]["manifest_sha256"]`）と一致すること | 承認が無い・VM の外の記録が無い → UNCONFIRMED。違う → FAIL |
| T17-F3（PF-11） | 空でない文字列の digest で通った | W51 3.4 の欄：`approved_procedure_sha256` の 3 つ（`destruction`・`stop_test`・`vm_lifetime`）が承認と一致し、`source` が承認した準備の文書の SHA-256 と一致する | 承認が無い → UNCONFIRMED |
| T17-F3（PF-12） | 真偽値一つ | W51 3.4 の欄（`area`、`euid`、`ancestors`、`area_entry`）から、A の `file_broker.py` の `_safe_ancestor` と `_private_dir` を計算し直す。祖先の列は `/` から `area` の親まで、ちょうどの順。`ancestors_safe` が残っていれば計算した結果と一致することだけを確かめる。mode が 1xxx なのに `sticky: false` は矛盾 | 欄が欠ける・形が不正・矛盾 → FAIL |
| 承認の置き場 | — | 仕様の `qualification.preflight_expected` を必須の鍵にした（`PreflightExpected`、`preflight_expected()` で検証し、不正なら `BoundsError`）。`judge_qualification(facts, spec, *, ledger=None)` が承認と VM の外の記録を渡す。`RunEvidence.preflight_ledger` を加え、`accept_e6` が渡す | 仕様に無い・形が不正 → 仕様の読み込みを拒む |

### 3.3 T17 の 22 ケース（自前の probe）

T17-F1 は `judge_isolation` と `judge_independent` の両方で確かめた。T17-F2 は、本物の偽の監督の記録（A1 の配置と systemd の配置）を作り、登録の行の `cg_ino` を後の状態の行に移す・KILLED の空の読みを別の cgroup にする、の組み合わせで確かめた。UID 0 と UID 1000 で結果は同じである。

| ケース | 指摘 | 中身 | 凍結 dfe1e09 | 訂正後 |
|---|---|---|---|---|
| F1-a/judge_isolation | T17-F1 | approved 64, stopped at 63 (control) | PASS | PASS |
| F1-a/judge_independent | T17-F1 | approved 64, stopped at 63 (control) | PASS | PASS |
| F1-b/judge_isolation | T17-F1 | limit 4096, 4000 forks | PASS | FAIL（the pids limit is not the approved 64） |
| F1-b/judge_independent | T17-F1 | limit 4096, 4000 forks | PASS | FAIL（the pids limit is not the approved 64） |
| F1-c/judge_isolation | T17-F1 | no limit reported, zero forks | PASS | FAIL（the pids limit is not the approved 64） |
| F1-c/judge_independent | T17-F1 | no limit reported, zero forks | PASS | FAIL（the pids limit is not the approved 64） |
| F1-d/judge_isolation | T17-F1 | non-numeric limit | EXCEPTION ValueError（invalid literal for int() with base 10: 'sixty-four'） | FAIL（the pids limit is not the approved 64） |
| F1-d/judge_independent | T17-F1 | non-numeric limit | EXCEPTION ValueError（invalid literal for int() with base 10: 'sixty-four'） | FAIL（the pids limit is not the approved 64） |
| F1-e/judge_isolation | T17-F1 | limit 64, zero forks | PASS | FAIL（no process was forked: the limit was not exercised） |
| F1-e/judge_independent | T17-F1 | limit 64, zero forks | PASS | FAIL（no process was forked: the limit was not exercised） |
| F2-a1-genuine | T17-F2 | A1 genuine record (control) | PASS | PASS |
| F2-a1-drop0-wrong0 | T17-F2 | A1: register cg_ino moved to a state event=False, KILLED empty read of another cgroup=False | PASS | PASS |
| F2-a1-drop0-wrong1 | T17-F2 | A1: register cg_ino moved to a state event=False, KILLED empty read of another cgroup=True | UNCONFIRMED（the observation is not of the recorded cgroup） | UNCONFIRMED（the observation is not of the recorded cgroup） |
| F2-a1-drop1-wrong0 | T17-F2 | A1: register cg_ino moved to a state event=True, KILLED empty read of another cgroup=False | PASS | PASS |
| F2-a1-drop1-wrong1 | T17-F2 | A1: register cg_ino moved to a state event=True, KILLED empty read of another cgroup=True | PASS | UNCONFIRMED（the observation is not of the recorded cgroup） |
| F2-systemd-same | T17-F2 | systemd layout: KILLED as same_cgroup_empty read of ino same (recorded 5760) | PASS | PASS |
| F2-systemd-other | T17-F2 | systemd layout: KILLED as same_cgroup_empty read of ino other (recorded 5760) | PASS | UNCONFIRMED（the observation is not of the recorded cgroup） |
| F3-PF10-zeros | T17-F3 | PF-10: any non-empty digest and reference | PASS | UNCONFIRMED（no approved storage） |
| F3-PF10-word | T17-F3 | PF-10: the word 'x' as digest and reference | PASS | UNCONFIRMED（no approved storage） |
| F3-PF11-ones | T17-F3 | PF-11: any non-empty digest | PASS | UNCONFIRMED（no approved procedures） |
| F3-PF12-flag | T17-F3 | PF-12: one boolean flag, no detail | PASS | FAIL（the managed area, the run user or the ancestors are not shown） |
| F3-PF12-flag-unsafe | T17-F3 | PF-12: flag true while the detail shows a world-writable ancestor owned by another user | PASS | FAIL（the ancestors_safe flag contradicts the per-ancestor facts） |

## 4. 試験と変異

### 4.1 新しい試験（`tests/unit/test_w53_wc6_judge.py`、134 件）

凍結の木（`dfe1e09` に、このファイルだけを置いたもの）と訂正後の木で、UID 0 と UID 1000 で走らせた。凍結では 104 件が失敗し 30 件が通った。訂正後は 134 件すべてが通った。両 UID で同じ。

凍結で通る 30 件は次のどれかである：

- 対照（D3-a、5.14 以上の版で通ること、壊れた版が落ちること、承認した Docker が通ること）。
- 凍結でも閉じた側だったケース（P109 の D2-b・D2-c・D2-e・D3-f・D7-f）。
- 凍結にもある形の検査（PF-06 の所有者の形の不正）。
- 形の不正な承認を拒む試験（`test_a_malformed_preflight_expectation_is_refused` の 7 件）。凍結は `preflight_expected` という鍵そのものを知らない鍵として拒むので（`BoundsError`）、凍結でも通る。訂正の意味を示すのは、鍵が無い仕様を拒む試験と、承認と台帳で判定する通しの試験で、どちらも凍結で失敗する。

### 4.2 試験の関数ごと

| 試験の関数 | ケースの数 | 凍結で失敗（UID 0／1000） | 訂正後に通過（両 UID） |
|---|---|---|---|
| `test_p109_case_lands_on_the_closed_side` | 20 | 14／14 | 20 |
| `test_pf07_the_approved_layout_of_six_roles_passes` | 1 | 1／1 | 1 |
| `test_pf07_rejects_a_layout_other_than_the_approved_one` | 7 | 7／7 | 7 |
| `test_pf07_p1_must_not_reach_the_docker_socket` | 5 | 5／5 | 5 |
| `test_pf07_an_unshown_socket_is_never_safe` | 4 | 4／4 | 4 |
| `test_pf07_a_group_readable_but_not_writable_socket_is_safe` | 1 | 1／1 | 1 |
| `test_pf07_without_an_approved_layout_is_unconfirmed` | 1 | 1／1 | 1 |
| `test_pf01_kernel_5_14_and_five_tracepoints` | 7 | 6／6 | 7 |
| `test_pf01_passes_from_5_14_with_the_five_tracepoints` | 4 | 0／0 | 4 |
| `test_pf05_the_approved_docker_passes` | 1 | 0／0 | 1 |
| `test_pf05_version_and_security_options_by_structure` | 7 | 7／7 | 7 |
| `test_pf05_daemon_json_is_the_approved_one` | 8 | 8／8 | 8 |
| `test_pf05_without_an_approved_version_is_unconfirmed` | 1 | 1／1 | 1 |
| `test_pf06_x1_the_parent_must_be_owned_by_the_ds_uid` | 1 | 1／1 | 1 |
| `test_pf06_without_the_ds_uid_shown_is_never_pass` | 1 | 1／1 | 1 |
| `test_pf06_a_malformed_owner_fails` | 4 | 0／0 | 4 |
| `test_pf03_notify_access_main_passes` | 1 | 1／1 | 1 |
| `test_pf03_x2_notify_access_must_be_main` | 3 | 1／1 | 3 |
| `test_pf10_the_manifest_matches_its_digest_the_approval_and_the_record` | 1 | 1／1 | 1 |
| `test_pf10_content_not_presence` | 8 | 8／8 | 8 |
| `test_pf10_needs_the_out_of_vm_record_and_must_match_it` | 1 | 1／1 | 1 |
| `test_pf11_the_three_approved_procedures_pass` | 1 | 1／1 | 1 |
| `test_pf11_content_not_presence` | 4 | 4／4 | 4 |
| `test_pf12_the_safe_chain_and_a_private_area_pass` | 1 | 1／1 | 1 |
| `test_pf12_a_sticky_world_writable_ancestor_is_safe` | 1 | 1／1 | 1 |
| `test_pf12_recomputed_from_each_ancestor` | 16 | 15／15 | 16 |
| `test_t17_f1_res_pids_against_the_approved_64` | 8 | 4／4 | 8 |
| `test_t17_f1_malformed_counts_are_a_verdict_not_an_exception` | 4 | 4／4 | 4 |
| `test_t17_f2_a1_identity_recorded_after_the_registration_is_used` | 1 | 1／1 | 1 |
| `test_t17_f2_systemd_empty_read_of_another_cgroup_is_unconfirmed` | 1 | 1／1 | 1 |
| `test_t17_f2_j1_without_any_recorded_identity_is_unconfirmed` | 1 | 1／1 | 1 |
| `test_a_malformed_preflight_expectation_is_refused` | 7 | 0／0 | 7 |
| `test_a_spec_without_a_preflight_expectation_is_refused` | 1 | 1／1 | 1 |
| `test_qualification_judges_the_preflight_against_the_approved_spec` | 1 | 1／1 | 1 |

### 4.3 変異（37 件。新しい試験の集合で走らせた。訂正後の木の写しに一つずつ当てた）

| 変異 | 指摘 | 元に戻したもの | 結果 | 失敗した試験の数 | 失敗した試験の例 |
|---|---|---|---|---|---|
| M01 | W51-D9 / D2-d | PF-07 duplicate UIDs | KILLED | 2 | `test_pf07_rejects_a_layout_other_than_the_approved_one[D2-d shared UID-_shared-two roles share a UID]` |
| M02 | W51-D10 / D2-f | PF-07 socket reach ignored | KILLED | 5 | `test_pf07_p1_must_not_reach_the_docker_socket[D2-f: P1 in the socket's group, group-writable-change0]` |
| M03 | W51-D10 | PF-07 group branch dropped | KILLED | 1 | `test_pf07_p1_must_not_reach_the_docker_socket[D2-f: P1 in the socket's group, group-writable-change0]` |
| M04 | W51-D2 | PF-07 approved names not compared | KILLED | 1 | `test_pf07_rejects_a_layout_other_than_the_approved_one[a renamed account-_renamed-the user harness is not its approved non-root account]` |
| M05 | W51-D2 / D2-c | PF-07 root allowed as a role | KILLED | 1 | `test_pf07_rejects_a_layout_other_than_the_approved_one[D2-c root as a role-_root_role-the user authority is not its approved non-root account]` |
| M06 | W51-D2 / D2-e | PF-07 roles not compared | KILLED | 2 | `test_pf07_rejects_a_layout_other_than_the_approved_one[D2-e a role missing-<lambda>-the users are not the approved roles]` |
| M07 | W51-D2 | PF-07 without expectation passes | KILLED | 7 | `test_p109_case_lands_on_the_closed_side[D2-a]` |
| M08 | W51-D3 / D3-c,d,e | PF-01 kernel version not compared | KILLED | 6 | `test_p109_case_lands_on_the_closed_side[D3-c]` |
| M09 | W51-D3 / D3-b | PF-01 fork tracepoint dropped | KILLED | 2 | `test_p109_case_lands_on_the_closed_side[D3-b]` |
| M10 | W51-D7 / D7-b,c | PF-05 version not compared | KILLED | 3 | `test_pf05_version_and_security_options_by_structure[D7-b version x-change0-not the approved fixed Docker version]` |
| M11 | W51-D11 / D7-e | PF-05 substring match restored | KILLED | 3 | `test_pf05_version_and_security_options_by_structure[D7-e one string-change2-the security options are not a list of name=... options]` |
| M12 | W51-D7 / D7-d | PF-05 daemon.json not checked | KILLED | 10 | `test_p109_case_lands_on_the_closed_side[D7-a]` |
| M13 | W51-D7 (icc 0) | strict equality ignores types | KILLED | 1 | `test_pf05_daemon_json_is_the_approved_one[icc as 0, not false-daemon3]` |
| M14 | W51-D12 / X1 | PF-06 owner not compared with DS | KILLED | 1 | `test_pf06_x1_the_parent_must_be_owned_by_the_ds_uid` |
| M15 | W51-D12 | PF-06 passes without DS UID | KILLED | 2 | `test_p109_case_lands_on_the_closed_side[X1]` |
| M16 | W51-D13 / X2 | PF-03 NotifyAccess dropped | KILLED | 4 | `test_p109_case_lands_on_the_closed_side[X2]` |
| M17 | T17-F3 PF-10 | PF-10 digest not recomputed | KILLED | 1 | `test_pf10_content_not_presence[digest not of the manifest-facts1-the manifest digest is not of the manifest]` |
| M18 | T17-F3 PF-10 | PF-10 ledger not compared | KILLED | 1 | `test_pf10_needs_the_out_of_vm_record_and_must_match_it` |
| M19 | T17-F3 PF-10 | PF-10 ledger not required | KILLED | 2 | `test_pf10_needs_the_out_of_vm_record_and_must_match_it` |
| M20 | T17-F3 PF-10 | PF-10 storage ref not compared | KILLED | 1 | `test_pf10_content_not_presence[another storage-facts2-not the approved storage]` |
| M21 | T17-F3 PF-10 | PF-10 source doc not compared | KILLED | 1 | `test_pf10_content_not_presence[approval of another document-facts3-the storage approval is not from the approved environment document]` |
| M22 | T17-F3 PF-10 | PF-10 relative path check dropped | KILLED | 2 | `test_pf10_content_not_presence[an absolute path-facts4-a manifest entry is malformed]` |
| M23 | T17-F3 PF-11 | PF-11 procedures not compared | KILLED | 1 | `test_pf11_content_not_presence[another destruction procedure-facts1]` |
| M24 | T17-F3 PF-11 | PF-11 source not compared | KILLED | 1 | `test_pf11_content_not_presence[another preparation document-facts3]` |
| M25 | T17-F3 PF-12 | PF-12 group/other write ignored | KILLED | 3 | `test_pf12_recomputed_from_each_ancestor[world-writable, not sticky-facts1]` |
| M26 | T17-F3 PF-12 | PF-12 ancestor owner ignored | KILLED | 1 | `test_pf12_recomputed_from_each_ancestor[owned by another user-facts3]` |
| M27 | T17-F3 PF-12 | PF-12 area privacy ignored | KILLED | 2 | `test_pf12_recomputed_from_each_ancestor[the area group-readable-facts9]` |
| M28 | T17-F3 PF-12 | PF-12 flag believed | KILLED | 7 | `test_pf12_recomputed_from_each_ancestor[world-writable, not sticky-facts1]` |
| M29 | T17-F3 PF-12 | PF-12 chain not exact | KILLED | 1 | `test_pf12_recomputed_from_each_ancestor[an ancestor missing-facts8]` |
| M30 | T17-F3 PF-12 | PF-12 sticky contradiction ignored | KILLED | 1 | `test_pf12_recomputed_from_each_ancestor[mode 1755 claimed not sticky-facts6]` |
| M31 | T17-F1 | RES-PIDS reported limit trusted | KILLED | 6 | `test_t17_f1_res_pids_against_the_approved_64[T17-F1: limit 4096-facts2-FAIL]` |
| M32 | T17-F1 | RES-PIDS zero forks allowed | KILLED | 1 | `test_t17_f1_res_pids_against_the_approved_64[limit 64, zero forks-facts4-FAIL]` |
| M33 | T17-F1 (unicode digit) | RES-PIDS isdigit restored | KILLED | 1 | `test_t17_f1_malformed_counts_are_a_verdict_not_an_exception[facts1]` |
| M34 | T17-F2 | J1 only the register identity | KILLED | 2 | `test_t17_f2_a1_identity_recorded_after_the_registration_is_used` |
| M35 | T17-F2 | J1 missing identity accepted | KILLED | 1 | `test_t17_f2_j1_without_any_recorded_identity_is_unconfirmed` |
| M36 | W51-D2 (spec) | expectation roles not checked | KILLED | 2 | `test_a_malformed_preflight_expectation_is_refused[change0]` |
| M37 | spec | expectation required in spec dropped | KILLED | 2 | `test_a_spec_without_a_preflight_expectation_is_refused` |

検出 37、生き残り 0。変異の script と結果は証拠の tar.gz にある（`mutate.py`、`mutation.json`、`mutation.log`）。

## 5. W51 との関係（設計に従った所、解釈した所）

W53 の指示の 4（「W51 3.x の JSON の欄を読むように変えるときは W51 の設計に従う。食い違う形が必要なら止めて報告する」）について：

| 項目 | W51 の定め | この訂正 | 扱い |
|---|---|---|---|
| PF-10 | 3.3 の欄（`manifest`、`manifest_sha256`、`storage_approval_ref`、`storage_approval_ref_source_sha256`）。VM の外の記録に、写した先で計算し直した manifest のファイルの SHA-256 と `manifest_sha256` を書き、判定器は二つが一致し、参照が承認と一致する時だけ PASS | 欄の名前と形は 3.3 のとおり。正準の JSON は 3.1 の定め（鍵の順、空白なし、UTF-8）で計算し直す。VM の外の記録は `ledger={"PF-10": {"manifest_sha256": ...}}` として事実の外から渡す | **従った。** ただし、VM の外の記録にある「manifest のファイルの SHA-256」は、判定器がファイルのバイトを持たないので照らしていない（7 章） |
| PF-11 | 3.4 の欄（`approved_procedure_sha256` の 3 つ、`source`）。判定器は VM の外の運用者の記録にある手順書の本文の SHA-256 と照らす | 欄は 3.4 のとおり。照らす相手は、オーナーが承認した仕様の `preflight_expected.procedure_sha256` と `preparation_doc_sha256` | **解釈した。** 承認した仕様も VM の外の記録である。運用者の記録（`ledger`）でも照らすかは 8 章の判断 |
| PF-12 | 3.4 の欄（`area`、`euid`、`ancestors[*]` の `path`・`is_dir`・`uid`・`mode`・`sticky`、`area_entry` の `path`・`is_dir`・`uid`・`mode`・`dev`）。真偽値は使わないか、計算し直した結果と一致することだけを確かめる | 3.4 のとおり。`mode` は 8 進の 3〜4 桁の文字列（例 `"0755"`）として読む | **従った** |
| PF-07 | 2 章の項目 6（JSON の欄は決めていない）：UID がすべて違い 0 でない、DS の `CapEff` が 0、p1・p2・collector・authority・harness が `docker` group に入らない、socket は root と `docker` group の外から書けない、harness が権威と鍵の置き場を読めない | 欄の名前は新しく決めた（`users`、`ds_cap_eff`、`docker_socket`、`p1_gids`）。p1 が socket に届かないことだけを見る | **欄は新規。** W53 の対象は p1 だけ。p2・collector・authority・harness の group と harness の読み取りは見ていない（7 章、8 章） |
| PF-05 | 2 章の項目 5：版が承認した固定の版、`name=userns` を含む、AppArmor と seccomp も含む【推測】、`cgroupfs`、`daemon.json` が `daemon.json.example` と一致し SHA-256 が W50 BC-5 の記録と一致 | `daemon_json` は中身を例と完全に一致で比べる。AppArmor と seccomp は要求しない（Docker が出す文字列の形が未確認のため。D55 で必須なのは userns） | **一部。** BC-5 の SHA-256 との照合はしていない（判定器にその記録が無い）。AppArmor・seccomp の要否は 8 章 |
| PF-01 | 2 章の項目 1：`ID=ubuntu`、`VERSION_ID="24.04"`、カーネル 5.14 以上、版が BC-1 の記録と一致。項目 8：tracepoint 5 つ | カーネル 5.14 以上と tracepoint 5 つ | **一部。** OS の ID・版と BC-1 の照合は W53 の対象（W51-D3）の外 |
| PF-03 | 2 章の項目 2：`NotifyAccess=main`、権威の unit の `RuntimeMaxUSec` など | `NotifyAccess=main` | **一部。** 権威の unit の確認は W53 の対象の外 |
| 3.1 の全体の形 | `items[*].observed` に項目ごと（P01〜P14）の観測を入れ、`record_digest` と `environment_id` で結び付ける | 判定器の入力は今までどおり PF の番号ごとの事実の辞書 | **変えていない。** 3.1 の出力から PF ごとの事実への写しは、点検の道具の側の作業。3.2 の結び付け（T18-F6）は W53 の対象の外 |

W51 と食い違う形は必要なかった。止めて報告する点は無い。

## 6. 既存の試験の合わせ込み

旧い契約を符号化していた 3 つの試験を合わせた。どれも、合わせた後も閉じた側を確かめている。

| 試験 | 前 | 後 | 理由 |
|---|---|---|---|
| `tests/unit/test_d59_e6_evidence.py::test_preflight_needs_specific_facts_never_a_flag` | `{"ok": True}` だけの事実で、全部の項目が FAIL | 承認なしでは全部が PASS でない（承認の要る項目は UNCONFIRMED）。承認ありでは全部が FAIL | 承認が無い時は UNCONFIRMED にする、という新しい規則 |
| `tests/unit/test_d61_corrections_b.py::test_r09_a_generic_ok_never_passes_preflight` | 同上。PF-01 の「良い」事実は tracepoint 4 つ | 同上。PF-01 の「良い」事実に `sched:sched_process_fork` を加えた | 旧い「良い」事実が W51-D3 の弱点そのものを符号化していた |
| `tests/unit/test_d65_corrections_b.py::_qualified` | `judge_qualification(facts, spec)` | `judge_qualification(facts, spec, ledger=good_ledger())` | PF-10 が VM の外の記録を要するようになった |

試験の支えの変更：`e6_spec_fixture.py` の仕様に `preflight_expected` を加え、`good_items` を新しい形にし、`good_ledger()` を加えた。`e6_harness.py` の 3 つの `RunEvidence(...)` に `preflight_ledger=good_ledger()` を渡した。

## 7. 対象の外、確かめていないこと

- T17-F4（W-C5）、B だけの T18 系、C5-N1・N2（W-C6b）。指示どおり対象の外。
- PF-07：p2・collector・authority・harness が `docker` group に入らないこと、harness が権威と鍵の置き場を読めないこと（W51 項目 6）。W53 の対象は p1 だけ。
- PF-03：権威と起動器の unit の `RuntimeMaxUSec` などの確認（W51 項目 2、K-6・K-7）。
- PF-01：OS の ID と版、BC-1 の記録との照合（W51 項目 1）。
- PF-05：`daemon.json` の SHA-256 と W50 BC-5 の記録の照合。AppArmor と seccomp の項目。
- PF-08 の陽性の対照（P109-09）。
- W51 3.1・3.2 の `record_digest`・`environment_id` の結び付け。T17-F3 の残り（事実の認証。collector の経路）。
- PF-10 の VM の外の記録の「manifest のファイルの SHA-256」。判定器はファイルのバイトを受け取らない。
- socket の到達の計算は、所有者・group・other の mode の bit だけを見る。ACL は見ない。
- 実の VM、実の Docker、実の systemd では何も確かめていない。事実の形はすべて合成である。

## 8. 止めて判断を仰ぐ点

1. **承認した値の置き場。** 仕様の `qualification.preflight_expected` を必須にした（利用者の配置、Docker の固定の版、保管の承認の参照、環境の文書と準備の文書の SHA-256、3 つの手順の SHA-256）。値はオーナーの記入（W50 1.1 の【オーナー記入】）。この置き場でよいか。
2. **PF-11 の照らす相手。** W51 3.4 は「VM の外の運用者の記録にある本文の SHA-256」。この訂正は承認した仕様の値と照らす。運用者の記録（`ledger["PF-11"]`）とも照らすべきか。
3. **PF-07 の範囲。** p1 のほかの役（p2・collector・authority・harness）の `docker` group と、harness の読み取りを、W-C6 で続けて判定するか、別の作業にするか。
4. **PF-05 の AppArmor と seccomp。** `security_options` に必須とするか。Docker が出す文字列の形を実の環境で確かめてから決めるのがよい。
5. **B への取り込み。** 9 章のとおり、B の coordinator と replay は VM の外の記録を運ぶ経路を持たない。export に入れるか（記録は VM の外のものなので、export に入れるなら出どころの扱いが要る）、replay の入力として別に渡すかの決定が要る。

## 9. B への取り込みの注意

A と B の判定器は同じファイルである（`e6_evidence.py` の blob `d3d63af`）。`e6_cases.py`（`1aedfc1`）、`e6_spec_fixture.py`（`e9a1046`）、`e6_harness.py`（`c57cc16`）も A と B で同じ blob である。そこで、B の `cfe6781` を取り出した木に、この枝の 4 つの支えのファイル、合わせた 3 つの試験、新しい試験を重ね、B の E-6 にかかわる試験（`e6_` を読む 60 のファイル）を UID 1000 で走らせた（記録だけ。B には push していない）。

| 木 | 結果 |
|---|---|
| B の `cfe6781` のまま | 1239 passed |
| B ＋ この訂正 | 22 failed、86 errors、1265 passed |
| B ＋ この訂正 ＋ B の 2 か所で `preflight_ledger` を渡す（試しの変更。取り込みの案ではない） | 2 failed、1371 passed |

- **VM の外の記録が無い。** B の `tests/support/e6_coordinator.py:685` と `tests/support/e6_replay.py:312` は `RunEvidence` を `preflight_ledger` なしで作る。そのため PF-10 が UNCONFIRMED になり、合成の通しの run が PASS でなく UNCONFIRMED になる。失敗と error の 106 件はこの一つの原因による（`test_d67_b_probes`、`test_d68_b_integration`、`test_d70_b_*`、`test_d72_b_lifecycle`、`test_d74_b_lifecycle_formal`、`test_d76_b_corrections`、`test_d78_b_corrections`、`test_d79f_b_predrive`、`test_d81〜d87_b_*real_replay`、`test_weekend_coordinator`、`test_weekend_integrated`）。replay は export から作り直すので、記録を export に入れるか、replay の入力として別に渡すかを決める必要がある（8 章の 5）。
- **能力の検出。** B だけの `tests/support/e6_capabilities.py` の `pf05` は `daemon_json` を出さない。B の `tests/unit/test_weekend_capabilities.py` の 2 件（`test_discovered_facts_satisfy_the_first_five_items`、`test_text_from_adapters_is_checked_too`）は、承認なしの `judge_preflight` で PF-05 が PASS か FAIL になることを期待しているが、訂正後は UNCONFIRMED になる。`pf05` に `/etc/docker/daemon.json` の読み取りを加え、試験に承認を渡す必要がある。PF-07 の新しい形（`users`、`docker_socket`、`p1_gids`）を出す検出は、B にはまだ無い。
- **合う所。** B の `pf03` は `REQUIRED_UNIT_SETTINGS` の鍵を読むので、`NotifyAccess` は自動で入る。B の `pf01` は tracepoint 5 つを既に読む。`test_d67_b_i2` の RES-PIDS（forked 64、limit 64）は訂正後も通る。`e6_requirements.py` は文の参照だけ。
- **衝突。** A と B が同じ blob なので、`git` の取り込みでは衝突しない見込み。ただし B だけのファイル（上の 2 つ）の変更が要る。

## 10. 確かめた結果

Python 3.12.3、Linux（cloud の container）。commit `501cf44` の git の clone で走らせた（UID 0 は root 所有の clone、UID 1000 は ubuntu 所有の clone）。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=... HOME=...`（D101〜D111 と同じ形）。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。fd の上限は既定（20000）のまま。UID 0 の basetemp は root 所有 0700 の `/root/w53-bt0` の下。

| 確認 | UID 0 | UID 1000 |
|---|---|---|
| 既定の試験の集合 | 5751 passed、1 failed、141 deselected | 5752 passed、141 deselected |
| 上の 1 failed（`test_wp08_nonroot.py::test_reads_writes_and_refusals_as_a_non_root_user`）の単独の再実行 | 1 passed | — |
| E-6 の判定器の試験（既存の 27 ファイル＋新しい試験） | 885 passed、3 deselected | 885 passed、3 deselected |
| 新しい試験（訂正後） | 134 passed | 134 passed |
| 新しい試験（凍結 `dfe1e09`） | 104 failed、30 passed | 104 failed、30 passed |
| 変異（37） | 37 を検出、生き残り 0 | — |

- `wp08` の失敗は環境による。この試験は root から `nobody`（UID 65534）に落として venv の python を起動する。venv と clone を置いた `/home/ubuntu` が 0750 なので、`nobody` が辿れず `PermissionError` になった。venv と clone を `/opt/w53`（誰でも読める）に写して同じ試験を単独で走らせ、通った。試験も判定器も変えていない。
- `wp10` は既定の fd の上限で通った。`ulimit -n 1024` での単独の実行は要らなかった。

静的な検査（commit `501cf44` の clone で）：

| 検査 | 結果 |
|---|---|
| `ruff format --check .` | 385 files already formatted（rc 0） |
| `ruff check .` | All checks passed（rc 0） |
| `mypy` | no issues found in 385 source files（rc 0） |
| `PYTHONPATH=src lint-imports` | Contracts: 10 kept, 0 broken（rc 0） |
| `tools/secret_scan.py --mode worktree／index／commit` | すべて rc 0 |

### 10.1 最初の回帰の実行（記録）

最初の実行は、`git archive` で取り出した木（git の repository でない）で、UID 0 は `-m` なし、UID 1000 は `runuser -u ubuntu` と `-m "not privileged"` で走らせた。

- **UID 0 は、`privileged` の印の付いた試験も走らせた。** 指示の「特権の試験はしない」と、これまでの回帰の形（両 UID で `not privileged`）に反する。走ったのは container の中の一時のディレクトリでの `chown`・`mknod`（文字の装置）の試験で、VM・外部・課金にはかかわらない。2 回目の実行（上の表）は `not privileged` で走らせ直した。
- 失敗はすべて環境によるものだった。UID 0（5754 passed、5 failed）：`secret_scan` の 3 件（git の repository でない）、`wp08`（上と同じ）、`wp10` の 1 件（並行して B の試験を走らせた CPU の競合による時間切れ）。UID 1000（5668 passed、84 failed）：66 件は写した venv の console script の shebang が元の venv（UID 1000 が読めない場所）を指していた（`lint-imports` の `PermissionError`）。約 12 件は `runuser` が PAM を通して fd の上限を 1024 にしたことによる `Too many open files` とその連鎖。3 件は `secret_scan`（git の repository でない）。
  - 注記（W61）：この wp10 の失敗は、W60 で見つけた背景の job の SIGINT が無視される件と同じ原因だった見込みが高い（未確認）。W60 の 17 章（17.6）を参照。
- どの失敗も判定器の訂正とは関係がない。2 回目の実行で、上の環境の原因を取り除いて確かめた。

## 11. 守ったこと、していないこと

- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、課金はしていない。
- `privileged` の印の付いた試験を、最初の回帰の実行の UID 0 で走らせてしまった（10.1）。2 回目の実行では除いた。
- A 枝・B 枝には push していない。B の木での確かめ（9 章）は手元の写しだけで行った。
- subagent は使っていない。
- 実装した agent 自身の確かめであり、独立の審査ではない。取り込みは③の点検の後に①が行う。

---

## 12. W55：判定器の直し2（P112 の直しと、設計担当の決定の追加分。DRAFT）

状態：**DRAFT。** `dev/w-c6-judge` の `ffdd391` の上に積んだ。A 枝・B 枝には取り込んでいない。E-5／E-6 の実行、実の VM、特権の試験、有料の API、課金はしていない。`e6_trust.py` と起動器（D114）のモジュールには触っていない（`git diff --name-only ffdd391..3cb01ff` は下の 4 ファイルだけ）。

### 12.1 起点と範囲

| 項目 | 値 |
|---|---|
| 起点 | `dev/w-c6-judge` の `ffdd391a64e219c2afc02ffb70b92c2084a17c92`（W53） |
| 読んだもの | agent-core-evidence の `claude/p112-evidence`（`adb77ce`）の `reviews/p112/`（`REPORT.md`、`scripts/p112_probe.py`、`scripts/p112_mutate.py` の変異の一覧 K01〜K32）。読んだだけで、変えていない |
| 変えたもの | `tests/support/e6_evidence.py`（判定器）、`tests/support/e6_spec_fixture.py`（よい事実と VM の外の記録を新しい形に）、`tests/unit/test_w53_wc6_judge.py`（試験の補助を新しい形に）、新しい試験 `tests/unit/test_w55_wc6_judge2.py`、この文書 |
| 判定器の blob | 凍結 `26c114a851699c7de583cc0f1c875893bd4e1b7b`（`ffdd391`）→ 訂正後 `88fe7622f78c3ec3603417b0cb03723aca253603` |
| 新しい試験の blob | `1e5a20404b8e70850c649f45d38f4c1c3ce7723a`（93 件） |

### 12.2 直しごとの再現・訂正・試験・変異

再現は、凍結 `ffdd391` の clone で P112 の probe（153 ケース）を両 UID で走らせて行った。出力は P112 の `probe_ffdd391_0` と同じだった（UID 0 と UID 1000 でも同じ）。

| # | 凍結 `ffdd391` での再現 | 訂正 | 試験（`test_w55_wc6_judge2.py`） | 変異 |
|---|---|---|---|---|
| F1 | ADV `PF12-sticky-flag-true-mode-0777` と `-777` が PASS | sticky を mode の bit（`0o1000`）から決める。旗は一致の確かめだけに使い、どちら向きの食い違いも FAIL（`an ancestor's mode and sticky flag disagree`）。mode は 4 桁の 8 進数だけ（`_mode4`）。3 桁は「祖先の形の不正」で FAIL | `test_f1_pf12_sticky_is_the_mode_bit_and_the_flag_must_agree`（"0777"＋旗 true、"777"＋旗 true、"1777"＋旗 false、"0755"＋旗 true など、計 10 件）、`test_f1_..._owned_by_another_user_is_unsafe` | K15（W55 の形に合わせた：sticky を旗から取る）、N01（3 桁を許す）、N02（食い違いの確かめを消す）、N03（W53 の片方向に戻す）、W53 の M30（合わせた） をすべて殺した |
| F2 | 8 件の生き残り（P112） | 判定器は K15 を除いて既に正しく落とす（P112 の記録どおり）。守りを固定する試験を加えた | K10：`test_f2_k10_a_key_twice_in_one_option_is_malformed`（`name=apparmor,name=userns` など、計 3 件。理由の文まで確かめる）。K18：`test_f2_k18_the_area_must_be_a_directory`。K20：`test_f2_k20_an_empty_manifest_is_no_manifest`。K23：`test_f2_k23_an_extra_procedure_is_not_the_three_procedures`。K24：`test_f2_k24_unit_settings_are_compared_with_their_types`（`KillSignal` が数の 9 ほか）と `test_f2_k24_a_value_of_another_type_equal_as_text_is_not_the_setting`。K25：`test_f2_k25_res_pids_limit_is_exactly_the_text_64`（`"064"` など、計 5 件。`judge_isolation` と `judge_independent` の両方）。K31：`test_f2_k31_j1_identity_is_never_taken_from_the_killed_event_itself` | 8 件とも殺した（12.5）。K15 は F1 の試験で殺した |
| F3 | ADV `PF07-gids-omit-primary` が PASS | 各役の主の group を必須の欄（`groups[役].primary`）にし、所属の一覧（`gids`）に含まれることを確かめる。空の一覧は「示されていない」で FAIL。古い `p1_gids` の形は FAIL（全ての役の group が要る） | `test_f3_pf07_every_role_shows_its_groups_with_its_primary`（5 件）、`test_f3_pf07_the_socket_in_p1s_primary_group_is_reached`、`test_f3_pf07_the_old_p1_gids_form_is_refused` | N04（主の group が一覧に無くても通す）、N05（`p1_gids` を許す）を殺した |
| I1 | N-D7-e6（`["name=userns"]` だけ）が PASS | 設計担当の決定（下の PF-05）として実装。構造の不正（`_security_options` が `None`）は FAIL、AppArmor・seccomp の項目の形が不明なら UNCONFIRMED。問題が複数ある時は FAIL を優先（`_worst`） | `test_i1_pf05_apparmor_and_seccomp_are_required`（8 件）、`test_i1_pf05_an_unknown_form_is_unconfirmed_not_pass`（6 件）、`test_i1_pf05_docker_default_seccomp_profiles_pass`（2 件） | N19〜N29 を殺した |
| I2 | — | `users` の項目は `{name, uid}` のまま。新しい事実は別の鍵（`groups`・`docker_group_gid`・`protected_stores`）に置いた | `test_i2_pf07_the_users_entries_stay_name_and_uid` | （W53 の M04〜M06 が引き続き殺される） |
| I3 | PF11-ok が VM の外の記録なしで PASS | 設計担当の決定（下の PF-11）として実装 | `test_i3_*`（7 件） | N16〜N18 を殺した |
| I4 | X1 の理由が `the DS UID is not shown (PF-07: the users are not the approved roles)` | PF-07 の項目そのものが無い時は `the DS UID is not shown (PF-07 is not shown)` | `test_i4_x1_without_pf07_says_pf07_is_not_shown` | N30 を殺した |
| I5 | ADV `raw-dict-expected` が `AttributeError` | `judge_preflight` は `PreflightExpected` でない `expected` を承認なしとして扱う（承認の要る項目は UNCONFIRMED） | `test_i5_only_an_approved_expectation_is_an_approval`（生の dict と、同じ欄を持つ別の object） | N31 を殺した |
| I6 | `expected/space-version`（`" "`）を受け入れる | `_name`：空でなく、前後に空白の無い文字列。利用者の名前、Docker の版、保管の承認の参照に使う | `test_i6_a_blank_or_padded_name_is_refused`（7 件） | N32・N33 を殺した |
| PF-11（決定） | VM の外の記録と照らさない | 承認した仕様の値と照らした後、`ledger["PF-11"]["procedure_sha256"]`（三つの鍵ちょうど、どれも 64 桁の 16 進数）と照らす。記録が無い・形が違う → UNCONFIRMED（`no out-of-VM record of the procedure digests`）。食い違う → FAIL（`a procedure differs from the out-of-VM record`）。仕様との食い違いは記録が無くても FAIL | `test_i3_*` | N16〜N18 |
| PF-07（決定） | p1 だけを判定 | p1・p2・collector・authority・harness のどれも `docker_group_gid` の group に入っていない（`P1 is in the docker group` など）、所有者・group・other の bit から socket に書けない（`... can reach the Docker socket`）。ds は判定しない（W51 項目 6 の一覧のとおり）（**W56 で訂正**：役が逆だった。docker group に入るのは承認した役（p2）だけで、ds を含むほかの役は入らない。13 章）。harness の UID と group から、`protected_stores` の `authority_store`（ディレクトリ：r か x で読めるとする）と `anchor_key`（ファイル：r）を読めない（`the harness can read the ...`）。置き場は `path`（絶対パス）・`is_dir`・`uid`・`gid`・4 桁の `mode` ちょうど。欠ければ FAIL | `test_pf07_*`（7 つの関数、24 件） | N06〜N15 |
| PF-05（決定） | AppArmor・seccomp を要求しない | `name=apparmor`（鍵は `name` だけ）と `name=seccomp,profile=<既定>`（`builtin` か `default`）を必須。新しい事実 `docker_default_profile`（`/sys/kernel/security/apparmor/profiles` の行）が `docker-default (enforce)`。無い・`unconfined`・`complain` などは FAIL、形が不明は UNCONFIRMED | I1 の試験 | N19〜N29 |

陽性のケース：`test_the_decided_layout_passes_every_judged_item` が、決まった配置の事実（PF-01・03・05・06・07・10・11・12）ですべて PASS になることを確かめる。

### 12.3 P112 の probe を新しい木で走らせた結果

`p112_probe.py` を、`3cb01ff` の clone で両 UID で走らせた。153 ケース。UID 0 と UID 1000 の出力は、`euid` の欄を除いて同じ。凍結 `ffdd391` と比べて結果が変わったのは 11 ケースで、どれも閉じた側への変化である。

| ケース | 凍結 | 新しい木 | 理由 |
|---|---|---|---|
| ADV `PF12-sticky-flag-true-mode-0777` | PASS | FAIL | `an ancestor's mode and sticky flag disagree`（F1） |
| ADV `PF12-sticky-flag-true-mode-777` | PASS | FAIL | `an ancestor is malformed or out of order`（F1） |
| ADV `PF07-gids-omit-primary` | PASS | FAIL | 古い `p1_gids` の形（F3。新しい形では下の補いの probe で FAIL） |
| ADV `raw-dict-expected` | EXCEPTION | UNCONFIRMED | I5 |
| `expected/space-version` | ACCEPTED | BoundsError | I6 |
| P109N `N-D7-e6` | PASS | FAIL | `AppArmor is not among the security options`（I1） |
| ADV `PF05-opt-eq-in-value` | PASS | FAIL | AppArmor が無い（PF-05 の決定） |
| P109N `N-D2-ok`（対照） | PASS | FAIL | 古い `p1_gids` の形。probe の事実が新しい必須の欄を持たない |
| ADV `PF07-p1-owner-mode-0060` | PASS | FAIL | 同上 |
| P109N `N-D7-ok`（対照） | PASS | FAIL | `docker_default_profile` が無い |
| T17F3 `PF11-ok`（対照） | PASS | UNCONFIRMED | probe が VM の外の PF-11 の記録を渡さない |

最後の 4 つは、P112 の probe の事実が W55 の新しい必須の欄を持たないことによる。そこで、PF-07・PF-05・PF-11 のケースを新しい形で書き直した補いの probe（`w55_probe_newform.py`、13 ケース。値は P112 の probe と同じ）を両 UID で走らせた。出力は両 UID で同じ。

| ケース | 結果 |
|---|---|
| `N-D2-ok/new`（6 つの役、新しい形） | PASS |
| `PF07-p1-owner-mode-0060/new`（p1 が所有、所有者の bit 0、group rw、p1 がその group。POSIX では届かない） | PASS |
| `PF07-gids-omit-primary/new` | FAIL（`the groups of p1 are not shown with its primary group`） |
| `PF07-socket-in-primary/new`（socket の group が p1 の主の group） | FAIL（`P1 can reach the Docker socket`） |
| `PF07-harness-in-docker/new` | FAIL（`harness is in the docker group`） |
| `PF07-harness-reads-key/new`（鍵が 0444） | FAIL（`the harness can read the anchor_key`） |
| `N-D7-ok/new` | PASS |
| `N-D7-e6/new` | FAIL（AppArmor が無い） |
| `PF05-opt-eq-in-value/new`（`profile=a=b`） | UNCONFIRMED（`the seccomp profile is not a known default profile`） |
| `PF05-complain/new` | FAIL（強制でない） |
| `PF11-ok/new`（記録あり） | PASS |
| `PF11-no-record/new` | UNCONFIRMED |
| `PF11-record-differs/new` | FAIL |

### 12.4 試験

| 試験 | 凍結 `ffdd391` | 訂正後 `3cb01ff` |
|---|---|---|
| `test_w55_wc6_judge2.py`（93 件） | 64 failed、29 passed（両 UID で同じ） | 93 passed（両 UID） |
| `test_w53_wc6_judge.py`（135 件。新しい形に合わせた） | —（凍結では W53 の形の補助で 134 件が通る） | 135 passed |

凍結で通る 29 件は、F2 の守りを固定する試験（凍結の判定器も正しく落とすもの。変異で確かめた。12.5）と、正しい側の対照（"1777"＋旗 true、"0777"＋旗 false の不安全など）である。

### 12.5 変異

| 集合 | 当て方 | 結果 |
|---|---|---|
| P112 の K01〜K32（32 件。K04・K05・K06・K13・K14・K15・K27 の 7 件は W55 のコードの形に合わせた）＋ W55 の N01〜N33（33 件） | 訂正後の木の写しに一つずつ当て、W53 と W55 の試験を走らせる。生き残れば E-6 の全試験（31 ファイル）を走らせる | 65 件すべてを殺した |
| W53 の M01〜M37（M02・M03・M11・M25・M30 の 5 件を合わせた） | 同上（W53 と W55 の試験） | 37 件すべてを殺した |
| P112 の生き残り 8 件のうち F1 以外の 7 件（K10・K18・K20・K23・K24・K25・K31） | **凍結 `ffdd391` のコード**にそのまま当て、W55 の F2 の試験だけ（凍結で 15 件すべて通る）を走らせる | 7 件すべてを殺した |

- 最初の実行では 3 件が生き残った（K24、N29、N31）。それぞれに試験を加えた（12.2）。
- **K24 は JSON の値では等価な変異である。** `dict(settings) != REQUIRED_UNIT_SETTINGS` でも、数の `9` は文字列の `"9"` と等しくならない（必要な値はすべて文字列）。P112 の書いた壊れ方（`KillSignal` が数の 9）は、K24 でも落ちる。違いが出るのは、文字列の部分型の値だけである。そこで、`str` の部分型の値で K24 を殺す試験を加えた。事実は JSON から来るので、実害の無い差である。
- N29（seccomp の項目の知らない鍵を許す）と N31（同じ欄を持つ別の object を承認とする）には、知らない鍵の試験と、別の object の試験を加えた。

### 12.6 既存の試験と fixture の合わせ込み

- `e6_spec_fixture.py`：`good_items()` の PF-07 を新しい形（`groups`・`docker_group_gid`・`protected_stores`）に、PF-05 に `docker_default_profile` を加えた。`good_ledger()` に PF-11 の記録を加えた。
- `test_w53_wc6_judge.py`：補助（`_pf07`・`_pf05`・`LEDGER`）を新しい形にした。D2-f（p1 が socket の group、group が書ける）の理由の文は、socket の group が docker group なので `P1 is in the docker group` になった（group の所属を先に判定する）。docker group でない group が socket を持つケースを加え、そちらは `P1 can reach the Docker socket`。「group が読めて書けない socket は安全」の試験は、p1 が docker group に入ると決定により FAIL なので、socket の group を docker group でない group（998）にした。
- 期待を緩めた試験は無い。

### 12.7 止めて判断を仰ぐ点

1. **PF-07 の事実の形。** `groups`（6 つの役の主の group と一覧）、`docker_group_gid`、`protected_stores` を必須にし、古い `p1_gids` の形は FAIL にした。点検（W51 項目 6）はこの形で出す必要がある。B の能力の検出にはまだ無い。
2. **ds と docker group。** W51 項目 6 の一覧（p1・p2・collector・authority・harness）に従い、ds は判定していない（docker group にいても PASS）。ds も外すべきか。（**W56 で訂正**：この判断の前提が逆だった。p2 だけが docker group に入り、ds を含むほかの役は入らない。13 章）
3. **harness の「読める」の定義。** ディレクトリは r か x（検索）があれば読めるとした（`0701` も FAIL）。名前を知っていれば中のファイルを開けるので、閉じた側に倒した。ACL は見ない。
4. **PF-05 の既定の seccomp の profile と AppArmor の行。** 既定と数える profile を `builtin` と `default`、強制でない mode を `complain`・`kill`・`unconfined`・`prompt` とした。Docker と kernel が出す文字列の正確な形は実の環境で確かめていない【推測】。違えば UNCONFIRMED に倒れる（PASS にはならない）。
5. **PF-11 の VM の外の記録の形。** `{"PF-11": {"procedure_sha256": {"destruction", "stop_test", "vm_lifetime"}}}`。誰が書き、どう渡すか。B の coordinator と replay は記録を運ばない（9 章の問題が PF-11 にも及ぶ）。
6. **socket の mode の桁。** PF-12 と `protected_stores` は 4 桁に限ったが、Docker の socket の mode は 3 桁も受ける（setuid などの bit が判定に関わらないため）。揃えるか。
7. **P112 の probe の対照。** 新しい必須の欄が無いので、P112 の probe の PF-07・PF-05・PF-11 の対照は FAIL か UNCONFIRMED になる（12.3）。③の次の点検は、補いの probe の形（新しい事実）を使う必要がある。

### 12.8 B への取り込みの注意（追加）

- B の `e6_capabilities.py` の `pf05` は `daemon_json` に加えて `docker_default_profile` も出さない。`pf07` に当たる検出（`groups`・`docker_group_gid`・`protected_stores`）も無い。
- B の coordinator と replay は、VM の外の記録（PF-10 に加えて PF-11）を運ばない。W53 の 9 章の決定が要る。
- B の木での試しは、W55 ではしていない。

### 12.9 確かめた結果

Python 3.12.3、Linux（cloud の container）。commit `3cb01ff` の git の clone で走らせた（UID 0 は root 所有の clone、UID 1000 は UID 1000 所有の clone。どちらも誰でも辿れる `/opt/w55` の下）。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=... HOME=...`。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。UID 0 の basetemp は root 所有 0700 の `/root/w55-bt0` の下。

| 確認 | UID 0 | UID 1000 |
|---|---|---|
| 既定の試験の集合 | 5846 passed、141 deselected（rc 0） | 5846 passed、141 deselected（rc 0） |
| E-6 の判定器の試験（`e6_` を読む 31 ファイル） | 1017 passed、3 deselected | 1017 passed、3 deselected |
| `test_w55_wc6_judge2.py`（訂正後） | 93 passed | 93 passed |
| `test_w55_wc6_judge2.py`（凍結 `ffdd391`） | 64 failed、29 passed | 64 failed、29 passed |
| P112 の probe（153 ケース）と補いの probe（13 ケース） | 12.3 の表 | UID 0 と同じ |
| 変異（65 ＋ 37 ＋ 凍結の 7） | すべて殺した | — |

静的な検査（commit `3cb01ff` の clone で。`tools/secret_scan.py` は文書の commit の後にも走らせた）：

| 検査 | 結果 |
|---|---|
| `ruff format --check .` | 386 files already formatted |
| `ruff check .` | All checks passed |
| `mypy` | no issues found in 386 source files |
| `PYTHONPATH=src lint-imports` | Contracts: 10 kept, 0 broken |
| `tools/secret_scan.py --mode worktree／index／commit` | すべて rc 0 |

- W53 の時の `wp08` の失敗（`/home/ubuntu` が 0750）は、clone を `/opt` の下に置いたので起きなかった。

### 12.10 守ったこと、していないこと

- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、特権の試験、課金はしていない。試験は `-m "not privileged and not sandbox and not simulation and not e5 and not e6"` で走らせた。
- A 枝・B 枝には push していない。`e6_trust.py` と起動器のモジュールには触っていない。
- subagent は使っていない。
- 実装した agent 自身の確かめであり、独立の審査ではない。

## 13. W56：PF-07 の docker group の役の逆転の訂正と、W55 の判断の反映（DRAFT）

状態：**DRAFT。** `dev/w-c6-judge` の `e58ba24` の上に積んだ。A 枝・B 枝には取り込んでいない。E-5／E-6 の実行、実の VM、特権の試験、有料の API、課金はしていない。`src/`、`e6_trust.py`、`e6_launcher.py` には触っていない（`git diff --name-only e58ba24..ae4ee71` は下の 5 ファイルだけ）。

### 13.1 起点と範囲

| 項目 | 値 |
|---|---|
| 起点 | `dev/w-c6-judge` の `e58ba24`（W55） |
| 誤りの指摘 | 設計担当が W55 の確認で見つけた。W55 の PF-07 は p2 を「docker group にいたら FAIL」とし、ds を判定しなかった。正しい配置が FAIL になり、ds が docker group にいても PASS になる（開いた側の穴） |
| 根拠（A `impl/phase-2-evaluation` の `d738f1b` で確かめた） | Docker の socket を使うのは P2 だけ：`src/agent_core_broker/__main__.py:61`（`--docker-socket`）、`src/agent_core_broker/docker_api.py:30`（`DEFAULT_SOCKET`）。DS は Docker に触れない：`src/agent_core_supervisor/__init__.py:3`。E-5 の配置：`docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` 230 行（`agentcore-p2` だけ `docker` の群）・80 行（DS は docker の群になく、Docker のソケットに接続できない）。`DEADLINE_SUPERVISOR_DESIGN.md` 26 行（Docker API は P2 だけが持つ）・172 行（DS は Docker API を持たない） |
| 変えたもの | `tests/support/e6_evidence.py`（判定器）、`tests/support/e6_spec_fixture.py`（承認の値とよい事実）、`tests/unit/test_w53_wc6_judge.py` と `tests/unit/test_w55_wc6_judge2.py`（W55 の逆の決定を書いた試験を直した）、新しい試験 `tests/unit/test_w56_wc6_judge3.py`、この文書 |
| 判定器の blob | 凍結 `88fe7622f78c3ec3603417b0cb03723aca253603`（`e58ba24`）→ 訂正後 `878564ab1aa43ad9953f3e6a40cf0a802e426d9f` |
| 新しい試験の blob | `77d65a833aab4d1e31ddf2d416c2f2317db3757f`（37 件。凍結の判定器でもそのまま走るよう、自己完結にした） |

### 13.2 訂正の中身

1. **PF-07 の docker group（W56 の直し 1）**
   - `preflight_expected` に任意の欄 `docker_socket_roles` を加えた（`PreflightExpected.docker_socket_roles`）。承認した役の名前の一覧で、今の承認は `["p2"]`。一覧でない、空、知らない役、文字列でない、重複 → `BoundsError`（承認を読む時に拒む）。
   - 一覧の外の役（ds・p1・collector・authority・harness）が docker group にいる → FAIL（`DS is in the docker group` など）。所有者・group・mode から socket に届く → FAIL（`... can reach the Docker socket`）。
   - 一覧の役（p2）が docker group にいない → FAIL（`P2 is not in the docker group`）。socket に届かない → FAIL（`P2 cannot reach the Docker socket`）。正しい配置で E-6 が動かないため。
   - 承認の値が無い → UNCONFIRMED（`no approved roles for the Docker socket`）。ほかに FAIL があれば FAIL を優先する（`_worst`）。
   - `p1_reaches_docker_socket` は真偽値か欠けているかに限る。それ以外は FAIL。真で p1 が一覧の外なら FAIL。
   - 役を順に見る（`ROLE_ORDER`：p1・p2・ds・collector・authority・harness）。W55 の `NOT_IN_DOCKER` は消した。
2. **harness の「読める」（W55 の判断 3）**
   - r か x のどちらかで「読める」とする決め方は、そのまま。
   - `protected_stores` の各項目に任意の欄 `extended_acl`（真偽値）を加えた。真偽値でない → FAIL（形の不正）。
   - mode が読みを許す → ACL によらず FAIL。mode は許さないが、ACL の事実が無い → UNCONFIRMED（`the ACL of the anchor_key is not shown` など）、拡張の ACL がある → UNCONFIRMED（`the anchor_key has an extended ACL` など）。
3. **Docker の socket の mode（W56 の直し 3）**：4 桁の 8 進数に限った（`_mode4`。PF-12 と置き場に合わせた）。3 桁などは「socket の所有者・group・mode の形の不正」で FAIL。3 桁を受けていた `_mode` は消した。

### 13.3 再現（凍結 `e58ba24`）と訂正後

`/opt/w56/scripts/w56_repro.py` で、各木の受ける形の事実を作って PF-07 を判定した（凍結の木では `docker_socket_roles` と `extended_acl` を渡せないので、その形で作る）。UID 0 と UID 1000 の出力は、`euid` の欄を除いて同じ。

| # | ケース | 凍結 `e58ba24` | 訂正後 `ae4ee71` |
|---|---|---|---|
| R1 | E-5 の配置（p2 だけが docker group） | **FAIL**（`P2 is in the docker group`） | PASS |
| R2 | W55 の「正しい」配置（ds が docker group、p2 はいない） | **PASS** | FAIL（`P2 is not in the docker group`） |
| R3 | ds と p2 が docker group | FAIL（P2 の理由） | FAIL（`DS is in the docker group`） |
| R4 | 誰も docker group にいない | **PASS** | FAIL（`P2 is not in the docker group`） |
| R5 | socket の mode が `"660"` | FAIL（P2 の理由に隠れる） | FAIL（形の不正） |
| R6 | ACL の事実が無い | FAIL（P2 の理由に隠れる） | UNCONFIRMED（`the ACL of the anchor_key is not shown`） |
| R7 | 承認の値が無い | FAIL（P2 の理由） | UNCONFIRMED（`no approved roles for the Docker socket`） |
| R5b | 凍結が受ける配置で socket が `"660"` | **PASS** | FAIL（形の不正） |
| R6b | 凍結が受ける配置で ACL の事実が無い | **PASS** | FAIL（`P2 is not in the docker group`） |

### 13.4 試験

| 試験 | 凍結 `e58ba24` | 訂正後 `ae4ee71` |
|---|---|---|
| `test_w56_wc6_judge3.py`（37 件） | 28 failed、9 passed（両 UID で同じ） | 37 passed（両 UID） |
| `test_w53_wc6_judge.py`（135 件）＋`test_w55_wc6_judge2.py`（92 件） | — | 227 passed |

- 凍結で通る 9 件：p1 が docker group にいれば FAIL（W55 でも正しかった）、形の違う承認の値 5 件（凍結は未知の鍵として拒むので、理由は違うが `BoundsError` になる）、socket の mode の `"06600"`・`"0o660"`・`""`（凍結の `_mode` も拒む）。
- 主な試験：正しい配置で PASS、一覧の外の役が docker group で FAIL（ds・p1・collector・authority・harness）、一覧の外の役が socket に届けば FAIL（所有者として、別の group として）、p2 が docker group にいないで FAIL、p2 が届かないで FAIL、役は承認の値から取る（`["p2", "ds"]` なら ds が入って PASS、ds がいないと FAIL）、承認の値の欠けで UNCONFIRMED、FAIL が UNCONFIRMED に勝つ、形の違う承認の値、P1 の主張の形、ACL の欠け・拡張・形、r か x の規則、socket の mode の 4 桁。
- W53・W55 の試験の直し：W55 の逆の決定を書いた試験（`test_pf07_no_role_but_the_ds_is_in_the_docker_group` など 3 つ）を、正しい決定の試験（`test_pf07_no_role_but_p2_is_in_the_docker_group` など）に置き換えた。補助（承認の値、p2 の docker group、`extended_acl: False`）を新しい形にした。「group が読めて書けない socket は安全」の試験は、socket の所有者を p2 にした。期待を緩めた試験は、決定の訂正のほかには無い。

### 13.5 変異

| 集合 | 当て方 | 結果 |
|---|---|---|
| W56 の V01〜V20 | 訂正後の木の写しに一つずつ当て、W53・W55・W56 の試験を走らせる。生き残れば E-6 の全試験（32 ファイル）を走らせる | 最初の実行で 19 件を殺した。V18（P1 の主張が真偽値でない時の確かめを消す）が生き残った。`test_a_malformed_p1_reach_claim_fails`（`0`・`""`・`None`・`"no"`・`1`）を加え、殺した |
| W55 の K01〜K32・N01〜N33（65 件） | 同上 | 58 件を殺した。7 件（K06・N06〜N09・N11・N12）は、消したコード（`NOT_IN_DOCKER`、W55 の `_pf07` の終わり）を狙うので当たらなかった。W56 のコードに合わせた K06a・N06a〜N09a・N11a・N12a を作り、すべて殺した |
| W53 の M01〜M37 | 同上 | 36 件を殺した。M02 は消したコードを狙うので当たらなかった。合わせた M02a を殺した |

V01〜V20 の中身：承認の値を無視して p2 を決め打ち、承認の値の欠けを PASS、W55 の逆の決定に戻す、役の 4 つの枝をそれぞれ消す、ds を役の順から落とす、3 桁の mode を許す、ACL の欠け・拡張・形の確かめを消す、最初の問題を採る、知らない・空・重複の役を許す、P1 の主張、主張の形、socket の形の不正、承認の値を読まない。

### 13.6 計画書の直し（`dev/plan-c-sg1` の `541067b` の上の `0a37c0a`）

- W49：W-C6 の受入の基準と中身（6.1）を「`docker` group に入るのは p2 だけ。ds を含むほかの役は入らない」に直した。5.4 の項目 6 も合わせた。
- W50：1.1 に「`docker` group の所属」の行を加え、根拠の文書と行を書いた。**構築の段には、p2 を `docker` group に加える手順がどこにも無かった**（ds を加える手順も無かった）。BC-5 に、Docker を入れた後に p2 だけを加え、`getent group docker` と socket の `stat` を記録する手順を加えた。BC-3 には、ここでは誰も加えないことを書いた（group は BC-5 でできる）。確かめの中で、**p2 を `agentcore-ds` の group に加える手順も無い**ことに気づき、BC-3 に加えた（DS の socket のディレクトリは `Group=agentcore-ds`・`RuntimeDirectoryMode=0750`。A の unit 13・54・55 行、E5_E6 計画 230 行）。1.3 と 4 章の 7 行も合わせた。
- W51：項目 6（読むもの・期待・止め方・事実の形・判定器との食い違い）、5 章の PF-07 の行、7 章に W51-D14（7.1 も）を直した・加えた。W55 の判断 4（seccomp・AppArmor の正確な文字列は段階 3 で確かめる）を項目 5 と 8 章に、判断 5（PF-11 の運用者の記録は E-6 の独立の担当が VM の外で書き、別の入力として渡す）を項目 12 と 3.4 に書いた。

### 13.7 止めて判断を仰ぐ点

1. **p2 と `agentcore-ds` の group（W50 BC-3）。** E-5 の配置（E5_E6 計画 230 行）に合わせて加えたが、W56 の指示の範囲（docker group）の外である。採るか。判定器はこの group を判定しない。
2. **承認の値の欠けは UNCONFIRMED。** 欄を任意にしたので、古い承認の文書でも読める。その時の PF-07 は UNCONFIRMED になる（PASS にはならない）。必須の欄にするか。
3. **ACL の事実の取り方。** 点検が `extended_acl` をどう出すか（`getfacl` など）は確かめていない【推測】。事実が無ければ UNCONFIRMED に倒れる。

### 13.8 確かめた結果

Python 3.12.3、Linux（cloud の container）。commit `ae4ee71` の git の clone で走らせた（UID 0 は root 所有の clone、UID 1000 は UID 1000 所有の clone。どちらも誰でも辿れる `/opt/w56` の下）。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=... HOME=...`。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。UID 0 の basetemp は root 所有 0700 の `/root/w56-bt0` の下。

| 確認 | UID 0 | UID 1000 |
|---|---|---|
| 既定の試験の集合 | 5882 passed、141 deselected（rc 0） | 5882 passed、141 deselected（rc 0） |
| E-6 の判定器の試験（`e6_` を読む 32 ファイル） | 1053 passed、3 deselected | 1053 passed、3 deselected |
| `test_w56_wc6_judge3.py`（訂正後） | 37 passed | 37 passed |
| `test_w56_wc6_judge3.py`（凍結 `e58ba24`） | 28 failed、9 passed | 28 failed、9 passed（失敗の一覧も同じ） |
| 再現（13.3 の 9 ケース） | 13.3 の表 | UID 0 と同じ |
| 変異（20 ＋ 65 ＋ 37 と、合わせた 9） | 13.5 の表 | — |

静的な検査（commit `ae4ee71` の clone で。`tools/secret_scan.py` は文書の commit の後にも走らせた。W55 の実行の記録では `rc` が `tail` の終了の状態を写していたので、W56 では secret_scan そのものの終了の状態を取るように直した）：

| 検査 | 結果 |
|---|---|
| `ruff format --check .` | 387 files already formatted |
| `ruff check .` | All checks passed |
| `mypy` | no issues found in 387 source files |
| `PYTHONPATH=src lint-imports` | Contracts: 10 kept, 0 broken |
| `tools/secret_scan.py --mode worktree／index／commit` | すべて rc 0 |

### 13.9 守ったこと、していないこと

- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、特権の試験、課金はしていない。試験は `-m "not privileged and not sandbox and not simulation and not e5 and not e6"` で走らせた。
- A 枝・B 枝には push していない。`src/`、`e6_trust.py`、`e6_launcher.py` には触っていない。
- subagent は使っていない。
- 実装した agent 自身の確かめであり、独立の審査ではない。

## 14. W57：P114 の直し（J1〜J4・PL4）と I3（DRAFT）

状態：**DRAFT。** `dev/w-c6-judge` の `8effd42` の上に積んだ（判定器と試験の commit `b70bbe7`、この章の commit はその次）。A 枝・B 枝には取り込んでいない。E-5／E-6 の実行、実の VM、特権の試験、有料の API、課金はしていない。`src/`、`e6_trust.py`、`e6_launcher.py`、`e6_c6.py` には触っていない（`git diff --name-only 8effd42..b70bbe7` は下の 7 ファイルだけ）。

### 14.1 起点と範囲

| 項目 | 値 |
|---|---|
| 起点 | `dev/w-c6-judge` の `8effd42`（W56） |
| 読んだもの | agent-core-evidence `claude/p114-evidence`（`ebd1644`）の `reviews/p114/`（報告、probe、変異の一覧）。`SHA256SUMS` は一致した |
| 指摘 | P114 の J1〜J4（判定器）、PL4（PF-07 の group の所属）、I3（この文書の 12 章の 2 か所）。PL1〜PL3 は計画書（14.6） |
| 変えたもの | `tests/support/e6_evidence.py`（判定器）、`tests/support/e6_spec_fixture.py`（承認の値とよい事実）、`tests/unit/test_w53_wc6_judge.py`・`test_w55_wc6_judge2.py`・`test_w56_wc6_judge3.py`（新しい形に合わせた）、新しい試験 `tests/unit/test_w57_wc6_judge4.py`、この文書 |
| 判定器の blob | 凍結 `878564ab1aa43ad9953f3e6a40cf0a802e426d9f`（`8effd42`）→ 訂正後 `ea066c2c52c5f0d8a538ec2106715d4d56995387` |
| 新しい試験の blob | `34e54834a499dfd7f4fbc48f0cd18533724f4712`（33 の関数、117 件。凍結の判定器でもそのまま走るよう、自己完結にした） |

### 14.2 訂正の中身

1. **J1：Docker の socket の ACL。** socket の欄は `uid`・`gid`・`mode` と任意の `extended_acl`（真偽値）だけ（`_SOCKET_KEYS`、`_well_formed_acl`）。余分な鍵、真偽値でない `extended_acl` → FAIL（`the Docker socket's owner, group or mode is malformed`）。ACL の事実が無い → UNCONFIRMED（`the ACL of the Docker socket is not shown`）、拡張の ACL がある → UNCONFIRMED（`the Docker socket has an extended ACL`）。mode からの FAIL（役が届く・届かない）が先に立つ（`_worst`）。
2. **J2：承認の役は必須で `["p2"]` ちょうど。** `docker_socket_roles` を `_EXPECTED_KEYS` に入れ、任意の欄の集合を消した。欠ければ `the preflight expectation is malformed`。値は list で `["p2"]` に厳密に等しい（`_strict_equal`。`APPROVED_SOCKET_ROLES`）。それ以外（p1 を含む、全部の役、ds だけ、`["p2","ds"]`、空、重複、`"P2"`、tuple、文字列）は `BoundsError`（`the Docker socket roles are not exactly ["p2"]`）。W56 の「欠ければ UNCONFIRMED」の枝は消した（W56 の判断 2）。
3. **J3：権威の置き場と鍵のパスを承認に持たせる。** `PreflightExpected` に `authority_store_path`・`anchor_key_path` を加え、必須にした。どちらも正規化した絶対のパスで、鍵は置き場の下（`store + "/"` で始まる）。そうでなければ `BoundsError`（`the authority's store and the anchor key below it need their paths`）。事実の側は、形の不正（`uid`・`gid` も 0 以上の整数。bool は不正）→ パスが承認と違う（`the X is not at its approved path`）→ 種類（置き場はディレクトリ、鍵はファイル。`not a directory`／`not a file`）→ harness が読める（`the harness can read the X`）→ 所有者が authority でない（`the X is not owned by the authority`）→ ACL の順に見る。
4. **PL4：`agentcore-ipc` と `agentcore-ds` の所属。** 事実に `ipc_group_gid`・`ds_group_gid` を加えた。無いか 0 以上の整数でない → FAIL（`the agentcore-ipc and agentcore-ds groups are not shown`）。docker・ipc・ds の GID のどれか 2 つが同じ → FAIL（`two of the docker, agentcore-ipc and agentcore-ds groups share a GID`）。`IPC_GROUP_ROLES = {p1, p2}`、`DS_GROUP_ROLES = {ds, p2}` の役が入っていない → FAIL（`P1 is not in the agentcore-ipc group` など）、ほかの役が入っている → FAIL（`DS is in the agentcore-ipc group` など）。役は判定器の定数で、承認の値ではない（14.7）。
5. **J4：P114 の生き残り。** 14.5 の表。

### 14.3 再現（凍結 `8effd42`）と訂正後

`/opt/w57/scripts/w57_repro.py` で、各木の受ける形の事実を作って判定した（凍結の木では新しい欄を渡しても読まない）。UID 0 と UID 1000 の出力は、`euid` の欄を除いて同じ。P114 自身の probe（`p114_probe.py` の写し）も凍結の木で走らせ、P114 の出力と同じ結果を得た（両 UID で同じ）。

| # | ケース | 凍結 `8effd42` | 訂正後 `b70bbe7` |
|---|---|---|---|
| 対照 | E-5 の配置（W57 の事実と承認） | PASS | PASS |
| J1-a | socket に拡張の ACL（`extended_acl: true`） | **PASS** | UNCONFIRMED（`has an extended ACL`） |
| J1-b | socket の ACL の事実が無い | **PASS** | UNCONFIRMED（`is not shown`） |
| J1-c | `extended_acl: "no"` | **PASS** | FAIL（形の不正） |
| J1-d | socket に余分な鍵 | **PASS** | FAIL（形の不正） |
| J1-e | socket が 0666 で拡張の ACL | FAIL（`P1 can reach`） | FAIL（`P1 can reach`。mode の FAIL が先） |
| J2-a〜d | 役が `["p1","p2"]`・全部・`["ds"]`・`["p2","ds"]`（事実はその役が docker group にいる） | **PASS** | `BoundsError`（`not exactly ["p2"]`） |
| J2-e〜g | 空・重複・`"P2"` | `BoundsError`（W56 の理由） | `BoundsError`（`not exactly ["p2"]`） |
| J2-h | 役の欄が無い | **UNCONFIRMED** | `BoundsError`（`malformed`） |
| J3-a | 置き場が別のパス（囮） | **PASS** | FAIL（`not at its approved path`） |
| J3-b | 置き場と鍵の種類が入れ替わる | **PASS** | FAIL（`not a file`） |
| J3-c | 鍵が置き場の外 | **PASS** | FAIL（`not at its approved path`） |
| J3-d | 置き場が root の所有 | **PASS** | FAIL（`not owned by the authority`） |
| J3-e | 鍵が p2 の所有 | **PASS** | FAIL（`not owned by the authority`） |
| J3-f・g | 承認で鍵が置き場の外・パスが無い | （凍結は欄を受けない） | `BoundsError` |
| PL4-a | 二つの GID が無い | **PASS** | FAIL（`not shown`） |
| PL4-b・c | p1・p2 が `agentcore-ipc` にいない | **PASS** | FAIL |
| PL4-d・e | ds・harness が `agentcore-ipc` にいる | **PASS** | FAIL |
| PL4-f | p2 が `agentcore-ds` にいない | **PASS** | FAIL |
| PL4-g・h | p1・collector が `agentcore-ds` にいる | **PASS** | FAIL |
| PL4-i | `agentcore-ipc` の GID が docker の GID と同じ | **PASS** | FAIL（`share a GID`） |

### 14.4 試験

| 試験 | 凍結 `8effd42` | 訂正後 `b70bbe7` |
|---|---|---|
| `test_w57_wc6_judge4.py`（117 件） | 64 failed、53 passed（両 UID で同じ。失敗の一覧も同じ） | 117 passed（両 UID） |
| `test_w53_wc6_judge.py`（135 件）＋`test_w55_wc6_judge2.py`（92 件）＋`test_w56_wc6_judge3.py`（37 件） | — | 264 passed |

- 凍結で通る 53 件：対照、mode からの FAIL（凍結でも正しい）、凍結も別の理由で拒む承認の値（空・重複・知らない役）、凍結も受ける形の J4 の試験の一部（P114 の生き残りの変異は凍結の判定器には無いので、凍結では通るのが正しい）など。
- 主な試験：J1（ACL の欠け・拡張・形・余分な鍵、FAIL が先）、J2（15 の悪い値、欠け）、J3（承認のパスの欠け 2 件と形 11 件、事実の囮・種類・外・所有者 9 件、所有者と group の形 24 件）、PL4（欠け、GID の重複、必須の役、余分な役、GID の形）、J4（14.5）。
- 既存の試験の直し：承認の値に二つのパスを加え、事実に `ipc_group_gid`・`ds_group_gid`・各役の所属（E-5 の配置）を加えた。`extended_acl` を書いていない古い試験の socket は、補助で `extended_acl: False` を足す（J1 の前の試験の意図を保つため）。W56 の「承認の値が無ければ UNCONFIRMED」「役は承認から取る（`["p2","ds"]` で PASS）」の試験は、J2 の決定に合わせて `BoundsError` を確かめる試験に書き換えた。期待を緩めた試験は無い。

### 14.5 J4：P114 の生き残り 11 件

| 変異 | 中身 | 結果 | 殺した試験・理由 |
|---|---|---|---|
| Y29 | PF-06 で親の cgroup を P2 が持っても PASS | 殺した | `test_j4_y29_pf06_the_parent_owned_by_another_role_fails`（p2・p1・collector・authority・harness） |
| Y17 | 置き場のディレクトリを x（検索）だけで読めるとする | 殺した | `test_j4_y17_a_store_the_harness_may_list_is_read`（0704・0740・0770） |
| Y22 | AppArmor の行を前方一致で比べる | 殺した | `test_j4_y22_a_line_that_only_starts_like_enforce_is_unconfirmed`（3 行） |
| Y02 | 所有者に所有者の bit が無いと group・other に落ちる | 殺した | `test_j4_y02_the_owner_class_alone_applies_to_the_owner`（p2 が socket を持ち 0060） |
| Y05 | `groups` に余分な役の鍵 | 殺した | `test_j4_y05_...` |
| Y06 | 役の項目に余分な鍵 | 殺した | `test_j4_y06_...` |
| Y21 | 強制でない mode から `prompt` を落とす | 殺した | `test_j4_y21_prompt_is_not_enforcing` |
| Y23 | 空の profile の行を UNCONFIRMED にする | 殺した | `test_j4_y23_an_empty_profile_line_is_not_shown` |
| Y32 | docker group の GID に bool・負の数 | 殺した | `test_j4_y32_the_docker_group_gid_is_a_count`（True・False・-1） |
| Y33 | 承認の役に `"P2"` のような知らない役 | 殺した | J2 の `test_j2_any_socket_roles_but_exactly_p2_are_refused`（`["P2"]`） |
| Y16 | ファイルを w でも「読める」とする（0o4 → 0o6）。**厳しくする向き** | 生き残った | 同値ではない（harness が書けるだけの鍵を FAIL にする）。判定器は W55 の決定で読みだけを見るので、今の試験では殺せない。W50 BC-10 は「読めず、書けない」と書く。判断を仰ぐ（14.7 の 1） |

### 14.6 変異

| 集合 | 当て方 | 結果 |
|---|---|---|
| P114 の変異（34 件。W57 のコードに合わせて当て直したものを含む：Y11・Y12・Y13・Y15・Y16・Y17・Y33） | 訂正後の木の写しに一つずつ当て、W53〜W57 の試験を走らせる。生き残れば E-6 の全試験を走らせる | 33 件を殺した。Y16（厳しくする向き）が生き残った（14.5） |
| W57 の Z01〜Z30 | 同上 | 最初の実行で 29 件を殺した。Z12（置き場の `gid` に bool を受ける）が生き残った。`test_j3_a_malformed_owner_or_group_of_a_store_fails`（24 件）を加え、殺した |

- 最後の実行（`w57_mutants_final.json`）：64 件のうち 63 件を殺し、Y16 だけが生き残った。
- Z01〜Z30 の中身：J2（W56 の形に戻す、p2 を含めば可、tuple、欠ければ p2）、J3（鍵が置き場の下でなくてよい、`/` の無い前方一致、パスを比べない、置き場だけ比べる、種類・所有者を見ない、root の所有を許す、`gid`・`uid` の bool）、J1（ACL を見ない、欠けだけ・拡張だけを見る、余分な鍵、真偽値でない旗、ACL が FAIL に勝つ）、PL4（欠けを問題にしない、GID の重複、役の集合の変更、必須・余分を見ない、ipc だけ、所属を見ない、GID の形）。
- 注：Z22〜Z25 は役の集合の定数を変える変異で、必須と許可が同時に変わるため、対照（E-5 の配置で PASS）で殺された。純粋に緩める向き（必須を見ない・余分を見ない）は Z26・Z27 で、どちらも PL4 の試験で殺した。
- W53・W55・W56 の変異の集合は、W57 では当て直していない（W57 で変えた PF-07 の部分は、P114 の当て直しと Z の変異で覆った）。

### 14.7 止めて判断を仰ぐ点

1. **harness の書き（Y16）。** W50 BC-10 は「p1・p2・ds・collector・harness から読めず、書けない」と書くが、判定器は読みだけを見る（W55 の決定）。harness が鍵や置き場に書ける配置も PASS になる。書きも FAIL にするか（勧め：する）。W57 では決定の外なので入れていない。
2. **PL4 の役は定数。** `agentcore-ipc` と `agentcore-ds` に入ってよい役は判定器の定数で、`docker_socket_roles` のような承認の値ではない。根拠は A の配置（`os_layout.py` 22〜23 行、DS の unit 13・54・55 行）。承認の値にするか。
3. **パスの食い違いは FAIL。** 置き場や鍵が承認のパスに無い時、事実を読み違えた可能性もあるが、閉じた側として FAIL にした（UNCONFIRMED ではない）。
4. **古い試験の補助。** `extended_acl` を書いていない W53・W55・W56 の試験の socket は、補助で `false` を足した。J1 の意図（欠ければ UNCONFIRMED）は W57 の試験で確かめる。

### 14.8 確かめた結果

Python 3.12.3、Linux（cloud の container）。commit `b70bbe7` の git の clone で走らせた（UID 0 は root 所有の clone、UID 1000 は UID 1000 所有の clone）。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=... HOME=...`。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`、fd の上限は既定のまま。UID 0 の basetemp は root 所有 0700 の `/root/w57-rbt0` の下。

| 確認 | UID 0 | UID 1000 |
|---|---|---|
| 既定の試験の集合 | 5999 passed、141 deselected（rc 0） | 5999 passed、141 deselected（rc 0） |
| E-6 の判定器の試験（`e6_` を読む 33 ファイル） | 1170 passed、3 deselected（rc 0） | 1170 passed、3 deselected（rc 0） |
| `test_w57_wc6_judge4.py`（訂正後） | 117 passed | 117 passed |
| `test_w57_wc6_judge4.py`（凍結 `8effd42`） | 64 failed、53 passed | 64 failed、53 passed（失敗の一覧も同じ） |
| 再現（14.3） | 14.3 の表 | UID 0 と同じ（`euid` を除く） |
| P114 の probe（凍結） | P114 の出力と同じ | UID 0 と同じ |
| 変異（64 件） | 14.6 の表 | — |

静的な検査（commit `b70bbe7` の clone で。`tools/secret_scan.py` は文書の commit の後にも走らせた）：

| 検査 | 結果 |
|---|---|
| `ruff format --check .` | 388 files already formatted |
| `ruff check .` | All checks passed |
| `mypy` | no issues found in 388 source files |
| `PYTHONPATH=src lint-imports` | Contracts: 10 kept, 0 broken |
| `tools/secret_scan.py --mode worktree／index／commit` | すべて rc 0 |

### 14.9 守ったこと、していないこと

- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、特権の試験、課金はしていない。試験は `-m "not privileged and not sandbox and not simulation and not e5 and not e6"` で走らせた。
- A 枝・B 枝には push していない。`src/`、`e6_trust.py`、`e6_launcher.py`、`e6_c6.py` には触っていない。
- subagent は使っていない。
- 実装した agent 自身の確かめであり、独立の審査ではない。

## 15. W58：W57 の判断への設計担当の決定（判定器の決定 1・2）（DRAFT）

状態：**DRAFT。** `dev/w-c6-judge` の `48eb24f` の上に積んだ（判定器と試験の commit `2338ef6`、この章の commit はその次）。A 枝・B 枝には取り込んでいない。E-5／E-6 の実行、実の VM、特権の試験、有料の API、課金はしていない。`src/`、`e6_trust.py`、`e6_launcher.py`、`e6_c6.py` には触っていない（`git diff --name-only 48eb24f..2338ef6` は下の 7 ファイルだけ）。

### 15.1 起点と範囲

| 項目 | 値 |
|---|---|
| 起点 | `dev/w-c6-judge` の `48eb24f`（W57） |
| 決定 | W57 の判断を仰ぐ点 1〜7 への設計担当の決定。判定器に入るのは決定 1（harness の書きも FAIL）と決定 2（`agentcore-ipc`・`agentcore-ds` の役を承認の値に）。決定 3（パスの食い違いは FAIL のまま）は W57 の判定器のまま。決定 4〜7 は計画書だけ（15.6） |
| 変えたもの | `tests/support/e6_evidence.py`（判定器）、`tests/support/e6_spec_fixture.py`（承認の値）、`tests/unit/test_w53_wc6_judge.py`・`test_w55_wc6_judge2.py`・`test_w56_wc6_judge3.py`・`test_w57_wc6_judge4.py`（承認の値に二つの欄を足した）、新しい試験 `tests/unit/test_w58_wc6_judge5.py`、この文書 |
| 判定器の blob | 凍結 `ea066c2c52c5f0d8a538ec2106715d4d56995387`（`48eb24f`）→ 訂正後 `06869f81b2fdd8bbd32e1a19ac71d71ce1dd8aea` |
| 新しい試験の blob | `216a7f251533fb96dcd7833cb1dd7182a2cd416e`（13 の関数、47 件。凍結の判定器でもそのまま走るよう、自己完結にした） |

### 15.2 訂正の中身

1. **決定 1：harness の書き。** `_harness_reads` で、読みの確かめの後に、harness の UID と group から w（`0o2`）が届けば FAIL（`the harness can write the X`）。読みと同じ `_access`（所有者・group・other の順の POSIX の規則）を使い、ACL の規則（mode が読みも書きも許さない時に ACL の事実が無いか拡張の ACL があれば UNCONFIRMED）はそのまま。読めて書ける時は読みの理由を先に出す。所有者（authority）や harness の入っていない group の w は harness の書きではない。W50 BC-10 の「読めず、書けない」に合わせた。
2. **決定 2：group の役は承認の値。** `PreflightExpected` に `ipc_group_roles`・`ds_group_roles`（frozenset）を加え、`_EXPECTED_KEYS` に入れて必須にした。値は list で `["p1", "p2"]`・`["ds", "p2"]` に厳密に等しい（`_strict_equal`。`APPROVED_IPC_GROUP_ROLES`・`APPROVED_DS_GROUP_ROLES`。順も含む）。それ以外（欠け、順が違う、多い・少ない、重複、大文字、tuple、文字列、None、dict、空）は `BoundsError`（`the agentcore-ipc group roles are not exactly ["p1", "p2"]`／`the agentcore-ds group roles are not exactly ["ds", "p2"]`。欠けは `the preflight expectation is malformed`）。`_group_members` は承認の値（`ctx.expected`）から役を取り、W57 の定数 `IPC_GROUP_ROLES`・`DS_GROUP_ROLES` は消した。
3. **決定 3：** パスの食い違いは FAIL のまま（W57 の J3。変えていない）。

### 15.3 再現（凍結 `48eb24f`）と訂正後

`/opt/w58/scripts/w58_repro.py` で、各木の試験の補助（`test_w58_wc6_judge5.py`）から事実と承認を作って判定した。UID 0 と UID 1000 の出力は、`euid` の欄を除いて同じ。

| # | ケース | 凍結 `48eb24f` | 訂正後 `2338ef6` |
|---|---|---|---|
| 対照 | E-5 の配置 | PASS | PASS |
| D1-a | 鍵 0420、group が harness | **PASS** | FAIL（`the harness can write the anchor_key`） |
| D1-b | 鍵 0402（other の w） | **PASS** | FAIL（同上） |
| D1-c | 鍵 0620、group が harness（Y16 のケース） | **PASS** | FAIL（同上） |
| D1-d | 置き場 0720、group が harness | **PASS** | FAIL（`the harness can write the authority_store`） |
| D1-e | 置き場 0702 | **PASS** | FAIL（同上） |
| D1-f | 鍵 0460（読めて書ける） | FAIL（`can read`） | FAIL（`can read`。読みが先） |
| D1-g・h | 鍵 0600（所有者の w）、鍵 0420 で group が p2 | PASS | PASS（harness の書きではない） |
| D2-a | 承認に `["p1","p2"]`・`["ds","p2"]` | `BoundsError`（凍結は欄を知らない：`malformed`） | PASS |
| D2-b・c | ipc・ds の役の欄が無い | `BoundsError`（`malformed`） | `BoundsError`（`malformed`） |
| D2-d〜m | `["p2","p1"]`・ds を足す・p2 だけ・空・重複・文字列、`["ds"]`・p1 を足す・`["p2","ds"]`・`"P2"` | `BoundsError`（`malformed`。凍結は役を定数で持ち、欄を拒むだけ） | `BoundsError`（`not exactly [...]`） |
| D2-n・o | 承認の役を広げる（ds を ipc に）・狭める（ds から p2 を除く）（`dataclasses.replace`） | （凍結は欄が無い） | PASS・FAIL（判定器は承認の役を使う） |

### 15.4 試験

| 試験 | 凍結 `48eb24f` | 訂正後 `2338ef6` |
|---|---|---|
| `test_w58_wc6_judge5.py`（47 件） | 35 failed、12 passed（両 UID で同じ。失敗の一覧も同じ） | 47 passed（両 UID） |
| W53〜W57 の判定器の試験 | — | 381 passed（W53〜W58 の 6 ファイルで 428 passed） |

- 凍結で通る 12 件：対照、読みが先の 4 件、所有者やほかの group の w の 4 件、ACL の規則の 1 件、group の役の欄の欠け 2 件（凍結も欄の集合で拒む）。
- 主な試験：決定 1（書けるだけの 5 件、読みが先の 4 件、harness の書きでない 4 件、Y16、ACL の規則、書きの FAIL が ACL の UNCONFIRMED に勝つ）、決定 2（対照、欠け 2 件、ipc の悪い値 13 件、ds の悪い値 12 件、判定器が承認の役を使う 2 件）。
- 既存の試験の直し：承認の値（fixture、W53・W55 の dict、W56・W57 の補助）に `ipc_group_roles`・`ds_group_roles` を足しただけ。期待を変えた試験は無い。

### 15.5 変異

`/opt/w58/scripts/w58_mutate.py`（W57 の変異の台本を元にした）。訂正後の木の写しに一つずつ当て、W53〜W58 の判定器の試験を走らせ、生き残れば E-6 の全試験を走らせる。

| 集合 | 結果 |
|---|---|
| P114 の変異（34 件）と W57 の Z01〜Z30。W58 で文の変わった Z22〜Z25・Z28・Z29 は同じ壊し方に当て直した（承認の役に足す・除く、ds の行を消す、`_group_members` の呼び出しを消す） | 64 件すべて殺した。**W57 で生き残った Y16（ファイルの w を読みとする）は、決定 1 の試験で殺した**（最初に失敗した試験：`test_d1_a_store_the_harness_can_write_fails`） |
| W58 の W01〜W14 | 14 件すべて殺した |
| 合計 | 78 件のうち 78 件を殺した（`w58_mutants.json`） |

W01〜W14 の中身：決定 1（書きを見ない、ファイルだけ、鍵だけ、書きを読みの前に、harness の group を見ない、other の bit だけ）、決定 2（ipc・ds の検証を消す、tuple を受ける、順を問わない、判定器が自分の定数を使う ×2、役の欄を任意にして欠ければ承認の役、二つの値を入れ替える）。

### 15.6 計画書の直し（`dev/plan-c-sg1` の `9e010fe` の上の `b853b85`）

W49・W50・W51 だけを直した。決定 1〜3 は W50 の BC-10・9.3・1.1、W51 の項目 6、W49 6.1 の W-C6 に、決定 4（DS の unit を `enable`）は W50 の BC-6・G-10 に、決定 5（broker の記録と staging は実行ごとに新しく作る）は W50 の BC-6a・新しい 2.2.2（BR-1〜BR-4）・G-12 に、決定 6（作業の image は E-5 と同じ busybox を ID で固定、項目 14 も同じ、ID は承認の値で値は段階 2）は W50 の BC-2・BC-5・G-5・付録 A の 59 行と W51 の項目 14 に、決定 7（image の取得は BC-5 のまま、段階 2 で確かめる）は W50 の G-15・7 章に書いた。W50 の 0.3 に決定の行を加え、6 章の #30 を外し、#28・#29 を残る値だけにした。W51 に W51-D16 を加えた。段と行の番号は付け替えていない。

### 15.7 止めて判断を仰ぐ点

1. **group の役の順。** 決定 2 の「ちょうど」を、list の順まで含むと読んだ（`["p2","p1"]` は拒む）。`docker_socket_roles` の `["p2"]` と同じ厳密さ。
2. **項目 14 の image の ID が承認と違う時。** W51 の項目 14 に「走らせずに FAIL」と【提案】で書いた。判定器はまだ項目 14 の image の ID を見ない（事実の形が決まっていない。値は段階 2）。
3. **2.2.2 の BR-1（前の実行の記録と staging を証拠へ移す）** は NR-3 に倣った【提案】で、決定の外。

### 15.8 確かめた結果

Python 3.12.3、Linux（cloud の container）。commit `2338ef6` の git の clone で走らせた（UID 0 は root 所有の clone、UID 1000 は UID 1000 所有の clone）。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=... HOME=...`。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`、fd の上限は既定のまま。UID 0 の basetemp は root 所有 0700 の `/root/w58-rbt0` の下。

| 確認 | UID 0 | UID 1000 |
|---|---|---|
| 既定の試験の集合 | 6046 passed、141 deselected（rc 0） | 6046 passed、141 deselected（rc 0） |
| E-6 の判定器の試験（`e6_` を読む 34 ファイル） | 1217 passed、3 deselected（rc 0） | 1217 passed、3 deselected（rc 0） |
| `test_w58_wc6_judge5.py`（訂正後） | 47 passed | 47 passed |
| `test_w58_wc6_judge5.py`（凍結 `48eb24f`） | 35 failed、12 passed | 35 failed、12 passed（失敗の一覧も同じ） |
| 再現（15.3） | 15.3 の表 | UID 0 と同じ（`euid` を除く） |
| 変異（78 件） | 15.5 の表 | — |

静的な検査（commit `2338ef6` の clone で。`tools/secret_scan.py` は文書の commit の後にも走らせた）：

| 検査 | 結果 |
|---|---|
| `ruff format --check .` | 389 files already formatted |
| `ruff check .` | All checks passed |
| `mypy` | no issues found in 389 source files |
| `PYTHONPATH=src lint-imports` | Contracts: 10 kept, 0 broken |
| `tools/secret_scan.py --mode worktree／index／commit` | すべて rc 0 |

### 15.9 守ったこと、していないこと

- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、特権の試験、課金はしていない。試験は `-m "not privileged and not sandbox and not simulation and not e5 and not e6"` で走らせた。
- A 枝・B 枝には push していない。`src/`、`e6_trust.py`、`e6_launcher.py`、`e6_c6.py` には触っていない。
- subagent は使っていない。
- 実装した agent 自身の確かめであり、独立の審査ではない。

## 16. W59：P116 の直し（K1〜K3・I1・I2）と、項目 14 の image の ID（DRAFT）

状態：**DRAFT。** `dev/w-c6-judge` の `fa93376` の上に積んだ（判定器と試験の commit `4fdd9c4`、この章の commit はその次）。A 枝・B 枝には取り込んでいない。E-5／E-6 の実行、実の VM、特権の試験、有料の API、課金はしていない。`src/`、`e6_trust.py`、`e6_launcher.py`、`e6_c6.py` には触っていない（`git diff --name-only fa93376..4fdd9c4` は下の 9 ファイルだけ）。

### 16.1 起点と範囲

| 項目 | 値 |
|---|---|
| 起点 | `dev/w-c6-judge` の `fa93376`（W58） |
| 読んだもの | agent-core-evidence `claude/p116-evidence` の `0edc10a` の `reviews/p116/`（`REPORT.md`、`scripts/p116_probe.py`、`scripts/p116_mutate.py`、`out/mut/p116_mutants.json`。`SHA256SUMS` で照らして OK） |
| 決定 | 設計担当の決定：K1（BC-10 の配置そのものを判定する）、I2（所有者の bit）、K2（鍵は置き場の直下）、I1（判定器の中で承認の値を照らし直す）、K3（P116 の生き残りの 4 件を殺す試験）、項目 14 の image の ID（W58 の判断を仰ぐ点 2） |
| 変えたもの | `tests/support/e6_evidence.py`（判定器）、`tests/support/e6_spec_fixture.py`（承認の値と PF-06 の事実）、`tests/unit/test_w53_wc6_judge.py`・`test_w55_wc6_judge2.py`・`test_w56_wc6_judge3.py`・`test_w57_wc6_judge4.py`・`test_w58_wc6_judge5.py`（承認の値に `work_image_id`、PF-06 の事実に `image_id` を足した。決定で期待の変わった 7 件は 16.4）、新しい試験 `tests/unit/test_w59_wc6_judge6.py`・`tests/unit/test_w59_wc6_p116_survivors.py`、この文書 |
| 判定器の blob | 凍結 `06869f81b2fdd8bbd32e1a19ac71d71ce1dd8aea`（`fa93376`）→ 訂正後 `faf881392d19dac926a6a997e14fc47f3fb9400e` |
| 新しい試験の blob | `test_w59_wc6_judge6.py` `320e4a1cb8c29f0252aa69562b99002d2dae4fe6`（119 件）、`test_w59_wc6_p116_survivors.py` `b4b43a00b6458dff3df3290bbc523812018f9967`（19 件）。どちらも凍結の判定器でそのまま走る |

### 16.2 訂正の中身

1. **K1（BC-10 の配置）。** `_harness_reads` を `_protected_stores` に置き換えた。権威の置き場と anchor の鍵について、パス・種類の確かめの後に、`STORE_DENIED_ROLES`（harness・p1・p2・ds・collector）の順に、各役の UID と group（主と補助）で mode が読み（置き場は r か x、鍵は r）か書き（w）を許すかを見て、許せばその役を名指しして FAIL（`the harness can read the anchor_key`、`P1 can write the authority_store` など）。所有者が authority でないことは harness の直後に見る（W57 の理由を残すため）。どの役も届かなくても、group と other の bit（`mode & 0o077`）が 0 でなければ FAIL（`the anchor_key gives its group or others a permission`）。harness だけを見ていた判定は、この判定に含めた。ACL の規則（mode が閉じていても ACL の事実が無いか拡張の ACL があれば UNCONFIRMED）はそのまま。
2. **I2（所有者の bit）。** 鍵は所有者の r（`0o400`）、置き場は所有者の rwx（`0o700`）が無ければ FAIL（`the authority cannot read the anchor_key`／`the authority cannot read, write and search the authority_store`）。
3. **K2（鍵は置き場の直下）。** `_key_in_store`（`key.rpartition("/")[0] == store`）。`preflight_expected` は、W57 のパスの規則の後に、直下でない鍵を拒む（`BoundsError: the anchor key is not directly in the authority's store`）。判定器が承認を使う時にも、I1 の照らし直しで同じ規則を見る。
4. **I1（承認の値の照らし直し）。** `_approved_values_problem` が、`PreflightExpected` の `docker_socket_roles`・`ipc_group_roles`・`ds_group_roles`（型が frozenset で、承認の定数と等しい）、`authority_store_path`・`anchor_key_path`（正規化されたパスで、鍵が置き場の直下）、`work_image_id`（形）を照らす。`judge_preflight` は、合わなければ `BoundsError: the preflight expectation is not an approved one: …` を投げる（判定はしない）。`dataclasses.replace` で広げた・狭めた承認も、ここで拒まれる。生の dict は今までどおり承認なし（UNCONFIRMED）。
5. **項目 14 の image の ID。** `PreflightExpected` に `work_image_id` を加え、`_EXPECTED_KEYS` に入れて必須にした。形は `sha256:` と 64 桁の小文字の 16 進（`docker image inspect --format '{{.Id}}'` の形。A `tools/e5/setup_host.sh` 60・112〜113 行）。それ以外は `BoundsError`。PF-06（W51 の項目 14）は、一時の container の image の ID（事実 `image_id`）が無いか形が違えば FAIL（`the image of the temporary container is not shown`）、承認の値と違えば FAIL（`the temporary container's image is not the approved work image`）。どちらも置き場の判定より先（項目 14 は違う image を走らせない）。承認が無ければ、形が正しい時は今までどおり UNCONFIRMED。
6. **K3。** 16.5。

### 16.3 再現（凍結 `fa93376`）と訂正後

P116 の `p116_probe.py`（P116 の証拠の写しを変えずに使った）を、凍結 `fa93376` で両 UID で走らせた。出力は P116 の証拠の出力（`out/probe/p116_probe_fa93376_uid{0,1000}.txt`）と byte で同じ（157 件、決定と食い違う件 0。答えの無い 12 件を含む）。

訂正後の木では、`p116_probe.py` はそのままでは走り切らない：承認に `work_image_id` が無いので、承認を作る所で `BoundsError: the preflight expectation is malformed` になり、73 件（すべて BoundsError）を出した後、237 行（`dataclasses.replace(approval()[0], …)`）で止まる（両 UID で同じ）。閉じた側の拒否で、PASS に倒れる件は無い。

そこで、`p116_probe.py` に 2 つだけ足した `p116_probe_w59.py` を作った（差分 46 行：承認に `work_image_id` を足す、W59 の決定で答えの決まる 13 件の「want」を決定から付ける）。159 件（P116 の 157 件と、`work_image_id` の欠け・null の 2 件）。

| ケース（P116 の名） | 決定 | 凍結 `fa93376` | 訂正後 `4fdd9c4` |
|---|---|---|---|
| F-p1-reads-key（鍵 0440、group が p1） | K1 | **PASS** | FAIL（`P1 can read the anchor_key`） |
| F-p2-reads-key | K1 | **PASS** | FAIL（`P2 can read the anchor_key`） |
| F-ds-reads-key | K1 | **PASS** | FAIL（`the DS can read the anchor_key`） |
| F-collector-reads-key | K1 | **PASS** | FAIL（`the collector can read the anchor_key`） |
| F-p1-writes-store（置き場 0730、group が p1） | K1 | **PASS** | FAIL（`P1 can read the authority_store`。x が先） |
| F-store-group-ipc（置き場 0770、group が agentcore-ipc） | K1 | **PASS** | FAIL（`P1 can read the authority_store`） |
| D1-key-0420-p2-group（鍵 0420、group が p2） | K1（W58 では PASS が答え） | PASS | FAIL（`P2 can write the anchor_key`） |
| F-key-0000 | I2 | **PASS** | FAIL（`the authority cannot read the anchor_key`） |
| F-store-0000 | I2 | **PASS** | FAIL（`the authority cannot read, write and search the authority_store`） |
| A-key-nested（承認の鍵が置き場の 2 段下） | K2 | **ACCEPTED** | BoundsError（`not directly in the authority's store`） |
| F-nested-approved（承認と事実の両方で 2 段下） | K2 | **PASS** | BoundsError（承認を読む所で） |
| F-store-key-nested（事実だけ 2 段下） | K2 | FAIL（`not at its approved path`） | FAIL（同じ） |
| D2-approval-widened-replace（`dataclasses.replace` で ipc に ds） | I1 | **PASS** | `BoundsError`（`… ipc_group_roles is not the approved roles`。`judge_preflight` が投げる） |
| A-missing-work_image_id・A-null-work_image_id | 項目 14 | （凍結は欄を知らない） | BoundsError（`malformed`／`the work image needs its approved image ID`） |
| ほかの 144 件 | — | P116 と同じ | P116 と同じ答え（食い違い 0） |

- `p116_probe_w59.py` の「want」との食い違い：凍結 `fa93376` で 13 件（上の太字の 11 件と、凍結が `work_image_id` を知らないことによる A-missing-work_image_id・A-ok の 2 件）、訂正後 `4fdd9c4` で **0 件**。A-key-nested は凍結でも BoundsError だが、凍結が `work_image_id` を知らない欄として拒んだもので、入れ子を拒んだのではない。
- 両 UID の出力は、`euid` の欄を除いて同じ（6 つの出力のすべて）。

### 16.4 試験

| 試験 | 凍結 `fa93376` | 訂正後 `4fdd9c4` |
|---|---|---|
| `test_w59_wc6_judge6.py`（119 件） | 107 failed、12 passed（両 UID で同じ。失敗の一覧も同じ） | 119 passed（両 UID） |
| `test_w59_wc6_p116_survivors.py`（19 件） | 19 passed（両 UID。今の判定は正しく、理由を固定する試験） | 19 passed（両 UID） |
| W53〜W59 の判定器の試験（7 ファイル） | — | 566 passed |

- 凍結で通る 12 件：対照、所有者が他の役・root の 5 件（W57 の理由のまま）、harness を先に名指す 1 件、所有者の bit と特別な bit だけの 4 件、事実だけ入れ子の鍵 1 件。
- 主な試験：K1（役ごとに主の group での読み・書き、置き場の r・x・w、補助の group、agentcore-ipc、役の所有、届かない group・other の bit、harness が先、ACL の規則）、I2（鍵の 4 つの mode、置き場の 6 つの mode、ACL より先）、K2（入れ子の承認、別の置き場の直下、事実の入れ子、`replace` の入れ子、W57 のパスの規則が理由を保つ 8 件）、I1（5 つの値と image の ID の 19 の書き換え、P116 のケースそのもの、同じ値の写しと生の dict）、項目 14（承認の image、違う image、置き場より先、形の違う 12 件、承認なし、承認の欠け、承認の形の違う 13 件）。
- 決定で期待を変えた既存の試験（7 件）：
  - W55 `test_pf07_a_key_others_may_only_execute_is_not_read`：鍵 0401 は PASS → FAIL（other の bit。K1）。
  - W57 `test_j3_a_key_deeper_below_the_store_is_accepted` → `…_is_refused`：2 段下の鍵は BoundsError（K2）。
  - W58 `test_d1_writes_by_the_owner_or_another_group_are_not_the_harness`：0600 は PASS のまま、0640・0750（group の bit）と 0420（group が p2）は FAIL（K1）。
  - W58 `test_d2_the_judge_takes_the_{ipc,ds}_roles_from_the_approval`：`replace` で広げた・狭めた承認は PASS／FAIL → BoundsError（I1）。
- そのほかの既存の試験の直しは、承認の値に `work_image_id`、PF-06 の事実に `image_id` を足しただけ。

### 16.5 K3：P116 の生き残りの 4 件

`test_w59_wc6_p116_survivors.py` は、生き残りが見る件の判定と理由をちょうどで固定する。今のコードは正しく判定していたので、凍結でも通る。P116 の `p116_mutate.py` を変えずに、凍結 `fa93376` にこの 1 ファイルだけを足した写しで走らせた（`p116_on_fa93376_with_k3.json`）。

| 変異 | P116（凍結、試験なし） | 凍結 ＋ K3 の試験 | 殺した試験 |
|---|---|---|---|
| V06 書きを harness の主の group だけで見る | 生き残り | **殺した** | harness の補助の group から鍵 0420・0620、置き場 0720 に書ける → `the harness can write the …` |
| V05 パスを大文字と小文字の区別なしで比べる | 生き残り | **殺した** | 事実のパス `/VAR/…`・`…/Anchor.key` → `the … is not at its approved path` |
| V13 agentcore-ds の GID に負の数を許す | 生き残り | **殺した** | `ds_group_gid` -1・-2、`ipc_group_gid` -1 → `the agentcore-ipc and agentcore-ds groups are not shown` |
| V01 パスの空の部分を許す | 生き残り | **殺した** | 承認の `//`・末尾の `/` → BoundsError（`below it need their paths`）、事実の `//`・末尾の `/` → `the … is malformed` |
| V04・V20・V21・V36（P116 が害の小さいもの・同等とした 4 件） | 生き残り | 生き残り（変えていない） | — |

訂正後の木でも、4 件（V06 は書き直した形）はすべて殺した（16.6）。

### 16.6 変異

`/opt/w59/scripts/w59_mutate.py`。訂正後の木（`4fdd9c4`）の写しに一つずつ当て、W53〜W59 の判定器の試験 7 ファイルを走らせ、生き残れば E-6 の全試験（`e6_` を読む 36 ファイル）を走らせる。

| 集合 | 結果 |
|---|---|
| P116 の V 系 33 件（P116 の証拠の `p116_mutate.py` から読む。W59 で文の変わった V06・V07・V08・V09・V10・V30・V38 の 7 件は、同じ壊し方に当て直した） | 29 件を殺した、4 件が生き残り（V04・V20・V21・V36。P116 と同じ 4 件） |
| W59 の X01〜X38 | 38 件すべてを殺した |
| 合計 | 71 件のうち 67 件を殺した（すべて 1 段目。当てられなかったもの 0） |

X01〜X38 の中身：K1（bit の判定を消す、group だけ・other だけ、鍵だけ、harness だけを見る、collector・DS を見ない、harness だけの書き、ほかの役の主の group だけ、所有者の判定を消す、P1 を先に、置き場を r だけで読む）、I2（鍵に r か w、置き場に r と x だけ・どれか 1 つ、所有者の bit の判定を消す）、K2（承認を読む時・照らし直す時の直下の判定を消す、何段下でもよい、前方一致、入れ子に古い理由）、I1（照らし直しを呼ばない、3 つの役のどれかを照らさない、型を問わない、狭めた役を許す、パスの形・image の形を照らさない）、項目 14（承認と比べない、形を問わない、大文字、`sha256:` を任意、前方一致、置き場の後に、承認の形を照らさない、承認の欄を任意に）。

- 最初の回で、P116 の V02（`.` の部分を許す）と V03（鍵が置き場そのもの）が、訂正後の木で生き残った。K2 の直下の規則が、W57 のパスの試験のケース（`…/./anchor.key`、鍵＝置き場）を別の理由で拒むようになったため。V02 は害がある（承認の `/var/lib/./…` を受け付ける）ので、W57 のパスの規則が自分の理由で拒むことを固定する試験（`test_k2_the_path_rules_before_it_keep_their_reason`、8 件）を足し、両方を殺した。上の表はその後の最終の回。

### 16.7 計画書の直し（`dev/plan-c-sg1` の `b853b85` の上の `b09ee7f`）

W49・W50・W51 だけを直した。W50 の 0.3 に決定の行（3 行）を加え、BC-10 に配置そのものの判定（K1・I2・K2）を、9.3 の harness・権威の置き場・anchor の鍵の行に同じことを、BC-5 と 6 章 #28 に承認の値の名前 `work_image_id` を書いた。W51 の項目 6 の期待と止め方に K1・I2・K2・I1 を、項目 14 の止め方の「image の ID が承認の値の ID と違う → 走らせずに FAIL」を【提案】から【決定】に改め事実 `image_id` を書き、5 章の PF-06・PF-07 の行、7 章（W51-D17）、7.1、8 章を合わせた。W49 6.1 の W-C6 の中身に W59 の決定を加えた。段と行の番号は付け替えていない。

### 16.8 止めて判断を仰ぐ点

1. **set-ID と sticky の bit。** 決定の「group と other の bit」を `0o077` と読み、`0o7000`（setuid・setgid・sticky）は見ない（置き場 1700・2700 は PASS。試験で固定した）。setgid の置き場（2700）は、中に作るファイルの group を置き場の group にするが、group の bit は 0 のままなので役は届かない。
2. **項目 14 で image が無い時。** W51 の項目 14 は「image が無い → UNCONFIRMED（取得しない）」とするが、点検の事実でそれをどう表すかは決まっていない。判定器は今、`image_id` が無いか形が違えば FAIL（示されていない）とする。image が無いことを表す事実の形（例：`image_id: null` を UNCONFIRMED にする）は決定が要る。
3. **I1 の応じ方。** 照らし直しで合わない承認は、`judge_preflight` が `BoundsError` を投げる（`preflight_expected` と同じ拒み方）。UNCONFIRMED（承認なし）として扱う形もあり得る。また、照らし直しには決定の 5 つの値に加えて、新しい承認の値 `work_image_id` の形も入れた。
4. **理由の順。** K1 の判定で名指す順を harness、所有者、p1・p2・ds・collector にした（W55〜W58 の理由を変えないため）。どの順でも判定（FAIL）は同じ。
5. **B への取り込み。** 承認の文書（実の qualification の `preflight_expected`）に `work_image_id` が要る。B の `e6_capabilities.py` は、PF-06 の事実に `image_id` を出す必要がある（今は出さないので、取り込めば PF-06 は FAIL になる）。P116 の取り込みの注意 3 に加わる。

### 16.9 確かめた結果

Python 3.12.3、Linux（cloud の container）。commit `4fdd9c4` の git の clone で走らせた（UID 0 は root 所有の clone、UID 1000 は UID 1000 所有の clone）。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=... HOME=...`。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`、fd の上限は既定のまま。UID 0 の basetemp は root 所有 0700 の `/root/w59-rbt0` の下。

| 確認 | UID 0 | UID 1000 |
|---|---|---|
| 既定の試験の集合 | 6184 passed、141 deselected（rc 0） | 6184 passed、141 deselected（rc 0） |
| E-6 の判定器の試験（`e6_` を読む 36 ファイル） | 1355 passed、3 deselected | 1355 passed、3 deselected |
| `test_w59_wc6_judge6.py`・`test_w59_wc6_p116_survivors.py`（訂正後） | 119 passed・19 passed | 119 passed・19 passed |
| 同（凍結 `fa93376`） | 107 failed・12 passed／19 passed | 同じ（失敗の一覧も同じ） |
| `p116_probe.py`（凍結） | P116 の出力と byte で同じ | P116 の出力と byte で同じ |
| `p116_probe_w59.py`（訂正後） | 159 件、食い違い 0 | UID 0 と同じ（`euid` を除く） |
| 変異 | 16.6 の表 | — |

静的な検査（commit `4fdd9c4` の clone で。`tools/secret_scan.py` は文書の commit の後にも走らせた）：

| 検査 | 結果 |
|---|---|
| `ruff format --check` | 391 files already formatted |
| `ruff check` | All checks passed! |
| `mypy` | Success: no issues found in 391 source files |
| `lint-imports` | Contracts: 10 kept, 0 broken |
| `tools/secret_scan.py`（worktree・index・commit） | rc 0（3 つとも） |

### 16.10 守ったこと、していないこと

- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、特権の試験、課金はしていない。試験は `-m "not privileged and not sandbox and not simulation and not e5 and not e6"` で走らせた。
- A 枝・B 枝には push していない。`src/`、`e6_trust.py`、`e6_launcher.py`、`e6_c6.py` には触っていない。
- subagent は使っていない。
- 実装した agent 自身の確かめであり、独立の審査ではない。


## 17. W60：W59 の判断の反映と T17-F5

状態：**DRAFT。** `dev/w-c6-judge` の `55eab20`（W59 の文書）の上に積んだ。T17-F5 の commit `b8808bc`、決定 1・2 の commit `ddd8807`、この章の commit はその次。A 枝・B 枝には取り込んでいない。E-5／E-6 の実行、実の VM、特権の試験、有料の API、課金はしていない。`src/`、`e6_trust.py`、`e6_launcher.py`、`e6_c6.py` には触っていない（`git diff --name-only 55eab20..ddd8807` は下の 5 ファイルだけ）。

### 17.1 起点と範囲

| 項目 | 値 |
|---|---|
| 起点 | `dev/w-c6-judge` の `55eab20`（W59 の 16 章。判定器は `4fdd9c4` と同じ） |
| 指示 | W60：設計担当の決定（W59 の判断を仰ぐ点 1〜5）と T17-F5。T17-F5 は W59 の報告の後に「W59 の追記」としても届いていて、その時点で始めた作業（`b8808bc`）を W60 に含めた |
| 読んだもの | ①の D117 の報告（agent-core-evidence `claude/d117-evidence` `2b9aa7f`。`d117_evidence.tar.gz` の `logs/t17_f5_repro.log`、`docs_text/D117_B_E6_PARTS.md` 9 章の判断 1。`SHA256SUMS` で照らして OK）。C02 の再現の script（`claude/agent-core-overnight-audit-2tye3n` `ff5f11b` の `C02_agent-core-audit-evidence_20261205.tar.gz` の `audit/evidence/T17/repro_exceptions.py`。`SHA256SUMS` で照らして OK。変えずに使った） |
| 変えたもの | `tests/support/e6_evidence.py`（判定器）、`tests/support/e6_cases.py`（`_pids`）、新しい試験 `tests/unit/test_w59_wc6_t17f5.py`（T17-F5）・`tests/unit/test_w60_wc6_judge7.py`（決定 1・2）、`tests/unit/test_w59_wc6_judge6.py`（決定で期待の変わった 14 件）、この文書 |
| 判定器の blob | `e6_evidence.py` `faf88139…`（`55eab20`）→ `b48769ee…`（`b8808bc`）→ `9ccf06da055e3827a0137f7760b9762a33f4d236`（`ddd8807`）。`e6_cases.py` → `dfc8568dfe40b5c2a94ea76bc10e310c43bfb321` |
| 試験の blob | `test_w59_wc6_t17f5.py` `84fe0ccb2db467d460918473b904e5c4387e3972`（81 件）、`test_w60_wc6_judge7.py` `b59161434d897641e04b15dd99e5e547d5a8c487`（37 件）、`test_w59_wc6_judge6.py` `ccc90df9f6803bf6185dd3d2bce51b26ab11834e` |

### 17.2 設計担当の決定と訂正

| 決定 | 中身 | 判定器 |
|---|---|---|
| 1 | 権威の置き場と anchor の鍵で、setuid・setgid・sticky の bit（`0o7000`）もすべて 0。付いていれば FAIL | `_protected_stores`：group・other の bit の判定の後に `if mode & 0o7000:` → FAIL（`the … has a set-user-ID, set-group-ID or sticky bit`）。所有者の bit（I2）と ACL より先 |
| 2 | 項目 14：事実に `image_id: null` があれば UNCONFIRMED（image が無い）。欄が無いか形が違えば FAIL（形の不正） | `_pf06`：欄が無い → FAIL（`the image of the temporary container is not shown`。今までの文）、`null` → UNCONFIRMED（`no work image: item 14 does not pull it, the temporary container did not run`。配置の判定の前。一時の container は走らないので配置は判定しない）、形が違う → FAIL（`the image ID of the temporary container is malformed`。新しい文）。承認が無くても同じ |
| 3 | I1 で承認の値が合わない時は `BoundsError` のまま | 変更なし（試験で固定：`test_decision3_a_mismatched_approval_stays_a_bounds_error`） |
| 4 | 理由で名指す順は今のまま | 変更なし。決定 1 の理由は group・other の後に置いたので、W59 までの理由は変わらない |
| 5 | B への取り込み（能力の検出が `image_id` を出す）は①が判定器を取り込む時 | 変更なし（17.9） |

T17-F5 の訂正：

1. `_ascii_count(value)`（`e6_evidence.py`）：str で、ASCII の `0〜9` だけの 1〜18 桁なら `int`、それ以外は `None`。18 桁は `int()` が必ず受け付ける長さで、MiB や fork の数には十分（CPython は 4300 桁を超える文字列を `int()` で拒む）。
2. tmpfs（`judge_tmpfs_limit`、もとの `e6_evidence.py:858`）：`written_mib` を `_ascii_count` で読む。`None` なら今までどおり UNCONFIRMED（`the amount is not a number`）。
3. RES-PIDS（`e6_cases._pids`）：`forked` を `_ascii_count` で読む。`None` なら FAIL（`the fork limit was not shown`）。上限は今までどおり文字列 `"64"` とちょうど比べる（`'064'`・`'٦٤'` は FAIL）。
4. PF-01（`_check_kernel`。同じ種類として見つけた）：`re.fullmatch(r"([0-9]{1,9})\.([0-9]{1,9})(?![0-9])[\w.\-+]*", release, re.ASCII)`。ASCII だけ（後ろの部分も `re.ASCII` の `\w`）、各数は 9 桁まで、9 桁より長い数を 9 桁で切って読まない（先読み）。合わなければ今までどおり FAIL（`no kernel release`）。

### 17.3 再現（先に失敗）

**T17-F5。** C02 の `repro_exceptions.py` を、凍結 `fa93376` と W59 の判定器（`4fdd9c4`。`55eab20` と同じ）で両 UID で走らせた（`run_c02.py` で木を `sys.path` に入れるだけ）。

| 値 | C02 の記録（D117 の凍結 B・今の B も同じ） | `fa93376`・`4fdd9c4`（両 UID で同じ） | 訂正後 `b8808bc`・`ddd8807` |
|---|---|---|---|
| tmpfs `'16'` | PASS | PASS | PASS |
| tmpfs `'١٦'` | **PASS** | **PASS** | UNCONFIRMED（`the amount is not a number`） |
| tmpfs `'²'` | **ValueError** | **ValueError** | UNCONFIRMED（同） |
| RES-PIDS limit `'64'` | PASS | PASS | PASS |
| RES-PIDS limit `''`・`'6²'` | **ValueError** | FAIL（W53 で直した） | FAIL |
| RES-PIDS forked `'²'` | **ValueError** | FAIL（W53 で直した） | FAIL |

- RES-PIDS の 3 件は、W53（T17-F1）で `_pids` を ASCII の正規表現と「上限はちょうど `"64"`」に直した時に閉じた側になっていた（指示のとおり）。tmpfs の `written_mib` は `str.isdigit()` のままだった。
- 自分の probe（`t17f5_probe.py`、46 件）で同じ種類の残りを探した。`fa93376` と `4fdd9c4` で 17 件が食い違い（両 UID・両方の木で同じ）：
  - tmpfs：`'²'`・`'6²'` は ValueError、`'١٦'`・`'۱۶'`・`'１６'`・`'𝟏𝟔'`・`'1٦'` は PASS、5000 桁の数は ValueError。`str.isdigit()` が真の非 ASCII の文字 798 個（1 つ、2 つ、`"1"` の後）では 134 件が PASS、384 件が ValueError。
  - RES-PIDS：`forked` が 5000 桁の数（`'9'*5000`、`'0'*5000 + '1'`）で ValueError（`[0-9]+` は ASCII だが長さを限らない）。
  - PF-01：カーネルの版の `\d` が非 ASCII の数字を受け付け、`'٦.٨.0'`・`'6.٨'`・`'６.８'`・`'5.١٤'` が PASS（6.8・5.14 と読む）。5000 桁の版は ValueError。
- 訂正後（`b8808bc` の clone）：46 件すべて期待どおり（食い違い 0、両 UID で同じ）。798 個の非 ASCII の数字は、tmpfs で 2394 件すべて UNCONFIRMED、RES-PIDS で 1596 件すべて FAIL、例外 0。

**決定 1・2。** 新しい試験を `55eab20` で先に走らせた（両 UID）。

| ケース | `55eab20` | 訂正後 `ddd8807` |
|---|---|---|
| 置き場 1700・2700・4700・7700、鍵 4400・2400・1400・6600 | **PASS** | FAIL（`… has a set-user-ID, set-group-ID or sticky bit`） |
| 鍵 4000（特別な bit と、所有者の r なし） | FAIL（`the authority cannot read the anchor_key`） | FAIL（特別な bit を先に名指す） |
| 鍵 2400 と、置き場の拡張の ACL | UNCONFIRMED（ACL） | FAIL（特別な bit） |
| 置き場 1770 | FAIL（group・other） | FAIL（group・other。順は変わらない） |
| `image_id: null`（承認あり・なし・配置の事実なし） | **FAIL**（示されていない） | UNCONFIRMED（image が無い） |
| `image_id` の欄が無い | FAIL（示されていない） | FAIL（同じ文） |
| `image_id` の形が違う（16 の値：`""`・`busybox`・大文字・改行つき・`"null"`・`False`・`0`・list・dict など） | FAIL（示されていない） | FAIL（`malformed`） |

### 17.4 試験

| 試験 | 凍結（赤） | 訂正後 `ddd8807` |
|---|---|---|
| `test_w59_wc6_t17f5.py`（81 件） | `fa93376`・`55eab20` とも 29 failed、52 passed（両 UID で同じ。失敗の一覧も同じ） | 81 passed |
| `test_w60_wc6_judge7.py`（37 件） | `55eab20` で 29 failed、8 passed（両 UID で同じ。失敗の一覧も同じ） | 37 passed |
| W53〜W60 の判定器の試験（9 ファイル） | — | 681 passed（両 UID） |

- `test_w59_wc6_t17f5.py`：C02 の値そのもの（判定器と `judge_independent` の両方の経路）、tmpfs の ASCII の数（境界の 14・17、18 桁は数、19 桁は数でない）と形の不正な 19 の値、`str.isdigit()` が真の全ての非 ASCII の文字の掃引（tmpfs・RES-PIDS・PF-01）、RES-PIDS の `forked`・上限の形の不正、PF-01 の ASCII の版（9 桁の境界）と形の不正な 12 の版。凍結で通る 52 件は、ASCII の数の判定、RES-PIDS の上限（W53 で直っていた）、RES-PIDS の非 ASCII の掃引など。
- `test_w60_wc6_judge7.py`：決まった配置の対照、決定 1（8 つの mode、決まった mode、理由の順 3 件）、決定 2（`null` の 3 件、欄なし、形の不正 16 件を承認ありとなしで、違う image、承認なし）、決定 3（`replace` で広げた承認は `BoundsError`）。事実は `support.e6_spec_fixture` の決まった配置。
- 決定で期待を変えた W59 の試験（14 件）：`test_k1_owner_bits_and_special_bits_alone_pass` の置き場 1700・2700（PASS → FAIL。試験は `test_k1_owner_bits_alone_pass` にして鍵 0600・0700 だけを残し、特別な bit は W60 の試験へ）、`test_item14_an_image_id_not_shown_fails` の 12 件（欄なしは `test_item14_no_image_id_fails` で同じ文、`None` は外して W60 の試験で UNCONFIRMED、形の違う 10 件は `test_item14_a_malformed_image_id_fails` で `malformed`）、`test_item14_without_an_approval_it_is_unconfirmed` の `busybox`（文が `malformed` に）。

### 17.5 変異

`/opt/w60/scripts/w60_mutate.py`（W59 の `w59_mutate.py` から）。`ddd8807` の clone の写しに一つずつ当て、W53〜W60 の判定器の試験 9 ファイルを走らせ、生き残れば E-6 の全試験（`e6_` を読むファイル）を走らせる。W59 の X32・X36 は PF-06 の新しい文に当て直した。

| 集合 | 結果 |
|---|---|
| P116 の V 系 33 件 | 29/33 を殺した。生き残りは V04・V20・V21・V36（P116 と W59 と同じ 4 件。E-6 の全試験 1470 件も通る） |
| W59 の X01〜X38 | 38/38 を殺した |
| T17-F5 の T01〜T17（`\d`、長さの限りなし・19 桁・17 桁・0 桁、前方一致、str でない値、tmpfs を `isdigit()` に戻す、FAIL にする、RES-PIDS を `isdigit()` に戻す・上限を数として読む、PF-01 の `re.ASCII` を外す・`\d` に戻す・先読みを外す・長さの限りなし・8 桁） | 17/17 を殺した |
| 決定 1・2 の U01〜U14（特別な bit を見ない・sticky／setgid／setuid の一つを見ない・置き場だけ・鍵だけ・所有者の bit の後に・group・other の前に、`null` を FAIL に戻す・PASS にする・欄なしを `null` と扱う・偽の値を `null` と扱う・配置の後に・形の不正を「示されていない」の文に） | 14/14 を殺した |
| 合計 | 98/102 を殺した（すべて判定器の試験 9 ファイルで。出力の文「KILLED by W53-W59 tests」は W59 の script から引き継いだ文で、走らせたのは W60 の試験を含む 9 ファイル） |

- T17-F5 の変異は、W60 の前に `b8808bc` でも走らせた（V・X・T の 88 件のうち 84 件を殺し、生き残りは V04・V20・V21・V36。T07 は最初の回で文が 2 か所に当たり当てられなかったので、当てる文を一意にして T07 だけ走らせ直し、殺した。`w59_mutants_t17f5*.json`）。

### 17.6 確かめた結果

Python 3.12.3、Linux（cloud の container）。commit `ddd8807` の git の clone で走らせた（UID 0 は root 所有の clone、UID 1000 は UID 1000 所有の clone）。条件は 16.9 と同じ。

| 確認 | UID 0 | UID 1000 |
|---|---|---|
| 既定の試験の集合 | 6299 passed、141 deselected | 6299 passed、141 deselected |
| E-6 の判定器の試験（`e6_` を読む 38 ファイル） | 1470 passed、3 deselected | 1470 passed、3 deselected |
| `test_w59_wc6_t17f5.py`・`test_w60_wc6_judge7.py`（赤） | 29 failed・29 failed | 同じ（失敗の一覧も同じ） |
| `t17f5_probe.py`（`b8808bc`） | 46 件、食い違い 0 | UID 0 と同じ（`euid` を除く） |

- 上の既定の試験の集合は 2 回目の結果。1 回目（背景の job から `run_all.sh` で起動）は、両 UID とも `tests/unit/test_wp10_cli_process.py::test_sigint_while_waiting_for_input` の 1 件が failed（6298 passed。CLI が SIGINT の後 60 秒で終わらず `TimeoutExpired`）。`b8808bc` の途中の回でも同じだった。
- 原因：背景の job は SIGINT を無視した状態（`SigIgn` の bit `0x2`）で始まり、pytest とそこから起動される CLI がそれを継ぐ。Python は起動の時に SIGINT が無視されていると `KeyboardInterrupt` の handler を入れないので、試験の送る SIGINT で CLI が終わらない。確かめ：この試験 1 件を、SIGINT が既定の shell で走らせると 1 passed（1.67 秒）、`trap '' INT` の下で走らせると 1 failed（61.02 秒、同じ `TimeoutExpired`）。判定器（`tests/support`）の変更とは関係しない。
- 2 回目は SIGINT を既定に戻してから（`sigdfl.py`。起動の時の `SigIgn` は `0000000001001000` で bit `0x2` が無いことを記録）、同じ clone で既定の試験の集合を両 UID で走らせ直した。E-6 の判定器の試験と静的な検査は 1 回目の結果（SIGINT に関わる試験を含まない）。

静的な検査（commit `ddd8807` の clone で。`tools/secret_scan.py` は文書の commit の後にも走らせた）：

| 検査 | 結果 |
|---|---|
| `ruff format --check .` | 393 files already formatted |
| `ruff check .` | All checks passed! |
| `mypy` | Success: no issues found in 393 source files |
| `lint-imports` | Contracts: 10 kept, 0 broken |
| `tools/secret_scan.py --mode worktree`・`index`・`commit` | いずれも rc 0（文書の commit の後も rc 0） |

### 17.7 計画書の直し（`dev/plan-c-sg1` の `b09ee7f` の上の `897f593`・`e1a93e1`）

- `897f593`（T17-F5）：W49 は T17-F5 を W-C6b（B だけ）に振り分けていた（W52 の H-13）。箇所が判定器の `tests/support` の中にあるので W-C6 に移した（W49 の変更の段、W-C6・W-C6b の行、指摘の表に T17-F5 の行）。
- `e1a93e1`（決定 1〜5）：W50 の 0.3 に決定の行（2 行）、BC-10 と 9.3 の 2 行に `0o7000`。W51 の項目 6 の止め方に決定 1・3、項目 14 の止め方に決定 2（【決定】）、5 章の PF-06・PF-07 の行、7 章に W51-D18、7.1、8 章の「点検の事実でどう表すか」を決まったものに改めた。W49 の変更の段と W-C6 の中身・期待に決定 1〜5 を加えた。段と行の番号は付け替えていない。

### 17.8 止めて判断を仰ぐ点

1. **PF-01 も直した。** 指示の場所は tmpfs と `_pids` だが、「数は ASCII の 0〜9 だけ」に当たる箇所として PF-01 のカーネルの版（`\d`）も直した。版の後ろの部分（`-45-generic` など）も ASCII に限ったので、`6.8.٠-generic` は FAIL になる。
2. **長さの限り。** 数は 18 桁まで、カーネルの版の各数は 9 桁まで。これを超える ASCII の数字の列は、`int()` の 4300 桁の限りによる ValueError を避けるため、数ではないとした（tmpfs は UNCONFIRMED、RES-PIDS・PF-01 は FAIL）。先頭の 0（`'016'`）は数として受け付ける（今までどおり）。RES-PIDS の上限だけは `"64"` とちょうど比べるので `'064'` は FAIL。
3. **tmpfs の形の不正は UNCONFIRMED。** 今までの判定（`isdigit()` が偽なら UNCONFIRMED）に合わせた。RES-PIDS・PF-01 の形の不正は今までどおり FAIL。どれも閉じた側。
4. **`image_id: null` の時の配置。** 決定 2 の UNCONFIRMED は、配置の事実（`container_cgroup_under_parent`・`parent_owner_uid`）より先に返す。image が無ければ一時の container は走らないので配置は示されない、と読んだ。配置の事実が FAIL を示していても UNCONFIRMED になる（どちらも閉じた側）。`False`・`0`・`""` は `null` でなく形の不正（FAIL）。
5. **B の写し。** B の `tests/support` は T17-F5 の直す前のまま（D117 の再現では B の今の木でも RES-PIDS の 3 件が ValueError）。決定 5 のとおり、①が W-C6 の判定器を取り込む時に入る。その時、B の能力の検出が PF-06 の `image_id` を出す必要がある（出さなければ PF-06 は FAIL、image が無ければ `null`）。

### 17.9 守ったこと、していないこと

- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、特権の試験、課金はしていない。試験は `-m "not privileged and not sandbox and not simulation and not e5 and not e6"` で走らせた。
- A 枝・B 枝には push していない。`src/`、`e6_trust.py`、`e6_launcher.py`、`e6_c6.py` には触っていない。
- subagent は使っていない。
- 実装した agent 自身の確かめであり、独立の審査ではない。
