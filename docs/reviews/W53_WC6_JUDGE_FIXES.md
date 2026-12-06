# W53：W-C6 判定器の弱点の訂正（E-6 判定器。DRAFT）

状態：**DRAFT。** 別の枝 `dev/w-c6-judge` での先行開発。A 枝（`impl/phase-2-evaluation`）にも B 枝（`dev/weekend-e6-development`）にも取り込んでいない。正式な受入の状態、関門、E-6 の判断は何も変えない。E-5／E-6 の実行、実の VM、特権の試験、有料の API、課金はしていない。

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
- どの失敗も判定器の訂正とは関係がない。2 回目の実行で、上の環境の原因を取り除いて確かめた。

## 11. 守ったこと、していないこと

- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、課金はしていない。
- `privileged` の印の付いた試験を、最初の回帰の実行の UID 0 で走らせてしまった（10.1）。2 回目の実行では除いた。
- A 枝・B 枝には push していない。B の木での確かめ（9 章）は手元の写しだけで行った。
- subagent は使っていない。
- 実装した agent 自身の確かめであり、独立の審査ではない。取り込みは③の点検の後に①が行う。
