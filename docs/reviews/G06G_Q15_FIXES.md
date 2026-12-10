# G06g：Q15 の直し（印の置き場の実際の親、弱い秘密の登録、印の版を MAC の中に）

> 文書の状態：**DRAFT**（2026-12-09 UTC。2〜4 章は実装の前に書き、1・5〜9 章は実装と試験の後に書く）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。
> 元：設計担当の指示「G06g：②の Q15（G08b・G06f の点検）の指摘の直し」。②の点検は `agent-core-evidence` `claude/q15-evidence` `7aba2c9` の `reviews/q15/Q15_REPORT.md`（判定は中 0・低 0、指摘 5）。
> 始めの木：`dev/pre-3a` `a4133be`（G08c の文書の commit）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

⑤が止まったので、この章は G10 で①が書いた：`docs/reviews/G10_P131_FIXES.md` の 6.1（2026-12-10）。

## 2. 設計担当の決定と、Q15 の指摘

| 決定 | Q15 | 中身 |
|---|---|---|
| 1 | 2-2・2-3・2-4 | 印の置き場の親の確かめを、path の字面（`path.parent.parent`）でなく、実際の親（印の folder を開いた記述子から `..` を `fstat` する）で行う。`..` を含む path は拒む。sticky の親でも、持ち主が P1 でも root でもなければ拒む。2-4（親の持ち主がほかの uid）は配備の条件として文書に書き、取り込みの時の配備の確かめ（preflight）に入れる |
| 2 | 3-2 | よく出る 1 語を弱い秘密として登録した時の誤検知の増え方を、測って文書に書く。登録の時に、短すぎる・よく出る語だけの秘密は警告して拒む（下限 8 文字に加えて、文字の種類の少なすぎるものを拒む） |
| 3 | 4-3 | 印の版 `v` を MAC の中に入れ、知らない版（1 以外）は拒む。変異 Y13 を殺す |

- Q15 の 2-2：相対の path（`spend.cp`）や `..` を含む path（`<親>/p1/sub/../spend.cp`）では、`path.parent.parent` が印の folder そのもの、または別の folder になり、0777 の親を見ない【Q15：確認済み、両 UID】。
- Q15 の 2-3：sticky（1777）の親の持ち主が別の uid なら、その uid は中の名前を入れ替えられる。
- Q15 の 2-4：0755 の親の持ち主が別の uid なら、入れ替えられる（G06f の 7 章の 4 の知られた限界）。
- Q15 の 3-2：よく出る 1 語（8 字以上の小文字）を秘密として登録すると、当たる file が G08b の前 467 → 後 536。
- Q15 の 4-3：変異 Y13（版の確かめを「int であること」だけにする）が生き残った。`v` は MAC の外。

## 3. 直し（設計）

### 3.1 決定 1：実際の親

- 【確認：読んだ】今の `SpendCheckpointFile._check_dir` は、印の folder を `os.lstat(path.parent)` で見て、親を `os.stat(path.parent.parent)` で見る。
- 変える：
  1. path の部分に `..` があれば、何も開かずに `BAD_PATH` で拒む（`load`・`save` とも）。
  2. 印の folder を `O_RDONLY | O_DIRECTORY | O_NOFOLLOW` で開き、その記述子を `fstat` して、持ち主（今の実効 UID）と権限（`0o077` の bit が無い）を確かめる。開けない（無い、folder でない、symlink）時は `DIR_UNAVAILABLE`。
  3. 同じ記述子から `os.stat("..", dir_fd=fd)` で実際の親を見る（kernel が実際の親をたどる。相対の path でも、symlink を通った path でも、印の folder を実際に入れている folder）。
  4. 親の確かめ：
     - 親が sticky なら、持ち主が P1（今の実効 UID）か root（0）でなければ `PARENT_NOT_PRIVATE`。
     - sticky でなければ、group か other が書けると `PARENT_NOT_PRIVATE`（G06f と同じ）。
     - sticky でない親の持ち主は見ない（2-4。決定のとおり、配備の条件と preflight に回す。7 章・9 章）。
