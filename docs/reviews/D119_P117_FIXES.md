# D119 P117 の直し（B の E-6 の部品：中断の報告、後始末の確かめ、VM の確かめ）

> 文書の状態：**DRAFT**（2026-12-07）。B だけの直し。判断を仰ぐ点は 9 章。回帰と静的な検査は 8 章。

## 1. 要約

- **出どころ**：agent-core-evidence `claude/p117-evidence`（`b2a3bd3`）の `P117_D117_CHECK/REPORT.md` と `scripts/`（P117 は D117 の点検。対象は A `369f182`・B `daac738`）。
- **凍結の木**：B `dev/weekend-e6-development` の `1c0304a`（D118 の後。P117 の対象の `daac738` の後に D118 が入ったが、F1〜F6 の場所の中身は同じ）。先に凍結の木で失敗を再現し、直し、試験を足し、変異の試験をした。
- **F1（中断の報告と `finish`）**：`run_e6` の始まりから受入まで（事例の前、普通の終わりの処理 `_finalize`、封印、受入）を一つの `try/except BaseException` に入れた（`run_e6` → `_ended`）。どこで中断しても（`KeyboardInterrupt` も、外へ出たほかの例外も）、同じ例外に報告（`e6_report`、FAIL、unsafe）を付けて投げ直し、`finish` は 1 回だけ呼ぶ。事例の中の中断は D117 の報告（中断した事例、止めた終わりの処理）のまま。
- **F2（中断した lifecycle の `cleanup_verified`）**：`bounded_run` が保護を解いた（disarm を adapter が True で答えた）ときだけ True にした。`bounded_run` は後始末を時間内に確かめた後でしか disarm しないので、解放は `bounded_run` の確かめそのもの。後始末・disarm・arm の中の中断は False（既定）。
- **F3（VM の確かめ）**：`prepare_vm.sh` は `systemd-detect-virt --vm` を呼ぶ。`prepare_check.py` は systemd-detect-virt(1) の container の名前（`docker` など 11）を VM として通さない。
- **F4（調べられない `cgroup.kill`）**：`PermissionError`（ほかの `OSError` も）は「確かめられない」とし、PF-02 を出さない（UNCONFIRMED、閉じた側）。同じ形の `etc/os-release` の `stat` も直した（指示の外、5 章）。
- **F5（P117 の生き残りの変異）**：P117 の probe で違いが出た 14 件（Y03・Y10・Y11・Z05〜Z08・W01・W04・V01・V02・V07・V08・V09）を、それぞれ殺す試験を足した。`prepare_vm.sh` を実際に走らせる試験を入れた（`--apply` は実装しないまま）。
- **F6（FIFO の `/etc/machine-id`）**：識別の file は `O_NONBLOCK` で開き、開いた後に普通の file であることを確かめてから読む。
- **T17-F5（F7）**：②が `dev/w-c6-judge` で直したので、ここでは触れない（判定器の取り込みの時に入る）。
- **D118 の判断を仰ぐ点 1〜6**：すべて案どおりに決まった。D118 の文書 10.1 に「決定」として書いた（A と共通の commit）。
- **外部の契約**：変えていない（7 章）。守るクラス、C6-A の試作、②の判定器の 4 ファイルも変えていない。

## 2. F1：中断の報告と `finish`（T18-F3 の残り）

### 2.1 再現・訂正・試験・変異の表

