# D121：判定器の取り込み（A・B）、B の部品の合わせ、D119・D120 の決定と小さな直し

> 文書の状態：**DRAFT**（開発の側の記録。独立の審査は受けていない）
> 作成：2026-12-07、更新：2026-12-08（追記 P119 #1。Claude Code ①、main-dev）
> 対象：A `impl/phase-2-evaluation`、B `dev/weekend-e6-development`
> 凍結の木：A `51b5fa9`、B `433b323`、判定器 `dev/w-c6-judge` `0e519df`（凍結。push しない）
> 費用 $0。CI・有料 API・本物のモデル・外部 VM・E-5/E-6 の実行・特権の試験・PR はしていない。

確かめた事実と推測を分けて書く。推測や未確認のものは、そう書く（10 章）。

## 0. まとめ

| 作業 | 結果 |
|---|---|
| 1 判定器の取り込み | A：`0e519df` を `--no-ff` で merge（`c5cb3ee`）。B：同じ 17 file を A の merge の後と同じ中身で上書き（`0c4ade6`）。判定器の 4 file（`e6_cases`・`e6_evidence`・`e6_harness`・`e6_spec_fixture`）を含む 17 file は、A・B・`0e519df` の三つで同じ（1 章）。判定器そのものは変えていない |
| 2 B の部品を判定器に合わせる | 判定器だけを入れた B（`0c4ade6`）で B だけの試験 114 件（25 failed、89 errors）が倒れた。preflight の記録（D-13）、PF の format、PF-05・06・07 の事実、承認の値を渡すようにして 114 件はすべて緑。FC-08 の B の実の replay で、正式な受入が使用の段に届く（W62 の計測 (c) は段 e で止まらない）（2 章） |
| 3(a) DS の呼び出しを予算の下に | `src/` の直し。A が先（`8aa3edd`）、B に `cherry-pick -x`（`d612147`）。DS が止まっても P1 は上限の中で理由を受け取る（3.1） |
| 3(b) `run_e6` の return と `finish` | すべての return を一覧にした。始めた後の return で `finish` が呼ばれない所が 3 通りあった（終わりの処理を始められない、門が `finish` の段を拒む、終わりの処理の守りの失敗）。直して試験を足した（B、`23dfc36`）。既存の試験 1 件（`test_d69_07`）は「呼ばない」を期待していたので、D121-1 に合わせて期待を変えた（B `d92f33f`、2.4）（3.2） |
| 3(c) `Mounts,Mounts` | `Mounts,HostConfig.Mounts` にした。A が先（`44d51ea`）、B に `cherry-pick -x`（`b443cb8`）（3.3） |
| 3(d) CLI の `serve` | E-6 の道（harness・coordinator・FC-08）は CLI の `serve` に頼っていない。そのことを守る試験を足した（A `1572c70`、B `7c056ed`）（3.4） |
| 4 記録をそろえる | `test_wp10_cli_process.py` を A と B で同じにした（A `8c38fdd`）。W61 の例外は無くなった。B の OWNER_DECISIONS に D72・D74 の行を写し、B の STATUS に「正本は A」と書いた（B `46273df`）（4 章） |
| 5 決定の記録 | A の OWNER_DECISIONS に D121-1、STATUS に「E-6 の VM で確かめる項目」（1.2）を書いた（A `6adaf28`、文書だけ）（5 章） |
| 追記 P119 #1（MEDIUM） | DS が拒んだ後の `discard` を要求の残りの時間の下に置き、時間が尽きたら watchdog に渡す。P1 は上限の中で DEADLINE_UNAVAILABLE を受け取る（P119 の script：10000 ms → 3000 ms、実時間「答えなし」→ 3002 ms）。A が先（`b169902`・`854a8b4`）、B に `cherry-pick -x`（`6c3dbfc`・`c7180d0`）。START の道のすべての呼び出しと上限を一覧にした（3.5） |

判定器を変えないと緑にならない所は無かった。外部の契約は変えていない。

## 1. 作業 1：判定器の取り込み

- A：`git merge --no-ff 0e519df` → `c5cb3ee`（`Merge dev/w-c6-judge 0e519df into impl/phase-2-evaluation (D121, W-C6)`）。衝突は無かった。
- B：A の merge の後の 17 file を `git checkout c5cb3ee -- <17 file>` で上書き → `0c4ade6`。
- 17 file：`docs/reviews/W53_*`、`tests/support/e6_cases.py`・`e6_evidence.py`・`e6_harness.py`・`e6_spec_fixture.py`、`tests/unit/test_d59_e6_evidence.py`・`test_d61_corrections_b.py`・`test_d65_corrections_b.py`、新しい試験 9 本（`test_w53_wc6_judge.py`〜`test_w60_wc6_judge7.py`）。
- 三つの木の比較：17 file の blob の SHA が A の HEAD、B の HEAD、`0e519df` で同じ（`git rev-parse <tree>:<path>`）。D121 の最後の commit の後にもう一度比べた（9 章）。

## 2. 作業 2：B の部品を判定器に合わせる

### 2.1 先に取った赤

判定器だけを入れた B（`0c4ade6`、UID 0）で、既定の印の集合を走らせた：25 failed、6537 passed、89 errors。倒れた 114 件の file ごとの数：

| file | 数 |
|---|---|
| `test_d76_b_corrections.py` | 19（error 18、failed 1） |
| `test_d70_b_export.py` | 17（error） |
| `test_d83_b_real_replay.py` | 9（error） |
| `test_d81_b_real_replay.py` | 9（error） |
| `test_d74_b_lifecycle_formal.py` | 9（error） |
| `test_d72_b_lifecycle.py` | 9（error 8、failed 1） |
| `test_d78_b_corrections.py` | 8（error 6、failed 2） |
| `test_d85_b_real_replay.py` | 7（error） |
| `test_d68_b_integration.py` | 6（failed） |
| `test_d114_b_launcher_formal.py` | 6（error 3、failed 3） |
| `test_d87_b_lease_real_replay.py` | 3（error） |
| `test_weekend_integrated.py`・`test_weekend_coordinator.py`・`test_weekend_capabilities.py`・`test_d70_b_scenarios.py` | 各 2（failed） |
| `test_d79f_b_predrive.py`・`test_d70_b_mutations.py`・`test_d70_b_lifecycle.py`・`test_d67_b_probes.py` | 各 1（failed） |

