# S3：P140 の指摘への直し（数え方・止めの順・folder の先頭の印・鍵の分離・見えない字）

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`d0f8c3b` から。元は S3 の指示と P140 の報告（`claude/p140-evidence` `902393d` の `reviews/p140/P140_REPORT.md`、`scripts/` と変異の定め `scripts/mut/p140_muts.py`）。S1・S2・G17・G18・G23 の文書は、この木の `docs/reviews/` にある版を読んだ。SNS の設計の本文そのものは受け取っていない（S1 の文書と同じ）。

## 1. 要約

- 低 1：入口の答えが「何も送っていない」と言い切れない時（送る試みの後で `attempt.nothing_sent` が偽、例えば書いている途中の失敗で stage `GATE`）は、投稿の記録に `UNKNOWN` として残し、1 日の数に入れる。P140 B04 の場面（上限 1）で次の投稿は `DAILY_LIMIT`。
- 低 2：止め（アカウント・SNS 全体）は、まずメモリの中で止まり、範囲の Run を入口で終え、それから `STOP` の記録を書く。記録が書けなくても止まったまま。P140 S06 の場面で、待っていた投稿は出ない。
- 低 3・指 3：SNS の folder の 2 つの鎖（投稿の記録・アカウント帳、止めは帳の記録）の先頭と、P1 の `uses` の鎖の先頭を、別の folder の印に入れた（G18 の証人の印と同じ形）。古い写しや、行を消して先頭を合わせた形は拒む（`ROLLED_BACK`）。印と一緒に持った行が鎖に無ければ、開く時に足し直す（G23 と同じ形）。
- 指 1：帳のオーナーの鍵と台帳のオーナーの鍵を分けた。同じ鍵 id、または同じ鍵の bytes（指紋）なら帳を組み立てる時に拒む。試験の配線も分けた。
- 指 2：検査係は、向きを変える字（U+202A〜U+202E、U+2066〜U+2069）を含む下書きを拒む（`BIDI_CONTROL`）。そのほかの見えない字は承認の画面で `⟨U+XXXX⟩` の印にし、見つけた字の一覧も出す。表示の hash は今までどおり元の本文。
- 試験：P140 の変異 H12（Origin の確かめを外す）を殺す試験を足した。
- 変えた src：S の package（`agent_core_harness` の `publisher.py`・`accounts.py`・`stop.py`・`store.py`・`checks.py`・`web.py`）と、pre-3a で足した `adapters/p1_folder.py`（G17）だけ。Phase 2 までの src・型、守る部品、`c6_foundation`、`e6_c6.py` は変えていない。

## 2. 低 1：送られたかもしれない投稿を数える

- `publisher._kept(outcome)`：stage が `SENT`・`STARTED` ならそのまま。送る試みが無い（`attempt` が None、PEP の前で断られた）か、`attempt.nothing_sent` が真なら、入口の stage をそのまま残す（数えない）。それ以外は `UNKNOWN`（数える）。
- 入口（`send_entrance.py`）は変えていない。入口は今までどおり台帳に「分からない」を記録し、stage `GATE` を返す。
- 試験：`test_l1_a_send_that_may_have_left_counts`（P140 B04：上限 1、書いている途中の失敗の後に次の投稿が `DAILY_LIMIT`）、対照に `test_l1_a_send_that_left_nothing_does_not_count`（1 バイトも出ない失敗は数えず、次が送れる）。

## 3. 低 2：止めの順

- `AccountBook.stop(scope, reason, owner_signature=, before_write=)`：
  1. `STOP` の記録を確かめる（署名・番号・規則。書かない）；
  2. メモリの中で止める（`_held`。`stopped()` はすぐにこれを答える）；
  3. `before_write`（`SnsStop` が範囲の Run を入口で `finish_run`）；
  4. 記録を書く（3 が失敗しても書く：`finally`）。書けたらメモリの止めは記録の止めに移る。
- 記録が書けない時：例外は呼び手に返る。メモリの止めは残り、folder は止まる（`STORE_STOPPED`）。どちらも、ハーネスを作り直す（再起動）まで解けない。同じ範囲の 2 回目の `STOP` は `ALREADY_STOPPED`、書けていない止めの `RESUME` は folder が止まっているので `STORE_STOPPED`。
- 再起動の後：行が印と一緒に持たれた後で書けなかったなら（4 章）、開く時に足し直され、止めは残る。印の folder への書き込みが失敗したなら、記録はどこにも無く、再起動の後は止まっていない（指示の「再起動まで」）。
- 試験：P140 S06（待っている投稿の間に止め、`STOP` の書き込みが失敗：送られない、Run は終わり、止めはメモリに残る）、Run を終えた後に記録が書かれること、Run を終えるのが失敗しても記録は書かれること、印の folder の失敗で再起動の後は止めが無いこと、メモリの帳でも記録より先に止まること。

## 4. 低 3・指 3：先頭の印

### 4.1 SNS の folder