| 指摘 | 再現（凍結 `1c0304a`、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| F1 普通の終わりの処理の中と後、事例の前の中断に報告が無い。`finish` も呼ばれない所がある | P117 の `p117_coord_probe.py`：clean な run の clock の呼び出し 105 回の各所で `KeyboardInterrupt` を起こすと、26 か所（1〜5、85〜105）で報告なし、17 か所（1〜5、85〜94、97、98）で `finish` 0 回。`p117_coord_probe2.py`：`RuntimeError` でも 10 か所（1〜5、85・86、103〜105）で報告なし、封印なし | `run_e6` の本体を `_run_e6` に移し、`run_e6` は全体を `try/except BaseException` で包む。外へ出た例外に報告が無ければ `_ended` が報告（どこまで進んだか `_Progress` から：決まった行、残りは unexecuted、理由は「the run was interrupted」と、終わりの処理の lifecycle の理由）を付け、collection を封印し（まだなら）、`finish` を呼ぶ（まだなら。`_Once` が 1 回だけにする）。`finish` が失敗したら、その失敗を報告付きで投げる（文脈は最初の中断） | `test_d119_coordinator.py`：clock の全 105 か所の走査（`KeyboardInterrupt`：報告・FAIL・unsafe・行の数・`finish` 1 回・封印。`RuntimeError`：報告と `finish` 1 回、外へ出たときは同じ所の中断と同じ扱い）、終わりの処理の中の中断で `finish` が失敗する場合、`finish` 自身の中断（再び呼ばない） | N01〜N08（11 章） |
| Z05 事例から外へ出たほかの例外 | 生き残り（P117）。D119 の試験：同じ所の `KeyboardInterrupt` と行・止まった所・終わりの処理の記録が同じであること | （D117 の形のまま） | 上の `RuntimeError` の走査 | Z05 |
| Z06 中断した run を封印しない | 生き残り（P117） | （D117 の形のまま） | 走査の各所で `collector.sealed` | Z06 |
| Z07 中断の終わりの処理を halted にしない | 生き残り（P117） | （D117 の形のまま） | 事例の中の中断の各所で、終わりの処理の lifecycle が `not_started` | Z07 |
| Z08 中断した行から lifecycle の理由を落とす | 生き残り（P117） | （D117 の形のまま） | `test_z08_the_interrupted_row_keeps_its_lifecycle_reasons` | Z08 |

凍結の木での新しい試験の結果は 11 章の表（赤）。

### 2.2 中断の前と後（`p117_coord_probe.py`・`p117_coord_probe2.py`、UID 0）【実験】

| | 凍結 `1c0304a` | D119 |
|---|---|---|
| `KeyboardInterrupt`：報告あり | 79／105 | 105／105 |
| `KeyboardInterrupt`：`finish` 0 回 | 17 か所 | 0 か所（どこでも 1 回） |
| `RuntimeError`：外へ出て報告なし | 10 か所 | 0 か所 |
| 中断の後の封印（collector がある所） | 封印なし 24 か所（3〜5・85〜105） | すべて封印 |

`p117_coord_probe.py` の「BAD」の印（行の数、判定、`finish` の回数の違い）は D119 で 0 件。

### 2.3 決めたこと

- 事例の前（clock の 1〜5）の中断でも `finish` を呼ぶ。中断した run は何も持ったままにしない（D111 の方針）ため。一方、中断でない早い return（信頼の源が無い、adapter が無い、準備の予算を超えた、仕様が変わった）は、今までどおり `finish` を呼ばない（変えていない。9 章の 2）。
- `finish` が一度呼ばれたら（失敗しても）、もう呼ばない。解放を二度しないため。fake の `finish` は二度目を何もしないが、本物がそうとは限らない。
- 事例の中の中断（D117 の `_interrupted`）は変えていない。その終わりの処理が `finish` の前で中断した場合（二回目の中断）にも、`_ended` が `finish` を呼ぶ。

### 2.4 STATUS の T18-F3

B の STATUS は T18-F3 を「訂正済み（D117）」と書いていた。実際は事例の中の中断だけだった。D119 の STATUS で「D117 では一部だけ。D119 で訂正（内部受入前）」に書き直した。

## 3. F2：中断した lifecycle の `cleanup_verified`

### 3.1 再現・訂正・試験・変異の表

| 指摘 | 再現（凍結、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| F2 後始末の中の中断で `cleanup_verified=True` | 2 番目の事例の `cleanup` の中（本当の後始末の前・後）、`disarm` の中、`arm` の後の中断で、行が `cleanup_verified=True`（4 件とも、`armed_left=['tok-2']` など保護が残る） | `_Tracked.disarm_emergency_stop` が、adapter が True と答えた token を `released` に記録する（時計を読む前に）。`_protected` は、この lifecycle の token が解放されたときだけ `_Interrupted.cleanup_verified` を True にする | `test_f2_an_interruption_inside_the_protection_is_not_a_verified_clean_up`（4 件）、`..._whose_disarm_failed_is_not_verified`、`..._whose_protection_was_released_is_verified`、走査の各所で「True の行の token は解放済み」 | N09〜N11 |

### 3.2 `bounded_run` から受け取る形について