- 印の file そのものの開き方（`O_NOFOLLOW | O_NONBLOCK`、`fstat` の確かめ）と、`save` の一時 file の扱いは変えない。
- 【推測】印の file を folder の記述子から開く（`dir_fd`）形にすると、folder の確かめと file の開きの間の入れ替えも閉じる。ただし、親の確かめで入れ替えそのものを防いでいるので、今回は変えない（9 章の取り込みの時の候補）。

### 3.2 決定 2：弱い秘密を登録しない

- 共通の module `agent_core_textscan.text` に、登録の確かめを 1 つ置き、G05（`agent_core_egress.inspector.fingerprint`）と G08（`agent_core.safety.sag_checks.fingerprint`）の両方が使う：
  - 区切りと空白を除いた形（`squeezed`）が 8 字より短い → `SECRET_TOO_SHORT`（今と同じ）。
  - その形の文字の種類が 2 つより少ない → `SECRET_TOO_WEAK`（新しい）。
  - 文字の種類は 4 つ：小文字、大文字、数字、そのほか（記号や、大文字・小文字の無い字）。区切り文字は除いた後なので数えない。
- これで、よく出る語（`synthetic`）も、語を区切りでつないだもの（`abcd-efgh`、`two-common-words`）も、数字だけ（`12345678`）も登録できない。
- 「警告」は、拒む理由の名（`SECRET_TOO_WEAK`）で出す。登録は呼ぶ側（配備の時の設定）がするので、その時に理由を見て直す【提案：8 章】。
- 測る（決定 2 の前半）：G08b の 5.3 と同じ文の集まり（`7d2b7c2` の text の file 613 個）で、よく出る 1 語（8 字以上の小文字）20 個を登録し、当たる file の数を、`7d2b7c2`（G08b の前）・`83ef674`（G08b）・`a4133be`（G08c）の 3 つの木で数える。G08c は部分文字列で探すので、さらに増えると見込む【推測】。

### 3.3 決定 3：版を MAC の中に

- `checkpoint_message(version, body)`：領域の後に `{"body": ..., "v": ...}` の正規の JSON を置く（今は body だけ）。`seal_checkpoint` は `v = 1` で作る。
- `read_checkpoint` は、`v` が int で 1 でなければ `CHECKPOINT_BROKEN`（今と同じ）。MAC は、読んだ `v` と body で確かめる。
- 版の確かめを外しても（Y13）、鍵で正しく封じた `v = 2` の印は MAC が合ってしまうので、試験が落ちる。MAC が `v` を覆わない形（K13）は、body だけを覆う古い形の印が通ってしまうので、試験が落ちる。
- 前の形（body だけの MAC）の印は、`CHECKPOINT_SIGNATURE` で拒まれる。pre-3a には配備した印は無い【確認：配線はまだ無い】。オーナーが印を消すと、P1 は初めから読む（G06f と同じ手順）。

## 4. 試験と変異

### 4.1 新しい試験（`tests/unit/test_g06g_q15_fixes.py`）

- 決定 1：
  - 相対の path：0777 の親の中の P1 の folder に入り（`chdir`）、`SpendCheckpointFile(Path("mark.json"))` の `load`・`save` が `PARENT_NOT_PRIVATE`（Q15 の場面 B）。親を 0700 に戻すと読める。
  - `..` を含む path（`<親>/p1/sub/../mark.json`）：親が 0700 でも `BAD_PATH`（`load`・`save`）。`..` の無い同じ所は読める。
  - symlink を通った path：0700 の folder に置いた symlink が、0777 の親の中の P1 の folder を指す。`<link>/mark.json` は `PARENT_NOT_PRIVATE`（実際の親を見る）。
  - sticky の親の持ち主：親を 1777 にし、`os.stat` の答えの持ち主だけを差し替える（G06f の X01・X02 と同じ作り）。別の uid → `PARENT_NOT_PRIVATE`。今の実効 UID・0 → 通る。
  - sticky でない 0755 の親の持ち主が別の uid → 通る（決定のとおり見ない。限界を試験で記す）。
  - folder の持ち主と権限は、開いた記述子で見る（folder の持ち主の差し替えは `fstat` の答えで作る）。
