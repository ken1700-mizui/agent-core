# D120 P118 の直しと隔離の箱の境界の穴（T11-F3・T11-F4）、決定の記録

> 文書の状態：**DRAFT**（2026-12-07）。A・B 共通。判断を仰ぐ点は 8 章。

## 1. 要約

- **出どころ**：
  - agent-core-evidence `claude/p118-evidence`（`a2eefd2`）の `reviews/p118/REPORT.md` と `scripts/`。P118 は D118 の点検で、対象は A `c15d399`・B `1c0304a`。
  - C02 の T11 の報告。`claude/agent-core-overnight-audit-2tye3n` のアーカイブの `audit/reports/T11.md` と `audit/evidence/T11/`。
- **凍結の木**：A `impl/phase-2-evaluation` の `68d2f72`（D119 の後）。P118 の対象の `c15d399` の後は文書の commit だけで、直した場所の中身は同じ。
- **進め方**：先に凍結の木で失敗を再現し、直し、試験を足し、変異の試験をした。A で commit し、B には `cherry-pick -x` で入れた。

**作業 1：P118 の直し**

| 指摘 | 何をしたか |
|---|---|
| #1 | 失敗した receipt の組の中は、最後に試した順（古い順）で回るようにした。P118 の形では、後から応える receipt が tick 5〜6 で止まる。前は 60 tick たっても止まらなかった。 |
| #2 | START の道の sandbox の呼び出し（`create`・`start_created`・`start`・`pid_of`、監視の外の container の `stop`）を、要求の残りの時間（`REQUEST_BUDGET_MS` の残り）の下に置いた。10 秒止まる呼び出しがあっても、要求は 3 秒で終わる。 |
| #5 | C6 の段 13（`_dispose`）の全体を一つの `try/finally` にした。outcome が無いまま抜けるときは、`_cut_short` が CLEANUP_INCOMPLETE を残して lock を返す。 |
| #3・#4・#6〜#9 | P118 の生き残りの変異 9 件（M27・M43・M22・M37・M07・M53・M18・M19・M25）を、それぞれ殺す試験を足した。 |
| #10・#12 | D118 の文書の数を直した。変えた既存の試験は 6 関数。守る class は、定義ごとに数えると A 13・B 14。D113 の試験 3 本の名前を中身に合わせた。 |
| #11 (a) | 割り込まれた append の扱いを 4 章に書いた。 |

**作業 2：隔離の箱の境界の穴（C02）**

| 指摘 | 何をしたか |
|---|---|
| T11-F3 | 開始の前の閉じ込めの確認（`DockerSandbox._verify`）で、次のものを拒むようにした。C02 の 8 つの場合はすべて拒まれ、container は消される。<br>・承認した staging の入力以外の mount<br>・`HostConfig.Mounts`・`DeviceCgroupRules`・`DeviceRequests`・`Sysctls`・`VolumesFrom`<br>・`runc` でない runtime<br>・既定より緩めた（または報告の無い）`MaskedPaths`・`ReadonlyPaths` |
| T11-F4 | inbox の無い broker は、入力の無い program（`EMPTY_INPUT_REF`）だけを準備する。ほかの `workspace_ref` は拒む（閉じた側）。 |

**作業 3：決定の記録（文書だけ、別の commit）**

- OWNER_DECISIONS に D120-1・D120-2（オーナーの決定、2026-12-07）を足した。
- STATUS 1.1 に、C02 の MEDIUM 13 本を直す期限を書いた。

**範囲**

- **外部の契約**：IPC の形、拒否の code、`SandboxBackend` は変えていない（6 章）。
- **守るもの**：変えていない。守る class、C6-A の試作、②の判定器の 4 file。
- **変えた既存の試験と支え**：`test_d113_retry_budget.py`（名前 3）、`test_wp2_02_broker.py`（入力 2）、`sandbox_world.py`・`docker_world.py`（既定の入力を「入力なし」に）。T11-F4 の後も、届けない入力で START まで進む前提を残さないため（3.2、8 章の 8）。基準は下げていない。
- **範囲の外**：P118 の #11 (b)〜(d)、#13、#14 はそのまま（4 章）。

## 2. 作業 1：P118 の直し

### 2.1 #1 失敗した receipt の組の順番（`_enforce_due`）

