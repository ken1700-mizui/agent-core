# D118 P115 と Q02 の直し（P2 の時間の上限、C6 の後始末、起動器の確定）

> 文書の状態：**DRAFT**（2026-12-07）。仮の値（`DUE_BUDGET_MS` など）はオーナーの判断を仰ぐ点（10 章）。10 章の判断を仰ぐ点 1〜6 は、D119 の指示で決まった（10.1、すべて案どおり）。D120 で 2.2・6 章・8 章の数を P118 の指摘（#10・#12）どおりに直した。

## 1. 要約

- **出どころ**：`claude/p115-evidence`（`28c4058`）の `reviews/p115/REPORT.md` と scripts（`d113_delay.py` ほか）、`claude/q02-evidence`（`e7d2f52`）の `reviews/q02/` の報告と scripts。
- **凍結の木**：A `impl/phase-2-evaluation` の `369f182`、B `dev/weekend-e6-development` の `daac738`（D117 の後）。先に凍結の木で失敗を再現し、直し、試験を足し、変異の試験をした。
- **作業 1（P2 の時間の上限、P115-N1〜N3）**：期限の強制を予算（`DUE_BUDGET_MS` 3 s、受領ごと `DUE_TRY_MS` 1 s）の中に入れた。要求の経路の全体を `REQUEST_BUDGET_MS`（3 s、P1 の client の 5 s より短い）で区切った。裏の watchdog の tick は `TICK_BUDGET_MS`（1.5 s）。`docker_api` の `time_limit` を呼び出し全体の締め切りにした。
- **作業 2（C6 の後始末、P115-C1〜C3・I1）**：成功の道でも lease の終わりを段 13 の中に入れた。後始末の各段の失敗（claim の解放、Budget の放棄、close、例外、中断）は問題として記録し、`CLEANUP_INCOMPLETE` の Outcome にした。claim の解放は status の `RELEASED` で確かめる。P115 の自作の変異のうち試験の抜けの 15 件を殺す試験を足した。launcher を閉じた後の consume の拒否も後始末する。
- **作業 3（起動器の確定、Q02-F1〜F8）**：
  - Permit の欄は一度だけ読んで写しを作る。launch は `launched` の行を書けてから登録する。C6 の段 4 は `launched` の行も求める。
  - `TrustedLauncher.record` は読み取りだけの窓にし、行は私的な token なしでは書けない。
  - `confirm_journal_head` は、P1・P2 が止まったことを確かめて行に書く。path は権威の配置から取り、O_NOFOLLOW で開く。
  - Q02 の生き残りの変異と、試されていない所を殺す試験を足した。CLI の試験の `_until` は生の bytes を読む。
  - Q02 の (c)・(d) は E-6 の範囲の外とした（D116 の文書 4.1、STATUS の追跡の行）。
- **追記（期待の head の確定の条件、P115 の項目 6）**：head は権威が WAL の無い自分の像から計算する。確定の行は `launch_id`・journal の識別（名前、像の SHA-256 と大きさ）・tenant・epoch・seq・head の hash を、head 用の鍵（HKDF の 4 つ目の用途）で MAC する。1 つの launch に確定の行は 1 つだけ。head を計算した像を起動器が保存し、C6 はその像を照合する。保証の範囲は D116 の文書 4.2（4.4）。
- **外部の契約**：変えていない（7 章）。守るクラスと C6-A の試作も変えていない（6 章）。

## 2. 作業 1：P2 の時間の上限（P115-N1〜N3）

### 2.1 再現・訂正・試験・変異の表