- 決定 2：
  - 文字の種類が 1 つの秘密（`synthetic-evidence`、`SYNTHETICEVIDENCE`、`12345678`、`abcd-efgh`、仮名だけの字）は、G05 は `ValueError("SECRET_TOO_WEAK")`、G08 は `SagRefusedError("SECRET_TOO_WEAK")`。
  - 2 つ以上の種類の秘密（`abcd1234`、`ABCDefgh`、`abcd-EFGH`、`abcdefg#`、`pass word value0123`）は登録できる（`"8:..."` など）。
  - 7 字以下は前と同じく `SECRET_TOO_SHORT`（種類より先に見る）。
  - 区切り文字は種類に数えない（`abc-def-ghi` は `SECRET_TOO_WEAK`）。
- 決定 3：
  - 鍵で正しく封じた `v = 2` の印（MAC は `v = 2` と body を覆う）は `CHECKPOINT_BROKEN`。何も読まない（Y13 を殺す）。
  - body だけを覆う前の形の MAC の印（`v = 1`）は `CHECKPOINT_SIGNATURE`（K13 を殺す）。
  - `v = 1` の MAC で `v` だけを 2 に書き換えた印は拒まれる。
  - `checkpoint_message(1, body)` と `checkpoint_message(2, body)` は違う。今の `seal_checkpoint` の印は読める。

### 4.2 変異（実装の前に決めた）

| 名 | 変える所 | 殺すはずの試験 |
|---|---|---|
| K01 | `..` を拒まない | `..` の試験 |
| K02 | 親を `path.parent.parent` の字面で見る（G06f の形に戻す） | 相対の path、symlink の path |
| K03 | sticky の親の持ち主を見ない | sticky の親の持ち主（別の uid） |
| K04 | sticky の親の持ち主に P1 を許さない（root だけ） | sticky の親の持ち主（P1） |
| K05 | sticky の親の持ち主に root を許さない（P1 だけ） | sticky の親の持ち主（root） |
| K06 | folder を `O_NOFOLLOW` なしで開く | 印の folder が symlink の試験（G06e） |
| K07 | 文字の種類を見ない | 種類が 1 つの秘密 |
| K08 | 種類を、区切りを除く前の形で数える | `abc-def-ghi`・`abcd-efgh` |
| K09 | 数字を小文字と同じ種類にする | `abcd1234` が登録できる |
| K10 | 大文字を小文字と同じ種類にする | `ABCDefgh` が登録できる |
| K11 | G05 が種類を見ない（長さだけ） | G05 の種類の試験 |
| K12 | G08 が種類を見ない（長さだけ） | G08 の種類の試験 |
| K13 | MAC が `v` を覆わない（body だけ） | 前の形の MAC の印 |
| Y13 | 版の確かめを「int であること」だけにする（Q15 の変異） | 鍵で封じた `v = 2` の印 |

- 合わせて、G06f の 19 件と G06e の 26 件、G08c の 43 件（共通の module と `fingerprint` に触れるので）を走らせ直す。決定 1 で `_check_dir` の行が変わるので、G06f の X02（folder の持ち主）・X04（`S_ISDIR`）・Y08〜Y10（親の確かめ）は当てはまらなくなると見込む。新しい行に写して走らせる（6 章に書く）。
- 前の試験の期待が変わると見込むもの（決定によるもの）：
  - `test_g08b_split_secrets.py` の `abcd-efgh` を登録する試験（小文字だけなので `SECRET_TOO_WEAK`）。
  - `test_g06f_q14_fixes.py` の folder と file の持ち主の試験（folder を `lstat` でなく開いた記述子の `fstat` で見るので、差し替える名が変わる。何を拒むかは同じ）。

### 4.3 実装の後に足した変異と試験