| 項目 | 内容 |
|---|---|
| 再現（凍結 `68d2f72`） | P118 の `p118_n_probe.py` を、この container でそのまま走らせた。<br>・`F-k5-always2`（応えない 2 件と、10 秒後に応える 3 件）：60 tick の後も後者 3 件は止まらない。止めの試みは `[59, 58, 1, 1, 1]`。<br>・`F-k6-always3`（応えない 3 件と、応える 3 件）：試みは `[58, 58, 1, 1, 1, 1]`。<br>どちらも BAD。P118 と同じ数。 |
| 直し | 各 receipt の enforcement を試すたびに、増えていく番号を付ける（`_due_tried`）。並べ方は `_due_order` で決める：<br>1. 失敗していない receipt が先<br>2. 失敗した receipt どうしは、最後に試した番号の古い順<br>3. そのうえで緊急度の順<br>止められた（`_release`）receipt は番号を消す。 |
| D120 の後の probe | `F-k5-always2`：応える 3 件が tick 5〜6（仮想の 11.5〜14 秒）で止まる。試みは `[58, 58, 3, 2, 2]`。<br>`F-k6-always3`：tick 5 で止まる。試みは `[39, 39, 39, 2, 2, 2]`。<br>どちらも ok。 |
| 試験（`test_d120_p2_bounds.py`） | `test_p118_1_receipts_that_answer_again_are_stopped`（P118 の形 (5,2)・(6,3)・(4,2)、60 tick）：<br>・全員がいつかの tick で試される<br>・応える receipt は 20 tick 以内に止まる<br>・応えない receipt は止まらず、印（`backend_unhealthy`）が残る<br>ほかに、`test_p118_1_the_failed_take_turns_oldest_try_first`（3 件が 3 tick で一巡し、同じ順でもう一巡する）と、`test_p118_1_a_receipt_that_succeeds_leaves_the_turn`。 |
| 変異 | R01（緊急度だけで並べる。D118 の形）、R02（新しい順）、R03（番号を付けない）、R04（失敗した receipt が先）。すべて殺した。 |

番号は時刻ではなく、試した順に増える数にした（8 章の 5）。

### 2.2 #2 START の道の時間の上限

| 項目 | 内容 |
|---|---|
| 再現（凍結） | P118 の probe で、`create`・`start_created`・`pid_of` がそれぞれ 10 秒止まる場合を見た。要求は 10 秒かかり、上限は見えない（`limit seen=[None]`）。BAD 3 件。<br>実時間（`real`）で 8 秒止まると、P1 は 5.0 秒で「答えなし」になる。 |
| 直し | `_within_request(what, call, ...)` を足した。START の道の sandbox の呼び出しは、すべて要求の残りの時間の中で走る（sandbox の `time_limit`）。<br>・残りが無ければ呼ばず、`_RequestTimeSpentError` を投げて `backend_errors` に残す。<br>・要求の外（`_cap_ms()` が None）では、前のとおり呼ぶ。<br>・`create` は `_supervise` の `try` の中にあるので、受け入れの前の DEADLINE_UNAVAILABLE（走らせていない）になる。<br>・受け入れの後の `start_created`・`start`・`pid_of` は SANDBOX_FAILURE（前と同じ code）。 |
| 注釈 | 予算の注釈（`server.py` の budgets の下）を、実際の振る舞いに合わせて書き直した：<br>・sandbox の呼び出しは、START の道も含めてすべて上限の下にある。<br>・Deadline Supervisor の呼び出し（`status`・`reserve`・`register`・`confirm_start`・`started`）は `REQUEST_BUDGET_MS` の下に無い。それぞれ client の socket の timeout（5 秒）だけで縛られる（8 章の 1）。 |
| D120 の後の probe | 仮想の時計：3 件とも 3000 ms で終わる（上限 3000.0 が見える）。<br>実時間：P1 は 3.00 秒で理由（DEADLINE_UNAVAILABLE・SANDBOX_FAILURE）を受け取る。 |
| 試験 | `test_p118_2_a_start_whose_backend_call_hangs_ends_within_the_budget`：3 つの呼び出しが 10 秒止まっても、要求は 3000 ms 以下で終わり、決まった理由で拒まれる。<br>`test_p118_2_every_start_call_runs_within_what_is_left`：上限は「予算 − 経過」以下。<br>`test_p118_2_a_start_with_no_time_left_does_not_call_the_backend`：残りが無ければ `create` を呼ばない。<br>`test_p118_2_real_time_p1_receives_the_reason_within_its_timeout`：実時間で、P1 が 5 秒より前に理由を受け取る（2 件）。 |
| 変異 | S01（`create` を上限の外で呼ぶ）、S02（`pid_of`）、S03（残りが無くても呼ぶ）、S04（上限を予算の全体にする）、S05（`start_created`）。すべて殺した。 |

### 2.3 #5 C6 の段 13 への割り込み

