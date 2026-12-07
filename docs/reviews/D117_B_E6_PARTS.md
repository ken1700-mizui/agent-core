# D117 B 枝の E-6 の部品の直し（W-C6b の前半）と D116 の判断の反映

> 状態：**DRAFT**（実装した agent 自身の確認。独立の審査ではない）
> 対象：A `impl/phase-2-evaluation`（開始 `ff4b70b`）、B `dev/weekend-e6-development`（開始 `3521b6f`）
> 読んだ証拠：`claude/agent-core-overnight-audit-2tye3n` の C02（`audit/FINDINGS_INDEX.md`、`reports/T17.md`・`T18.md`・`C5.md`、`evidence/T17`・`T18`・`C5` の再現の script）、`dev/plan-c-sg1`（`9e010fe`）の W51 の 3.1・3.2・4 章

## 1. 要約

- **作業 1（D116 の判断 2・4・5 の反映、A と B）**：合成の DS の記録は `p1_journal_head` の事象を既定で書かない（実の DS は書かないため）。偽の事象が要る試験だけが明示して渡す。tick の失敗の後の START の拒否の見直しを STATUS の追跡の行にした（判断 4）。起動器の記録の `at_ns` は参考の情報で、順序は鎖の `seq` で決めることを D116 の文書 10.1 に書いた（判断 5）。A で直し、B に `cherry-pick -x` した。
- **作業 2（B だけ、C02 の指摘）**：T18-F1・C5-N1・C5-N2（trace の欄の位置の解析）、T18-F2（回復の stop を予算の関門の外へ）、T18-F3（中断の報告と finish）、T18-F4（緊急の停止と後始末の失敗）、T18-F5（能力の検出）、T18-F6（`prepare_vm.sh` の host の結び付け）を直した。**T17-F5 は直していない**：該当の箇所が触れてはいけない `tests/support` の 4 ファイル（`e6_evidence.py`・`e6_cases.py`）の中にあるため（9 章の判断 1）。
- どれも先に凍結の木（A `ff4b70b`／B `3521b6f`）で失敗を再現してから直した【実験】。変異 42 をすべて両 UID で振る舞いの試験が殺した【実験】。
- 守るクラス（`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation`）と C6-A の試作は変えていない（AST の比較で 11 SAME【静的】）。`src/` も変えていない。②の `dev/w-c6-judge` が変えている 4 ファイル（`e6_cases.py`・`e6_evidence.py`・`e6_harness.py`・`e6_spec_fixture.py`）には触れていない。
- 対象から外したもの（指示どおり）：VM の外の記録の受け渡し（preflight_ledger、PF-11 の運用者の記録）と、能力の検出が新しい PF-05・PF-07 の事実を出すこと。②の判定器の直しを B に取り込む時に一緒に行う。

## 2. 作業 1：D116 の判断の反映

| 判断 | 変えたもの | 確認 |
|---|---|---|
| 2（合成の DS の記録の `p1_journal_head` を消す） | `tests/unit/test_d115_c6_minimal.py` の `build_source` は既定で事象を書かない（`head_events` を明示した時だけ書く）。偽の事象は `forged_head_event(image)` で作り、それを要る試験（起動器の記録が無い時の S11、W3 の差し替え）だけが渡す。`tests/support/e6_c6.py` の `HEAD_EVENT` の定数を除いた（使う所が無くなった）。成功の試験は `result["events"] == []` を確かめる。 | 凍結（A `ff4b70b`）の試験は `events[0] == "p1_journal_head"` を確かめていた（合成が実とずれていた）。C6 の本体（`e6_c6.py` の `Pipeline`）は変えていない：期待の head は D116 の作業 3 から起動器の記録だけで決まるので、事象を消しても結果は同じ。D115・D116 の関係の試験 165 は A・B・両 UID で合格。 |
| 4（tick の失敗の後の START の拒否） | 方針は変えない。STATUS に追跡の行「tick の失敗の後の START の拒否（長時間の運用の前に見直す）」を足した：一つの受領の失敗が続くと START が止まり続ける。 | 文書だけ |
| 5（起動器の記録の `at_ns`） | D116 の文書 10.1 に、`at_ns` は参考の情報で、順序は鎖の `seq` で決めると書いた。 | 文書だけ |
| 1・3 | 変更なし（L1-g の実の chown の試験は段階 3、`StoredRuleUnsupportedError` はそのまま）。 | — |

