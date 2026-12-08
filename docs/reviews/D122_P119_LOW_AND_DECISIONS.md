# D122：P119 の LOW の直しと、D121 の判断を仰ぐ点への答え（D122-1）の実装

> 文書の状態：**DRAFT**（開発の側の記録。独立の審査は受けていない）
> 作成：2026-12-08（Claude Code ①、main-dev）
> 対象：A `impl/phase-2-evaluation`、B `dev/weekend-e6-development`
> 凍結の木：A `9689597`、B `e42d5cd`（始める前に remote の A・B がこの SHA のままであることを確かめた）
> 追記：③ の P122（D121 の点検。`agent-core-evidence` `claude/p122-evidence` `82b0651`、`reviews/p122/P122_REPORT.md`）への対応（8 章）。
> 費用 $0。CI・有料 API・本物のモデル・外部 VM・E-5/E-6 の実行・特権の試験・PR はしていない。W-C3 には手を付けていない。

確かめた事実と推測を分けて書く。推測や未確認のものは、そう書く（10 章）。

## 0. まとめ

- P119 の LOW：#2（C6 段 13 の lock が残る行）・#3（状態と outcome の窓）・#4（行の走査の試験の穴）・#5（`cgroup.kill` の一段上の EPERM・EIO、B）・#7（inspect の未確認の欄 17）・#8（入力の道の変異 W5）を直した（1 章）。#6（二度目の割り込み）は記録だけ（1.7）。
- D121 の判断を仰ぐ点への答え D122-1 の 1〜10 を実装し、OWNER_DECISIONS に D122-1 として記録した（2 章）。STATUS 1.2 に VM の確認項目 3 つ、1.3 に W-C11〜13 の条件を書いた。
- P122（D121 の点検）への対応（8 章）：#1（LOW）tick の終わりで期限の強制を残った後始末より先にした（A `91985b9`、B `b20369a`）。#2 D121 8.9 を決める試験を足した。#4 D121 の文書 3.5 の表に local の記録の書き込み 4 行を足した。**#8（DS の予約を返す）は DS に新しい操作が要り、外部の契約の変更になるので、実装せず止めて報告する**（8.4、9 章の 6）。
- 期待を変えた既存の試験は 3 件（3 章）。どれも閉じた側への変更。
- 新しい試験は凍結の木（P122 の 2 件は直す前の A）で赤、直した木で緑（4 章）。変異は A 27 件・B 9 件を両 UID ですべて殺した（6 章）。回帰・静的な検査・守るものの確認は 7 章。
- 長い走り（変異・回帰）は SIGINT・SIGHUP を既定に戻す wrapper を通し、各 pytest の process の `SigIgn` が `0000000001001000` であることを記録した（6・7 章、P122 の追記の共通の決まり）。

判定器（`e6_cases`・`e6_evidence`・`e6_harness`・`e6_spec_fixture` を含む 17 file）は変えていない。外部の契約は変えていない。守る部品（Budget, _Ledger, OwnershipRegistry, _Claims, _Gate, _running, _exclusive, _invocation）と `tests/prototypes/c6_foundation` には触れていない。

## 1. P119 の LOW の直し

### 1.1 #2：C6 段 13 で lock が残る行（`tests/support/e6_c6.py`、A が先）

- 場面（P119）：段 13 の後始末の途中、`_authorize` の中に割り込み（`KeyboardInterrupt`）が来ると、`step` がそれを捕まえて `authority` が False になり、「権限が拒まれた」と同じ扱いで lock を持ち続けた。`_unlock` の中の割り込みでは、権限があっても lock が返らなかった。
- 直し：`_dispose` で、`_authorize` の step の間に割り込みが記録されたら `authority` を None（拒みでない）にする。lock は `authority is not False` の時に返す（権限が本当に拒まれた時だけ持つ。D120 の `_cut_short` と同じ）。`_unlock` の step の間に割り込みが記録され、lock がまだ返っていなければ、もう一度だけ返し、改めて確かめる（`the lock (again)`）。どちらも後始末の問題として残る（CLEANUP_INCOMPLETE、claim は返さない）。
- 守る部品には触れていない（`_dispose` は `Pipeline` の中、`e6_c6.py` は共有の試験の支え）。

### 1.2 #3：状態と outcome の窓（`e6_c6.py`、A が先）

- 場面（P119）：成功の道で `_finish` が `_move(State.ACCEPTED)` で状態を変えた後、outcome を作る前に割り込まれると、`_cut_short` の作る outcome が ACCEPTED のまま `accepted=False` になった（受け入れないので閉じた側）。
- 直し：`_finish` は先に outcome を組み（`state=target`、`history=(*history, target)`）、`_move(target, outcome)` が状態・履歴・outcome を一つの代入文で置く。その文の中には呼び出しも行の境も無いので、割り込みは両方を見るか、どちらも見ない（CPython 3.12 は割り込みを `CALL`・`JUMP_BACKWARD`・`RESUME` でだけ確かめる）。

### 1.3 #4：行の走査で割り込みが起きない、試験の穴（A が先）