| 項目 | 内容 |
|---|---|
| 再現（凍結） | `sys.monitoring` の LINE の事象で、行ごとに `KeyboardInterrupt` を入れた。<br>・P118 の 6 つの窓（`_use` の 2、`_dispose` の 4）：outcome が残らない（6 failed）。<br>・W-I1（launcher を閉じた後）：同じく残らない。<br>・全行の走査（`consume`・`_use`・`_dispose`）：30 の行で、outcome が無いか lock が残る。 |
| 直し | `_dispose` の本体（`DISPOSING` への移りから `_finish` まで）を一つの `try` に入れた。`finally` で outcome が無ければ `_cut_short` を呼ぶ。`_cut_short` は次のことをして、最後に割り込みを投げ直す：<br>・理由「the disposal was interrupted before its outcome」を足す<br>・disposal の権限が拒まれた時（`authority is False`）のほかは lock を返す（返せない時は理由に残す）<br>・表の許す範囲で DISPOSING → CLEANUP_INCOMPLETE → REJECTED へ移る<br>・`accepted=False`・`cleanup_confirmed=False`・`E6_C6_CLEANUP_INCOMPLETE` の outcome を残す<br>`consume` には `except BaseException` を足した。証拠を消費した後（`_consumed`）で outcome が無ければ、失敗にして `_dispose` してから投げ直す（`_use` と段 13 の間の割り込み）。`_use` の `self._result = result` は `try` の中に移した。 |
| 試験（`test_d120_c6.py`、105） | `test_p118_5_an_interruption_on_any_line_leaves_an_outcome_and_no_lock`：`consume`（その `try` の中から）、`_use`、`_dispose`、`_cut_short` の全行、91 の場合。どの行の割り込みでも次が成り立つ：<br>・outcome が残る<br>・lock が返る<br>・割り込みは外へ出る<br>・受け入れた outcome は後始末が確かめられたものだけ<br>ほかに：<br>・P118 の 6 つの窓<br>・W-I1<br>・`_cut_short` があること |
| 変異 | C01（`_cut_short` を呼ばない）、C02（`consume` が後始末をしない）、C03（`_cut_short` がいつも lock を持つ）、C04（権限が無くても返す）。すべて殺した。 |

`consume` の最初の 2 行（門の `acquire` と、その直後の `try:` の行）は走査から外した。ここでの割り込みは門を取ったまま残る。これは Python の `with lock:` と同じ窓で、段 13 の外にある（INFO、8 章の 2）。

### 2.4 生き残りの変異を殺す試験（#3・#4・#6〜#9）

各変異の形は P118 の `p118_mutate.py` と同じにした。M37 だけは D120 で行の字下げが変わったので、同じ弱め方を新しい場所に当てた。

| 指摘 | 変異 | 足した試験 | 結果 |
|---|---|---|---|
| #3 | M27（connect の前の `_arm()` を消す） | `test_d120_docker_api.py`：<br>・backlog の埋まった合成の Unix socket への `version()`（timeout 1 秒）が 1.5 秒以内に DockerError で終わる<br>・`time_limit(0.5)` の下で 1 秒以内に終わる<br>・`_connect_unix` 自身が期限で終わる | 殺した |
| #4 | M43（`_read_at` の `O_NONBLOCK` を消す） | `test_p118_4_a_fifo_at_a_journal_name_is_refused_without_waiting`：journal・`-wal`・`-journal` の名前に FIFO を置くと、confirm が 5 秒以内に拒まれる。止まった時は、FIFO を書く側で開いて試験を終わらせる。 | 殺した |
| #6 | M22（後へ回したことを `_due_failure` に入れない） | `test_p118_6_a_complete_tick_with_a_deferral_keeps_new_starts_refused`：complete な tick で後へ回しがあれば、`backend_unhealthy` に `deferred` が残る。 | 殺した |
| #7 | M37（権限が無くても lock を返す） | `test_p118_7_a_refused_disposal_authority_keeps_the_lock`（`begin_disposal` の失敗）と、その後に割り込みがある場合（`_cut_short` の道）。 | 殺した |
| #8 | M07（observe の取り分を 3/4 にする） | `test_p118_8_the_observe_takes_at_most_half_of_the_receipts_time`：observe の上限は窓の半分以下で、stop には残りの半分以上がある。 | 殺した |
| #9 | M53（`isinstance` に緩める） | `test_p118_9_m53_a_unit_state_of_a_str_subclass_is_refused`：`inactive` に等しい `str` の派生型は拒まれる。 | 殺した |
| #9 | M18（Docker 以外の失敗を記録しない） | `test_p118_9_m18_a_failure_other_than_dockers_is_recorded`：`RuntimeError` の文が `backend_errors` に残る。 | 殺した |
| #9 | M19（observe の失敗を失敗の印にしない） | `test_p118_9_m19_a_failed_observe_puts_the_receipt_after_the_others`：次の tick では、もう一方の receipt が先に止められる。 | 殺した |
| #9 | M25（`sendall` の前の `_arm()` を消す） | `test_p118_9_m25_*`（socketpair）：<br>・期限の過ぎた `sendall` は送らずに TimeoutError<br>・`sendall` は残りの時間で切れる | 殺した |