| 指摘 | 再現（凍結の A、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| N1 期限の強制が予算の外 | `d113_delay.py`：5 つ詰まる（期限切れ、grace 60 s）で tick 431 s・victim 350 s、STATUS で 1294 s（2.3） | `_enforce_due` を `_due_left_ms()`（tick／要求ごとの `DUE_BUDGET_MS`）の中に入れた。受領ごとの各呼び出しは `time_limit`（`DUE_TRY_MS` と残りの短い方）の下で行う。observe は受領の時間の半分まで。予算を使い切ったら強制せず「deferred to the next tick」を記録し、START を拒否する。同じ tick／要求で試した受領は飛ばす。stop の grace は最初の stop の要求から数え続ける。前の tick で届かなかった受領は次の tick の最初に強制する | `test_d118_p2_time_bounds.py` の `test_n1_*`（期限の切れた受領が 2・3・5 つで各々が待つ場合を含む）、`test_d118_q02_tick.py`。凍結の木で赤 | N1a〜N1n（2.4） |
| N3 要求の経路に上限がない | 同上（C6〜C8 の要求 26〜1294 s） | `handle` の `_tick`＋`_answering` の全体を `REQUEST_BUDGET_MS`（3 s）で区切った。要求の前の tick は `REQUEST_TICK_MS`（1 s）で打ち切り、残りは裏の watchdog の tick（1 s ごと）に回す。watchdog の tick も lock を持つ間を `TICK_BUDGET_MS`（1.5 s）まで。届かなかった受領は失敗にしない。届いた受領の失敗は残す | `test_n3_*`。そのうち実時間の試験 2 本で、P1 が `SANDBOX_FAILURE` を 5 s の内に受け取ることを示した（watchdog が並んで tick しても同じ） | N3a〜N3i |
| N2 `time_limit` が socket の操作ごと | `d113_dribble`：1 byte ずつ答える daemon で `time_limit(1.0)` の呼び出しが 28.42 s、本体で 7.61 s | `_DeadlineSocket`：呼び出し全体の締め切りを持ち、送受信（`recv`・`recv_into`・`send`・`sendall`）の前ごとに残りを測り直す。0 以下なら `TimeoutError`。Docker 自身の timeout も同じ締め切り | `test_d118_docker_deadline.py`（socket の対で daemon の代わり）。凍結の木で赤 | N2a〜N2d |

### 2.2 既存の試験の変更（D113 の試験）

`tests/unit/test_d113_retry_budget.py` の 6 関数を新しい上限に合わせた（D120 で訂正：前は「3 本」と書いていた。P118 #10）。基準は下げていない。

- 変えた 6 関数：`test_the_retries_of_one_request_operation_end_within_the_budget`（要求の操作）、`test_a_retry_never_starts_once_the_budget_is_spent`（予算の後のやり直し）、期限が他の操作のやり直しの間に来る 3 関数（D120 で名前を中身に合わせた：`test_a_deadline_reached_during_another_executions_retries_is_stopped_within_one_try`・`test_a_deadline_that_falls_due_during_the_last_retry_is_stopped_within_one_try`・`test_a_deadline_reached_while_the_tick_works_is_stopped_within_one_try`。前の名前は `..._is_enforced_before_the_next`・`..._is_enforced_in_the_same_tick`・`..._is_judged_when_its_turn_comes`）、`test_the_other_executions_are_tried_once_before_a_retry_not_retried`（一続きの 1 回の訪問、上限は DUE_TRY 以下）。

- 要求の操作の試験は、「最初の試みは Docker 自身の timeout」を「最初の試みも要求の残りの中（`limit <= 3000`）」に変え、要求の全体を `REQUEST_BUDGET_MS` 以下にした（前より厳しい）。
- 予算を使い切った後のやり直しの試験は、watchdog の tick で示す形にした。要求の経路では最初の試みも上限の下にあり、予算の外の最初の試みはもう起きない。
- 期限が他の操作のやり直しの間に来る試験は、tick の時間で届かない場合に次の tick の最初で止まることを許した。遅れの上限（1 試み＝1000 ms）は同じ。

### 2.3 `d113_delay.py` の新しい木での表【実験】

仮想の秒（偽の時計。Docker の呼び出しは Docker 自身の timeout まで掛かる）。凍結の A（`369f182`）と D118 の木。`d118_delay.py` は、victim が止まるまで tick を 1 s ごとに続ける版。