指示は「後始末を確かめたかどうかを `bounded_run` から受け取る」。`bounded_run` は②の判定器の 4 ファイルの一つ（`tests/support/e6_evidence.py`）にあり、触れない決まり（指示の 4）。そこで `bounded_run` 自身は変えず、`bounded_run` が呼ぶ adapter の包み（coordinator の `_Tracked`）で、`bounded_run` の確かめの最後の段（disarm）に届いたかを受け取る形にした。`bounded_run` は、後始末が True を返し、かつ時間内であったときだけ disarm する（`e6_evidence.py` の `bounded_run` の後半）。この順が変われば、この受け取り方も変える必要がある（9 章の 1）。

## 4. F3・F6：VM の確かめ（`prepare_check.py`・`prepare_vm.sh`）

### 4.1 再現・訂正・試験・変異の表

| 指摘 | 再現（凍結、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| F3 container の名前が VM として通る | `p117_prepare_probe.py`：`docker`・`lxc`・`podman`・`systemd-nspawn`・`wsl`・`container-other` が status 0（BAD 6）。この container では `systemd-detect-virt` が `docker`、`--vm` で `kvm`（確かめた） | `prepare_vm.sh`：`systemd-detect-virt --vm`。`prepare_check.py`：`CONTAINERS`（systemd-detect-virt(1) の 11 の名前）を拒む。理由の文は `systemd-detect-virt --vm: '<名前>'` | `test_f3_a_container_is_never_a_virtual_machine`（11）、`test_f3_a_virtual_machine_passes`、走らせた script で `systemd-detect-virt` が `--vm` だけで呼ばれること | N12〜N14、V10 |
| F6 FIFO の `/etc/machine-id` で止まる | 子プロセスで `main` を走らせると 20 s で時間切れ（凍結の木） | 最後の部分を `O_NONBLOCK` で開く。読む前に `fstat` で普通の file を確かめる（前から） | `test_f6_a_fifo_identity_file_never_blocks_the_check`（子プロセス、期限 20 s、「not a regular file」で拒否） | N18・N19 |
| V01 大文字の virt | 生き残り（P117） | （前から小文字だけ） | `test_v01_a_virtualization_name_is_lower_case` | V01 |
| V02 上限ちょうどの file | 生き残り（P117） | （前から上限は含む） | `test_v02_an_identity_file_of_exactly_the_bound_is_read` | V02 |
| V07 directory のリンク | 生き残り（P117） | （前から辿らない） | `test_v07_no_directory_of_an_identity_file_is_followed`（`etc`、`sys`、`sys/class/dmi`、`sys/class/dmi/id`） | V07 |
| V08 host の検査の失敗を無視 | 生き残り（P117） | （前から止まる） | `test_v08_v10_a_failed_host_check_stops_apply_at_once`（script を走らせる） | V08 |
| V09 設定の検査の失敗を無視 | 生き残り（P117） | （前から止まる） | `test_v09_a_failed_config_check_stops_even_the_dry_run`（placeholder、別の環境の記録、形の違う記録） | V09 |

### 4.2 script を走らせる試験

`prepare_vm.sh` を `bash` で走らせる。`PATH` の先頭に fake の `id`（`-u` で 0）と `systemd-detect-virt`（引数を記録し、`--vm` なら `none`、無ければ `docker`）を置く。

- dry run：計画を出し、`dry run only: nothing was changed` で終わる。何も確かめに行かない。
- 設定の検査の失敗（V09）：計画の前に止まる（rc 1）。
- `--apply`：root の確かめ（fake）の後、host の検査が失敗すると、その 1 行だけで止まる（後の確かめは走らない）。host の検査は、この host の本物の `/etc/machine-id` と `/sys/class/dmi/id/product_uuid` を読む。承認の参照を与えないので、どこでも必ず拒まれる。何も準備しない（`--apply` は実装していない）。
- root でない（fake の `id` が 1000）：`not root` で止まり、`systemd-detect-virt` は呼ばれない。

D117 の文書の「script は走らせない」は、D119 からは当たらない（走らせるが、何も変えない）。

## 5. F4：調べられない `cgroup.kill`（と `os-release`）