### 2.5 #10・#12 D118 の文書の数と試験の名前

- D118 の文書の 2.2 で、変えた既存の試験は 6 関数とし、名前を書いた。D120 で変えた名前は、前と後を両方書いた。
- 6 章と 8 章では、守る class の二つの数え方を書いた：
  - 定義ごと（P113・P118 の `ast_protected.py`）：A 13・B 14
  - file と名前の組（D118 の `ast_protected.py HEAD`）：11
- `test_d113_retry_budget.py` の 3 関数の名前を、中身（期限が来た receipt は、一つの try の内に止められる）に合わせた：
  - `..._is_enforced_before_the_next` → `..._is_stopped_within_one_try`
  - `..._is_enforced_in_the_same_tick` → `test_a_deadline_that_falls_due_during_the_last_retry_is_stopped_within_one_try`
  - `..._is_judged_when_its_turn_comes` → `test_a_deadline_reached_while_the_tick_works_is_stopped_within_one_try`

  中身と数は変えていない（44 passed）。

## 3. 作業 2：隔離の箱の境界の穴（C02 T11-F3・T11-F4）

### 3.1 T11-F3 開始の前の閉じ込めの確認（`DockerSandbox._verify`）

| 項目 | 内容 |
|---|---|
| 再現（凍結） | C02 の `repro_f3_verify_gaps.py` と `fake_docker.py` を変えずに、凍結の木で走らせた。出力は C02 の `repro_f3_output.txt` と 1 字も違わない。拒まれたのは `Privileged` と rw の volume だけで、次の 8 つは ACCEPTED（would start, CONTAINED）だった：<br>・`HostConfig.Mounts` による host の `/` の読み取りの bind<br>・`/var/run/docker.sock` の読み取りの bind<br>・`DeviceCgroupRules`<br>・`DeviceRequests`<br>・空にした `MaskedPaths`<br>・`Sysctls`<br>・ほかの `Runtime`<br>・`VolumesFrom` |
| 直し（`docker_backend.py`） | 調べた container は次をすべて満たさなければならない：<br>・`Mounts`（type、source、destination、rw）が、承認した staging の入力の一つだけ（`/in` に読み取り専用、source は `input_dir`）と同じ。入力が無ければ mount は無い。形の読めない答えは拒む。<br>・`HostConfig` の `Mounts`・`DeviceCgroupRules`・`DeviceRequests`・`Sysctls`・`VolumesFrom` が空。<br>・`Runtime` が `runc`（`DEFAULT_RUNTIME`）。<br>・`MaskedPaths`・`ReadonlyPaths` が、daemon の既定（moby の既定の spec）の path を全部含む。報告が無いものは拒む。<br>満たさなければ前と同じく container を消し、`the container differs from the profile: …` で拒む。 |
| D120 の後の再現 | C02 の script では、11 の場合すべてが拒まれた。ただし C02 の偽の inspect は `Runtime`・`MaskedPaths`・`ReadonlyPaths` を返さないので、対照（`control`）も拒まれた（8 章の 3）。daemon の既定を返す偽の API（`support/fake_docker_api.py`。C02 の `fake_docker.py` の形を元にした）では、対照は通り、C02 の 8 つの場合は拒まれる。 |
| 試験（`test_d120_container_check.py`、29） | 18 の異なり（C02 の 10 と、同じ規則で閉じるもの）は拒まれ、container は消される。異なりの一覧：<br>・C02 の 8 つと、C02 で前から拒まれていた 2 つ<br>・`HostConfig.Mounts` だけ、host の `/` の bind だけ<br>・`MaskedPaths`／`ReadonlyPaths` を片方ずつ空にしたもの<br>・`/proc/kcore`・`/proc/sys` を外したもの<br>・`MaskedPaths`・`Runtime` の報告が無いもの<br>・形の読めない `Mounts`（2）<br>入力の mount については：<br>・ほかの source、rw、ほかの場所、socket を足したもの、mount が無いものは拒まれる<br>・承認の無い mount は拒まれる<br>・承認した入力だけの mount と、既定より多い masked path は通る |
| 変異 | F301〜F315 の 15 件：<br>・mount を比べない／rw・source を比べない／余分な mount を通す／形の読めない答えを「なし」とする（F305）<br>・5 つの欄をそれぞれ調べない<br>・runtime の報告が無くても通す／どの runtime も通す<br>・path の報告が無くても通す／空の一覧を通す／path が一つ欠けても通す<br>F305 は最初の試験で生き残った。形の読めない `Mounts` の 2 つの場合を足して殺した（9.2）。 |