| 場合 | 凍結：最初の tick／要求 | 凍結：victim | D118：最初の tick／要求 | D118：victim |
|---|---|---|---|---|
| C1 1 つ詰まる（期限内） | 13 s | 0 s | 1.5 s（表示 2 s） | 0 s |
| C2 1 つ詰まる（期限切れ、grace 0） | 31 s | 10 s | 1 s | 1 s |
| C3 1 つ詰まる（期限切れ、grace 60 s） | 91 s | 10 s | 1 s | 1 s |
| C4 5 つ詰まる（期限内） | 65 s | 0 s | 1.5 s | 0 s |
| C5 5 つ詰まる（期限切れ、grace 60 s） | 431 s | 350 s | 1.5 s | 6 s（tick 3） |
| C6 STATUS、1 つ詰まる | 26 s | 0 s | 3 s | 0 s |
| C7 STATUS、5 つ詰まる（期限切れ） | 1294 s | 350 s | 3 s | 9 s（tick 4） |
| C8 STATUS、3 つ詰まる | 52 s | 0 s | 3 s | 0 s |

1 byte ずつ答える daemon（`d113_dribble`、0.4 s／byte）では、凍結の木の `time_limit(1.0)` が 28.42 s（頭）・7.61 s（本体）、`time_limit(3.0)` が 15.61 s だった。D118 の木ではそれぞれ 1.00 s・1.00 s・3.00 s で打ち切った。上限なし（Docker の timeout 10 s）は 15.61 s から 10.00 s になった。

### 2.4 変異の試験【実験】

`muts_n.py` の 27 件（N1a〜N1n の 14、N3a〜N3i の 9、N2a〜N2d の 4）。最初の UID 0 の回では N1b・N1c・N1d・N1f・N1l・N1m・N3f・N3g が生き残った。それぞれを殺す試験を足した：
- 1 tick に予算の分だけ試す
- 要求の中の延期は START の拒否を残す
- 読めない期限は期限切れ
- tick の途中で期限の来る受領
- 要求の tick が届かなかった受領は失敗でない
- 不完全な要求の tick は前の失敗を残す

次の回で N1n と N2b が生き残った。observe に失敗した期限切れの受領を tick の最初で強制する試験と、使い切った締め切りは用意のできた受信も拒否する試験を足した。最終の結果は 11 章（27／27、両 UID）。

## 3. 作業 2：C6 の後始末（P115-C1〜C3・I1）

### 3.1 再現・訂正・試験・変異の表

| 指摘 | 再現（凍結の A、両 UID） | 訂正 | 試験 |
|---|---|---|---|
| C1 成功の道の lease の終わりが段 13 の外 | 閉じない snapshot を残すと、成功の道で lease の終わりの失敗が生の例外で外に出て、後始末の段が走らなかった。lease の終わりの例外（`RuntimeError`）・中断（`KeyboardInterrupt`）も同じ | `_dispose` の最初の段を「lease の終わり」にした。成功の道も `_dispose` を通る。その失敗は問題の一覧に足す。例外と中断は、ほかの出口と同じく全部の段を試してから外に出す（中断はその後で raise） | `test_d118_c1_*`（close の失敗、例外、中断） |
| C2 claim の解放・Budget の放棄の失敗が問題にならない | 解放・放棄が raise しても Outcome は `CLEANUP_INCOMPLETE` にならなかった。解放の後の status を確かめていなかった | 各段を `step()` で包み、失敗を問題として記録して `E6_C6_CLEANUP_INCOMPLETE` の Outcome を返す。claim の解放の後に `registry.status` が `RELEASED` であることを確かめる。Budget の放棄に失敗しても、承認・lock・claim の段を試す | `test_d118_c2_*`（4 本） |
| C3 試験の抜け（P115 の自作の変異 15 件） | P115 の `d115_mutations_mine.py` の Z01・Z03'・Z04〜Z07・Z09'・Z12〜Z14・Z16・Z20・Z22〜Z24 が生き残っていた | 試験だけを足した（`test_d115_c6_minimal.py` の D118 C3 の節） | z01・z03・z04・z05_z06・z07・z12・z13・z14・z16・z20・z22・z23_z24 |
| I1 launcher を閉じた後の consume の拒否が後始末しない | 閉じた launcher の anchor で consume を拒否した後、lock・claim・承認が残った | consume の拒否（anchor が生きていない）でも `_dispose` を通す。段 4 の `_check_evidence` の中の anchor の重複の確かめは外した（consume が gate の下で直前に確かめる） | `test_d118_i1_*`（2 本） |