- 新しい試験 `tests/unit/test_d122_c6_interrupt.py`：`e6_c6.py` の**すべての** code object（呼ばれる側、入れ子の関数を含む）の LINE の事象を数え、20 の場面のそれぞれで、1 番目から最後までの各事象で一度ずつ割り込む。各 run は割り込みが本当に起きたことを確かめ、その後の不変 I1〜I7（割り込みは外へ出る、outcome と状態がそろう、lock は返る（権限が拒まれた場面だけ持つ）、claim、門、`abandon`、二度目の consume の拒否）を見る。
- 20 の場面：成功、use の例外、journal、段 12 の size・digest、claim の release の失敗・未確認、権限の拒み、launcher の閉じ、lock の release の例外・返らない・早く返る・確かめの失敗、use の期限切れ・予算超え、段 12 の期限切れ、門が使用中、放棄、他の launch の証拠、未確認の証拠。
- `test_d120_c6.py` の行の走査（D120 の 91 件）で、その行に届かなかった件（`m.calls == 0`）は「`returned accepted=True`」だけを見て通っていた。D122 では、その件を、その行に届く場面（`scenario_reaching`）で同じ行に割り込んで確かめる。どの場面でも届かない行は、一度目の割り込みの後にだけ届く行（`_cut_short` など。`after_interruption`）か、名前をつけた届かない行（`NOT_REACHED`、8 行：`_approve` の「no accounting」、`_claim_held` の `return False` とその状態の 4 行、`_move` の 2 つの守り）でなければ失敗する。
- 試験の模型の注（D122 で分かったこと）：LINE の callback から例外を投げる注入は、本物の割り込みより強い。`with` 文の正常な出口（`with` の行の二度目の事象、`__exit__` を呼ぶ前）でも投げられ、そこで投げると `Lease` の guard の lock が残り、走査はその後の `active` で待ち続けた（止まって、失敗にもならない）。CPython 3.12 では本物の割り込みはそこに届かない（`CALL` で確かめるのは呼び出しが返った後、つまり `__exit__` の後）。D122 の注入は、その事象を数えず、割り込まない（`_with_exits`）。数えなかった事象の数は 7 章に書く。
- #6 の類（`_cut_short` の中の二度目の割り込み、一度目の割り込みの後にだけ届く行での二度目）は記録だけ（1.7）。

### 1.4 #5：`cgroup.kill` の一段上の EPERM・EIO（B だけ、`tests/support/e6_capabilities.py`）

- 場面（P119）：委ねた directory、またはその親が開けない時、EACCES は `cgroup_kill: False`（「無い」：判定器は FAIL）になり、EPERM・EIO は例外が `pf02` の外へ出た。
- 直し：`_reach` が「無い（ENOENT・ELOOP・ENOTDIR、link、含まれない）」と「届かない（ほかの `OSError`、root を開けない）」を分ける。`_kill_file` は届かない時 None（UNCONFIRMED）、無い時だけ False。`_open_beneath` を使うすべての読み手は、届かない時に事実なし（例外を出さない）。

### 1.5 #7：inspect の未確認の欄 17（`src/agent_core_broker/docker_backend.py`、A が先）

- 直し：`_verify` が次も比べ、違えば container を消して拒む（start しない）。
  - 設定しない欄は「設定なし」（null・空・0・false）であること：`HostConfig` の `Capabilities`・`GroupAdd`・`Ulimits`・`OomScoreAdj`・`OomKillDisable`・`Cgroup`・`CpusetCpus`・`CpuShares`・`Annotations`・`PublishAllPorts`、`Config` の `Entrypoint`・`Tty`・`OpenStdin`。
  - `ShmSize` は報告なしか、0 以上 64 MiB（daemon の既定）以下の整数。
  - `LogConfig` は報告され、`Type` が `json-file`・`local`・`journald`（network に送らない driver）。
  - 上の段の `AppArmorProfile` は報告なし、`docker-default`、または空（AppArmor の無い host）。
  - `Config.Cmd` は送った command（`timeout -s KILL` の包みを含む）。`Config.WorkingDir` は送った値（`CONTAINER_TMP`）。
- 試験の中の Docker API（`tests/support/fake_docker_api.py`）は、これらの既定を返すようにした。
- 実の daemon がこれらをどう返すかは**未確認**（STATUS 1.2 に足した）。

### 1.6 #8：入力の道の変異 W5（A が先、試験だけ）

- P119 の W5（監視の外の `start` に `input_dir` を渡さない）は、入力のすべての試験で生き残った。監視の外の道に入力があるのは、DS の無い開発用の診断（`diagnostics_without_supervisor`）だけで、その試験は Docker の daemon が要った。
- 新しい試験 `tests/unit/test_d122_unsupervised_input.py`：その形の P2 を、`start` が `input_dir` を受ける FakeSandbox の上で動かし、PREPARE が置いた directory がそのまま `start` に渡ること、入力の無い program には渡らないことを確かめる。src は変えていない。W5 は殺された（7 章）。

### 1.7 #6：二度目の割り込み（記録だけ。WP2-12 の前に直す）