### 3.2 T11-F4 inbox の無い時の準備（`_stage_input`）

| 項目 | 内容 |
|---|---|
| 再現（凍結） | C02 の `repro_f4_no_inbox_prepares.py` を、変えずに凍結の木で走らせた。出力は C02 と同じ：inbox の無い broker（CLI の `serve` が作る形）が、届いていない bundle に `prepared=True` を返す。 |
| 直し | `_stage_input` を次の順にした：<br>1. 入力の無い program（`EMPTY_INPUT_REF`）なら True<br>2. inbox が無ければ False（入力は届けられない。閉じた側）<br>3. あとは前と同じ |
| D120 の後の再現 | C02 の script で `no inbox … prepared=False`。 |
| 試験（`test_d120_inbox.py`、6） | ・inbox が無い時、bundle と digest の `workspace_ref` は準備されない<br>・対照：inbox がある時も同じ<br>・入力の無い program は、inbox があっても無くても準備される<br>・拒まれた PREPARE の後は、sandbox に何も届かない |
| 変異 | F401（inbox が無ければ True、D120 の前の形）、F402（入力の無い program にも inbox を求める）。どちらも殺した。 |
| 変えた既存の試験 | `test_wp2_02_broker.py` の 2 関数。<br>・`test_prepare_start_status_collect_reap`：inbox の無い broker で `b.digest("workspace")` を準備できることを前提にしていた。`EMPTY_INPUT_REF` に変えた（この試験の目的は lifecycle で、入力ではない）。<br>・`test_an_unknown_profile_is_not_prepared`：拒む理由を profile だけにするため、同じく変えた。<br>どちらも基準は下げていない。凍結の木でも通る（9.1）。 |
| 変えた試験の支え | `tests/support/sandbox_world.py`・`docker_world.py` の既定の `workspace_ref` を `EMPTY_INPUT_REF` にした。<br>・前は届けない入力の digest（`b.digest("workspace")`）で、inbox の無い broker がそれを準備していた（C02 の見つけた fail-open）。<br>・この世界の program（exit0・hang など）は入力を読まない。入力を送る試験は、自分で `workspace_ref` を渡している。<br>・これが無いと、既存の 27 件が PREPARE の拒否（ABORTED_BEFORE_DISPATCH）で落ちる：`test_b1a_record_and_binding`・`test_wp2_02_sandbox_gate`・`test_d63_corrections_b`・`test_d65_corrections_b`・`test_d78_a_shared`。<br>・最初の回帰で見つけた。最初の targeted の確認（PREPARE を名で呼ぶ file）では見落とした。<br>・変えた支えで、この 2 つの世界を使う試験（293）は凍結の木でも D120 の木でも通る（`logs/frozen_worlds_uid0.txt`）。 |

## 4. #11 (a) 割り込まれた append（`e6_launcher.py` `confirm_journal_head`）

journal の head の確認の流れ：

1. 読み取りの部分（名前・tenant・一度だけの確認・unit の状態・P1 の home の journal）を一つの `try` に入れ、`except BaseException` で `head_refused` または `interrupted` の行を残す（D118）。
2. その後で `_heads[launch_id]` に印を付ける。
3. 最後に記録へ `JOURNAL_HEAD_OP` の行を `append` する。

2 と 3 の間、または `append` の中で割り込まれると、次のようになる：

- `_heads` には印が残るので、同じ launch の確認はもう一度できない（「already confirmed」で拒む）。
- 記録には行が無いので、行を読む側（`journal_head_rows`・anchor）は確認を見つけられず、拒む。
- 「割り込まれた」という行も残らない。

どちらも閉じた側に倒れるので、D120 ではコードを変えず、この文書に書くだけにした（P118 の提案どおり）。

P118 の #11 (b)〜(d)・#13・#14 は、P118 の提案（そのままでよい／必要なら）どおり変えていない。

## 5. 作業 3：決定の記録

- `docs/decisions/OWNER_DECISIONS.md` に 2 行を足した。出典として W61（`dev/plan-c-sg1` の `f383df4`）と Q03（`3117ce2`）の 0 章を読んで確かめた。
  - D120-1：E-6 は B の決めた 1 つの commit で行う。合格したら A に merge し、B は凍結。main は Phase 2 の終わりに決める。証拠の束は repository に入れない。
  - D120-2：SG-1 の前に受け入れる WP は、Sandbox の WP（02・03・04）と WP2-01 の安全の条件。WP2-05・07・08・11 の C02 の所見は、WP2-12 などの前に直す条件として持ち越す。