凍結の木の赤：7 本が失敗（両 UID、`logs/red_frozenA_c6_uid{0,1000}.txt`）。

### 3.2 変異の試験【実験】

`muts_c3.py`：P115 の 13 件と Z03'（同じ journal の確定の head が二つ）・Z09'（I1 の確かめを外す）の 15 件。両 UID で 15／15 を殺した（11 章）。Z09 の元の形は、consume が `_check_evidence` の前に anchor を確かめるので等価の変異だった。I1 の確かめを外す Z09' に定義し直した。

## 4. 作業 3：起動器の確定（Q02）

### 4.1 再現・訂正・試験・変異の表

| 指摘 | 再現（凍結の A） | 訂正 | 試験 |
|---|---|---|---|
| F1 Permit の欄の読み直し・`launched` の行のない launch | `q02_f1.py`：inventory の読みの最中に欄を入れ替えると、`launched` の行を書けずに launch が登録されたまま残った（`swap:mac-unrecorded-launch`、`launched_row_for_launch-1: false`、C6 まで通った `unrecorded-launch-through-c6`） | `_exact_copy` は全部の欄を inventory の読みの前に一度だけ読み、写しはその値から作る。`launched` の行の書き込みに失敗したら refused を記録して `LaunchRefusedError`（launch id は使用済み）。登録は行の後。`journal_head_rows` はその launch の `launched` の行（collector の session と鍵の digest が一致）を一つ求める | f1 の入れ替え・登録の順・段 4（幽霊の launch、別の session、別の鍵） |
| F2 公開の `record.append` で確定の行を偽造できる | `q02_w3.py` の `forged-row-public-append` が `ACCEPTED` | `OperationRecord.append(token, op, …)` は私的な `_MINT` でなければ `RecordError`。`TrustedLauncher.record` は `RecordView`（session・sealed・export だけ）。`journal_head_rows` は、権威が自分で確定した `(launch_id, journal)`（`_heads`）の行だけを渡す | f2 の読み取りだけ・確定していない行の拒否 |
| F3・F6 止まる前の確定・symlink | `confirm-while-p1-open` と `confirm-path-symlink` が確定できた（その後の C6 は不一致で拒否） | `path` の引数を外した。P1・P2 の unit の状態（`run_units`）が `inactive` か `failed` であることを確かめ、`p1_state`・`p2_state` を行に書く。probe なし・失敗・止まっていない状態は「stopped」を含む理由で拒否する。journal は `<p1_root>/<launch id>/<journal>` から、各段を `O_NOFOLLOW` で開く。WAL も同じ形で読み、hot rollback journal は拒否する。私的な directory に写してから `VACUUM INTO` と C5 の検査 | f3（引数・行の状態）、f3_f6（6 つの unit の状態、symlink 3 か所）、hot rollback journal |
| F4・F5 生き残りの変異・試されていない所 | Q02 の変異 K01・K02・K03・K06・K07・L04〜L07・L10・L11・L15〜L17・W04・W06・W08 が生き残った | 試験だけを足した | `test_d118_q02_tick.py`（K01・K03・K06・K07）、`test_d116_launcher_q01.py` の D118 の節（L・W）。K02 は N1l の試験が殺す |
| F8 `_until` の時間切れ（負荷の下） | 一度の write で 2 行が届くと、2 行目が text の buffer に残り、select が待ち続けた（凍結の helper で赤、`logs/red_frozenA_f8_uid0.txt`） | `os.read` で生の bytes を読み、自分で行に分ける。poll で待つ（B の D116 F9 と同じ） | `test_d118_f8_*`（2 本）。負荷の下（4 CPU に 8 つの busy loop）で 3 回とも 9 passed |