- A のコミット `99b12cf`、B の `cherry-pick -x` は `398b41f`。patch-id はどちらも `f48666bbc7c676f114cb06e9d48655ea69e6bbf3`（同一）。

## 3. 作業 2：C02 の指摘ごとの再現・訂正・試験・変異

### 3.1 表

| 指摘 | 再現（凍結 B `3521b6f`）【実験】 | 訂正 | 試験（凍結 B → 直した後） | 変異 |
|---|---|---|---|---|
| T18-F1 | comm を `a dst_id=7` にすると、cgroup の外への移動が中への移動に読まれ、終わりの判定が PASS（`worker` なら UNCONFIRMED） | trace の行を、保存した print format に従う欄の位置で解析する（3.2） | `test_d117_tracefs_fields.py`（22）：凍結では import の段で失敗（`DEFAULT_FORMATS`・`print_fmt` が無い）、直した後 22 passed | M-F1a〜h（8）殺した |
| C5-N1 | 既定の fork の欄（`parent_pid`）を kernel は出さないので fork の行が一つも読まれない。kernel の名前にすると、`child_comm` の `a pid=1` で親が pid 1 になり PASS | 既定を kernel の出す名前（`pid`・`child_pid`）にし、位置で読む | 同上 | M-F1d ほか |
| C5-N2 | comm の `a sig=15`・`x sig=9` で sig が 15・9 に置き換わる（SIGCHLD が SIGKILL に見える） | 位置で読む | 同上（sig は 17 のまま） | M-F1a ほか |
| T18-F2 | 予算を使い切った後の回復で `trace_source.stop` が関門に拒否され、窓が開いたまま（`trace windows still open: ['w-…']`、recovery `unverified`） | 回復の stop と `is_active` は関門の外の元の adapter（`recovery_view`）で呼ぶ | `test_d117_coordinator.py`（8）：凍結 6 failed／2 passed、直した後 8 passed | M-F2 殺した |
| T18-F3 | `run_e6` の中の `KeyboardInterrupt` で報告が無く、`finish`（封印・supervisor の解放）も呼ばれない | 中断した事例・残りの未実行・処分 UNSAFE を記録し、止めた時の finalization（`finish` を含む）を走らせ、報告を `e6_report` に付けて**同じ例外**を投げ直す（D111 の方針）。後始末が中断を `CleanupIncompleteError` に変えても中断として扱う。finish の中の二度目の中断は、最初を context にして上げる | 同上 | M-F3a〜d（4）殺した |
| T18-F4 | 緊急の停止が働き後始末も失敗した時に `cleanup_verified=True` | `cleanup_verified` を失敗の型（`CleanupIncompleteError` でない）から決める | 同上 | M-F4 殺した |
| T17-F5 | 再現した（凍結と今の木で同じ）：`'²'`・`''`・`'6²'` で `ValueError`、`'١٦'`（非 ASCII の数字）が PASS | **直していない**（9 章の判断 1） | — | — |
| T18-F5 | 実の `/` から何も分からない：`mounts` 0 件、`pf02` None、`os_release` `{}`、`environment_facts` の os が None | W51 4.2 に従う（3.3） | `test_d117_capabilities.py`（31）：凍結 30 failed／1 passed、直した後 31 passed | M-F5a〜m（13）殺した |
| T18-F6 | `grep -q '<'` は、`<` を埋めて上限を 0 のままにした設定を受け付ける（`require_real` は拒否）。host の確かめはどの Ubuntu 24.04 でも通る | `tools/e6/prepare_check.py`（新しい）で `require_real` と host の結び付け（3.4） | `test_d117_prepare_vm.py`（36）：凍結では import の段で失敗（モジュールが無い）、直した後 36 passed | M-F6a〜o（15）殺した |

- 再現と赤の数は両 UID で同一（`logs/red_all_frozenB.log`、`logs/c02_repro_*.log`）。
- C02 の再現の script を、凍結と直した後の木の両方で走らせた（T18-F1・C5-N1・C5-N2：`c02_repro_tracefs.log`、T18-F2〜F4：`c02_repro_coordinator.log`、T18-F5：`c02_repro_capabilities*.log`、T18-F6：`c02_repro_prepare_vm.log`）。