| 指摘 | 再現（凍結） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| F4 `r--` の委ねた directory で `PermissionError` が pf02 の外へ出る | UID 1000 で実の `0444` の directory：`PermissionError`（UID 0 は拒まれないので再現しない）。`os.stat` を差し替えた `EACCES`・`EPERM`・`EIO`：両 UID で外へ出る | `_kill_file` は `FileNotFoundError` を「無い」（False）、ほかの `OSError` を「確かめられない」（None）にする。`pf02` は None のとき PF-02 を出さない（UNCONFIRMED） | `test_f4_a_kill_file_that_cannot_be_examined_is_unconfirmed`（3）、`..._without_search_permission`（UID 1000 は None、UID 0 は見える）、`..._missing_kill_file_is_still_absent` | N15・N16 |
| （指示の外）`etc` が search できないと `os-release` の `stat` で同じ例外 | `os.stat` を差し替えた `EACCES`・`EIO`：外へ出る | `os-release` の `stat`・`readlink` の `OSError`（`FileNotFoundError` を除く）は事実なし | `test_f4_an_os_release_that_cannot_be_examined_is_no_fact`（2） | N17 |
| W01 `.../os-release` のどれでも辿る | 生き残り（P117） | （前から `usr/lib/os-release` だけ） | `test_w01_only_usr_lib_os_release_is_followed`（4） | W01 |
| W04 書き込みの bit のどれでも | 生き残り（P117） | （前から owner だけ） | `test_w04_only_the_owner_write_bit_makes_the_kill_file`（4） | W04 |

## 6. F5：P117 の生き残りの変異（trace の欄）

| 変異 | P117 の probe の違い | 試験 |
|---|---|---|
| Y03 2 つの読みの数の欄だけを比べる | path と comm の偽造で偽の PASS | `test_y03_a_line_whose_texts_read_two_ways_is_not_read`（2）、同じ欄の 1 通りの読みは読む |
| Y10 print_fmt で escape を残す | `'a=%d\\n'` を返す | `test_y10_a_print_format_with_another_escape_is_unusable`（`\n`・`\t`・`\x41`・`\101`） |
| Y11 求める欄に `%s` を許す | 理由の文だけ違う（P117） | `test_y11_...`：`pid=%s`・`dst_id=%s` の format では事象を読まない（変異の後は数として読んでしまう）、理由の文 |

ほかの 11 件（Z05〜Z08、W01・W04、V01・V02・V07〜V09）は 2〜5 章の表。P117 で違いが出なかった 12 件（Y01・Y05・Y08・Y09、Z02〜Z04、W02・W05、V03・V05・V10）は指示の範囲の外（V10 は F3 の試験で殺す）。

## 7. 既存の試験、道具、守るもの、外部の契約

- **既存の試験**：変えていない。D117 の試験（`test_d117_*`）は直した後もそのまま通る。
- **道具**（証拠の枝）：`mut/mutate.py`（D118 の runner の写し、作業の場所を `/tmp/d119/mut` にした）、`mut/muts_d119.py`（34 件）、`red/red.sh`、`scripts/reg.sh`（D118 の写し、B の集合に D119 の 4 file を足した）、`p117/`（P117 の scripts の写しと、`pvm/` の入力を作り直したもの）、`probe/`（P117 の probe の出力：凍結と D119）。
- **守るもの**：守るクラスと C6-A の試作は `ast_protected.py HEAD` で 11 SAME（8 章）。②の判定器の 4 ファイルは変えていない（`bounded_run` は `e6_evidence.py` にあるので、3.2 の形にした）。
- **外部の契約**：P1・P2 の IPC、拒否の code、`SandboxBackend` は変えていない。`run_e6` の口（引数と戻り値）は同じ。外へ出る例外に `e6_report` が付く所が増えた（D117 の方針の範囲）。`prepare_check.py` の理由の文が `systemd-detect-virt --vm:` に変わった。`pf02` は、`cgroup.kill` を調べられないとき None を返す（前は例外）。どれも試験の支えと道具の中で、外部の契約ではない。

## 8. 回帰と静的な検査【実験】

木は B `68af781`（code と試験。後の 2 つの commit は文書だけ）と A `68d2f72`（D118 の決定の記録と STATUS。code は D118 のまま）。走らせ方は D118 と同じ（`scripts/reg.sh`。印 `not privileged and not sandbox and not simulation and not e5 and not e6`、`-W error::ResourceWarning`、`-p euidplug -s`）。記録は証拠の枝の `reglogs/`。