- `docs/STATUS.md` 1.1 に、C02 の MEDIUM 13 本の直す期限の表を書いた。
- 作業 1・2 とは別の commit（文書だけ）。B の OWNER_DECISIONS には D72・D74 の行が無いが、`cherry-pick -x` は衝突なしに入った。前後の行が違うので、この commit だけ A と B で patch-id が違う（7 章）。

## 6. 既存の試験、道具、守るもの、外部の契約

- **変えた既存の試験**：
  - `test_d113_retry_budget.py`：3 関数の名前と docstring（2.5）
  - `test_wp2_02_broker.py`：2 関数の `workspace_ref`（3.2）
  - どちらも基準は下げていない。
- **変えた試験の支え（既存）**：`sandbox_world.py`・`docker_world.py` の既定の `workspace_ref`（3.2）。`docker_world` を使う `sandbox` の印の試験は、この container に Docker が無いので走らせていない（10 章）。
- **試験の支え**：
  - `tests/support/slow_docker.py` に `create`・`start_created`・`pid_of` を足した（費用と `time_limit` の記録）。
  - `tests/support/fake_docker_api.py` を新しく足した（daemon の既定を返す偽の Docker API）。
  - `tests/support/e6_c6.py` の直しは 2.3。
- **回帰の集合**：A・B の既定の集合に次の file を足した。
  - D120 の 5 file
  - `test_wp2_02_broker.py`（変えたので）
  - `test_sr04_docker_io.py`・`test_sr04_docker_io_residual.py`（`_verify` を変えたので）
- **守るもの**：守る class と C6-A の試作は SAME（7 章）。②の判定器の 4 file は変えていない。
- **外部の契約**：P1・P2 の IPC の形、拒否の code、`SandboxBackend` の口は変えていない。振る舞いの変わったところは次の 3 つで、どれも指示された直し：
  - START の呼び出しが止まった時は、前の code（DEADLINE_UNAVAILABLE・SANDBOX_FAILURE）で 3 秒以内に答える。
  - inbox の無い broker は、入力のある PREPARE に `prepared=False` を返す。
  - 閉じ込めの確認が厳しくなった。

## 7. 回帰と静的な検査【実験】

木は A `9018dd7` と B `66b1efa`（`9018dd7` の cherry-pick。code と試験は D120 の最後の形。後の commit は文書だけ）。走らせ方は D119 と同じ（`tools/scripts/reg.sh`。印 `not privileged and not sandbox and not simulation and not e5 and not e6`、`-W error::ResourceWarning`、`-p euidplug -s`）。記録は証拠の枝の `reglogs/`。

| 集合 | A UID 1000 | A UID 0 | B UID 1000 | B UID 0 |
|---|---|---|---|---|
| 回帰の集合（set。D120 の 5 file、`test_wp2_02_broker.py`、`test_sr04_docker_io*.py` 2 を足した） | 2754 passed、4 deselected | 2754 passed、4 deselected | 3053 passed、4 deselected | 3053 passed、4 deselected |
| C6-A の試作（c6a） | 1082 passed | 1082 passed | 1082 passed | 1082 passed |
| 判定器の集合（judge） | 1087 passed、3 deselected | 1087 passed、3 deselected | 1712 passed、3 deselected | 1712 passed、3 deselected |
| D80 の集合（d80） | — | — | 2 passed、34 deselected | 2 passed、34 deselected |
| bp | 6 passed | 6 passed | 6 passed | 6 passed |
| 全部（`tests/`） | 17 failed、6403 passed、141 deselected | 14 failed、6406 passed、141 deselected | 17 failed、7035 passed、141 deselected | 14 failed、7038 passed、141 deselected |

- **全部の失敗**：どれも `tests/unit/test_secret_scan.py` だけ（UID 1000 で 17、UID 0 で 14）。D112〜D119 と同じ、走らせ方の問題（`-s` の下の `euidplug` の行が試験の捕まえた stdout に混ざる。UID 1000 では木の持ち主が違う）。同じ file を素で走らせると A・B とも UID 0 で 59 passed（`reglogs/secretscan_plain_wt-{a,b}_uid0.txt`）。`euidplug` なしの UID 0 の全体の確認では、A 6420 passed・B 7052 passed で失敗 0（`logs/whole_check_{A,B}.txt`）。
- **数の照合**：A の全部の合計 6420 は Q03 の数（`c15d399` の既定の集合 6257）に D120 の新しい試験 163 を足した数。B の 7052 は D119 の 6889 に 163 を足した数。どちらも一致する。
- **set の deselected 4**：足した `test_sr04_docker_io*.py` の中の `sandbox` の印の試験（Docker が要る）。
- **最初の回帰の中止**：最初の回帰（`0585942` の木）は、A の set と judge で FC-08 の 3 件が落ちたので止めた。原因は試験の世界の既定の入力（3.2）。直した後に全部をやり直した（記録は `reglogs_aborted/`）。
- **静的な検査**（`scripts/static.sh`。凍結の木は A `68d2f72`・B `1f80e3a`）：