### 3.2 trace の欄の位置の解析（T18-F1・C5-N1・C5-N2）

- 前は行の `\w+=\S+` を全部辞書にし、最後のものが勝っていた。comm（workload が決める）は大事な欄より後に出るので上書きできた。
- 今は、事象ごとの print format（tracepoint の `format` ファイルの `print fmt: "..."`、PF で保存する）から正規表現を作り、行**全体**がその形に一致する時だけ読む。各変換は、その前に書かれた名前（`dst_id=%llu` → `dst_id`）で呼ぶ。
- 一つの行が二通りに読める時（怠惰な一致と貪欲な一致の組が違う）は読まない（`a line read two ways (ambiguous fields)`）。行の頭（`comm-pid (tgid) [cpu] flags ts: name:`）も同じ方法で二通りを拒否する。
- 使えない format（対応しない変換、名前の無い変換、名前の重複、要る名前が無い、要る欄が数でない）の事象は一つも読まず、問題として一度だけ記録し、窓は不完全（UNCONFIRMED）になる。
- 数の欄：符号なしは `\d+`、符号ありは `-?\d+`。対応する変換は `lld|llu|ld|lu|d|i|u|s|%` だけ（幅・旗は拒否）。
- `print_fmt(text)` は保存した `format` の文から `print fmt` の文字列を取り出す（`\"` と `\\` 以外の escape を含めば None）。
- 既定（`DEFAULT_FORMATS`）は一般に公開されている format の形で、**E-6 の kernel では未確認**（8 章）。PF で保存した format を収集と再生へ渡す配線は、VM の外の記録の受け渡しと一緒に後で行う（9 章の判断 2）。
- 既存の `test_weekend_tracefs.py` の「名前を変えられる」試験は、名前に合う format も一緒に渡すようにした（期待は変えていない）。

### 3.3 能力の検出（T18-F5、W51 4.2 と試験の計画 T5-1〜9）

- **os-release**（T5-1〜3）：`etc/os-release` が普通のファイルなら前と同じ。リンクなら、相対で、`root` の中で `usr/lib/os-release` に正規化される時だけ一回辿る（辿った先はリンクを辿らずに開くので、二段のリンクは拒否）。`etc/os-release` が無ければ `usr/lib/os-release` を読む（os-release(5)）。`etc` 自体がリンク・ほかの名前・絶対のリンク・`root` の外は読まない。読んだ所は `os_release_source(root)` が返す（`path`・`link`・`resolved`）。
- **proc/<pid>**（T5-4・5）：`proc/self`（実の系ではリンク）の代わりに `proc/<pid>`（既定は `os.getpid()`、正の int、bool は拒否）を読む。PF-02 は `<pid>` と PID 1 の `ns/mnt` のリンクの値が読めて等しい時だけ出す。読めない（無い、リンクでない、kernel が拒否する EACCES）時は None（UNCONFIRMED）。
- **cgroup.kill**（T5-6・7）：開かない（kernfs は書くだけの 0200 のファイルを読むために開くと拒否する）。委任の directory をリンクを辿らずに開き、その記述子から `stat(follow_symlinks=False)` で調べる。普通のファイルで所有者の書く bit がある時だけ真。委任の directory の所有者を `delegated_owner` に記録する（リンクなら None）。
- **読み**（T5-8）：`MAX_FACT_BYTES` の内で EOF まで繰り返して読む（一回の `read` が一部だけを返しても全体を読む。超えれば事実なし）。
- **T5-9**（実の `/` での確認、この container）：直した後は `mounts` 26 件、`os_release` と `environment_facts` の os が `ubuntu`・`24.04` になった。PF-02 は None のまま：この container では PID 1 の `ns/mnt` を読むと UID 0 でも EACCES になる（**この確認の途中で見つけ、試験 `test_t5_5_a_namespace_link_refused_by_the_kernel_is_unconfirmed` を先に足して直した**：前は `PermissionError` で落ちていた）。`proc/self` をリンクにした偽の木（C02 の木に ns のリンクと 0200 の cgroup.kill を足したもの）では、両 UID で PF-02 が出る（`delegated_owner` は 0／1000）。凍結の木は `pid` の引数を持たない（`t5_9_fake_uid*.log`）。
- 既存の偽の木（`test_weekend_capabilities.py`、`test_d67_b_config.py`）は `proc/self/mountinfo` を `proc/<PID>/mountinfo` にし、`ns/mnt` のリンクを足し、`pid` を渡すようにした。`test_d67_b_config.py` の期待には `delegated_owner`（リンクの時 None、directory の時 `os.getuid()`）を足した。期待を緩めたものは無い。