- 4.2 の表に足した変異：K14（folder を記述子でなく path の `lstat` で見る）、K15（folder を `O_DIRECTORY` なしで開く）、K16（記号などを小文字と同じ種類にする）。
- 前の変異の写し（6 章の 11）：X02a・X04a（K15 と同じ形）・Y08a・Y09a・W04a・W13a。
- 試しの変異（`2d5dd45` の離した checkout、root で 1 回。`evid/mut/dev/`）で K04・K05・K15・X04a が生き残ったので、試験を 3 つ足した（6 章の 2・5）：
  - `test_a_sticky_parent_is_taken_from_p1_or_root_only_when_p1_is_not_root`（3 件：P1 の uid を 4242 にして、P1・root・ほかの uid）→ `69ae453`。
  - `test_a_file_in_the_mark_folders_place_is_unavailable`（2 件：0600・0644 の file）→ `69ae453`。K15 は殺さなかった（6 章の 2）。
  - `test_a_fifo_in_the_mark_folders_place_is_refused_at_once` → `19eb09f`。K15・X04a を殺す。

## 5. 結果

### 5.1 commit と試験

- `aa19ab0` fix(g06g)：src の 5 file（`spend_checkpoint_file.py`・`checkpoint.py`・`text.py`・`inspector.py`・`sag_checks.py`）。
- `2d5dd45` test(g06g)：新しい `tests/unit/test_g06g_q15_fixes.py`（28 件）と、前の試験 2 file（6 章の 10）。
- `69ae453`・`19eb09f` test(g06g)：試しの変異で見つけた試験の穴（4.3）。新しい試験は 34 件。
- push は `a4133be → 2d5dd45`、`2d5dd45 → 19eb09f`。どちらも `ls-remote` で前と後を確かめた。CI の走りは 0 件【確認：`logs/push*.txt`】。

### 5.2 赤（実装の前）

- `a4133be` の離した checkout に、試験の file（28 件。`2d5dd45` の file と sha256 が同じ）だけを置いて走らせた。UID 1000・UID 0 とも **15 failed・13 passed**、rc=1。落ちた試験の名は両 UID で同じ【確認：`evid/red/`】。
- 落ちたのは、相対の path、`..` の path（2 件）、sticky の親の持ち主（3 件）、folder を記述子で見る試験、種類が 1 つの秘密（6 件）、body だけの MAC の印、`checkpoint_message`。
- 通ったもの（13 件）は、前から守られていた所（symlink を通った path、sticky の親の P1・root、0755 の親の限界、folder の symlink、2 種類の秘密の登録、短い秘密、版 2 の印など）。版 2 の印の試験は、版の確かめが前から在るので赤では通る（Y13 は、その確かめを外す変異）。
- 1 回目の root での走りは、`root.sh` に試験の引数を `--` なしで渡して、試験を走らせずに止まった（`missing -rf`）。証拠に残した（`evid/red/red_uid0_first_attempt_bad_args.txt`）。

### 5.3 弱い秘密の誤検知（決定 2）【実験】

- 測り方：`/tmp/g06g/tools/measure_weak.py`（証拠の `tools/`）。文の集まりは G08b の 5.3 と同じ `7d2b7c2` の text の file 613 個（8,069,117 字）。秘密は植えていない。弱い秘密は、この集まりで最も多く出る小文字だけの 8 字以上の語 20 個（`evidence` 2289 回、`supervisor`、`reservation`、`synthetic`、`deadline`、`approval`、`required`、`manifest`、`isinstance`、`monkeypatch`、`expected`、`instance`、`parametrize`、`identity`、`operation`、`container`、`approved`、`descriptor`、`recorded`、`registry`）。それぞれの木の `src` で、G08 の `CredentialScanner.scan` と G05 の `FinalEgressInspector.inspect`（text/plain の本文）を当てた。1 回ずつ、root で【確認：`evid/meas/weak_*.txt`】。
- 当たった file の数（613 のうち）：