error は fixture の中の PASS の前提が UNCONFIRMED に倒れたもの。原因は W61 の 2.7・5 章、W62 の 6.1.3 の問題 3 のとおり、判定器が読む承認の値（`PreflightExpected`）と新しい事実（PF-05・06・07）、PF-10・11 の preflight の記録を B の部品が渡していなかったこと。一覧の全体は証拠の `red_b/red_list_uid0.txt`。

### 2.2 直したもの（B だけの部品。判定器は変えていない）

| 部品 | 直し |
|---|---|
| preflight の記録（D-13） | `run_e6` が `preflight_ledger` を `facts` と別に受け取り、深い写しを `RunEvidence` に持つ。export には中身を入れず、指紋（linkage の `preflight_ledger_sha256`）だけを入れる。`replay_export` は VM の外の保管の場所からの記録を別の入力として受け取り、mapping でない、または run が名指した指紋と違う記録は replay しない（UNCONFIRMED）。保管の場所は A と共通の `e6_trust.PreflightRecords`（権威が run ごとに 1 回だけ記録し、`verify_run` が replay に渡す。`TrustedLauncher.record_preflight` が記録の行 `preflight_recorded` を残す。A `9e09c41`、B `c86aa06`） |
| PF の format（D117 の 9 章の判断 2） | PF-01 が読んだ kernel の print format を `formats` に保存する（`e6_capabilities.formats`）。収集（`collect_case_execution`）と replay（`_window`）は `e6_tracefs.formats_of(facts)` の format で読む。保存が無い run は `DEFAULT_FORMATS`、保存が壊れていれば format なし（窓は使えない：UNCONFIRMED） |
| PF-05 | AppArmor の `docker-default` の行（二つあれば項目なし）と `/etc/docker/daemon.json`（無ければ事実なし＝判定器が FAIL、読めない・通常の file でなければ項目なし、JSON でない・鍵が二度なら事実なし） |
| PF-06 | `docker image inspect` の `Id`（行が無ければ `image_id` None＝UNCONFIRMED、二行以上は項目なし）、一時の container の cgroup が委ねた親の下か、親の持ち主の UID |
| PF-07 | 承認した account の UID と group、docker・agentcore-ipc・DS の group の GID、DS の `CapEff`、Docker の socket（`/run/docker.sock`、socket でなければ・symlink なら項目なし）、権威の保管と鍵（承認した path、持ち主・group・mode・拡張 ACL の有無）。読めないものは項目なし |
| fixture・能力の検出・coordinator | fixture（`CoordinatedRun`・`FC08Run`）が承認の値と良い preflight の記録（`good_ledger()`）を持ち、`run_e6` に渡す。権威を作る試験は preflight を記録する |

### 2.3 合格の条件の確かめ

| 条件 | 確かめ方 | 結果 |
|---|---|---|
| 正しい合成の run は PASS に届く | 赤の 114 件の file を直しの後に走らせた | 259 passed（UID 0） |
| 壊した run は閉じた側のまま | `test_d121_b_judge_parts.py`（記録が無い・違う・mapping でない → UNCONFIRMED または FAIL）、`test_d121_b_capabilities.py`（各 PF の壊れた事実 → FAIL、読めない → 項目なし） | 緑。2 章の変異で確かめた（7 章） |
| FC-08 の実の replay で正式な受入が使用の段に届く | `test_fc08_real_replay_reaches_the_use_stage`：replay は PASS、`formal_acceptance` は検証済みの証拠を使い（`_accept`、formal）その使用は PASS。その次の段（合成の出どころ）で `synthetic provenance never qualifies`（UNCONFIRMED）。W62 の計測 (c) は段 e で止まらない | 緑。権威の記録が無ければ「did not reconstruct」で使用に届かない、両側に記録が無ければ段 e で止まる、も試験にした |

### 2.4 期待を変えた試験（一件ずつ理由）

| 試験 | 変えたこと | 理由 |
|---|---|---|
| `test_d114_b_launcher_formal.py` の起動器の操作の一覧 | `["open","launched","retained","verified"]` → `["open","launched","retained","preflight_recorded","verified"]` | 起動器が VM の外の preflight の記録を残すようになった（D-13）。操作が一つ増えたことを書いた。ほかの期待は変えていない |
| `test_d70_b_lifecycle.py` の `test_d69_07_the_finalization_never_starts_after_the_deadline`（B `d92f33f`、作業 3(b) の結果） | `finished == []`（run の `finish` は呼ばれない）→ `finished == [42.0]`（t=42 に 1 回）と `LATE_FINISH` が理由にあること | オーナーの決定 D121-1（D119 の判断 2）：始めた後の return では `finish` を必ず 1 回呼ぶ。この試験の run は collector と三つの case を始めた後に、終わりの処理を締め切りまでに終われないので始めない。前の期待は D121-1 と逆の「呼ばない」だった。終わりの処理そのものを始めないこと（守りを張らない：`arms == 3`）、判定 FAIL、処置 UNSAFE、理由「cannot end by the run's deadline」の期待はそのまま。D121 の回帰（判定器の集合）で見つけた（7.3） |
| `test_d121_ds_bounds.py` の `test_p1_receives_the_reason_within_the_budget_when_the_supervisor_hangs`（`register`・`confirm_start` の 2 例。D121 の 3(a) で足した私の試験。A `b169902`、B `6c3dbfc`） | 「作った container は要求の中で捨てた」（`sandbox.created == {}`）→「要求の中で捨てたか、捨てていなければ `discards_left` に渡され、次の watchdog の tick で捨てた」 | 追記の P119 #1 の直し：DS が要求の時間を使い切ると、残りの無い要求は `discard` を Docker に頼まず watchdog に渡す（オーナーの追記の指示「時間が尽きた時は、後始末を監視の側に渡す」）。実の時計では残りが 0 ms か 1 ms かで両方の結果があり得るので、どちらでも「残ったものと渡したものが一致し、tick の後に何も残らない」を確かめる。緩めてはいない（前は捨てたかだけ、今は渡したことと tick の後に捨てたことも見る） |
| `test_weekend_capabilities.py` | 入力を変えた：`judge_preflight` に承認の値（`EXPECTED`）を渡す。偽の root に `docker-default` の行、`daemon.json`、format の file を足す。Docker の版と seccomp を承認の値にする。`no_userns` の例は承認の版・apparmor・seccomp を持たせ、理由を `("userns-remap is not among the security options",)` と正確に確かめる。足した確かめ：PF-06・07 は adapter が要る（`NEEDS_ADAPTERS`）ので UNCONFIRMED、`formats == DEFAULT_FORMATS` | 判定器（W53 以後）が承認の値と新しい事実を読むようになったため、前の入力では関係の無い理由で倒れた。期待（PASS／FAIL）は緩めていない。`no_userns` は、前は他の理由と混ざって FAIL していたものを、userns だけの理由で FAIL することに締めた |