### 3.4 `prepare_vm.sh` の host の結び付け（T18-F6、W51 3.2 の 1）

- 使い方を `prepare_vm.sh CONFIG.json HOST_RECORD.json [--apply]` にした。`HOST_RECORD.json` は運用者が構築の時に **VM の外**で書く記録（W50 BC-1）：`{"environment_id", "machine_id", "product_uuid", "source"}`。`machine_id`・`product_uuid` は VM の `/etc/machine-id`・`/sys/class/dmi/id/product_uuid` の正確な bytes の SHA-256（`sha256sum` の出力と同じ）。
- **config の確かめ**（計画の表示の前、dry run でも）：`e6_environment.require_real`（`<…>` の文字、0 の上限、欄の形）と、host の記録の形が厳密で、設定の `environment_id` を名乗ること。`grep -q '<'` は除いた。
- **host の確かめ**（`--apply` だけ、root の確かめの直後、ほかの確かめより前）：二つのファイルの SHA-256 が記録と一致する（ファイルはどの段もリンクを辿らずに開き、普通のファイルで、4096 bytes 以下）。`systemd-detect-virt` が仮想機械を名乗る（`none`・空は拒否）。`AGENTCORE_E6_PREPARE_APPROVAL` が設定の `evidence.approval_ref` と等しい。食い違いは全部を理由に並べ、どれか一つで準備の全体を拒否する。
- `--apply` は実装しない（最後は前と同じく「applying is not implemented」）。試験は script を実行しない（文の順序を静的に確かめ、`prepare_check.py` を偽の root で呼ぶ）。
- 既存の `test_weekend_environment.py` の guard の文の一覧は、除いた `placeholders`（`grep` の拒否の文）の代わりに `no host record`・`prepare_check.py" config`・`prepare_check.py" host` を確かめる。0 の上限を拒否する振る舞いは `test_d117_prepare_vm.py` の C02 の試験が確かめる。

## 4. 変異の試験のまとめ【実験】

- 道具：`mut/mutate.py`（各変異を木の写しに一つだけ入れ、対応する試験の文を走らせる）と `mut/extra_muts.py`。
- 結果：UID 0 で 42/42、UID 1000 で 42/42 を殺した（`logs/mut_all_uid0.log`・`mut_all_uid1000.log`）。

| 組 | 数 | 内容 |
|---|---|---|
| M-F1a〜h | 8 | key=value の走査に戻す、欄・行の頭の二通りの確かめを外す、fork の既定を `parent_pid` に戻す、要る名前・名前の無い変換・幅つきの変換・符号の確かめを外す |
| M-F2・M-F3a〜d・M-F4 | 6 | 回復を関門の中に戻す、中断の報告・原因の鎖の探索・finalization・投げ直しを外す、`cleanup_verified` を処分から決める |
| M-F5a〜m | 13 | os-release の名前・絶対のリンク・無い時の代わり、`proc/self` を読む、名前空間を見ない・自分だけ読む・bool の pid、cgroup.kill を開く・書く bit を見ない・リンクを辿る、一回だけ読む、拒否された名前空間で落ちる、所有者を記録しない |
| M-F6a〜o | 15 | `load_environment` だけ、environment_id を結ばない、記録の形・digest の形を見ない、識別を比べない、`none`・空の仮想化を受け付ける、承認の参照を見ない、リンクを辿る・特別なファイルを読む・上限なし・空白を除いて hash する、main で host を見ない、script に `grep` を戻す・host の確かめを外す |