| 木 | 20 語を登録した時 | G05 | 登録 |
|---|---|---|---|
| `7d2b7c2`（G08b の前） | 469 | 469 | 20 語とも登録できる |
| `83ef674`（G08b） | 535（+66、+14%） | 535 | 同じ |
| `a4133be`（G08c） | 542（+7） | 542 | 同じ |
| `2d5dd45`（G06g） | **0** | 0 | **20 語とも `SECRET_TOO_WEAK` で拒む**（G05・G08 とも） |
| `2d5dd45`、登録の確かめを外して | 542 | 542 | （探し方そのものは G08c と同じ、を確かめるため） |

- 1 語ずつ（G08）：`synthetic` 198 → 232 → 232、`evidence` 113 → 209 → 209、`deadline` 69 → 151 → 157、`parametrize` 7 → 167 → 174、`instance` 69 → 123 → 225（`7d2b7c2` → `83ef674` → `a4133be`）。G08b で増えたのは、`-`・`_`・`.`・`/`・`:` が区切りになって、`q14-evidence` などの中の語が単独の片になったため【推測：Q15 と同じ読み】。G08c で増えたのは、部分文字列で探すようになり、`isinstance` の中の `instance` なども当たるため【推測】。
- Q15 の数（467 → 536）とは 2〜1 だけ違う。語の数え方（Q15 の script は見ていない）の違いと読む【推測】。`synthetic`・`evidence`・`deadline` の 1 語ずつの数は Q15 と同じ。
- G05 の数は G08 と同じだった。G05 は最初の理由で止まるので、ほかの理由で拒んだ file（1〜3 個）の中の一致は数えていない。
- 登録の確かめの、ほかの形の秘密への影響（`2d5dd45`、種を決めた 50 個ずつ）：

| 形 | 拒んだ数 |
|---|---|
| ランダムな英数字 8 字・12〜60 字、base64（28 字＋`=`）、uuid（小文字の hex と `-`）、小文字の hex 40 字、license key（英大文字と数字の 4×4）、`語;英数字 10 字` | 0 / 50 |
| 数字 8 桁 | 50 / 50（`SECRET_TOO_WEAK`） |
| 小文字の語 4 つを `-` でつないだ passphrase | 50 / 50 |
| ランダムな小文字 16 字 | 50 / 50 |

- 前の木（`7d2b7c2`〜`a4133be`）では、どの形も拒まない（長さが 8 字以上なので）。

### 5.4 変異

`docs/reviews/G10_P131_FIXES.md` の 6.2 に書いた（⑤の報告の数。log は⑤の会話の中だけで、①は確かめていない）。add2 の変異の数（⑤の言う「10.5」）は同じ文書の 6.4。

### 5.5 回帰と静的な確かめ

`docs/reviews/G10_P131_FIXES.md` の 6.3（G10 の直しの後に、まとめて 1 回走らせた。結果は同じ文書の 5.5・5.6）。

## 6. 実装の時に決めたこと