| 検査 | A | B |
|---|---|---|
| ruff check | All checks passed | All checks passed |
| ruff format | 409 files already formatted | 467 files already formatted |
| mypy | 409 source files、問題なし | 467 source files、問題なし |
| lint-imports | 10 kept、0 broken | 10 kept、0 broken |
| 守るもの（`ast_protected.py HEAD`、file と名前の組） | 11 SAME | 11 SAME |
| 守るもの（P118 の `ast_protected.py`、定義ごと、凍結の木と比べて） | 13 SAME | 14 SAME |
| 判定器の 4 file と C6-A の試作の差分（凍結の木に対して） | 空 | 空 |

- **commit と patch-id**（`git patch-id --stable`）：

| 内容 | A | B（`cherry-pick -x`） | patch-id |
|---|---|---|---|
| code と試験（作業 1・2） | `de34171` | `a566eb5` | 同じ `369d5af2…` |
| 決定の記録（作業 3、文書だけ） | `c149fa9` | `7bd31ea` | 違う（A `3de257cb…`・B `49011b30…`。B の OWNER_DECISIONS・STATUS の前後の行が違う。衝突は無かった） |
| 形の読めない `Mounts` の試験 | `0585942` | `2f5c4f5` | 同じ `e902c286…` |
| D120 の文書と D118 の文書の数 | `8ca68b0` | `a7e339b` | 同じ `f418f953…` |
| STATUS | `3794144` | `4601f4c`（B の STATUS。別に書いた） | — |
| 試験の世界の既定の入力 | `9018dd7` | `66b1efa` | 同じ `4f9577b5…` |

- **CI**：push の後に `check_ci.sh` で A・B の head の workflow run と check を数える（結果は報告と証拠の枝 `logs/check_ci_*.txt`）。

## 8. 判断を仰ぐ点

1. **START の道の DS の呼び出し**：`status`・`reserve`・`register`・`confirm_start`・`started` は `REQUEST_BUDGET_MS` の下に無い。それぞれ client の socket の timeout（5 秒）だけで縛られる。DS が止まると、P1 は「答えなし」になりうる。これも予算の下に置くか（client の timeout を残りの時間にする）、注釈のとおり残すか。
2. **`consume` の門の窓（INFO）**：門の `acquire` と、その直後の `try:` の行での割り込みは、門を取ったまま残る。Python の `with lock:` と同じ窓で、段 13 の外にある。走査から外した。
3. **runtime と path の一覧（T11-F3）**：
   - 決め方：`Runtime` は `runc` だけを通す。`MaskedPaths`・`ReadonlyPaths` は、報告が無いと拒む。
   - 未確認：実の Docker の inspect がこれらを返すか（この container に daemon は無い）。返さない daemon では、どの START も拒まれる（閉じた側）。
   - 例：C02 の偽の inspect は返さないので、対照も拒まれた。
   - 既定の runtime が `crun` などの daemon も拒まれる。
   - E-6 の VM で `docker inspect` を一度見て、一覧と runtime を決めたい。
4. **CLI の `serve` と inbox**：CLI には inbox の option が無い。D120 の後、CLI の broker は入力の無い program だけを準備する。option を足すかは、外部の口（CLI）を変えるので決めていない。
5. **#1 の「時刻」**：最後に試した「時刻」ではなく、試すたびに増える番号にした。並び方は同じで、仮想の時計が戻っても崩れない。
6. **`_cut_short` と権限**：disposal の権限が拒まれた後の割り込みでは、lock を持ったままにした（C6-A の設計どおり。M37 の試験と同じ）。
7. **bind の source の比べ方**：`str(input_dir)` と、inspect の `Source` を字のまま比べる。staging の path に symlink がある時に、daemon が解決した path を返すかは未確認（返すなら拒まれる：閉じた側）。
8. **試験の世界の既定の入力（3.2）**：二つの試験の世界の既定を、入力の無い program にした。既存の 27 件の試験の前提（届けない入力で START まで進む）は、T11-F4 の穴そのものだったため。入力を届ける形（inbox を作って bundle を置く）に変える案もあるが、試験の目的（gate・lifecycle）とは関係しないので採らなかった。
9. **`Mounts` の名前の重なり（INFO）**：`HostConfig.Mounts` による bind では、理由が `Mounts,Mounts` と二度出る（inspect の `Mounts` と `HostConfig.Mounts`）。拒む振る舞いは正しい。名前を分けるかは決めていない。