- P119 の #6：一度目の中断の後、`e6_coordinator._ended` の封印の中に二度目の `KeyboardInterrupt` が来ると、外へ出る二度目に報告が無く、場合により `finish` が 0 回になる。指示により D122 では直さない。WP2-12 の前に直す。
- 同じ類として、C6 の `_cut_short` の中の二度目の割り込み、一度目の割り込みの後にだけ届く行での二度目の割り込みも、D122 の試験の範囲の外とした（`test_d122_c6_interrupt.py` は一つの run で一度だけ割り込む）。

## 2. D121 の判断を仰ぐ点への答え（D122-1）の実装

A の `docs/decisions/OWNER_DECISIONS.md` に D122-1 として記録し、B に同じ file を写した（5 章）。

| 番号 | 決定 | 実装 | 試験 |
|---|---|---|---|
| 1 | PF-01 の format を保存していない run は UNCONFIRMED（閉じた側）。判定器は変えず、包みの側。新しい run は必ず保存 | B：`e6_tracefs.formats_of` は、保存の無い facts に `{}`（format なし。窓は使えない）を返す（D122 の前は `DEFAULT_FORMATS`）。保存されているが形の悪いものは前から `{}`。能力の検出の `pf01` は前から必ず `formats` を保存する。試験の中の協調の run（`e6_fakes.coordinated_run`）は `saved_facts` で保存した format を持つ | `test_d122_b_decisions.py`（保存の無い run で SV-03 は集められない、`no usable print format (no print format)`）。既存の 1 件の期待を変えた（3 章） |
| 2 | print_fmt の `\\` は拒むまま。E-6 の VM の確認項目に残す | コードは変えない | STATUS 1.2 の行に D122-1 の 2 を書いた |
| 3 | 拡張 ACL を xattr の名前で判断するのはこのまま。VM の確認項目に足す | コードは変えない | STATUS 1.2 に足した |
| 4 | `time_limit` を持たない DS の port は E-6 の道では使えない。起動器は START の前に拒む。同じ process の supervisor は試験だけ | A：`Broker`（`__init__`・`open`）に `require_bounded_supervisor`（既定 False）を足した。True で、port に呼べる `time_limit` が無ければ、すべての START を、何も作らず登録もせずに DEADLINE_UNAVAILABLE で拒む。P2 の起動（`python -m agent_core_broker` の `main`）は True で開く | `test_d122_p2_cleanup.py` の decision 4 の 4 件（`main` の引数は AST で確かめる） |
| 5 | DS の group の名前は推定しない。OD-87 の表の名前を明示の値で持ち、preflight で照らし、合わなければ拒む | B：`e6_capabilities.DS_GROUP = "agentcore-ds"`。PF-07 は DS の group をこの名前で探し（D121 は `expected.users["ds"]`）、DS の account の primary group と違えば事実から外す（判定器は「agentcore-ipc and agentcore-ds groups are not shown」で FAIL） | `test_d122_b_decisions.py` の decision 5 の 4 件 |
| 6 | Docker の socket は `/run/docker.sock` のまま。symlink を追わず lstat で確かめる。VM の確認項目に足す | B：コードは変えない（D121 から、socket の directory を O_NOFOLLOW でたどり、`os.stat(..., follow_symlinks=False)` で見る）。注を足した | `test_d122_b_decisions.py`：socket が link、`/run` が link なら PF-07 は項目なし（UNCONFIRMED）、本物の socket は事実。STATUS 1.2 に足した |
| 7 | PF-06・PF-07 の実の VM の adapter は今は作らない。W-C11〜13 の条件として STATUS に書く | 作っていない | STATUS 1.3 |
| 8 | `release` は `discard` と同じ形（要求の上限の中、尽きたら watchdog） | A：`_release` は `_release_or_leave` を通して `_ds("release", ...)`（要求か tick の残りの時間の中）で呼ぶ。届かない（`DsUnavailableError`、時間切れを含む）時は `backend_errors` に書き、`_left_to_release` に残す。拒まれた時は残さない（DS が期限を強制し続ける）。tick は（期限の強制の後、P122 #1）`_discard_left` の後に `_release_left` で、tick の残りの時間の中で一つずつ試す。残った `release` は START を拒まない | decision 8 の 5 件 |
| 9 | 終わっていない `discard` が 1 つでもある間は、どの receipt の新しい START も拒む | A：`_start` が `backend_unhealthy` の確かめの後、`_left_to_discard` が空でなければ DEADLINE_UNAVAILABLE（受け入れる前）。D121 の「同じ receipt だけ拒む」確かめは消した | decision 9 の 1 件。既存の 2 件の期待を変えた（3 章） |
| 10 | 渡しかけの `discard` は今の形（memory と `recover_backend`）のまま。P2 を起き直させる試験を足し、片付けが終わるまで START を受けないことを確かめる | A：形は変えない。起き直しの `recover_backend` で、記録の知らない（NOT_SEEN）container の片付けが失敗したら、また受け入れて作っただけの container（D22）の片付けが失敗したら、`_left_to_discard` に入れる（決定 9 で START を拒む）。`main` は `recover_backend` の後に `serve` する | decision 10 の 6 件（P2 を閉じて同じ記録と sandbox で開き直す。AST で `main` の順を確かめる） |