1. **folder の確かめは開いた記述子で**：`_check_dir` は、印の folder を `O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC` で開き、その記述子を `fstat` し（持ち主と権限）、同じ記述子から `os.stat("..", dir_fd=…)` で実際の親を見る。開いた記述子はすぐ閉じる。G06f の `S_ISDIR` の確かめは、`O_DIRECTORY` が folder でない物を開かないので外した（残すと殺せない変異になる）。
2. **`O_DIRECTORY` が守るもの**【確認：変異 K15】：普通の file が folder の場所に在る時は、`O_DIRECTORY` が無くても `os.stat("..", dir_fd=…)` が `ENOTDIR` で落ち、同じ `DIR_UNAVAILABLE` になる。違いが出るのは FIFO の時だけ（`O_DIRECTORY` が無いと、開きが書き手を待って止まる）。dev の変異で K15 が生き残ったので、FIFO の試験を足した（G06f の FIFO の試験と同じ作り：2 秒待ち、止まっていれば書き手を開いて待ちを解き、落ちる）。
3. **`..` の確かめは字面で**：`self.path.parts` に `..` があれば、何も開かずに `BAD_PATH`。`.` は `Path` が消すので見ない。symlink を通った path は拒まない（実際の親を見るので、0777 の親に在れば `PARENT_NOT_PRIVATE` になる。試験で確かめた）。
4. **sticky の親の持ち主**：`os.geteuid()` か 0。sticky でない親は G06f と同じく、group と other が書けないこと（`0o022`）だけを見て、持ち主は見ない（決定のとおり。7 章・9 章）。
5. **P1 と root を分ける試験**【確認：変異 K04・K05】：root で走らせると P1 の uid が 0 なので、「P1 の持ち物」と「root の持ち物」の試験が同じ場面になり、K04（P1 を許さない）と K05（root を許さない）が root では生き残った（UID 1000 では殺せる）。adapter の `os` の `geteuid` を 4242 にし、`fstat` の持ち主も 4242 にする試験を足し、両 UID で殺せるようにした。
6. **秘密の文字の種類**：小文字（`str.islower`）・大文字（`str.isupper`）・数字（`str.isdigit`）・そのほかの 4 つ。区切りと空白を除いた形（`squeezed`、G08c の共通の形）で数える。仮名や漢字は「そのほか」（大文字・小文字が無い）なので、仮名だけの秘密は 1 種類で拒む。
7. **「警告して拒む」の形**：登録の関数（`fingerprint`）が、理由の名（`SECRET_TOO_WEAK`）で例外を出す（G05 は `ValueError`、G08 は `SagRefusedError`）。log に出す別の警告は置かなかった（登録は配備の時の設定がするので、例外の理由がそのまま警告になる）。短すぎる（`SECRET_TOO_SHORT`）を先に見る。
8. **G05 と G08 の確かめを 1 つに**：`agent_core_textscan.text.secret_problem` に置いて、両方が使う（G08c の共通の module。import の向きの契約は変わらない：`lint-imports` 14 kept）。
9. **版を MAC の中に**：`checkpoint_message(version, body)` を公開の名にした（試験が同じ形を自分で作って比べる）。読む時は、版の確かめ（`v` が int で 1）を MAC より先に置いたまま、MAC は読んだ `v` で確かめる。だから `v = 2` の印は、鍵で正しく封じてあっても `CHECKPOINT_BROKEN`（Y13 を殺す）。G06f の形（body だけの MAC）の印は `CHECKPOINT_SIGNATURE`。
10. **期待を変えた前の試験**（どれも決定によるもの。緩めたものは無い）：
    - `test_g08b_split_secrets.py`：区切りを除いて 8 字の秘密が登録できる試験の `abcd-efgh`（小文字だけ）を `abcd-EFGH` にした。区切りを除いて長さを数える、という試験の中身は同じ。
    - `test_g06f_q14_fixes.py`：folder の持ち主の試験は、`lstat` でなく `fstat` の答えを差し替える（folder の dev/ino に合う記述子だけ）。file の持ち主の試験は、`fstat` の差し替えを普通の file だけにした（folder も `fstat` で見るようになったので）。何を拒むか（`DIR_NOT_PRIVATE`・`NOT_PRIVATE`）は同じ。
11. **前の変異の一覧**：決定 1 と 3 で変えた行の変異（G06f の X02・X04・Y08・Y09、G06e の W04・W13）は当てはまらなくなる。同じ意味の写し（X02a・X04a・Y08a・Y09a・W04a・W13a）を足して走らせた。G06f の Y10（`_OTHERS_WRITE = 0o002`）は行が変わらないので、そのまま当てはまる。

## 7. わかったこと・残ること（限界）