| 集合 | A UID 1000 | A UID 0 | B UID 1000 | B UID 0 |
|---|---|---|---|---|
| 回帰の集合（set） | 2539 passed | 2539 passed | 2838 passed | 2838 passed |
| C6-A の試作（c6a） | 1082 passed | 1082 passed | 1082 passed | 1082 passed |
| 判定器の集合（judge） | 1087 passed、3 deselected | 1087 passed、3 deselected | 1712 passed、3 deselected | 1712 passed、3 deselected |
| D80 の集合（d80） | — | — | 2 passed、34 deselected | 2 passed、34 deselected |
| bp | 6 passed | 6 passed | 6 passed | 6 passed |
| B の全部（`tests/`） | — | — | 17 failed、6872 passed、141 deselected | 14 failed、6875 passed、141 deselected |

- **B の全部の失敗**：どちらの UID も `tests/unit/test_secret_scan.py` だけ（UID 1000 で 17、UID 0 で 14）。理由は、`-s` の下で `euidplug` が書く `EUID <uid> <node id>` の行が、試験の捕まえた stdout に混ざること（`assert (0, '\nEUID 0 …') == (0, '')`、`'' != 'blob.bin: binary-file-not-allowed'` など）。走らせ方の問題で、D119 の変更とは関係しない。同じ file を `euidplug` と `-s` なしで走らせると A・B とも UID 0 で 59 passed（`reglogs/secretscan_plain_wt-{a,b}_uid0.txt`）。UID 1000 だけの 3 件（`test_this_repository_has_no_findings`）は、scan が 2（走査の誤り）を返した。木の持ち主が root で、UID 1000 の git がその repository を拒む（safe.directory）ためと見る【推定、git の出力は記録に無い】。UID 0 では通った。
- **数の照合**：B の全部の合計 6889（UID 1000 と UID 0 で同じ）は、P118 の時点の 6820 に D119 の新しい試験 69 を足した数と一致する。
- **静的な検査**（`scripts/static.sh`）：

| 検査 | A `68d2f72` | B `68af781` |
|---|---|---|
| ruff check | All checks passed | All checks passed |
| ruff format | 403 files already formatted | 461 files already formatted |
| mypy | 403 source files、問題なし | 461 source files、問題なし |
| lint-imports | 10 kept、0 broken | 10 kept、0 broken |
| 守るもの（`ast_protected.py HEAD`） | 11 SAME | 11 SAME |
| 判定器の 4 file と C6-A の試作の差分（凍結の木に対して） | 空 | 空 |

- **CI**：push の後に `check_ci.sh` で A・B の head の workflow run と check を数える（結果は報告と証拠の枝 `logs/check_ci_*.txt`）。

## 9. 判断を仰ぐ点