- 印の folder：`SnsMarkFolder`（SNS の folder とは別の folder。同じ確かめ：絶対の path、symlink なし、0700、持ち主、親の書き込み、排他の lock）。中は `sns_marks.json` だけ：鎖（`book`・`posts`）ごとに最後の記録の番号と行の hash、足している途中ならその行。
- 書く順（`_Chain.append`）：印を次の記録に上げて行を持つ（`hold`）→ 行を足す → 先頭（`*.head`）を上げる → 印の行を放す（`settle`）。印が書けなければ何も書かず folder を止める（`STORE_WRITE_FAILED`）。
- 開く時（`_Chain._meet`）：鎖の先頭と印を比べる。
  - 同じ記録：開く（持った行があれば放す）。
  - 1 つ足りず、持った行がその鎖に続く（番号・前の hash・行の hash）：足し直す。続かなければ `MARK_MISMATCH`。
  - 記録が少ない：`ROLLED_BACK`。それ以外（多い、hash が違う）：`MARK_MISMATCH`。
- 印が無い時：SNS の folder が作られていれば（`folder.json` がある）`MARK_MISSING`。新しい folder なら印を 0 で書いてから folder を作る。印があって folder が新しい（消された）なら、記録が少ないので `ROLLED_BACK`。
- `SnsFolder(path, book_id=, marks=SnsMarkFolder(...))`：印は必ず渡す。試験の配線（`tests/sns_support/world.py`）は SNS の folder の隣に `<名>-marks` を作る。
- 試験：P140 F01（古い写し：数が 2→1、acct-b の止めが消える）・F02（行を消して先頭を合わせる）・F05（STOP の前の帳）がどれも `ROLLED_BACK`。印が消された時 `MARK_MISSING`、folder を作り直した時 `ROLLED_BACK`、足し直し（`STARTED` の行が書けなかった後の再起動で数に入る）、持った行を書き換えた時 `MARK_MISMATCH`。

### 4.2 P1 の uses

- 印は証人の folder（`WitnessFolder`）の `chain_marks.json`（`ChainMarkStore`）。中は `uses` の最後の番号・行の hash、足している途中ならその行、そして印を付けた時の台帳の先頭の番号（`ledger_seq`）。
- 書く順（`DurableApprovalUses._write`）：印に行を持つ → 行を足す → 先頭 → 印の行を放す。印が書けなければ何も数えず folder を止める（`WRITE_FAILED`）。
- 開く時（`DurableApprovalUses._meet`）：同じ記録なら開く。1 つ足りず持った行が続けば足し直す。uses が少ない時：
  - 台帳の先頭も印の時より前（folder 全体が古い写し）：G17/G18 の復元の門の場合。開いて `uses_rolled_back`（folder の番号、印の番号）に残し、印を folder に合わせる。門が台帳の巻き戻りを証人から見つけ、オーナーの再開まで P1 を止める。再起動の世代の結び付けが前に署名された承認を拒む（G13 #6）。
  - 台帳はそのまま（uses だけが戻された）：`ROLLED_BACK`。P140 G2c の場面（使用 0 で開く）はこれ。
- 印が無い時：証人の folder に証人の印があれば `MARK_MISSING`。無ければ（初めての起動、または証人の folder ごと消えた：G18 の前提の外）今の先頭で印を書く。
- 印を持たない `WitnessMarkStore`（試験の代役）には、P1 の folder がメモリの印を使う（再起動を越えない）。本物の `WitnessFolder` は持つ。
- 試験：P140 G2c が `ROLLED_BACK`、folder 全体の古い写しは門へ（G17/G18 の試験も今までどおり通る）、印が消された時 `MARK_MISSING`、足し直し、印に台帳の番号があること。

### 4.3 期待を変えた古い試験

- `test_g23_p139_fixes.py::test_t14_a_use_not_written_counts_nothing_and_stops`：uses の行が書けなかった後の再起動で、使用回数 0 → 1。行は印と一緒に持たれていたので、開く時に足し直される（指示の「足し直し（G23 と同じ形）」）。何も送られていないことの確かめは残し、`_sends` の確かめを 1 つ足した。数える側に変わる（同じ承認は使えなくなる）ので、弱めではない。
- `test_s1_sns_harness.py`：帳の記録の署名を台帳のオーナーの鍵から帳のオーナーの鍵に替え、台帳のオーナーの鍵の署名が `OWNER_SIGNATURE` で拒まれる確かめを 2 か所足した。`AccountBook(...)` に `ledger_owner` を渡す。

## 5. 指 1：鍵の分離

- `AccountBook(owner_verifier=, ledger_owner=)`：どちらも指紋（`fingerprint`：domain と鍵の bytes の hash。鍵そのものではない）を持つ `OwnerVerifier`。同じ鍵 id か同じ指紋なら `ValueError`。承認係の鍵が台帳のオーナーの鍵 id でも `APPROVER_KEY_NOT_ITS_OWN`。
- 試験の配線：帳のオーナーの鍵は `b"s" * 32`（id `sns-owner-1`、`book_owner_signer()`）、台帳のオーナーの鍵は今までどおり `owner_signer()`（`b"w" * 32`）。P140 の場面（台帳のオーナーの鍵で作った RESUME が止めを解く）は `OWNER_SIGNATURE` で拒まれる。
- 本当の分離はパスキーと入口の検査の変更で、鍵の決定の後。今の分離は、ハーネスの配線の中で 2 つの鍵を取り違えないようにするだけ。