1. **sticky でない親の持ち主（Q15 2-4）**【G10 で閉じた：G06g-add1 により、sticky でない親も持ち主が P1 か root でなければ `PARENT_NOT_PRIVATE`。試験の名は `…_is_refused` に変わった。`G10_P131_FIXES.md` の 3.2。以下は G06g の時の記述】【限界・決定のとおり】：親が 0755 で、持ち主が P1 でも root でもない uid なら、その uid は印の folder の名前を入れ替えられる。adapter は見ない（試験 `test_q15_2_4_a_closed_parent_of_another_uid_is_not_checked` が、この限界を記す）。配備の条件にし、取り込みの時の preflight で確かめる（9 章）。
2. **親より上の folder**：見ない（G06f と同じ）。上の folder の持ち主か、書ける者は、親ごと入れ替えられる。1 と同じく配備の条件と preflight に入れる。
3. **folder の確かめと file の開きの間**【推測】：folder は記述子で確かめるが、印の file は今までどおり path で開く。親の確かめが通れば、ほかの uid は folder の名前を入れ替えられないので、間の入れ替えは P1 か root にしかできない。file を folder の記述子から開く形（`dir_fd`）は、取り込みの時の候補にする（9 章）。
4. **弱い秘密の確かめは形だけ**：文字の種類が 2 つ以上でも、よく出る語に数字を 1 つ足したもの（`evidence1`、`password1` など）は登録できる。そういう秘密は、その語が書かれた所で当たる。辞書で拒むことはしていない（新しい依存か、辞書のデータが要る）。5.3 の測りでは、ランダムな秘密の誤検知は増えない。
5. **小文字だけの passphrase は登録できない**：`correct-horse-battery-staple` のような、小文字の語を区切りでつないだものは `SECRET_TOO_WEAK`。登録する時に、大文字か数字を混ぜる（または別の形の秘密を使う）。5.3 の「登録の結果」の表を見る。
6. **前の形の印**：G06f までの形（body だけの MAC）の印は `CHECKPOINT_SIGNATURE` で拒まれる。pre-3a には配備した印は無い【確認：配線はまだ無い】。もし在れば、オーナーが印の file を消すと、P1 は初めから読む。

## 8. 判断を仰ぐ点

1. **文字の種類の下限を 2 にした**（決定の「文字の種類の少なすぎるもの」の数）。2 だと、小文字だけ・大文字だけ・数字だけ・記号だけ・仮名だけの秘密を拒む。3 にすると、`abcd1234` のような 2 種類のものも拒む。5.3 の表で、ランダムな形（英数字・base64・uuid・hex・license key）は 2 で全部通る。
2. **小文字だけの passphrase を拒む**（7 章の 5）。決定の文のとおりに拒んだ。語の数で通す（例：4 語以上の passphrase は通す）案もあるが、語の数え方が区切りに頼り、「よく出る語」を通す道になるので、入れなかった。
3. **「警告」の形**：理由の名の例外だけ（6 章の 7）。log に別の警告を出すか。
4. **sticky の 1755 の親**（G10 でこの差は無くなった：sticky でない 0755 の親も同じに拒む）：sticky で、持ち主が P1 でも root でもなければ、group と other が書けなくても拒む（決定の文のとおり。試験 `test_a_sticky_parent_of_another_uid_is_refused_whatever_its_mode[1005]`）。sticky でない 0755 の同じ持ち主の親は通る（7 章の 1）。この差を残してよいか。
5. **preflight の中身**（9 章の 1）：取り込みの時に入れる確かめの形。

## 9. 取り込みの時にすること

1. **配備の確かめ（preflight）に入れる**（決定 1、Q15 2-4）【提案：中身】：P1 の起動の前に、印の folder から根（`/`）までの folder を、実際の親をたどって（`..` を記述子で開く）見る。どれも：
   - 持ち主が root か P1 の uid、かつ
   - group と other が書けない（`0o022` の bit が無い）、または sticky。
   - 満たさなければ P1 は起動しない（理由の名を出す）。
   - 印の folder そのものは 0700 で P1 の持ち物（adapter と同じ）。
2. 配備の文書：1 の条件を書く。印の file を backup から戻さない（G06f の 9 章の 2 と同じ）。前の形の印は消す（7 章の 6）。
3. 印の file を folder の記述子から開く形（`os.open(name, …, dir_fd=folder)`）にするか（7 章の 3）。
4. 秘密の登録の時の手順：`SECRET_TOO_SHORT`・`SECRET_TOO_WEAK` を受けたら、秘密の形を見直す（大文字か数字を混ぜる）。登録できない秘密を黙って外さない（登録の失敗で起動しない）【提案】。
5. G08c の 9 章の dead な `_HEX.fullmatch` の削除（G08c からの持ち越し）。