### 4.2 変異の試験【実験】

- Q02 の 17 件（K02・K03 は D118 で場所が変わったので同じ弱め方を新しい場所に当てた K02'・K03'）：両 UID で 17／17 を殺した。
- 新しい確定の code の自作の変異 19 件（F1a〜F1f、F2a〜F2c、F3a〜F3j）：最初の UID 0 の回で F1e（鍵の digest を比べない）と F3j（hot rollback journal を許す）が生き残った。試験を足して両方を殺した。最終の木で両 UID 19／19。
- 追記の変異 13 件（H）：両 UID で 13／13（11 章）。

### 4.3 範囲の外（Q02 の (c)・(d)）

D116 の文書 4.1 に書いた。E-6 の攻撃者は sandbox の中の作業で、P1 は試される側の Agent Core 自身だからである。Phase 4 の前に見直す（STATUS の追跡の行）。

### 4.4 追記：期待の head の確定の条件（P115 の項目 6）

先に失敗で再現する試験を書き、`232e2db`（作業 3 の後、追記の前）で 26 本の失敗を確かめた（`logs/red_addendum_232e2db_uid0.txt`。通った 2 本は、引数の形の試験〈作業 3 で既に満たす〉と z04 の書き直し）。直しは `54f127f`。

| 条件 | 訂正 | 試験（`test_d116_launcher_q01.py` の h1〜h4、`test_d115_c6_minimal.py` の h3・h4） | 変異（`muts_h.py`） |
|---|---|---|---|
| H1 head は権威が WAL の無い snapshot から自分で計算する | `_checkpointed_image`（写した journal と WAL を私的な場所で `VACUUM INTO`）の像から head・epoch を計算する（C5 が WAL の形の像を拒む）。`confirm_journal_head` は `launch`・`journal`・`tenant` だけを受ける | P1 が WAL に最後の commit を残したまま止まった場合、確定の head は P1 の journal の head と同じで、保存した像は WAL の無い形。WAL の形の像（header 2/2）からは head を作らない。seq・head の値を渡すと `TypeError` | H1a（P1 の main file から計算）・H1b（WAL を写さない）・H1c（epoch を像から取らない） |
| H2 確定の行を MAC で束ねる。鍵の domain を分ける | 行に `image_sha256`・`image_bytes`・`owner_epoch`・`head_mac` を足した。`head_mac` = HMAC-SHA256（head の鍵、`agent-core/e6-journal-head/v1\n` ＋ `HEAD_FIELDS` の正準の JSON）。head の鍵は `_INFO_HEAD`（`agent-core/e6/journal-head-key/v1`）で導く。`journal_head_rows` が確かめる | 4 つの鍵が全部違う。行の欄と MAC の作り方が仕様どおり。各欄（journal・像の digest と大きさ・tenant・epoch・seq・head）を 1 つ変えた行、MAC の無い行、record の鍵の MAC の行を拒否する | H2a（MAC を確かめない）・H2b（MAC の無い行を通す）・H2c（head の鍵を record の domain で導く）・H2d（seq を束ねない）・H2e（domain の文字列を外す） |
| H3 1 つの launch に確定の行は 1 つだけ | `confirm_journal_head` は、その launch の確定が既にあれば、どの journal でも拒む。`journal_head_rows` は行が 0 か 2 以上なら拒む。C6 の段 4 も確定の head が 1 つでなければ拒む | 2 度目の確定（別の journal）の拒否、行の無い launch・行が 2 つの launch の拒否、C6 の段 4（行なし、journal を 2 つ持つ layout） | H3a（2 度目の確定を許す）・H3b（最後の行を取る）・H3c（C6 が複数の head を取る） |
| H4 head を計算した像を保存し、C6 はその像を照合する | 起動器は像そのものを `_heads` に保持する。`journal_head_image(anchor, launch)` は行の digest と大きさで確かめて返す（P1 の file を読み直さない）。C6 の段 4 で像を受け取り、段 8 で証拠の journal の bytes が像と同じであることを求め、C5 をその像に当てる | 確定の後に P1 の file を変えても像は同じ。保存した像が行と違えば拒否。page の大きさだけ違う（head は同じ）像を証拠にすると C6 が拒否。fixture の証拠の像は権威の像と同じ bytes | H4a（C6 が像と比べない）・H4b（像を行と照らさない） |