### 2.1 解釈した所（判断を仰ぐ点、9 章）

- 決定 4 の「起動器」は、P2 の起動（`python -m agent_core_broker`／`Broker.open`）と読んだ。TrustedLauncher は DS の port を持たない。
- 決定 5 の「OD-87 の表の名前」：W49 4.2.3（OD-87-2 の表）は役割だけを並べ、group の名前は書いていない【未確認】。名前 `agentcore-ds` は E5_E6_EXECUTION_PLAN の 269 行、A の `tools/e5/setup_host.sh` の 79〜84 行、W53 PL4 から取った。

## 3. 期待を変えた試験（一件ずつ理由）

| 試験 | 前の期待 | 今の期待 | 理由 |
|---|---|---|---|
| A・B `test_d121_start_cleanup.py::test_the_tick_before_a_request_tries_it_within_its_own_part` | 残った `discard` のある間の別の receipt の二度目の START は「答えあり」 | DEADLINE_UNAVAILABLE、新しい container は作られない | D122-1 の 9（どの receipt の START も拒む） |
| A・B `test_d121_start_cleanup.py::test_a_tick_tries_no_discard_once_its_time_is_spent_and_they_take_turns` | 二つ目の残りを二度目の START で作り、`register` は 2 回 | 二つ目の残りは sandbox に直に作って `_left_to_discard` に入れ、`register` は 1 回 | D122-1 の 9 で二度目の START は拒まれ、残りを作れなくなった。確かめること（tick が時間の尽きた後に `discard` を始めない、順番に回す）は同じ |
| B `test_d121_b_judge_parts.py::test_formats_of_reads_what_pf01_saved` | 保存の無い facts 3 通りは `DEFAULT_FORMATS` | `{}` | D122-1 の 1（保存の無い run は UNCONFIRMED） |

どれも期待を緩めたものではない（閉じた側へ変えた）。

## 4. 新しい試験と赤の確かめ

凍結の木（A `9689597`、B `e42d5cd`）に新しい試験（と、要る時は共有の試験の支え `fake_docker_api.py`）だけを写して走らせた。A の `src/` を読む試験は凍結の木の `src` を `PYTHONPATH` の先頭に置いた。両 UID（実効 UID 1000 と 0）で走らせた。違いは表に書いた 1 行だけ。

| 木 | 試験 | 凍結の木での結果（両 UID） | 赤の理由 |
|---|---|---|---|
| A | `test_d122_c6_interrupt.py`（基線、網羅、場面 ok・use-raises・release-fails・lock-release-raises・lock-verify-fails を選んだ） | 4 failed、3 passed | ok は 286 事象のうち 23、use-raises は 181 のうち 14、release-fails は 290 のうち 14、lock-verify-fails は 191 のうち 14 で不変が崩れる（I3 lock が残る 60 行、I6 outcome が ACCEPTED のまま受け入れない 9 行。P119 の数と同じ）。通った 3 件：基線、網羅（凍結の木には D122 の行が無い）、lock-release-raises（その場面は元から lock を持つ） |
| A | `test_d120_c6.py`（変えた走査） | 105 passed | 赤にならない。届かない行を届く場面で確かめる直しは、凍結の `e6_c6.py` でも崩れない行だけだった（#2・#3 の赤は上の試験が示す）。試験の穴を埋めた直し |
| A | `test_d122_inspect_fields.py` | 26 failed、11 passed | 17 の欄を比べていない（通る形 10 件と、送った command を報告する 1 件は凍結の木でも通る） |
| A | `test_d122_p2_cleanup.py` | 13 failed、3 passed | `require_bounded_supervisor`・`releases_left` が無い、`release` が要求の上限の外、残った `discard` は同じ receipt だけを拒む、起き直しの片付けの失敗を残さない。通った 3 件：起き直しで残りを片付ける、`main` が `recover_backend` の後に `serve` する、同じ process の supervisor は既定で使える（今の形を守る試験） |
| A | `test_d121_start_cleanup.py`（期待を変えた 2 件） | 2 failed | 決定 9 の前は二度目の START が答えた |
| A | `test_d122_unsupervised_input.py` | 2 passed | 赤にならない（#8 は試験の穴。src は元から正しい）。W5 の変異で落ちることを 6 章で示す |
| B | `test_d122_b_capabilities.py`（root を開けない 3 件の追加の前の版、10 件） | UID 1000：9 failed、1 passed。UID 0：8 failed、2 passed | `_open_beneath` が EPERM・EIO で例外、EACCES で「無い」。両 UID で通った 1 件：無い directory は無い（今の形を守る）。mode 000 の親の 1 件は UID 0 では拒まれないので通る（UID による違いは試験の中で分けてある）。追加の 3 件は凍結の木に `_reach` が無いので落ちる |
| B | `test_d122_b_decisions.py` | 5 failed、4 passed | `DS_GROUP` が無い、DS の名前の group を数える、primary でない group を数える、保存の無い run を `DEFAULT_FORMATS` で読む。通った 4 件：決定 6 の 3 件（コードは変えていない。D121 から link を追わない）と、DS の primary group が `agentcore-ds` の時の事実 |
| B | `test_d121_b_judge_parts.py`（期待を変えた 1 件） | 1 failed | 保存の無い facts が `DEFAULT_FORMATS` を返す |