1. **F2 の受け取り方**：`bounded_run`（②の `e6_evidence.py`）を変えずに、adapter の包みで disarm の答えを受け取る形にした（3.2）。`bounded_run` が確かめた結果を自分で返す形にするかは、判定器の取り込み（D120）で②の側と決めたい。
2. **中断でない早い return と `finish`**：信頼の源が無い、adapter が無い、準備の予算を超えた、仕様が変わった、で返るとき、`run_e6` は `finish` を呼ばない（D119 の前から）。中断のときは D119 から呼ぶ。早い return でも呼ぶようにするか。
3. **container の名前の一覧**：systemd-detect-virt(1) の container の名前を拒む一覧（denylist）にした。`--vm` を使うので container の中でも VM の名前か `none` しか出ないはずで、一覧は二重の守り。VM の名前の一覧（allowlist）にする案は、新しい systemd の名前を拒んでしまうので採らなかった。
4. **`os-release` の同じ形の例外**：指示は `_kill_file` だけだったが、同じ file の `_os_release` にも同じ形（`stat` の `PermissionError` が外へ出る）があったので直した。
5. **print_fmt の `\\` の後の文字（INFO、直していない）**：`\\` の後に `"` と `\` 以外の文字が続く format（例 `a=%d \\ x`）は、正しい escape でも使えないとして拒む（閉じた側）。Y10 の試験を書く中で見つけた。実の kernel の format にこの形があるかは未確認。

## 10. 未確認の項目

- 実の systemd-detect-virt の `--vm` の出力（E-6 の VM の上で）。この container では `kvm` だった。
- 実の kernfs で、search のない委ねた directory の `cgroup.kill` の `stat` が `EACCES` になること（fake の root で確かめた）。
- 実の DS・実の adapter での中断（clock の走査は fake と合成の clock だけ）。
- P117 の `p117_survivor_probe*.sh` は P117 の container の path（`/tmp/p117/...`、`/tmp/p106/venv`）に結ばれていて、そのままでは走らない。D119 では probe 本体（`p117_*_probe.py`）を直接走らせた。
- P117 の `p117_prepare_probe.py` の入力（`pvm/real.json`・`c02_zero_bounds.json`）は P117 の証拠に無い。D119 では、D119 の試験の `_filled()`（承認の参照は probe に合わせ `APPROVAL-1`）と、雛形の `<...>` を埋めて限度を 0 のまま残したもので作り直した（証拠の `p117/pvm/`）。P117 の入力と同じとは確かめていない。凍結の木での BAD の数（6）は P117 の `daac738` の値と同じだった。

## 11. 結果【実験】

### 11.1 凍結の木での新しい試験（赤）

新しい試験の 4 file を凍結 `1c0304a` の写しに入れて走らせた（`red/red.sh`、記録は `logs/red_final_uid{1000,0}.txt`）。

| 試験 | UID 1000 | UID 0 |
|---|---|---|
| 合計 | 32 failed、37 passed | 31 failed、38 passed |
| F1 の走査（`KeyboardInterrupt`・`RuntimeError`）、`finish` の失敗、`finish` 自身の中断 | 4 failed | 4 failed |
| F2（後始末・disarm・arm の中の中断、disarm の失敗） | 5 failed | 5 failed |
| F3 の container の名前 | 11 failed | 11 failed |
| V01 大文字の virt | 4 failed（理由の文が `--vm:` に変わったため。凍結の木でも拒否はする） | 4 failed（同じ） |
| F6 FIFO | 1 failed（20 s で時間切れ） | 1 failed |
| V08・V10 の script の `--apply` | 1 failed（`systemd-detect-virt` が `--vm` なしで呼ばれた。host の検査の失敗では止まる） | 1 failed |
| F4（`os.stat` を差し替えた `EACCES`・`EPERM`・`EIO`、`os-release`） | 5 failed | 5 failed |
| F4 の実の `r--` の directory | 1 failed（`PermissionError`） | passed（UID 0 は拒まれない） |

通った 37／38 件は、P117 の生き残りの変異を殺す試験（凍結の木のコードは正しい）と、閉じた側の試験（`F3` の VM の名前、`v02`・`v07`・`v09`、dry run、root でない時、`f2` の解放の場合、`z08`、`f4` の無い file、`w01`・`w04`、`y03`・`y10`・`y11`）。

### 11.2 変異の試験（最終の木 `68af781`）

各変異は木の写しに一つずつ当てた（`mut/mutate.py`、`mut/muts_d119.py`）。試験は D119 と D117 の 8 file。

| 組 | 数 | UID 0 | UID 1000 |
|---|---|---|---|
| P117 の生き残り（Y03・Y10・Y11・Z05〜Z08・W01・W04・V01・V02・V07〜V10） | 15 | 15 殺した | 15 殺した |
| D119 の直し（N01〜N19） | 19 | 19 殺した | 19 殺した |

- 当てられない変異（pattern の数が 1 でない）は 0。生き残りは 0。各 UID の記録の `KILLED` の数（34）が仕様の件数（`len(MUTS)` 34）と一致することを数えて確かめた（`mut_logs/mut_final_uid{0,1000}.log`）。
- V07・V10 は D119 で code の場所が変わったので、同じ弱め方を新しい場所に当てた（仕様に「adapted」と書いた）。V10 は P117 で違いの出なかった件だが、F3 の試験で殺せるので入れた。
- N11 は D117 の決め方（失敗の型から）に戻す変異。F2 の試験で殺した。

### 11.3 P117 の probe（凍結と D119、UID 0）

| probe | 凍結 `1c0304a` | D119 |
|---|---|---|
| `p117_coord_probe.py`（clock の走査 105） | 報告なし 26、`finish` 0 回 17 | 報告なし 0、BAD 0 |
| `p117_coord_probe2.py`（`KeyboardInterrupt`・`RuntimeError`） | 報告なし KI 26・RE 10、封印なし 24 | 報告なし 0、封印なし 0（collector の無い 1・2 を除く） |
| `p117_prepare_probe.py`（`pvm/` は作り直した、10 章） | BAD 6（container の名前） | BAD 0 |
| `p117_trace_probe.py`・`p117_cap_probe.py` | BAD 0 | BAD 0 |