**既存の試験の変更**（基準は下げていない）：
- `test_w3_the_rows_of_another_launch_are_not_this_launchs`：確定の無い launch の行は、前は空の組だった。今は「行が 1 つでない」として拒否する（追記の「無いなら拒否する」）。
- `test_d118_c3_z04_*`：起動器が 2 度目の確定を拒むので、別の journal の余分な行は段 4 に直接渡す形にした（同じ拒否の理由を確かめる）。
- `muts_f.py` の F2b・F3i：code の場所が変わったので、同じ弱め方を新しい場所に当てた。

**等価として数えない変異**：C5 を証拠の bytes に当てる変異は、段 8 が先に証拠と像の一致を求めるので等価（数えていない）。

## 5. 道具（証拠の枝に保存）

- `mut/mutate.py`、`mut/muts_{n,c3,q02,f,h}.py`：一つずつ当てて、名前の試験を走らせる。
- `red/red.sh`：新しい試験を凍結の木に写して走らせる。
- `logs/`：赤の記録、`d113_delay`・`d118_delay`・`dribble` の出力、F8 の負荷の記録。
- `q02out/`：`q02_f1.py`・`q02_w3.py` の凍結の木と D118 の木での出力。

## 6. 守るもの

- 守るクラスと C6-A の試作：すべて SAME。数え方は二つある（D120 で訂正、P118 #12）。P113・P118 の `ast_protected.py`（すべての `.py` の、守る名前の定義を一つずつ）では A 13・B 14。D118 の `ast_protected.py HEAD`（4 つの file の、file と名前の組）では 11。前はこの文書に 11 とだけ書いていた。
- ② の判定器の 4 ファイル（`tests/support/e6_cases.py`・`e6_evidence.py`・`e6_harness.py`・`e6_spec_fixture.py`）は変えていない。

## 7. 外部の契約

- P1 と P2 の IPC の形、拒否の code、`SandboxBackend` の口は変えていない。`time_limit` は D113 で足した口のまま。
- 起動器の口は試験の支え（`tests/support/`）の中の試作で、外部の契約ではない。`confirm_journal_head` の `path` を外し、`open` に `p1_root`・`run_units` を足し、`record` を読み取りだけにした。B の `test_d114_b_launcher_formal.py` は `record.export` だけを使うので変更は要らない。
- 追記で、`p1_journal_head` の行に欄を足し（`image_sha256`・`image_bytes`・`owner_epoch`・`head_mac`）、`DerivedKeys` に `head` を足し、`journal_head_image` を足した。C6 の `Layout` の型は変えていないが、journal を 2 つ持つ layout は段 4 で拒否されるようになった（10 章の 5）。

## 8. 回帰と静的な検査【実験】

最終の木（A `54f127f`、B `68f1066`）で、両 UID（1000 と 0）。記録は証拠の `reglogs/`。