| A | `test_d122_p2_cleanup.py` の P122 の 2 件（D122 の部品を使うので、凍結の木ではなく直す前の A `8d9d572` に写した） | 1 failed、1 passed | #1：tick の中で `stop` されない。通った 1 件は #2（今の形を決める試験、8.2） |

緑：直した木（A `91985b9`、B `b20369a`）で上の試験はすべて通る（7 章の回帰）。

## 5. SHA と patch-id

- A（`9689597` の上）：`36e65d4`（#7）→ `92655cc`（#8 の試験）→ `6371ff2`（D122-1 の 4・8・9・10）→ `6526473`（決定 10 の試験の追加、変異 S07）→ `3136537`（#2・#3・#4）→ `8d9d572`（#7 の試験の書式）→ `91985b9`（P122 #1・#2）→ 文書だけの commit（この文書、STATUS、OWNER_DECISIONS の D122-1、D121 の文書の 3.5）。
- B（`e42d5cd` の上）：`8597339`（`36e65d4` の `cherry-pick -x`）→ `12ac328`（`92655cc`）→ `29c2fa1`（`6371ff2`）→ `c9e9155`（#5、B だけ）→ `fca54e3`（D122-1 の 1・5・6、B だけ）→ `76152e0`（`6526473`）→ `df8e82d`（#5 の試験の追加、変異 B02、B だけ）→ `4556042`（`3136537`）→ `9905422`（`8d9d572`）→ `b20369a`（`91985b9`）→ 文書だけの commit（この文書と STATUS、A と同じ OWNER_DECISIONS の写し、D121 の文書の 3.5）。衝突は無かった。
- `src/` を変える直し（`36e65d4`・`6371ff2`・`91985b9`）と共有の試験の支え（`fake_docker_api.py`・`e6_c6.py`）は A で先に入れ、B に `cherry-pick -x` した。A の HEAD と B の HEAD の `src/`・`pyproject.toml`・`uv.lock` は同じ（`git diff --stat` が空）。
- 共有の試験は A と B で同じ（cherry-pick の分）。B だけの部品（`e6_capabilities.py`・`e6_tracefs.py`・`e6_fakes.py`）は A に無い。