ほかに期待を変えた試験は無い（上の 4 つ）。呼び出しに `preflight_ledger=` を足した所（20 file の 31 か所の `run_e6`、直接の replay 4 か所）、権威を作る試験に preflight の記録を足した所（5 file）は、入力を足しただけで期待は変えていない。

### 2.5 新しい試験（B、赤の確かめ）

| 試験 | 数 | 凍結 `433b323` | `0c4ade6`（判定器だけ） | 直しの後 |
|---|---|---|---|---|
| `test_d121_preflight_records.py`（A と共通） | 12 | 12 failed | 12 failed | 12 passed |
| `test_d121_b_judge_parts.py` | 24 | 23 failed（変異の後に足した 1 件は数えていない） | 24 failed | 24 passed |
| `test_d121_b_capabilities.py` | 55 | 収集の error | 51 failed（同時に走らせた weekend の 7 は passed：うち新しい試験の 1 件「`docker-default` が無い → FAIL」は木を区別しない守り、ほかの 6 は前からの試験）。変異の後に足した 4 件も failed | 55 passed |

## 3. 作業 3：D119・D120 の決定に基づく小さな直し

### 3.1 (a) START の道の DS の呼び出しを `REQUEST_BUDGET_MS` の下に（`src/`、A が先）

- 前（凍結 `51b5fa9`）：`status`・`reserve`・`register`・`confirm_start`・`started` は client の socket の timeout（socket の操作ごとに 5 秒、呼び出しの全体には上限なし）だけで縛られた。DS が答えないと要求は予算を越え、P1（timeout 5 秒）は理由を受け取れなかった。
- 直し：
  - `SupervisorClient`：一つの呼び出しが全体で `CALL_TIMEOUT_S`（5 秒）の中に終わる（connect・送り・受けのすべてを一つの締め切りで縛る `_Bounded`）。`time_limit(seconds)` があれば締め切りを min(5 秒, 残り) にし、残りが無ければ呼び出しを始めない（`DsUnavailableError`）。入れ子の上限は早い方を保つ。`unix_connector` の connect も同じ締め切りを守る。
  - P2（`Broker._ds`）：五つの呼び出しを要求の残りの時間（`_cap_ms`）の `time_limit` の下で行う。残りが無ければ始めない。受入の前の失敗は今までどおり `DEADLINE_UNAVAILABLE`（実行しない）、`started` の失敗は記録（`supervisor_report`）し、その後の観察で要求の時間が尽きて `SANDBOX_FAILURE`。
  - `time_limit` を持たない port は同じ process の supervisor（試験）で、待つ socket が無い（判断を仰ぐ点 8.4）。
  - server の説明（`REQUEST_BUDGET_MS` の注釈）を D121 の形に書き直した。
- 試験 `test_d121_ds_bounds.py`（19。最後の 1 件は変異 A04 の後に足した）：本物の `SupervisorServer` と `SupervisorClient` を socket の組でつなぎ、一つの種類の要求に答えない DS で、P1（本物の client、timeout 5 秒）が `REQUEST_BUDGET_MS` の中で理由を受け取ることを五つの呼び出しごとに確かめる。ほかに、各呼び出しの上限が残りの時間であること、時間が尽きた後に次の呼び出しが始まらないこと、client の呼び出しが全体で上限の中に終わること（1 byte ずつ答える DS）、`time_limit` の入れ子、connect の timeout。
- 赤（凍結 A）：15 failed、2 errors（teardown：`time_limit` が無い）、3 passed（対照の 1 と、`reserve`・`create` で時間が尽きる 2：前も後も同じ結果になる守り）。P1 は 5.0 秒で答えを受け取れなかった（`took 5.0056 < 3.75` が偽）。
- B：`cherry-pick -x`（`d612147`）。

### 3.2 (b) `run_e6` の早い return と `finish`（B だけ）

`_run_e6` の return を行の順にすべて一覧にした（`test_every_return_of_the_run_is_listed` が数を守る）：

| # | return | 始めたか | `finish` | 前 | 後 |
|---|---|---|---|---|---|
| 1 | 仕様が変わった（`verify_unchanged`） | 始める前 | 呼ばない。理由 FAIL | 同じ | 同じ |
| 2 | 承認の run の上限か母集団が無い | 始める前 | 呼ばない。理由 FAIL | 同じ | 同じ |
| 3 | 信頼の源（trust）が無い | 始める前 | 呼ばない。理由 FAIL | 同じ | 同じ |
| 4 | adapter が無い（BLOCKED） | 始める前 | 呼ばない。理由 `E6_ADAPTER_MISSING` | 同じ | 同じ |
| 5 | 準備の予算を超えた | 始める前 | 呼ばない。理由 FAIL | 同じ | 同じ |
| 6 | 終わりの処理の判定（`final`） | 始めた後 | 1 回 | **外れ**：終わりの処理が締め切りまでに終われず始めなかった時、門が `finish` の段を拒んだ時（時間・操作の数）、守りが本体の前に失敗した時は 0 回 | 1 回（`run_e6` が終わりの処理の後に呼び、理由 `LATE_FINISH` を足す。失敗は報告を付けて投げる） |
| 7 | 受入 | 始めた後 | 1 回（終わりの処理の中） | 同じ | 同じ |
| — | 例外（中断を含む） | どこでも | 1 回（D119 の `_ended`） | 同じ | 同じ |

「始めた」の境は信頼された collector を作った所（その後に許可の使用、記録の開き、container の作成がある）。1〜5 の前に `run_e6` は何も始めていない（`_reconcile` は計算だけ）。呼び出し側が先に作った世界（broker、DS）は、始める前の return の後は呼び出し側が閉じる（D78、D77-02 の `close`）。