- 最初の実行で生き残ったもの：M-F1e・M-F1h（使えない format の理由を確かめる試験を強めて殺した）、M-F5a（他の名前のファイルが無かったので、偽の木に置いて殺した）、M-F5g（`proc/1` と `proc/True` に mountinfo を置いて殺した）、元の M-F5b（`link.startswith("/")` を外す変異）は同値だった（絶対のリンクは正規化で `usr/lib/os-release` にならず、`_read` も絶対の path を拒否する）。この冗長な確かめを除き、M-F5b を「絶対のリンクを root の中で解決する」変異に替えて殺した。

## 5. 守るもの

- 守るクラスと C6-A の試作：AST の比較で A・B とも 11 SAME（`/tmp/d112/scripts/ast_protected.py`）【静的】。
- `src/`、`tests/prototypes/`、②の 4 ファイルは A `ff4b70b`・B `3521b6f` から変わっていない（`git diff --stat` が空）【静的】。
- E-5 の受入の結果（`893f4e6`）は変えた後のコードに広げない。

## 6. 外部の契約

- C02 の指摘の直しに、外部の契約（IPC の形、拒否の符号、記録の形式、RunSpec の `config_digest`、②の判定器の入力）の変更は要らなかった。
- B の中の変更（どれも B の暫定の部品）：`parse_raw` に `formats` の引数（既定 `DEFAULT_FORMATS`）、`FIELDS` の fork の既定、`e6_capabilities` の `pf02`・`mounts`・`discover` に `pid` の引数と `pf02` の出力に `delegated_owner`、`os_release_source` と `mount_namespace_matches` の追加、`run_e6` の中断の時の振る舞い（`e6_report` を付けて投げ直す）、`prepare_vm.sh` の第 2 引数（host の記録）。
- environment の文書（`deploy/e6/environment.example.json`）の形と `config_digest` は変えていない。host の記録を environment の文書に入れる案は `config_digest` を変えるので採らなかった（9 章の判断 3）。

## 7. 回帰と静的な検査【実験】

- 条件：両 UID（実効 UID 1000 と 0）、`-W error::ResourceWarning`、fd の上限は既定（ulimit を変えない）、UID 0 の basetemp は root 所有の 0700 の場所、`-m "not privileged and not sandbox and not simulation and not e5 and not e6"`（D116 と同じ runner：`/tmp/d114/reg/nonroot.sh`・`root.sh`）。
- 集合：既定の集合は D116 の集合に D117 の新しい試験 4 本（B だけ）を足したもの（A 64 file、B 81 file）。E-6 の判定器の試験は `support.e6_*` を import する全ファイル（A 32、B 68）。一覧は証拠の `sets/`。

### 7.1 結果

| 集合 | A・UID 1000 | A・UID 0 | B・UID 1000 | B・UID 0 |
|---|---|---|---|---|
| 既定の集合 | 2395 passed | 2395 passed | 2632 passed | 2632 passed |
| C6-A の全試験（`tests/prototypes/c6_foundation`） | 1082 passed | 1082 passed | 1082 passed | 1082 passed |
| E-6 の判定器の試験 | 1005 passed、3 deselected | 1005 passed、3 deselected | 1561 passed、3 deselected | 1561 passed、3 deselected |
| D80 の組 | — | — | 2 passed（34 deselected） | 2 passed（34 deselected） |
| `test_wp2_02_broker_process.py` | 6 passed | 6 passed | 6 passed | 6 passed |
| B の `tests/` の全体（ulimit は既定） | — | — | 6666 passed、17 failed | 6669 passed、14 failed |

- A の数は D116 と同じ（作業 1 は既存の試験を変えただけ）。B の既定の集合・判定器の試験・全体は D116 より 97 多い（D117 の新しい試験 22＋8＋31＋36）。
- B の全体の失敗は全部 `tests/unit/test_secret_scan.py`（D112〜D116 と同じ環境の原因：runner の plugin が捕らえる標準出力に行を足すこと、UID 1000 の git の dubious ownership）。plugin と `-s` を外した素の実行（UID 0）では A・B とも 59 passed（`reglogs/secretscan_plain_*`）。
- 作業 1 の関係の試験（D115・D116 の 165）は、A・B・両 UID で 165 passed（`logs/w1_*`）。

### 7.2 静的な検査