| 集合 | A UID 1000 | A UID 0 | B UID 1000 | B UID 0 |
|---|---|---|---|---|
| 既定の試験の集合 | 2539 passed | 2539 passed | 2769 passed | 2769 passed |
| C6-A の全試験（`tests/prototypes/c6_foundation`） | 1082 passed | 1082 passed | 1082 passed | 1082 passed |
| E-6 の判定器の試験 | 1087 passed（3 deselected） | 1087 passed（3 deselected） | 1643 passed（3 deselected） | 1643 passed（3 deselected） |
| broker の process（`test_wp2_02_broker_process.py`） | 6 passed | 6 passed | 6 passed | 6 passed |
| D80 の 2 件（B だけ） | — | — | 2 passed | 2 passed |
| B の `tests/` の全体 | — | — | 6803 passed、17 failed | 6806 passed、14 failed |

- B の全体の失敗は全部 `tests/unit/test_secret_scan.py` で、D112〜D117 と同じ環境の原因による。
  - runner の plugin（`-s` と各試験の EUID の表示）が、試験の捕らえる標準出力に行を足す（14 件、両 UID）。
  - UID 1000 では、ほかに git の dubious ownership で `test_this_repository_has_no_findings` の 3 件が失敗する。
  - plugin と `-s` を外した素の実行（UID 0）では、A・B とも **59 passed**（`reglogs/secretscan_plain_wt-{a,b}_uid0.txt`）。
- 静的な検査（`reglogs/static_{a,b}.txt`）：
  - ruff check：A・B とも通った。
  - ruff format：A 403 files、B 457 files、直すところ無し。
  - mypy：A 403 files、B 457 files、問題無し。
  - import-linter：A・B とも 10 kept、0 broken。
  - `ast_protected.py HEAD`：A・B とも 11 SAME（file と名前の組で数える。定義ごとに数えると A 13・B 14、すべて SAME。D120 で書き足した）。
  - ② の判定器の 4 ファイルと C6-A の試作：凍結の木（A `369f182`、B `daac738`）からの差分なし。

## 9. 未確認の項目

- 実の Docker daemon が切断の後にどう振る舞うか（呼び出しを打ち切った後の接続の再利用、stop の要求が届いたか）。試験は socket の対（daemon の代わり）だけ。
- `run_units` の probe と `p1_root` の配置は、systemd の unit の状態（`ActiveState`）と P1 の home の合成の代わり。実の unit の名と配置は E-6 の環境で決める。
- 実時間の上限（P1 の 5 s の内）は、この container の負荷で測った。実の host の負荷では測っていない。
- P115 の `d115_probe.py`（D1〜D9）は、D116 の後の fixture の形と合わないので再実行していない（11.2）。

## 10. 判断を仰ぐ点

1. **仮の値**：`DUE_BUDGET_MS` 3000、`DUE_TRY_MS` 1000、`REQUEST_BUDGET_MS` 3000、`REQUEST_TICK_MS` 1000、`TICK_BUDGET_MS` 1500。OD-87-10 の仮の値と同じ扱いでよいか。
2. **victim の遅れ**：詰まった期限切れの受領が多いと、victim の停止は数に比例して遅れる（C5 で 6 s、C7 で 9 s）。上限は（詰まった受領の数＋1）×（`TICK_BUDGET_MS`＋周期 1 s）程度。E-6 でこれを許すか（T07-F2 の残りと同じく Phase 4 の前に縮めるか）。
3. **延期は失敗**：予算の外に回した強制を失敗として記録し、次の tick まで START を拒否する。閉じた側として妥当と考える。
4. **確定の前提**：P1・P2 の止まったことを unit の状態で確かめる。probe の実装（systemd への問い合わせ）は E-6 の環境の準備で作る。
5. **1 つの launch に 1 つの journal**：確定の行を launch ごとに 1 つとしたので、C6 は journal を 2 つ持つ layout を受け入れない（今の E-6 の layout は P1 の journal 1 つ）。複数の journal が要るなら、1 行に複数の journal を束ねる形を別に決める必要がある。
6. **像の保持**：起動器は確定の像を memory に持つ（上限 `MAX_JOURNAL_IMAGE` 1 GiB、launch ごとに 1 つ）。E-6 の 1 回の実行では問題にならない大きさと考えるが、実の環境で file に保存する形にするかは E-6 の環境の準備で決める。