- 直し：`run_e6` が、`_run_e6` の return の後に、始めていて（`progress.collector` がある）`finish` がまだ呼ばれていなければ 1 回呼ぶ。守る部品（`_Gate` など）は変えていない。
- 試験 `test_d121_b_run_returns.py`（10）：一覧の数、始める前の 5 つ（`finish` 0 回、collector なし、run adapter の呼び出しなし、理由あり）、普通の終わり（1 回）、外れの 2 つ（終わりの処理を始められない、門が `finish` の段を拒む：1 回、`LATE_FINISH`）、遅い `finish` の失敗（報告を付けて投げる、二度は呼ばない）。
- 既存の試験の期待を一つ変えた（`test_d69_07`、2.4、B `d92f33f`）。`23dfc36` の時に走らせた集合に入っておらず、D121 の回帰の判定器の集合で倒れて見つけた。変えた期待は `4ef41d6`（直しの前）で倒れ（`finished == []`）、直しの後に通る。
- 赤：凍結の B（`433b323`・`0c4ade6`）では `preflight_ledger` が無いので 10 件すべて倒れる（理由が違う）。そこで作業 2 の後・直しの前の `4ef41d6` で走らせた：4 failed（一覧の数と外れの 3 つ）、6 passed（始める前の 5 つと普通の終わり：前も後も同じ、守り）。

### 3.3 (c) 拒む理由の名前（`src/`、A が先）

`docker_backend._verify` の HostConfig 側の `Mounts` を `HostConfig.Mounts` と名付けた。両方が違う container は `Mounts,HostConfig.Mounts` で拒まれる。確かめ自体は変えていない。試験 `test_d121_container_labels.py`（23：両方・片方ずつ・C02 の全例で名前が二度出ない）。赤（凍結 A）：3 failed。B：`cherry-pick -x`（`b443cb8`）。

### 3.4 (d) CLI の `serve` と E-6 の道

確かめたこと：

- CLI の `serve`（`python -m agent_core_broker serve`）を起動するのは `tests/unit/test_wp2_02_broker_process.py` と `tests/unit/test_d120_inbox.py` だけ（`--include=*.py,*.sh,*.toml,*.md,*.yml,*.service` の全文の検索）。
- E-6 の道（`e6_harness`・`e6_coordinator`・`e6_fc08`・`e6_fakes`・起動器）は P2 を試験の process の中で作る（`broker_world.make_broker`、FC-08）。E-6 の support の module で process を始めるのは `e6_identity` の `git` だけ。
- よって E-6 の道は CLI の `serve` に頼っていない。止める理由は無かった。

このことを守る試験 `test_d121_e6_no_cli_serve.py`（2）を A に足し（`1572c70`）、B に `cherry-pick -x`（`7c056ed`）。B の E-6 の module（A より多い）でも緑。凍結の木でも通る（守り）。

### 3.5 （追記）P119 #1：START の失敗の後始末を要求の残りの時間の下に（`src/`、A が先）

オーナーの追記の指示（P119：`agent-core-evidence` `claude/p119-evidence` `d5492e4`、`reviews/p119/P119_REPORT.md` の #1、MEDIUM）。P119 の LOW #2〜#8 と INFO には手を付けていない（D122）。

- 前（凍結 `51b5fa9`、D121 の 3(a) の後の `ed6b45e` も同じ）：DS が `register`（または `confirm_start`）を拒む（`DsRefusedError`）か答えない（`DsUnavailableError`）と、`_supervise` は作った container（まだ始めていない）を `self.sandbox.discard` で捨てる。この `discard`（Docker：inspect と DELETE）は Docker の client の timeout のほかに何にも縛られていなかった。`discard` が 10 秒止まると要求は 10 秒かかり、実時間では P1（timeout 5 秒）は 5.0 秒で「答えなし」になった。
- 直し（A `b169902`、B `6c3dbfc`。`server.py`）：
  - `discard` を `_within_request` の下で行う（要求の残りの時間が sandbox の `time_limit`。残りが無ければ Docker に頼まない）（`_discard_or_leave`）。
  - 失敗した時、または残りが無かった時は、記録（`backend_errors`）して監視の側（watchdog）に渡す（`_left_to_discard`、公開の読み `discards_left`）。要求は今までどおり DEADLINE_UNAVAILABLE（何も走っていない）を、上限の中で返す。
  - 毎回の tick（watchdog の tick と、要求の前の tick）が、渡された `discard` を tick の残りの時間の中でもう一度試す（`_discard_left`：`_backend` の再試行つき）。終わったものは忘れる。失敗したものは残し、順番の最後に回す（一つが止まり続けても、ほかを待たせない）。時間が尽きたら次の tick に回す（理由を記録）。記録の誤り（`ExecutionRecordError`）は失敗の `discard` と取り違えず、tick を終わらせ、`discard` は残る。
  - 渡された `discard` が終わるまで、同じ receipt の START は DS にも Docker にも頼まずに DEADLINE_UNAVAILABLE で拒む（何も走らない）。
  - 渡された `discard` は新しい START を拒む理由（`backend_unhealthy`）にはしない。作っただけで始めていない container は走らないため（判断を仰ぐ点 8.9）。
    - （D122 で追記）決定 D122-1 の 9 で、残った `discard` が一つでもある間は、どの receipt の START も拒むことになった。拒む理由は残っていること（`_left_to_discard`）で、`backend_unhealthy` は今も立てない。P122 #2 の試験（`test_p122_2_a_left_discard_that_keeps_failing_never_marks_the_backend`）で決めた。
  - P2 が止まった場合は、今までどおり起動の後の `recover_backend` が記録の知らない container を片付ける。
- 試験 `test_d121_start_cleanup.py`（14、A `b169902`・`854a8b4`、B `6c3dbfc`・`c7180d0`）：
  - P119 の場面（DS の `register`／`confirm_start` が拒む・答えない、の 4 通り）で `discard` が 10 秒止まる：要求は `REQUEST_BUDGET_MS` の中で DEADLINE_UNAVAILABLE、`discard` の上限は要求の残り、`discard` は watchdog に渡される。
  - 要求の時間が尽きた後は `discard` を Docker に頼まず、watchdog が捨てる。
  - `discard` がすぐ終われば何も渡さない（対照）。
  - watchdog が捨てる。止まり続ける `discard` は tick の上限の中で終わり、残る。要求の前の tick も `REQUEST_TICK_MS` の中で試し、要求は上限の中で答える。時間が尽きた tick は残りを頼まず（理由を記録）、次の tick は失敗したものを後に回す。記録の誤りは投げて `discard` を残す。
  - `discard` が残る receipt の START は拒む。
  - 実時間：本物の P1 の client（timeout 5 秒）が、`discard` が 8 秒止まっても上限の中で DEADLINE_UNAVAILABLE を受け取る。
  - 監視の外の `stop`（DS が `started` を NOT_A_MEMBER で拒んだ container）が止まっても、要求の残りの中で切られ、P1 は上限の中で SANDBOX_FAILURE を受け取る（P119 が【未確認】とした所。D120 から上限の下にあり、凍結の A でも通る守り）。