| 検査 | A `99b12cf` | B `04a157b` |
|---|---|---|
| `ruff format --check .` | 399 files already formatted | 453 files already formatted |
| `ruff check .` | All checks passed | All checks passed |
| `mypy` | no issues（399） | no issues（453） |
| `lint-imports` | 10 kept、0 broken | 10 kept、0 broken |
| 秘密情報の検査（各コミットの前の `--mode index`、後の `--mode commit --rev HEAD`） | rc=0 | rc=0 |

## 8. 未確認の項目

- `DEFAULT_FORMATS` が E-6 の kernel（Ubuntu 24.04 の 6.8 系）の `format` の `print fmt` と一致すること。PF で保存した format を使えば、既定に頼らない。
- 実の VM で、検出の process が PID 1 の `ns/mnt` を読めること（この container では UID 0 でも EACCES。読めなければ PF-02 は UNCONFIRMED）。
- 実の cgroup v2 の委任の木で、`cgroup.kill` が mode 0200 の普通のファイルとして見えること（W51 4.2 の前提）。
- 事業者の VM で、`/etc/machine-id`・`product_uuid` が構築の時と準備の時で同じであること、`product_uuid` が root だけ読めること、`systemd-detect-virt` の出力（W51 7 章の未確認と同じ）。
- 中断の時、fake の sandbox の container は `RUNNING` のまま残る（C02 の再現の (a)）。`finish` の範囲は封印と supervisor の解放で、container の後始末は事例の後始末の側（実の adapter では未確認）。

## 9. 判断を仰ぐ点

1. **T17-F5（直していない）**：形の不正な値（`'²'`、`''`、`'6²'`）で `ValueError`、非 ASCII の数字（`'١٦'`）を受け付ける。箇所は `e6_evidence.py`（tmpfs の `written_mib.isdigit()`）と `e6_cases.py`（`_pids`）で、どちらも今回は触れない 4 ファイル。②の `dev/w-c6-judge`（`48eb24f`）は `_pids` を ASCII の正規表現で直しているが、`written_mib`（`e6_evidence.py:858`）はまだ。②の側で直すか、B でこの 2 か所だけ触れてよいかの判断が要る。
2. **PF で保存した format の配線**：今は収集と再生が `DEFAULT_FORMATS`（未確認）を使う。PF の保存した format を `parse_raw(formats=…)` へ渡す配線は、VM の外の記録の受け渡しと一緒に②の取り込みの時に行う予定でよいか。
3. **host の記録を別の入力にしたこと**：W51 3.2 の「構築の記録」を `prepare_vm.sh` の第 2 引数（別のファイル）にした。environment の文書に `expected_host` を足す案は `config_digest`（RunSpec の束縛）を変えるので採らなかった。この形でよいか。
4. **中断の扱いの限界**：`current.clear()` と `outcomes.append` の間に届いた二度目の signal は、その事例の行を失いうる（一回の中断が対象）。fake の container が残ることは 8 章のとおり。
5. **PF-02 の名前空間の比較**：PID 1 の `ns/mnt` が読めない環境では PF-02 は常に UNCONFIRMED。VM で root が読めることを前提にしてよいか（読めなければ別の事実が要る）。

## 10. 道具（証拠の枝に保存）

- `red/run.sh`（木の `src` と `tests` を path に入れて script を `-I` で走らせる）、`red/red_tracefs.py`、`red/t5_9_fake.py`、`mut/mutate.py`・`mut/extra_muts.py`、回帰の `scripts/reg.sh`（集合の一覧は `sets/`）。

## 11. SHA

| 枝 | 開始 | コミット |
|---|---|---|
| A `impl/phase-2-evaluation` | `ff4b70b` | `99b12cf`（作業 1）→ `369f182`（STATUS） |
| B `dev/weekend-e6-development` | `3521b6f` | `398b41f`（作業 1、`99b12cf` の `cherry-pick -x`）→ `276ffae`（T18-F1・C5-N1・C5-N2）→ `dbd169e`（T18-F2〜F4）→ `d07ac93`（T18-F5）→ `04a157b`（T18-F6）→ この文書と STATUS のコミット |

- patch-id（`git patch-id --stable`）：`99b12cf` = `398b41f` = `f48666bbc7c676f114cb06e9d48655ea69e6bbf3`。
- push の前に remote が A `ff4b70b`・B `3521b6f` のままであることを確かめた。通常の push だけ。