### 10.1 決定（D119 の指示、2026-12-07。すべて案どおり）

上の 1〜6 は、D119 の指示（設計担当の判断をオーナーが送ったもの）で、次のとおり決まった。

1. **仮の値**：`DUE_BUDGET_MS` 3000、`DUE_TRY_MS` 1000、`REQUEST_BUDGET_MS` 3000、`REQUEST_TICK_MS` 1000、`TICK_BUDGET_MS` 1500 は仮の値とし、B8 で固定する（OD-87-10 と同じ扱い）。
2. **victim の遅れ**：期限切れの受領が詰まったときの victim の停止の遅れ（受領の数に比例する）は、E-6 では許す。E-6 の J1 は DS だけで決まるため。Phase 4 の前に見直す（STATUS の追跡の行「T07-F2 の残りと要求ごとの上限の残り」に入れた）。
3. **延期は失敗**：予算の外に回した強制を失敗として記録し、次の tick まで START を拒否する今の形でよい。
4. **確定の前提**：P1・P2 の止まったことの実の probe（systemd への問い合わせ）は、E-6 の環境の準備で作る。それまでは unit の状態で確かめる今の形とする。
5. **1 つの launch に 1 つの journal**：今の形でよい（今の E-6 の配置と合う）。
6. **像の保持**：確定の像は、E-6 では memory に持つ（上限 `MAX_JOURNAL_IMAGE` 1 GiB）。file にするかは E-6 の環境の準備で決める。

コードと試験は変えていない（決定はどれも D118 の今の形を認めるもの）。

## 11. 結果【実験】

### 11.1 変異の試験（最終の木）

各変異は木の写しに一つずつ当てた（元の木は変えていない）。N の組は server・docker_api だけを変えるので、`232e2db` の木（追記の前。server と docker_api は `54f127f` と同じ）で走らせた。ほかの組は `54f127f`（追記の後のコード）で走らせた。

| 組 | 数 | UID 0 | UID 1000 | 木 |
|---|---|---|---|---|
| N（N1a〜N1n、N3a〜N3i、N2a〜N2d） | 27 | 27 殺した | 27 殺した | `232e2db` |
| C3（P115 の 13 件と Z03'・Z09'） | 15 | 15 殺した | 15 殺した | `54f127f` |
| Q02（K・L・W、K02'・K03' を含む） | 17 | 17 殺した | 17 殺した | `54f127f` |
| F（F1a〜F1f、F2a〜F2c、F3a〜F3j） | 19 | 19 殺した | 19 殺した | `54f127f` |
| H（追記：H1a〜H1c、H2a〜H2e、H3a〜H3c、H4a・H4b） | 13 | 13 殺した | 13 殺した | `54f127f` |

当てられない変異（pattern の数が 1 でない）は 0。生き残りは 0。

### 11.2 新しい木での再実行

- `d113_delay.py`・`d118_delay.py`（`54f127f`）：2.3 の表と同じ値（`logs/d1{13,18}_delay_final_uid0.txt`）。
- Q02 の `q02_f1.py`・`q02_w3.py`（`54f127f`）：受け入れた場合は 0。前の木（`232e2db`）との違いは、確定の行が無い場合の拒否の理由が「行が 1 つでない」に変わったことだけ（`q02out/`）。
- P115 の `d115_probe.py`：D115 の fixture（`_launcher` が 2 つの値を返す形）に合わせて書かれていて、凍結の木でも新しい木でも fixture の形の違いで止まる（`logs/d115_probe_*_uid0.txt`）。C1〜C3 は D118 の試験で示した（3 章）。