- 赤：最後の file（14）を凍結の A（`51b5fa9`）で両 UID とも 13 failed、1 passed（監視の外の `stop` の守り）。対照の「すぐ終われば何も渡さない」は、凍結の A では `discards_left` が無いことだけで倒れる（`discard` の結果は前も後も同じ）。
- P119 の再現の script（`reviews/p119/scripts/p119_start_probe.py`、そのまま）：

| 場面 | 凍結 `51b5fa9`（両 UID） | 直しの後 `b169902`（両 UID） |
|---|---|---|
| X-discard（仮想の時計） | 10000 ms → BAD | 3000 ms、DEADLINE_UNAVAILABLE → ok |
| X-discard（実時間、本物の P1） | 5006 ms、「答えなし」→ BAD | 3002 ms、DEADLINE_UNAVAILABLE → ok |
| S-create・S-start_created・S-pid_of | 3000 ms → ok | 3000 ms → ok |
| D-status〜D-started（仮想）、D-register（実時間） | 5000 ms（5004〜5005 ms）→ outside (D121) | 同じ。**この script の DS は同じ process の supervisor を包み、`time_limit` を持たない**（P2 は上限を渡せない）。本物の DS の client（socket）では五つとも上限の下にある（3.1、`test_d121_ds_bounds.py`）。判断を仰ぐ点 8.4 |

- 既存の試験の期待を一つ変えた（2.4）：`test_d121_ds_bounds.py`（D121 の 3(a) で私が足した試験）の、DS が要求の時間を使い切る場合の「作った container は要求の中で捨てた」を、「要求の中で捨てたか、残りが無ければ watchdog に渡し、次の tick で捨てた」にした。
- B：`cherry-pick -x`（`6c3dbfc`、`c7180d0`）。patch-id は A と同じ（6 章）。

#### START の道のすべての呼び出しと上限（D121 の後、A = B）

| # | 呼び出し | 相手 | 要求の上限（`REQUEST_BUDGET_MS`）の下か | 仕組み | 試験 |
|---|---|---|---|---|---|
| 1 | 要求の前の tick（期限の強制、観察、残った `discard`） | sandbox | 下（`REQUEST_TICK_MS` と要求の残り） | D118 `_tick_before`・`_backend`・`_enforce_due`、D121 `_discard_left` | D118・D120 の試験、`test_the_tick_before_a_request_tries_it_within_its_own_part` |
| 2 | `knows_program` | sandbox | 呼び出しが無い（表を引くだけ） | — | — |
| 3 | `_boot_now` | boot の時計（local の読み） | Docker・DS ではない | — | — |
| 4 | `status` | DS | 下：min(5 秒, 残り) | D121 `_ds` と client の `time_limit` | `test_d121_ds_bounds.py` |
| 5 | `reserve` | DS | 下 | 同上 | 同上 |
| 6 | `create` | sandbox | 下 | D120 `_within_request` | D120 の試験、P119 S-create |
| 7 | `register` | DS | 下 | D121 `_ds` | `test_d121_ds_bounds.py` |
| 8 | `confirm_start` | DS | 下 | 同上 | 同上 |
| 9 | `discard`（7・8 が拒む・答えない後） | sandbox | **下（D121 の追記から）**。残りが無い・失敗は watchdog に渡す | `_discard_or_leave`・`_discard_left` | `test_d121_start_cleanup.py`、P119 X-discard |
| 10 | `record.accept` | 実行の記録（local の file、fsync） | 上限なし（Docker・DS ではない。D118 からの範囲の外） | — | — |
| 11 | `start_created`（監視あり） | sandbox | 下 | D120 `_within_request` | D120 の試験、P119 S-start_created |
| 12 | `start`（監視なし：DS の無い開発用の診断だけ。E-6 の道には無い） | sandbox | 下 | D120 `_within_request` | 遅い `start` の試験は無い（`SlowSandbox` は `start` を遅くできない）【未確認】 |
| 13 | `pid_of` | sandbox | 下 | D120 `_within_request` | D120 の試験、P119 S-pid_of |
| 14 | `started` | DS | 下 | D121 `_ds` | `test_d121_ds_bounds.py` |
| 15 | 監視の外の `stop`（14 が NOT_A_MEMBER） | sandbox | 下 | D120 `_within_request` | `test_the_stop_of_a_container_found_unsupervised_is_under_the_request`（D121 で足した守り） |
| 16 | 終わりの観察（`_observe` → `observe`） | sandbox | 下 | D118 `_answering`・`_backend` | D118 の試験 |
| 17 | 失敗の後の `record.update` | 実行の記録 | 上限なし（local） | — | — |
| 18 | `record.raise_epoch`（受け入れの前、`backend_unhealthy` を見る前） | 実行の記録 | 上限なし（local。#10・#17 と同じ扱い） | — | — |
| 19 | 始めた後の `record.update`（`containment`） | 実行の記録 | 上限なし（local） | — | — |
| 20 | `_report_started` の `record.update`（`supervised`・`supervisor_report`・`stopped_by`） | 実行の記録 | 上限なし（local） | — | — |
| 21 | `_observe` の `record.finished`・`record.stopped`（#16 の観察の結果） | 実行の記録 | 上限なし（local） | — | — |

DS の 4・5・7・8・14 は、port が `time_limit` を持つ時（本物の `SupervisorClient`）に上限の下にある。持たない port（同じ process の supervisor、試験）には P2 は上限を渡せない（判断を仰ぐ点 8.4）。

（D122 で追記。P122 #4）#18〜#21 は P122（`agent-core-evidence` `claude/p122-evidence` `82b0651`、`reviews/p122/P122_REPORT.md` の INFO #4）が数えていないと指摘した、START の道の local の記録への書き込み。どれも実行の記録（local の file）への書き込みで、#10・#17 と同じく Docker・DS の呼び出しではなく、要求の上限の範囲の外（D118 から）。上限の外の Docker・DS の呼び出しが増えたわけではない（P122 の 3 も同じ結論）。D122 の後の #1 の tick の終わりの順は「期限の強制 → 残った `discard` → 残った `release`」（D122 の文書の P122 #1）。

## 4. 作業 4：A と B の記録をそろえる（W61 の 3.4）