## 6. 指 2：見えない字

- 検査係（`checks.py`）：本文・題・hashtag・画像の参照のどれかに U+202A〜U+202E、U+2066〜U+2069 があれば `BIDI_CONTROL`。
- 画面（`web.py`）：書式の字（Unicode の類 `Cf`）、制御の字（改行と tab のほか）、行・段落の区切り（U+2028・U+2029）を `⟨U+XXXX⟩` で見せる。下書きの頁は本文の下に「見えない字: U+200B x1」などの一覧（無ければ「なし」）。一覧の頁の 1 行目も印にする。
- 表示の hash（`text_sha256`）は元の本文のまま。直しの form（textarea）は元の本文のまま（印を入れると直した本文に印が混じるため）。
- 試験：向きの字 9 つがそれぞれ本文・題・画像の参照・hashtag で `BIDI_CONTROL`。見えない字 7 つ（U+200B・200C・200D・2060・FEFF・00AD・E0041）が頁と一覧で印になり、生の字が出ず、hash は元の本文のもの、承認して送れること。

## 7. 試験の一覧

- 新しい試験：`tests/unit/test_s3_p140_fixes.py`（42 件）。
- 赤：`d0f8c3b` の写しに新しい試験だけを入れて、両 UID で 34 failed / 5 passed（通った 5 つは対照の試験と H12）。H12 の試験は直しの前から通る（変異を殺すための試験）。
- 直しの後：42 passed。

## 8. 結果

どれも UID 1000 と UID 0 の両方で、SIGINT・SIGHUP を既定に戻す wrapper を通した（SigIgn `0000000001001000`）。

### 8.1 変異（変えた所だけ）

- 31 個（`muts_s3.py`）：数え方 2、止め 5、鍵 3、向きの字 4、画面 4、H12 1、SNS の印 5、P1 の uses の印 7。
- 両 UID とも 31 killed、生き残り 0。
- P140 の H12（Origin の確かめを外す）は `test_h12_a_form_from_another_origin_is_refused` が殺す。
- 書かなかった変異：同じ範囲の 2 回目の `STOP` で、メモリの止めを見ない形。帳の lock の中でしか起きず（同じ thread の入れ子は lock で止まる）、同じ動きになる。

### 8.2 全体の回帰

- `1c16739` の既定の選び方を、各 UID が持つ git clone の中で 1 回。
- UID 1000：8757 passed、141 deselected、失敗 0、rc 0。UID 0：8757 passed、141 deselected、失敗 0、rc 0。
- 作業の folder（`/tmp/s3`）は mode 755（G23 の教訓）。`/tmp` は 1777 のまま。

### 8.3 静的検査

- ruff check・ruff format --check・mypy（504 files）・lint-imports（14 kept、0 broken）がすべて通った。
- 守る定義は `d0f8c3b` と同じ（11 checked、DIFF 0）。

### 8.4 秘密の検査

- code の commit（`1c16739`）：index mode と commit mode の両方で rc 0。

## 9. 限界

- 台帳（`ledger.jsonl`）と binding の帳（`bindings.jsonl`）の先頭には、この単位で印を付けていない。台帳は証人と P1 の checkpoint が守る（G18）。
- 印の folder（SNS）・証人の folder（P1）がまるごと消された時は守りの外（G18 の前提）。SNS の側は folder が作られていれば `MARK_MISSING` で止まる。SNS の folder と印の folder の両方を消すと、新しいハーネスとして始まる。
- folder 全体の古い写し（P1）は門に任せる。その時 uses の印は folder に合わせる（門が止め、オーナーが再開を決める）。
- 足し直しは、書けたかどうか分からない記録を「書けた」側に倒す：送られていない投稿の `STARTED` も 1 日の数に入り、書けなかった use も 1 回と数える（どちらも安全側）。
- 鍵の分離は配線の中だけ（5 章）。指紋は試験の HMAC 鍵の hash で、本物の鍵の形はパスキーの決定の後。
- 直しの form は見えない字を印にしない（6 章）。改行 CRLF の CR が直しの form で残る件（P140 の事実）は扱っていない。

## 10. 判断を仰ぐ点

- P1 の uses の巻き戻り：台帳も前なら門に任せ、台帳がそのままなら拒む、と分けた（4.2）。指示の「古い写しを拒む」を、G17/G18 の「folder 全体の古い写しは復元の門で扱う」と両立させるための選び方。全部を拒むなら、オーナーの復元の手順（古い写しからの立て直し）が使えなくなる。
- G23 の試験 1 つの期待を、足し直しに合わせて変えた（4.3）。