## 9. 結果【実験】

### 9.1 凍結の木での新しい試験（赤）

新しい試験の 5 file と、変えた試験の支え（`slow_docker.py`・`fake_docker_api.py`）、変えた既存の試験の 2 file を、凍結 `68d2f72` の写しに入れて走らせた（`red/red.sh`、記録は `logs/red_uid{1000,0}.txt`）。`e6_c6.py` の直しは入れていない。

| file | 凍結の木（UID 1000 と UID 0 で同じ） |
|---|---|
| `test_d120_p2_bounds.py`（18） | 13 failed（#1 の 4、#2 の 9）。5 passed（M22・M07・M18・M19 を殺す試験と、#1 の「成功した receipt は組から出る」。凍結のコードもそうなっている） |
| `test_d120_c6.py`（凍結では 78） | 39 failed：<br>・全行の走査 30（`_dispose` 20・`_use` 6・`consume` 4）<br>・P118 の窓 6<br>・W-I1 1<br>・`_cut_short` の有無 1<br>・権限の拒否の後の割り込み 1<br>39 passed（M37・M43・M53 の試験を含む） |
| `test_d120_container_check.py`（最終 29、最初の赤の時は 27） | 最終の file で 23 failed（C02 の 8 と、後から足した形の読めない `Mounts` の 2 を含む。`logs/red_container_check_final_uid{1000,0}.txt`）。6 passed（対照、既定より多い masked path、承認した入力だけの mount、前から拒んでいた `Privileged`・rw の volume・rw の入力） |
| `test_d120_inbox.py`（6） | 3 failed。3 passed |
| `test_d120_docker_api.py`（5） | 5 passed（M27・M25 を殺す試験。凍結のコードは正しい） |
| `test_d113_retry_budget.py`（44）・`test_wp2_02_broker.py`（33） | すべて passed（名前と入力の変更だけ） |
| 合計（最初の赤の走り） | 76 failed、135 passed |

- `test_d120_c6.py` の数が凍結で違うのは、凍結の木に `_cut_short` が無く、その行の場合（18）が作られないため。
- 後から足した形の読めない `Mounts` の 2 つの場合は、凍結の木で `AttributeError` で終わる（拒みの文ではない）。

### 9.2 変異の試験

各変異は木の写しに一つずつ当てた（`mut/mutate.py`、`mut/muts_d120.py`）。最終の木（`0585942`、code は今の head と同じ）で、UID 0 と UID 1000 の両方で走らせた（`mut_logs/mut_final_uid{0,1000}.log`）。最初の走り（`mut_logs/first/`）では F305 が両 UID で生き残り、試験を足した（3.1）。

| 組 | 数 | UID 0 | UID 1000 |
|---|---|---|---|
| P118 の生き残り（M07・M18・M19・M22・M25・M27・M37・M43・M53） | 9 | 9 殺した | 9 殺した |
| D120 の直し（R01〜R04・S01〜S05・F401・F402・F301〜F315・C01〜C04） | 30 | 30 殺した | 30 殺した |

- 当てられない変異（pattern の数が 1 でない）は 0。生き残りは 0。各 UID の記録の `KILLED` の数（39）が仕様の件数（`len(MUTS)` 39）と一致することを数えて確かめた。

### 9.3 P118・C02 の probe（凍結と D120）

| probe | 凍結 `68d2f72` | D120 |
|---|---|---|
| `p118_n_probe.py`（仮想の時計） | BAD 5：START の 3 つ、`F-k5-always2`・`F-k6-always3` | BAD 0 |
| `p118_n_probe.py real` | START の 2 つで P1 は 5.0 秒で「答えなし」 | 3.00 秒で理由を受け取る |
| C02 `repro_f3_verify_gaps.py` | C02 と同じ出力（8 つが ACCEPTED） | 11 すべて拒む（対照も。3.1） |
| C02 `repro_f4_no_inbox_prepares.py` | C02 と同じ出力（`prepared=True`） | `prepared=False` |

## 10. 未確認の項目

- 実の Docker の inspect の `HostConfig.Runtime`・`MaskedPaths`・`ReadonlyPaths`・`Mounts[].Source` の値（8 章の 3・7）。この container には daemon が無い。
- 実の DS が START の間に止まった時の P1 の振る舞い（8 章の 1）。fake の supervisor だけで見た。
- 負荷の高い host での実時間の試験の余裕。`test_p118_2_real_time_*` は、3 秒の予算に 0.5 秒の余裕を見ている。
- C02 の T11 のほかの所見（F1・F2・F5）は、この指示の範囲の外で、見ていない。