- `test_wp10_cli_process.py`：A の読み手は D118（`232e2db`）で既に `selectors`（poll）だった。B だけにあった descriptor 1024 より上の試験（B `7b7593f`）を A に入れた（`8c38fdd`）。file は A と B で同じになり、W61 の例外は無くなった。この試験は凍結の A でも通る（読み手は既に直っていた。守り）。B には中身が同じなので `cherry-pick` は空になり、入れていない。
- B の `docs/decisions/OWNER_DECISIONS.md` に、A にある D72・D74 の行と注を写した（file は `8c38fdd` の時点の A と同じ）。B の STATUS の冒頭に「決定の記録の正本は A」と書いた（`46273df`）。D121-1 は A の正本に書き、B の写しには D121 の最後の文書の commit で写した（9 章）。

## 5. 作業 5：決定の記録（文書だけ）

- A の OWNER_DECISIONS に D121-1：D119 の判断 1〜5 と D120 の判断 1〜9 への設計担当の決定（2026-12-08）。指示文の表現から記録した。
- A の STATUS 1.2「E-6 の VM で確かめる項目」：`systemd-detect-virt --vm` の出力、実の kernfs での `cgroup.kill` の stat の `EACCES`、`docker inspect` の `Runtime`・`MaskedPaths`・`ReadonlyPaths`、bind の `Source` に symlink がある時の値、実の kernel の `print_fmt` の `\\` の形。
- A `6adaf28`（文書だけの別の commit）。

## 6. SHA と patch-id

A（`impl/phase-2-evaluation`、凍結 `51b5fa9` から）と B（`dev/weekend-e6-development`、凍結 `433b323` から）の commit。B の `cherry-pick -x` は、A の対応する commit と `git patch-id --stable` が同じ。

| 内容 | A | B | patch-id（A = B） |
|---|---|---|---|
| 作業 1：判定器の merge／上書き | `c5cb3ee`（merge `--no-ff`） | `0c4ade6`（17 file を `c5cb3ee` と同じ中身に） | —（merge と上書き。中身は 1 章で比べた） |
| 作業 2：VM の外の preflight の記録（`e6_trust`・`e6_launcher`、共通） | `9e09c41` | `c86aa06` | `8cadcba11500e9d9…` 同じ |
| 作業 2：B の部品を判定器に合わせる | — | `4ef41d6` | —（B だけ） |
| 作業 3(b)：始めた後の return は `finish` を 1 回 | — | `23dfc36` | —（B だけ） |
| 作業 3(a)：DS の呼び出しを予算の下に（`src/`） | `8aa3edd` | `d612147` | `429744bfc3c184d4…` 同じ |
| 作業 3(c)：`HostConfig.Mounts`（`src/`） | `44d51ea` | `b443cb8` | `f063d8084fac475f…` 同じ |
| 作業 3(d)：E-6 の道は CLI の `serve` を使わない（試験） | `1572c70` | `7c056ed` | `5c32f06c8c95e78b…` 同じ |
| 作業 4：descriptor 1024 より上の試験を A に | `8c38fdd` | —（B は `7b7593f` で同じ中身を持つ。`cherry-pick` は空） | `8c38fdd` 9166185… と、B の `7b7593f` のこの file の部分 8c45005… は違う（`7b7593f` は FC-08 の世界の直しも含み、文脈が違う）。file の中身は A と B で同じ |
| 作業 4：B の決定の記録を A の写しに、STATUS に正本は A | — | `46273df` | —（B だけ） |
| 作業 5：D121-1 と STATUS 1.2（文書だけ） | `6adaf28` | 最後の文書の commit で写す（9 章） | — |
| 追記 P119 #1：START の `discard` を要求の下に（`src/`） | `b169902` | `6c3dbfc` | `f1ac285471974c22…` 同じ |
| 追記 P119 #1：記録の誤りの試験 | `854a8b4` | `c7180d0` | `9110f3a27ff6321d…` 同じ |
| 変異 A04 を殺す試験（send） | `ed6b45e` | `a5b943e` | `1680cb2c75c64942…` 同じ |
| 変異 B06・B08・B16・B20・B21・B25 を殺す試験 | — | `31b3496` | —（B だけ） |
| `test_d69_07` の期待を D121-1 に合わせる（2.4） | — | `d92f33f` | —（B だけ） |
| この文書と STATUS | 9 章 | 9 章 | — |

W61 の条件：`src/`・`pyproject.toml`・`uv.lock` は A の HEAD と B の HEAD で同じ（`git diff --stat` が空）。`src/` を変えた 2 つ（3(a)・3(c)）は A で先に入れ、B に `cherry-pick -x` した。

## 7. 確かめ方の結果

### 7.1 赤から緑

| 試験 | 赤（凍結の木） | 緑 |
|---|---|---|
| B だけの既存の試験 114 件（2.1） | `0c4ade6`（判定器だけ）：25 failed、89 errors | 直しの後：その file で 259 passed（UID 0） |
| `test_d121_preflight_records.py`（12、A・B） | A `51b5fa9`：12 failed。B `433b323`・`0c4ade6`：12 failed | 12 passed |
| `test_d121_ds_bounds.py`（19、A・B） | A `51b5fa9`：15 failed、2 errors、3 passed（守り：対照と、前も後も同じ結果の 2 件） | 19 passed |
| `test_d121_container_labels.py`（23、A・B） | A `51b5fa9`：3 failed、20 passed（C02 の各例で名前が二度出ない：前から通る守り） | 23 passed |
| `test_d121_e6_no_cli_serve.py`（2、A・B） | 守り（前から通る） | 2 passed |
| `test_wp10_cli_process.py` の descriptor 1024 より上（A に入れた 1） | 守り（A の読み手は D118 で直っていた） | passed |
| `test_d121_b_judge_parts.py`（24、B） | 2.5 | 24 passed |
| `test_d121_b_capabilities.py`（55、B） | 2.5 | 55 passed |
| `test_d70_b_lifecycle.py::test_d69_07…`（期待を変えた 1、B） | `4ef41d6`（3(b) の前）：1 failed（`finished` が `[]`：`finish` は呼ばれなかった） | passed |
| `test_d121_start_cleanup.py`（14、A・B、追記 P119 #1） | A `51b5fa9`：両 UID とも 13 failed、1 passed（監視の外の `stop` の守り） | 14 passed |
| P119 の `p119_start_probe.py`（X-discard） | A `51b5fa9`：両 UID とも 10000 ms BAD、実時間 5006 ms「答えなし」 | 3000 ms ok、実時間 3002 ms DEADLINE_UNAVAILABLE |
| `test_d121_b_run_returns.py`（10、B） | `4ef41d6`：4 failed（一覧の数と外れの 3 つ）、6 passed（守り）。`433b323`・`0c4ade6`：10 failed（`preflight_ledger` が無いため。理由が違う） | 10 passed |