| A | B | patch-id（--stable） | 一致 | 件名 |
|---|---|---|---|---|
| `36e65d4` | `8597339` | `b936c1817742` | 同じ | D122 (P119 #7): compare the 17 inspected fields P119 found unchecked |
| `92655cc` | `12ac328` | `105e3486a343` | 同じ | D122 (P119 #8): test that the staged input reaches an unsupervised START |
| `6371ff2` | `29c2fa1` | `6e988b2ab562` | 同じ | D122 (D122-1 decisions 4, 8, 9, 10): P2's clean-up and its supervisor port |
| `6526473` | `76152e0` | `6ad47746bd14` | 同じ | D122 (D122-1 decision 10): test the accepted never-started leftover too |
| `3136537` | `4556042` | `56b0c23e88d6` | 同じ | D122 (P119 #2, #3, #4): C6 stage 13 under an interruption at any line |
| `8d9d572` | `9905422` | `a922cdd23487` | 同じ | D122 (P119 #7): format the inspect fields test (ruff format) |
| `91985b9` | `b20369a` | `a6cdc7bab3fd` | 同じ | D122 (P122 #1, #2): enforce what fell due before the left clean-ups |

B の 7 件の本文には `(cherry picked from commit …)` がある。

## 6. 変異の試験（両 UID）

一つずつ当てた写し（A `91985b9`、B `b20369a` の `git archive`）で、名をあげた試験が落ちることを確かめた（`-x`、実効 UID 0 と 1000）。A 27 件（P122 の Q01・Q04 を含む）、B 9 件、**両 UID ですべて殺した**（生き残り 0、当たらない 0）。

走らせ方（P122 の追記の共通の決まり）：全件の走行は `tools/sigdfl.py`（SIGINT・SIGHUP・SIGQUIT・SIGTERM を SIG_DFL に戻して exec）を通して始めた（nohup は使っていない）。各変異の pytest の process は plugin `sigplug` で自分の `SigIgn` を記録した。72 件（A 27×2、B 9×2）すべてで `0000000001001000`（SIGPIPE と SIGXFSZ だけ。CPython が自分で無視するもの）。wrapper の記録も `before 0000000001001000 after 0000000001001000`。

| 名 | 変異 | UID 0 | UID 1000 |
|---|---|---|---|
| C01 | an interrupted authority is a refusal (#2) | 殺した | 殺した |
| C02 | no second release of the lock (#2) | 殺した | 殺した |
| C03 | state and outcome in two statements (#3) | 殺した | 殺した |
| K01 | unset HostConfig fields not compared (#7) | 殺した | 殺した |
| K02 | unset Config fields not compared (#7) | 殺した | 殺した |
| K03 | no upper bound of ShmSize (#7) | 殺した | 殺した |
| K04 | any log driver but none (#7) | 殺した | 殺した |
| K05 | LogConfig not reported passes (#7) | 殺した | 殺した |
| K06 | AppArmor profile not compared (#7) | 殺した | 殺した |
| K07 | the command not handed to the comparison (#7) | 殺した | 殺した |
| K08 | WorkingDir not compared (#7) | 殺した | 殺した |
| K09 | _unasked not used (#7) | 殺した | 殺した |
| W5 | the unsupervised start gets no input (#8) | 殺した | 殺した |
| S01 | an unbounded port is not refused (d4) | 殺した | 殺した |
| S02 | the requirement is ignored (d4) | 殺した | 殺した |
| S03 | P2's launch does not require it (d4) | 殺した | 殺した |
| S04 | a left discard refuses no START (d9) | 殺した | 殺した |
| S05 | only that receipt's START is refused (d9) | 殺した | 殺した |
| S06 | recovery's failed removal is not left (d10) | 殺した | 殺した |
| S07 | _reap_left's failure is not left (d10) | 殺した | 殺した |
| S08 | release outside _ds (d8) | 殺した | 殺した |
| S09 | an unreachable release is not left (d8) | 殺した | 殺した |
| S10 | a refused release is left (d8) | 殺した | 殺した |
| S11 | the tick tries no release left (d8) | 殺した | 殺した |
| S12 | releases left ignore the spent tick (d8) | 殺した | 殺した |
| Q01 | the tick tries the left clean-ups before the deadlines（P122 #1、D121 の順） | 殺した | 殺した |
| Q04 | a failed left discard also marks the backend（P122 #2、D121 8.9） | 殺した | 殺した |
| B01 | an unreachable directory is absent (#5) | 殺した | 殺した |
| B02 | an unopenable root is absent (#5) | 殺した | 殺した |
| B03 | _kill_file takes unknown for absent (#5) | 殺した | 殺した |
| B04 | a missing directory is unknown (#5) | 殺した | 殺した |
| B05 | the DS group by the account's name (d5) | 殺した | 殺した |
| B06 | no primary-group check (d5) | 殺した | 殺した |
| B07 | the socket is examined through links (d6) | 殺した | 殺した |
| B08 | no formats read with the defaults (d1) | 殺した | 殺した |
| B09 | a new run saves no formats (d1) | 殺した | 殺した |

- 最初の走行（A `6371ff2`・B `fca54e3` の写し）で生き残ったのは 2 件：**S07**（`_reap_left` の失敗を残さない。受け入れて作っただけの container の起き直しを試す試験が無かった）と **B02**（root を開けない時を「無い」と取る。両 UID）。それぞれ試験を足した（A `6526473`→B `76152e0`、B `df8e82d`）。足した後は両 UID で殺した（上の表は最後の写し（P122 の直しの後）での全件の走行）。
- C01〜C03 は場面 ok の走査だけで確かめた（ほかの場面でも落ちるかは見ていない）。
- W5 は P119 の変異 W5 と同じ形（監視の外の `start` に `input_dir` を渡さない）。

## 7. 回帰・静的な検査・守るもの

走らせ方：A `91985b9`、B `b20369a`（P122 の直しの後）の木で、実効 UID 1000 と 0、既定の fd の上限、`-W error::ResourceWarning`、UID 0 の basetemp は root の 0700 の directory の下。全体を `tools/sigdfl.py`（SIGINT・SIGHUP を既定に戻す wrapper）を通して始めた。各 pytest の process は `sigplug` で `SigIgn` を記録し、**すべての run で `0000000001001000`**（wrapper の記録も `before 0000000001001000 after 0000000001001000`）。

| 集まり | A（UID 1000 / 0） | B（UID 1000 / 0） |
|---|---|---|
| D121 の集まりに D122 の試験を足したもの | 2888 passed / 2888 passed（4 deselected） | 3297 passed / 3297 passed（4 deselected） |
| C6-A（`tests/prototypes/c6_foundation`） | 1082 / 1082 | 1082 / 1082 |
| E-6 の判定器の集まり | 1780 / 1780（3 deselected） | 2516 / 2516（3 deselected） |
| D80 の対（B だけ） | — | 2 / 2 |
| broker の process | 6 / 6 | 6 / 6 |
| 木の全体 `tests/` | 7240 passed、17 failed / 7243 passed、14 failed | 7982 passed、17 failed / 7985 passed、14 failed |
| UID 0、EUID の plugin なし：`test_secret_scan.py` | 59 passed | 59 passed |
| UID 0、EUID の plugin なし：木の全体 | 7257 passed（failed 0） | 7999 passed（failed 0） |

- 木の全体で落ちたのは `tests/unit/test_secret_scan.py` だけ（UID 1000 で 17、UID 0 で 14。D112〜D121 と同じ、EUID の plugin（`-s`）のある走らせ方による環境の原因）。同じ file を plugin なしの UID 0 で走らせるとすべて通り、木の全体も plugin なしでは 0 failed（上の表の最後の 2 行）。
- 一度目の走行で B の木の全体（UID 1000）は disk が満ちて途中で切れた（UID 1000 の run の既定の basetemp `/tmp/pytest-of-ubuntu` と、前の作業の basetemp が残っていた）。それらを消し、B の木の全体を両 UID でやり直した（`tools/reg3.sh`。切れた log は証拠に `B_whole_uid1000_diskfull_cut.txt` として残した）。A の木の全体と集まりは一度目の走行の結果（disk が満ちる前に終わり、log は完全）。
- 静的な検査（A・B）：`ruff check`・`ruff format --check`（A 427、B 490 file）・`mypy`（A 427、B 490 file、問題なし）・`lint-imports`（10 kept、0 broken）。
- 守るもの：守る部品の (file, name) の比べで 11 SAME（A・B）。P118 の `ast_protected.py` で凍結の木と比べ、A 13/13、B 14/14 SAME。`tests/prototypes/c6_foundation` と判定器の 4 module は凍結の木から変わっていない（`git diff --stat` が空）。
- 判定器の 17 file：A `91985b9`・B `b20369a`・`0e519df` で blob が同じ（17 SAME、`git diff --stat` が空）。
- `src/`・`pyproject.toml`・`uv.lock`：A と B で同じ。
- C6 の割り込みの走査（`test_d122_c6_interrupt.py`）は、`with` の正常な出口の事象（20 の場面の合計 3958 事象のうち 34）で割り込まない（1.3）。

## 8. P122（D121 の点検）への対応

P122 は「大きな直しは要らない」（HIGH 0、MEDIUM 0、LOW 1、INFO 7）。指示どおり #1・#2・#4・#8 を扱い、INFO の #3・#5・#6・#7 は直していない。

### 8.1 #1（LOW）：止まったままの残った `discard` が、tick の最後の期限の強制を次の tick に回す（`src/`、A が先）

- 前（A `8d9d572`）：`_tick` の終わりは `_discard_left` → `_release_left` → `_enforce_due`。残った `discard` が止まり続けると tick の残りを使い切り、tick の間に期限が来た実行の強制（最後の `_enforce_due`）は `_time_spent` で始まらず、次の tick まで待った。
- 直し（A `91985b9`、B `b20369a`。`server.py`）：tick の終わりの順を `_enforce_due` → `_discard_left` → `_release_left` にした。期限の強制は後始末より先。後始末は強制の後の残りの時間の中で行う（形は D121・D122-1 の 8 と同じ）。
- 試験 `test_p122_1_a_deadline_due_during_the_tick_is_enforced_before_a_stuck_left_discard`（`test_d122_p2_cleanup.py`）：P122 の probe（`test_p122_stuck_discard_and_a_deadline_due_during_the_tick`）を試験にした。期限 10 秒の実行が走り、残った `discard` が止まり続ける。tick の始めには期限前（9.9 秒）、その実行の観察が 200 ms かかり、tick の間に期限が来る。その tick の中で `stop` され、`stop` は `discard` を試すより前に来る。残った `discard` は残る。
  - P122 の probe は残りを作るために START の順を変えていた。D122-1 の 9（残る間はどの START も拒む）のため、試験では先に走る実行を始め、後から残りを作った（期限を 10 秒にして、残りを作る START の時間（最大 3 秒）の後でも期限前にした）。
- 赤：直す前の A `8d9d572` に試験だけを写し、両 UID で 1 failed（`stop` が無い。tick の log は `observe` と `discard` だけ）。直した後は通る。
- 変異 Q01（P122 の Q01 を今の形に合わせた。tick の終わりを D121 の順に戻す）：両 UID で殺した（6 章）。

### 8.2 #2（INFO）：D121 の文書 8.9 を決める試験（試験だけ、A が先）

- D121 の 8.9（残った `discard` は `backend_unhealthy` にしない）は、D122-1 の 9 で「残る間はどの receipt の START も拒む」になった。拒む理由は残っていること（`_left_to_discard`）で、`backend_unhealthy` は今も立てない。これを試験で決めた。
- 試験 `test_p122_2_a_left_discard_that_keeps_failing_never_marks_the_backend`：残った `discard` が tick でまた失敗する。`backend_errors` に書かれ、残る。`backend_unhealthy` は None のまま。START は残りがあるので拒まれる。残りが片付いた後の tick の後、START は答える。
- 試験の模型の注【確認】：P2 は START と tick を一つずつ行い（`_lock`）、終わった（complete な）tick は最後に `backend_unhealthy` を新しく決める。そのため、変異 Q04（失敗した残った `discard` で `backend_unhealthy` を立てる）は、tick の外からは見えない（tick の終わりで消える）。時間の尽きた（complete でない）tick では、`_discard_left` は始まらない（同じ `_cap_ms` を見る）。そこで試験は、同じ tick の次の呼び出し（REAP が残した `release`、D122-1 の 8）の時の `backend_unhealthy` も読み、None であることを確かめる。Q04 は両 UID でここで殺した（6 章）。
- 赤：直す前の A `8d9d572` でも通る（今の形を決める試験。8.9 の判断は前から実装されていた）。

### 8.3 #4（INFO）：D121 の文書 3.5 の表に、START の道の local の記録への書き込みを足した（文書だけ）

A・B の `docs/reviews/D121_JUDGE_MERGE.md` の 3.5 の表に #18〜#21 を足した：`record.raise_epoch`（受け入れの前）、始めた後の `record.update`（`containment`）、`_report_started` の `record.update`、`_observe` の `record.finished`・`record.stopped`。どれも local の実行の記録への書き込みで、#10・#17 と同じく要求の上限の範囲の外（Docker・DS の呼び出しではない）。表の下に注と、D122 の後の tick の終わりの順を書いた。3.5 の 8.9 の行の下に、D122-1 の 9 と P122 #2 の試験の注を足した。

### 8.4 #8（INFO）：`_supervise` で `reserve` が通り `create` が失敗した時の DS の予約（**止めて報告する**）

- 指示：DS の予約を要求の残りの時間の中で返し、間に合わなければ watchdog に渡す（決定 8 と同じ形）。
- 調べたこと【確認】：
  - DS の公開の操作（`SupervisorPort`：`status`・`reserve`・`register`・`confirm_start`・`started`・`release` など）に、予約を返す操作は無い。
  - `release` は登録された target だけを扱う（`_known` は `_targets` だけを見る）。予約（`_reserved`）には `UNKNOWN_TARGET` で拒む。
  - DS は、登録されないままの予約を、始まりの窓（`start_window_ms`、既定 10 秒）の後に自分で片付ける（中の process を先に kill し、空の親を消す。既存の試験 `test_e5_r03_a1_parent.py::test_a_reservation_never_registered_is_removed_and_any_process_in_it_killed`）。
  - probe（A `91985b9`、A1 の親の layout、試験にはしていない。証拠の `p122_8_probe/`）：`create` が失敗した START は DEADLINE_UNAVAILABLE、DS への呼び出しは `status`・`reserve` だけ。DS は予約を 1 つ持つ。その予約への `release` は `UNKNOWN_TARGET`。次の別の receipt の START は答える（残った予約は START を止めない）。DS の時計で 10 秒の後、DS の tick 2 回で予約は 0。
- 判断：P2 の側から予約を返すには、DS に新しい操作（例：`unreserve`）を足し、`SupervisorPort`・client と server の間の通信の形・DS の記録の事象を変える必要がある。これは外部の契約（P2 と DS の間の protocol）の変更なので、指示の決まり（「外部の契約を変える必要が出たら、止めて報告する」）に従い、**実装していない**。`release` を呼んで `UNKNOWN_TARGET` を「返した」と取る形も考えたが、拒まれたものを成功と読むことになるので採らなかった。
- 今の形で起きること：予約は最大で始まりの窓（10 秒）DS に残り、DS が自分で片付ける。その間、ほかの START は止まらない。D121 の前から同じ（P122 の注どおり）。
- オーナーに選んでいただきたいこと：9 章の 6。

### 8.5 直さなかった INFO（#3・#5・#6・#7）

指示どおり直していない。#3（P119 の script の実時間の D-register が P1 の 5 秒と競る）は、D122-1 の 4 で同じ process の DS を E-6 の道で使わないことになったので、E-6 の道の問題ではない（試験の script の形）。

## 9. 判断を仰ぐ点

1. **決定 4 の範囲**：`require_bounded_supervisor` は P2 の起動（`main`）だけで True にした。B の E-6 の道の試験（同じ process の supervisor）は既定の False のまま。E-6 の実の道で P2 を `main` 以外から開く所があれば、そこも True にする必要がある（今は見つけていない）。
2. **決定 5 の名前の出どころ**：`agentcore-ds` は OD-87-2 の表そのものには無い（2.1）。表に名前の列を足すか、今の出どころ（E5_E6_EXECUTION_PLAN 269、`setup_host.sh`）でよいか。
3. **#7 の既定の値**：`ShmSize` の上限 64 MiB、log driver の 3 つ、AppArmor の 2 つは、Docker の既定に合わせた推定の値。実の daemon の値は VM で確かめる（STATUS 1.2）。違えば今は拒まれる（閉じた側）。
4. **注入の模型**（1.3）：`with` の正常な出口の事象では割り込まない、とした。CPython の版が変わる（3.13 以後）と、割り込みを確かめる所が変わり得る。今の lock は 3.12 で固定（`pyproject.toml`）。
5. **#6 の類**（1.7）：二度目の割り込みは WP2-12 の前に直す（指示どおり）。C6 の `_cut_short` の中の二度目も同じ時に扱うか。
6. **P122 #8 の DS の予約**（8.4）：(a) DS に予約を返す操作を足す（外部の契約の変更。オーナーの承認が要る。足すなら `release` と同じ形で、要求の残りの中、尽きたら watchdog）、(b) 今の形（DS が始まりの窓の後に自分で片付ける）を正式の形として記録し、試験で決める、のどちらにするか。どちらに決まるまで、今の形のまま。

## 10. 未確認の事項

- E-6 の VM の上での値（STATUS 1.2 の項目、特に D122 で足した 3 項目）。
- 独立の審査。D122 の結果は開発の側が走らせたもので、独立に確かめられたものではない（P122 は D121 の点検。D122 の点検はまだ）。
- W-C11〜13 の中身（STATUS 1.3）。
- CI は走らせていない（指示による）。