### 7.2 変異の試験（両 UID）

一つずつ木の写しに入れ、名指した試験が倒れることを確かめた。殺せないものは無い。

| 走り | 写し | 実効 UID 0 | 実効 UID 1000 |
|---|---|---|---|
| A の一覧（24） | A `ed6b45e`、最後にもう一度 A `854a8b4` | 24 KILLED（両方の写し） | 24 KILLED（両方の写し） |
| B の一覧（29） | B `31b3496`、最後にもう一度 B `c7180d0` | 29 KILLED（両方の写し） | 29 KILLED（両方の写し） |
| 追記 P119 #1 の一覧（11） | A `854a8b4`、B `c7180d0` | 11 KILLED（各） | 11 KILLED（各） |

最後の写し（`854a8b4`・`c7180d0`）での二度目の走りは、追記の直しで `server.py` と A の一覧を殺す `test_d121_ds_bounds.py` が変わったため。P119 #1 の一覧：P01 the discard is outside the request、P02 the discard gets the whole budget again、P03 a failed discard in the request is not left、P04 the tick does not try the left discards、P05 a START of a left receipt is not refused、P06 a done discard is kept、P07 a failed discard does not go last、P08 a failed discard of the tick is forgotten、P09 the tick tries discards once its time is spent、P10 a record error forgets the discard、P11 the discard is not tried in the request at all（中身は証拠の `tools/muts_p.py`）。

最初の走り（UID 0）で生き残った 7 件と、足した試験：

| 変異 | 生き残った理由 | 足した試験 |
|---|---|---|
| A04 送りに締め切りをかけない | 要求が小さく、送りが止まることが無かった | `test_a_send_that_cannot_go_ends_within_the_call`（buffer を満たした socket で、送りが呼び出しの残りの中に終わる） |
| B06 replay が記録を浅く写す | replay の側の写しの試験が無かった | `test_the_replay_copies_the_record_handed_in` |
| B08 replay が既定の format で読む | 試験の保存した format が既定と同じだった | `test_the_replay_reads_with_the_exported_formats` の保存した format に、窓に無い event を一つ足して既定と区別した |
| B16 daemon.json の鍵の二度を受ける | 試験の二度の鍵の値が承認の値でなかった | `test_pf05_a_daemon_json_key_given_twice_is_not_the_approved_file`（後の値が承認の file になる形） |
| B20 symlink をたどる | socket の symlink の試験は socket でないことで拒まれた | `test_pf07_is_left_out_for_a_link_a_non_socket_or_two_cap_lines`（鍵の symlink） |
| B21 socket でない file を socket とする | 試験が無かった | 同上（通常の file の socket） |
| B25 `CapEff` の二行を受ける | 試験が無かった | 同上（二行の `CapEff`） |

変異の一覧（名前。中身は証拠の `tools/muts_a.py`・`muts_b.py`）：

- A（`src/` の 3(a)・3(c)、共通の `e6_trust`・`e6_launcher`）：A01 the call end is not cut by the time limit、A02 a call starts once the limit is spent、A03 a receive is not armed、A04 a send is not armed、A05 the connect ignores the call end、A06 an inner limit extends the outer、A07 the call end is not published to the connect、A08 no own bound of the call、A09 _ds runs without the time limit、A10 _ds starts a call once the time is spent、A11 _ds gives the whole budget again、A12 status outside _ds、A13 reserve outside _ds、A14 register outside _ds、A15 confirm_start outside _ds、A16 started outside _ds、K01 HostConfig.Mounts named Mounts again、T01 a second preflight record replaces the first、T02 a record that is not a mapping is kept、T03 the verified replay gets no preflight record、T04 a record not JSON is kept as text、L01 the launcher records for a launch it does not own、L02 a refused record leaves no note、L03 the record row is not written
- B（B だけの作業 2 の部品と 3(b)）：B01 the run keeps the caller's record (shallow)、B02 the run drops the record、B03 the collection ignores the saved formats、B04 the collection's formats are not passed on、B05 the replay takes a record that is not a mapping、B06 the replay keeps the given record (shallow)、B07 the replay takes another record、B08 the replay reads with the default formats、B09 a replayed window ignores the formats、B10 the export names an empty record、B11 malformed saved formats read with the default、B12 no saved formats read with none、B13 PF-01 saves no formats、B14 two docker-default lines accepted、B15 an unreadable daemon.json taken for absent、B16 a daemon.json key given twice accepted、B17 two image ids accepted、B18 any cgroup is under the parent、B19 two unified cgroup lines accepted、B20 a symlink is followed、B21 a non-socket is taken for the socket、B22 the ACL fact is dropped、B23 a table line of another width accepted、B24 a name given twice accepted、B25 two CapEff lines accepted、R01 no late finish、R02 a run that never started is finished、R03 the late finish is not said、R04 a failed late finish carries no report

### 7.3 回帰（両 UID）

最後の回帰は A `854a8b4`・B `c7180d0`（code と試験は push する HEAD と同じ。この後の commit は文書だけ）。実効 UID 1000 と 0、既定の fd の上限、`-W error::ResourceWarning`、UID 0 の basetemp は root の 0700 の directory の中。印の選び：`not privileged and not sandbox and not simulation and not e5 and not e6`。

| 集合 | A UID 1000 | A UID 0 | B UID 1000 | B UID 0 |
|---|---|---|---|---|
| 既定の集合（A 81 file、B 104 file） | 2825 passed | 2825 passed | 3212 passed | 3212 passed |
| C6-A（`tests/prototypes/c6_foundation`） | 1082 passed | 1082 passed | 1082 passed | 1082 passed |
| 判定器（A 42 file、B 85 file。W-C6 の 9 本を含む） | 1780 passed | 1780 passed | 2494 passed | 2494 passed |
| bp（`test_wp2_02_broker_process.py`） | 6 passed | 6 passed | 6 passed | 6 passed |
| D80（B の実の replay の 2） | — | — | 2 passed | 2 passed |
| 全体（`tests/`） | 7155 passed、17 failed | 7158 passed、14 failed | 7875 passed、17 failed | 7878 passed、14 failed |

- 全体で倒れたのは、四つとも `tests/unit/test_secret_scan.py` だけ（UID 1000 で 17、UID 0 で 14）。D112〜D120 と同じ、EUID の plugin の下での環境の理由。plugin なしの UID 0 で：`test_secret_scan.py` だけ A 59 passed、B 59 passed。全体 A 7172 passed、0 failed、B 7892 passed、0 failed。
- 途中で見つけて直したもの：
  - 最初の回帰（A `ed6b45e`・B `31b3496`）の B の判定器の集合で `test_d70_b_lifecycle.py::test_d69_07_the_finalization_never_starts_after_the_deadline` が倒れた。D121-1 に合わせて期待を変えた（B `d92f33f`、2.4）。
  - その後の回帰の途中で追記の指示（P119 #1）が来たので止め、直しの後に A・B の全部を走らせ直した（上の表）。止めた走りの記録は証拠の `reglogs_prev/`・`reglogs_aborted/`。

### 7.4 静的な検査と守るもの

| 検査 | A `854a8b4` | B `c7180d0` |
|---|---|---|
| ruff・ruff format | 通る（423 file） | 通る（484 file） |
| mypy | 問題なし（423 file） | 問題なし（484 file） |
| lint-imports | 10 kept、0 broken | 10 kept、0 broken |
| 守るもの（file と名前） | 11 SAME | 11 SAME |
| 守るもの（定義ごと、P118 の `ast_protected.py`、凍結の木と比べて） | 13 / 13 SAME | 14 / 14 SAME |
| C6-A の試作の差分（凍結の木から） | 空 | 空 |
| 判定器の 4 file の凍結の木からの差分 | merge の分だけ（1 章） | 上書きの分だけ（1 章） |
| `src/`・`pyproject.toml`・`uv.lock`（A の HEAD と B の HEAD） | 同じ（`git diff --stat` が空） | 同じ |

## 8. 判断を仰ぐ点

1. **保存の無い PF-01 の format**：PF-01 が format を保存していない run（D121 の前の facts）は `DEFAULT_FORMATS` で読む。E-6 の kernel で `DEFAULT_FORMATS` が正しいかは未確認（D117 の 8 章）。保存が無い run を UNCONFIRMED にする（閉じた側に寄せる）か。
2. **print_fmt の `\\` の形**：D119 の判断 5（INFO のまま）のとおり、`\\` の後に `"`・`\` 以外の字が続く format は拒まれる（閉じた側）。PF-01 の format の保存でも同じ。実の kernel にその形があれば、その event の窓は使えない。STATUS 1.2 の VM の項目にした。
3. **拡張 ACL の事実**：PF-07 の `extended_acl` は、file の xattr の名前（`system.posix_acl_access`・`system.posix_acl_default`）があるかで決める（`os.listxattr(follow_symlinks=False)`、dir fd から）。実の VM の filesystem で同じに見えるかは未確認。
4. **`time_limit` を持たない DS の port**：P2 は `time_limit` を持たない port（同じ process の supervisor）には上限をかけない（待つ socket が無いため）。本物の DS（`SupervisorClient`）は持つ。P119 の `p119_start_probe.py` の DS の行（D-status〜D-started）が D121 の後も 5000 ms なのはこのため（その script の DS は同じ process の supervisor を包む）。持たない port を拒む（閉じた側）にするかは、試験の世界を変えるので決めていない。
5. **DS の group の名前**：PF-07 は DS の group を DS の account と同じ名前（`expected.users["ds"]`）とした。A の `tools/e5/setup_host.sh` の作り方に合わせた推定で、W53 の承認の値に group の名前は無い。
6. **Docker の socket の path**：`/run/docker.sock` とした（`/var/run` は通常その symlink。PF-07 は symlink を拒むので、`/var/run/docker.sock` を読むと項目なしになる）。
7. **PF-06・PF-07 の入力の作り手**：`docker image inspect` の text、一時の container の pid、DS の pid は adapter が渡す。実の VM の adapter はまだ無い（`NEEDS_ADAPTERS`、能力の検出では UNCONFIRMED）。
8. **`release` の呼び出し**：D121 の (a) は指示の五つの呼び出しだけを予算の下に入れた。要求の中の `release`（`_release`）は今までどおり client の上限（D121 からは全体で 5 秒）だけで縛られる。
9. **残った `discard` と新しい START**（追記 P119 #1）：watchdog に渡した `discard` が終わらなくても、ほかの receipt の新しい START は拒まない（`backend_unhealthy` にしない）。作っただけの container は走らないので期限の強制の問題ではない、と判断した。記録（`backend_errors`）には毎回残る。閉じた側に寄せて新しい START を拒むかは決めていない。
10. **渡した `discard` の持ち方**（追記 P119 #1）：渡した receipt は P2 の memory にだけ持つ。P2 が止まって起き直した時は、記録の知らない container を `recover_backend` が片付ける（D121 の前からの仕組み）。また、`confirm_start` が失敗した時、DS には登録が残り得るが、P2 はそれを `release` しない（D121 の前と同じ。変えていない）。

## 9. 最後の確かめ（D121 の最後の commit の後）

- 判定器の 17 file の三つの木の比較を、code と試験の最後の commit（A `854a8b4`、B `c7180d0`）の上でもう一度行った：17 file の blob がすべて A・B・`0e519df` で同じ。`git diff --stat` は A と判定器、B と判定器の両方で空（証拠の `w1/three_way_final_pre_docs.txt`）。
- この文書と STATUS（A・B）、B の決定の記録の写し（D121-1 を含む A の file と同じ）と B の STATUS 1.2 は、文書だけの最後の commit で入れる。その commit は判定器の file に触れない。その後にも同じ比較を行い、証拠に残す（`w1/three_way_final.txt`）。
- push（普通の push）の後の A・B の HEAD、CI が走っていないこと（workflow の run と check-run が 0）は、報告と証拠（`claude/d121-evidence` の `PROVENANCE.md`）に書く。この文書は自分の commit の SHA を書けないため。

## 10. 未確認の事項

- E-6 の VM の上での値（STATUS 1.2 の 5 項目、8 章の 1・3・5・6）。
- 独立の審査。D121 の結果は開発の側が走らせたもので、独立に確かめられたものではない。
- 追記 P119 #1：監視のない `start`（DS の無い開発用の診断だけ）が止まる場合の試験は無い（3.5 の表の 12）。実の Docker の daemon で `discard`（inspect と DELETE）が `time_limit` で切られた後に container がどう残るかは、実の VM で見ていない。
- P119 の `p119_start_probe.py` の DS の行は、同じ process の supervisor を包むので、D121 の後も上限の外に見える（8 章の 4）。本物の DS の client での確かめは `test_d121_ds_bounds.py` だけ。
- CI は走らせていない（指示による）。
