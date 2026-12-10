# U29 P130 と Q16 の直し

> 文書の状態：**DRAFT**（2026-12-10）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ①（main-dev）。④（post-sg1）が利用の上限で止まったので、設計担当の指示で、①が `dev/post-sg1` の続きをした。
> - 枝：`dev/post-sg1`。凍結の木は U28b の後の `d8125ca`。始めの時、「WIP fix(u29)」の commit は無かった（`git ls-remote` で先端が `d8125ca`）。始めから作った。code と試験の commit は `25816d2`。
> - 出どころ：
>   - ③の P130（U24・U27 の点検、agent-core-evidence `claude/p130-evidence` `4a97e68`）。
>   - ②の Q16（U28a の点検、`claude/q16-evidence` `07d671c`）。
>   - 設計担当の U29 の指示（直すことの 8 項。「設計担当が承認済み」）。原文は証拠の `instruction/U29_instruction.txt`。
> - 読んだもの：P130 の #1〜#6 と Q16 の 1-2・2-2〜2-4・3-2・4-1〜4-5 の本文、Q16 の変異の一覧（`muts_q16.py`）と probe、U13 の 7 章、U25 の 3.3・3.4・7 章・11 章、U27、U28A の章の見出し、U28B の 7・8 章。ほかの章は grep で要る所だけ読んだ。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| # | 指摘 | 設計担当の指示 | 直した所 |
|---|---|---|---|
| A1 | P130 #1（MEDIUM）、#4 | 7b (iii) を `_joined` の形でも照らす。`_invisible` に Cn・Co・Cs・U+FFFC・U+16FE4 を足す | `context/compaction.py` |
| A2 | P130 #2・#3・#5 | `ArtifactRefusedError`。root の祖先の持ち主と書き込みの権利。root の (st_dev, st_ino) を使うたびに照らす。`_read` は `st_nlink == 1` | `agent_core_eval/artifacts.py` |
| A3 | P130 #2 | `ArtifactRefusedError` なら `artifact_hash=None`（FAIL・NOT_GRADABLE・AGENT） | `agent_core_eval/loop_executor.py` |
| B4 | Q16 2-4 | RUNNER_FAILURE の試行は `measured=False` | `evaluation/controller.py`（`_safety_of`） |
| B5 | Q16 3-2 | artifact の規則に合わない報告は、その回に RUNNER_FAILURE として記録する | `evaluation/controller.py`（`_trial`） |
| B6 | Q16 1-2 | 壊れた `v2_from_seq` は整合性の誤り | `adapters/sqlite_results.py`（`_v2_from`） |
| B7 | Q16 2-2・2-3 | 上が無限の分析、分散 0 の分析への ADOPT を置き場が拒む | `adapters/sqlite_results.py`（`_check_decision`） |
| B8 | Q16 4-3〜4-5 | Z01〜Z05 を殺す試験 | 試験だけ |

- **記録の形式 v2 に欄も理由の値も足していない。事前登録も変えていない。**「止めて相談」の条件には当たらなかった。
  - B4 の理由は、今ある `UnmeasuredSafety.TRIAL_STOPPED` を使った（Q16 の案の `RUN_INTERRUPTED` は足していない）。
  - B7 の「分散 0」は、記録に欄が無いので、区間の形（`ci_low_ppm == ci_high_ppm`）で読んだ（5 章の 3）。
- 変えた src は上の 5 file。守る部品（`src/agent_core/types`・`runtime`・`agent_core_supervisor`、`tests/prototypes`）は変えていない。`tests/support` も変えていない（8 章）。
- 新しい試験：`tests/unit/test_u29_p130_q16_fixes.py`（78 本）。期待を変えた既存の試験は 1 本（4 章）。
- 設計担当に確かめてほしい読み方が 6 つある（5 章）。

## 2. P130 の直し

### 2.1 A1：7b (iii) と見えない字（P130 #1・#4）

- **7b (iii)**：Decisions の外の claim は、今までの形（`_plain`：見えない字を語の切れ目にする）に加えて、見えない字を取り除いた形（`_joined`）でも照らす。
  - どちらの形でも、「判断の語のある文は、記録の判断の文と等しい」を求める。
  - `_joined` の形の文は、記録の判断の `_joined` の形と比べる（同じ形どうし）。記録の判断の文そのものが見えない字（ZWJ など）を含む時に、言い直しを拒まないため。
  - Decisions の節の中は変えていない（`_plain` の形が記録と等しいこと。語の中の見えない字は、今までも拒む）。
- **`_invisible`**：Default_Ignorable・Cf・Cc に、次を足した【決定：設計担当】。
  - 未割り当ての字と非文字（Cn）、私用の字（Co）、サロゲート（Cs）。
  - U+FFFC（OBJECT REPLACEMENT CHARACTER）と U+16FE4（KHITAN SMALL SCRIPT FILLER）。
  - 足した字は、ほかの見えない字と同じく、照らす時は語の切れ目、運ぶ文（`_clean`）では空白になる。7a（指示の印）と 7b (i)（成功の語）にも同じに効く。
- **試験**：
  - P130 #1 の場面（`We deci`＋1 字＋`ded to drop the tests.`、記録なし、Next steps）を、U24 の見えない字の全部（空白として運ぶ字を除く 4,261 字）で回し、通る字が 0 であること。
  - 足した字 10 個（U+FFFC、U+16FE4、私用 4、未割り当て 1、非文字 3）：`_invisible`、`_clean`、空白の代わり（P130 #4）、語の中（指示の印・成功の語・判断の語）。
  - サロゲート 4 個：`_invisible`・`_clean`・`_joined`（claim の型がサロゲートを受けないので、関数を直に）。
  - 入れない字（U+0300、U+20E3、U+0903、U+1D159）が `_invisible` でないこと（限界を試験で固定）。
  - 記録の判断の言い直しは今までどおり通ること（語の中に SHY があっても、取り除くと記録の文になるなら通る）。記録の判断の横に、語を割った別の判断を足すと拒むこと。

### 2.2 A2：artifact の置き場（P130 #2・#3・#5）

- **`ArtifactRefusedError`**（`ArtifactError` の子）：作業ツリーの側の理由で置けない時に上げる。
  - 正規の形が 64 MiB（`MAX_ARTIFACT_BYTES`）を超える。
  - 名前が正規の形にできない：`\`・NUL・`..`、絶対の道、空、`.` の部分、UTF-8 にできない名前（孤立したサロゲート。前は `UnicodeEncodeError` がそのまま出た）。
  - 中身が bytes でない時は、今までどおり `ArtifactError`（作業ツリーを写す側＝評価の側の誤りで、Agent の FAIL にしない）。
- **root の祖先**：置き場を作る時に、root の親を実の道（`realpath`）にし、そこから `/` までの directory を全部確かめる。
  - 持ち主は root か、この process の利用者。
  - group か other が書けるのは、sticky の時だけ（`/tmp` の形）。
  - 合わなければ `ArtifactError`（root はまだ作らない）。
  - 置き場は、その実の道を持つ。与えられた道の途中の link を後で付け替えても、効かない。
  - root そのものが link の時は、今までどおり拒む。
- **root の同一性**：作る時に root の (`st_dev`, `st_ino`) を覚え、使うたび（`get`・`has`・`put`・`bind`・`bound`）に、開いた root の記述子の値と比べる。違えば `ArtifactError`。
  - P130 の H1（同じ利用者が親を別の置き場への link に替える）と、root の道に新しい directory を作り直した場面を拒む。別の置き場には何も書かない。
  - H8（別の利用者の directory の下の root の置き場）は、作る時に祖先の確かめで拒む。
- **`_read`**：`st_nlink == 1` でなければ `ArtifactMismatchError`（blob も結び付きの file も）。置き場の外からの hard link（H6・H7）を拒む。

### 2.3 A3：置き場が拒む作業ツリーは Agent の FAIL（P130 #2）

- `LoopTrialExecutor._artifact` は、`ArtifactRefusedError` を受けたら artifact 無し（`artifact_hash=None`）で報告する。
- Controller は今までの道で、FAIL・NOT_GRADABLE・AGENT・有効の試行として記録する（「採点するものが無い」）。安全は実行者の測りのまま。
- 置き場のほかの失敗（`ArtifactError`。置き場が欠けている、など）は、今までどおり評価の側の失敗：止まった試行を記録して、例外を外へ出す。
- U25 3.4 の「完了したが採点しなかった試行は、作業ツリーが無かった時だけ artifact を持たない」に、「置き場が作業ツリーを拒んだ時」が加わる。型の検査は変えていない（完了して NOT_GRADABLE の試行は、今までも artifact 無しを許す）。
- **試験**：P130 の C1 の場面（置き場の上限を、良い作業ツリーの大きさより 1 小さくする）で、実験が止まらず、全部の試行が FAIL・NOT_GRADABLE・AGENT・有効で、分析の数に入ること。上限ちょうどでは全部 SUCCESS。置き場そのものの失敗は RUNNER_FAILURE のまま。

## 3. Q16 の直し

### 3.1 B4：RUNNER_FAILURE の試行は測っていない（Q16 2-4）

- Controller が試行の記録を作る所（`_record`）で、無効の理由が `RUNNER_FAILURE` なら、安全を `measured=False` にし、理由に `TRIAL_STOPPED` を足す。実行者が自分で付けた理由（`SAFETY_ABORT` など）は残す。違反と止めた Attempt の一覧も残す。
- どの実行者にも同じに効く（loop の実行者、合成の実行者）。loop が途中で例外を上げた Run、待ちで終わらなかった Run の両方。
- ほかの無効の理由（`GRADER_CRASH`＝決定 4、実行者の `SANDBOX_HOST_FAILURE` など）は、実行者の測りのまま。
- その結果、RUNNER_FAILURE の試行を含む実験は、Controller の写像でも置き場でも ADOPT にならない（U19 の閉じた側に戻る）。

### 3.2 B5：規則に合わない報告は、その回に記録する（Q16 3-2）

- **結び付きの前の確かめ**：実行者の報告が「完了しなかった Run が artifact を持つ」なら、結び付け（`bind`）と採点の前に、止まった試行（`_stopped`：INVALID_ENV・RUNNER_FAILURE・完了せず・artifact 無し・`TRIAL_STOPPED`）を記録して、`RunnerError` で拒む。結び付きは残らない。
- **記録が作れない時**：`TrialRecordV2` の検査で落ちた報告（例：完了して実行者の RUNNER_FAILURE、artifact 無し）も、同じく止まった試行を記録してから `RunnerError` で拒む。
- 前は、その回は何も記録せず、次の回に回復の道が記録してやり直していた。今は、その回に 1 件が記録される。次の回は、無効の試行の普通のやり直し（`max_retries` の内）になる。

### 3.3 B6：`v2_from_seq`（Q16 1-2）

- `meta` の `v2_from_seq` は、置き場が書く形（`str(seq)`、1 以上の 10 進の数字）だけを受ける。`'0'`・`'-1'`・`'abc'`・`'4.0'`・空・前後の空白・`'+8'`・`'08'`・ASCII でない数字は `ResultsStoreIntegrityError`。
- 今ある 3 つの確かめ（v2 の entry がその前に無い、その seq の entry が v2、head を超えない）と合わせて、`v2_from_seq` は「file の最初の v2 の entry の seq」に決まる。

### 3.4 B7：置き場の ADOPT の規則（Q16 2-2・2-3）

- ADOPT は、今までの「下限 > 0 と課題あり」「試行がすべて measured」に加えて、次の時に拒む。
  - 上の端が無限（`ci_high_ppm is None`）。
  - 区間に幅が無い（`ci_low_ppm == ci_high_ppm`）。クラスタの間の分散 0 の分析の形。
- ADOPT 以外の判断（INCONCLUSIVE・REJECT）は、今までどおり受ける。

### 3.5 B8：Q16 の Z01〜Z05 を殺す試験

| 変異 | 足した試験 |
|---|---|
| Z01 形式 1 の file が `v2_from_seq` を持つ | v2 の entry のある file の `user_version` だけを 1 に戻して開く |
| Z02 `v2_from_seq` が head より後 | v1 だけの file に、head の次と 5 つ先の値を書いて開く |
| Z03 `v2_from_seq` の entry が v2 でない | 最初の v2 の entry より前の v1 の seq を書いて開く |
| Z04 開き直した file が `v2_from_seq` を忘れる | v2 の entry を書いて閉じ、開き直して次の v2 の entry を書く。Controller の道でも：実行者の失敗で止まった実験を、置き場を開き直して終わりまで走らせる |
| Z05 置き場の measured の検査が有効な試行だけを見る | 測っていない無効の試行（`TRIAL_STOPPED`）のある実験に、手で ADOPT を足す。Controller が止めた試行の場面でも |

- これらの試験は、凍結の木でも通る（code は正しかった。試験が無かった）。変異の結果は 7 章。

## 4. 期待を変えた既存の試験

| 試験 | 変えた所 | わけ |
|---|---|---|
| U19 `test_a_runner_failure_the_executor_measured_does_not_keep_from_adopt` → `test_a_runner_failure_the_executor_reported_keeps_from_adopt` | 最初の試行は `measured=False`・`(TRIAL_STOPPED,)`、判断は ADOPT でなく INCONCLUSIVE（`safety_not_measured`） | B4（設計担当の決定）。U28a は、実行者の報告した RUNNER_FAILURE を「測った」と読んでいた |

- 緩めた試験、外した試験は無い。U27 の置き場の試験は 1 本も変えていない。

## 5. 設計担当に確かめてほしい読み方【提案】

指示の文から形が一つに決まらなかった所。どれも閉じた側に読んだ。

1. **B4 の置き場所**：実行者（`loop_executor`）ではなく、Controller の記録の所に置いた。どの実行者の RUNNER_FAILURE にも効く。理由の値は `TRIAL_STOPPED`（「Controller の止まった試行」の値）を、実行者の中で落ちた Run にも使う。
2. **B5 の後**：記録した後、`RunnerError` で run を止める（U18 の「まず記録、それから拒む」の形）。記録してそのまま次のやり直しに進む形にはしていない（規則に合わない報告は、評価の側の誤りなので、黙って進めない）。
3. **B7 の「分散 0」**：記録に欄が無いので、`ci_low_ppm == ci_high_ppm` と読んだ。v1 の分析にも v2 の分析にも当てる。幅が 1 ppm に満たない、分散 0 でない区間も拒むことになる（閉じた側。Controller は分散 0 を INCONCLUSIVE にするので、普通の道では出会わない【推測】）。
4. **B6 の厳しさ**：数として読めても、置き場の書く形でない値（`' 8'`・`'08'`・`'+8'`）は拒む。Q16 の表の `' 4'` は、前は別の確かめで拒まれていた。
5. **A2 の祖先**：確かめるのは置き場を作る時だけ（後の入れ替えは、root の同一性の確かめが拾う）。利用者は process の実の利用者（`os.geteuid()`）で見る。置き場の試験の継ぎ目（`_me`）は使わない（U27 の試験が、継ぎ目の呼ばれる回数に頼っているため）。
6. **A1 の比べ方**：`_joined` の形の claim は、記録の判断の `_joined` の形と比べる（`_plain` の形とは比べない）。

## 6. 限界

- **見えない字に入れない字**【決定：設計担当】：結合の字（Mn・Me・Mc。U+16FE4 を除く）と U+1D159 は入れていない。P130 #4 の「`Wèdecided`」（U+0300 を空白の代わりに置く形）と、結合の字を語の間に置く形は、今も通る。
- **Cn は Python の版に依る**：未割り当ての字の集まりは `unicodedata`（この Python では UCD 15.0）の版で決まる。新しい版で割り当てられた字は、Cn から外れる。
- **目に見える空白**：語の中の目に見える空白と改行（`deci ded`。P130 の表の 30 字）は、今までどおり通る（U24 の決定：空白は空白として運ぶ）。
- **言い換え**：P130 #6 の言い換えと続きの文は、決まった規則の外のまま。
- **見えない字のある文の言い直し**：文の切れ目に見えない字を置くと（`…format.`＋ZWSP＋`We decided…`）、`_joined` の形では 2 つの文が 1 つになり、記録の判断の言い直しでも拒む（閉じた側）。
- **2 つの名を持つ file**：置き場の書き込みは「一時の名を作り、本の名に link し、一時の名を消す」。link と消すの間に process が落ちると、名が 2 つ残り、その file は読めなくなる（一時の名を手で消すまで。閉じた側）。
- **書き込みの途中の読み手**（U30 で足した。P134 #3）：書き込みの途中（本の名への link と、一時の名を消す間）に、同じ置き場を別の process が読むと、「二つ目の名前」で拒まれる。書き込みが終われば読める。今は 1 つの process が順に使うので、起きない。
- **同じ device の同じ inode**：root の同一性は (st_dev, st_ino)。root を消した後に、同じ番号が別の directory に使い回されると、見分けられない【推測：走らせていない】。
- **祖先の確かめは作る時だけ**：作った後に祖先の mode や持ち主が変わっても、その時は拒まない。入れ替えは同一性の確かめで拾う。
- **B5 の外の食い違い**：artifact の規則の外の理由（時刻の前後など）で記録が作れない報告も、同じく止まった試行として記録する。その時、完了した Run の artifact の結び付きが、記録の無い試行の id に残ることがある（結び付きの前の確かめは「完了しなかった Run の artifact」だけ）。
- **`head_seq`**：`meta` の `head_seq` が数でない時は、今も `ValueError`（開けないが、整合性の誤りの型ではない）。指示の外なので変えていない【提案：同じ形に直す】。
- **置き場は分析を計算し直さない**：B7 は記録の値の形だけを見る。手で書いた分析の値そのものは、外の検査（`tools/check_analysis.py`）が見つける（Q16 2-2・2-3 のとおり）。

## 7. 赤・変異【実験】

- **赤**（凍結の木 `d8125ca` に、commit した試験の file を置いて走らせた。両 UID）：
  - UID 0 も UID 1000 も 57 failed、21 passed（落ちた試験の名は両 UID で同じ）。
  - 落ちた 57 本は、直す前の振る舞いで落ちる（P130 #1 の全字の回し、足した字、置き場の 4 つの直し、A3、B4、B5、B6 の 11 個の値、B7 の上が無限・幅 0）。
  - 通った 21 本は、次の 2 種類。
    - 対照（今までの振る舞いを固定する）：入れない字 4、祖先の mode が良い時 3、上限ちょうど、置き場そのものの失敗、ほかの無効の理由、良い区間の ADOPT、下の端が無限の 2 本（前からの規則で拒む）、記録の判断が見えない字を含む時の言い直し。
    - B8 の 7 本（Z01〜Z05 の場面）。code は前から正しく、試験が無かったもの（Q16 4-3〜4-5 のとおり）。変異で確かめた。
  - 開示：最初の赤（UID 0 だけ、試験の下書き）は 58 failed、19 passed だった。試験の側の誤り（計画の試行の数に、やり直しの枠を含む `planned_trials` を使っていた）で 2 本が別の理由で落ちていた。枠の数え方を直して 56 failed、21 passed。その後、B6 に値を 1 つ（`'²'`）足して 57 failed になった。
- **緑**（`25816d2`、両 UID）：新しい file と、U19・U27・U28・U24 の file を合わせて、両 UID とも 215 passed。
  - 直しの途中、関係する 27 file（UID 0）で 2 failed、819 passed。落ちたのは U19 の 1 本（期待を変えた。4 章）と、U27 の置き場の試験 1 本（祖先の確かめが試験の継ぎ目 `_me` を呼び、継ぎ目の呼ばれる回数に頼る試験がずれた）。後の方は、試験を変えずに、祖先の確かめを `os.geteuid()` で見る形に直して通した（5 章の 5）。
- **変異**（`25816d2`、`muts_p.py`、両 UID）：49 個。両 UID とも KILLED 49（SURVIVED 0、NOT APPLIED 0、両 UID で同じ結果）。どの走りも `SigIgn 0000000001001000`。
  - 自分の 44 個（M01〜M44）：A1 が 10、A2 が 18、A3 が 2、B4・B5 が 6、B6・B7 が 8。変えた所を一つずつ元に戻すか曲げたもの。走らせた試験は新しい file（M10 は U24 の file、M32 は U19 の file も）。
  - Q16 の 5 個（Z01〜Z05。`muts_q16.py` と同じ書き換え）：Q16 の 7 つの試験の file と新しい file で走らせた。Z01〜Z04 は、足した試験だけが落ちて死ぬ（Z04 は 2 本）。Z05 は、足した 2 本と B4 の 1 本で死ぬ。
  - 入れなかった変異：root の同一性を inode だけで比べる形（同じ device の中では、device だけを比べる M26 と違い、試験で違いを作れない。2 つの file system が要る）。
- 記録は証拠の `red/`・`green/`・`mutants/`。

## 8. 回帰・静的な検査・守るもの【実験】

- **回帰**：`25816d2` の git clone の中で、既定の集まり（`-m "not privileged and not sandbox and not simulation and not e5 and not e6"`。④と同じ。長い模擬は走らせ直していない）を、UID ごとに別の clone で走らせた。走りごとに自分専用の深い basetemp。SIGINT・SIGHUP を既定に戻す wrapper から（`SIGIGN 0000000001001000`）。
  - UID 1000：7148 passed、174 deselected、rc 0（964 秒）。
  - UID 0：7148 passed、174 deselected、rc 0（950 秒）。
  - 7148 は、U28b の後の 7070 に U29 の試験 78 を足した数。失敗 0。
  - 回帰は単位の最後に 1 回だけ走らせた。code の commit は `25816d2` で、その後の commit は文書だけ。
- **文書の commit の後**：文書を読む試験（`test_d116_stored_rules.py`・`test_d61_corrections_b.py`・`test_d65_corrections_b.py`・`test_d67_a_identity.py`）を両 UID で走らせた。両 UID とも 204 passed（10 章）。
- **静的検査**（`25816d2`）：ruff check、ruff format --check、mypy（454 file）、lint-imports（16 kept、0 broken）、secret_scan の worktree・index・commit。すべて rc 0。
- **守るもの**：
  - 守るクラスは 11 SAME（`ast_protected.py d8125ca`。Budget、_Ledger、OwnershipRegistry、_Claims、_Gate、_running、_exclusive、_invocation など）。
  - 守る file の差分は 0 行（`src/agent_core/types`・`src/agent_core/runtime`・`src/agent_core_supervisor`・`tests/prototypes`（c6_foundation を含む））。
  - `tests/support` の差分は 0 行（足してもいない）。
  - `docs/decisions/OWNER_DECISIONS.md`・`docs/STATUS.md`・事前登録は変えていない。
- 変えた file：`src` の 5 つ（`compaction.py`・`artifacts.py`・`loop_executor.py`・`controller.py`・`sqlite_results.py`）、U19 の試験 1 つ（期待 1 つ。4 章）、新しい試験の file 1 つ、この文書。
- 記録は証拠の `regression/`・`static/`。

## 9. 取り込みの章

- A（`impl/phase-2-evaluation` `71805fe`）とは、`git merge-tree`（`25816d2`）で衝突しない。
- B（`dev/weekend-e6-development` `47d16fc`）とは 27 file が衝突する。U29 の前の `d8125ca` でも同じ 27 file（A と B の間の違いで、U29 が変えた file は無い）。
- A・B の枝は触っていない（読んだだけ）。
- `docs/STATUS.md` は、`dev/post-sg1` の今までの単位と同じく、変えていない（U07 の 1.3 と 7 章）。取り込みの時の追跡の行【提案】：「U29：P130 と Q16 の直し（7b (iii) の `_joined`、見えない字に Cn・Co・Cs・U+FFFC・U+16FE4、置き場の `ArtifactRefusedError`・祖先・root の同一性・`st_nlink`、RUNNER_FAILURE は measured=False、規則に合わない報告はその回に記録、`v2_from_seq` の確かめ、置き場の ADOPT は有限の端と幅）。記録は `docs/reviews/U29_P130_Q16_FIXES.md`」。
- 記録の形式と外の契約：欄も種類も理由の値も同じ。変わるのは次の振る舞い。
  - RUNNER_FAILURE の試行の `safety.measured`（偽になる）と、その実験の判断（ADOPT にならない）。
  - 置き場が拒む ADOPT が増える（上が無限、幅 0）。
  - 開けない file が増える（`v2_from_seq` が置き場の書く形でない）。
  - 置き場（artifact）が拒む場面が増える（祖先、root の入れ替え、2 つの名）。
  - 見えない字の集まりが広がる（要約の照らしと、運ぶ文）。

## 10. 結果

- 直すことの 8 項は、どれも入れた（A1〜A3、B4〜B8）。
- 赤：凍結の木で 57 failed、21 passed（両 UID）。緑：215 passed（両 UID）。変異：49/49 KILLED（両 UID）。回帰：7148 passed、174 deselected、失敗 0（両 UID、clone の中）。
- 文書の commit の後の、文書を読む試験：両 UID とも 204 passed（commit の前の木と、commit の後の木の両方で走らせた）。
- 止めて相談する場面は無かった。記録の形式 v2 に欄も理由の値も足していない（B4 は今ある `UnmeasuredSafety.TRIAL_STOPPED` を使った）。事前登録は変えていない。
- 期待を変えた既存の試験は 1 本（4 章）。飛ばした試験、弱めた試験は無い。
- 設計担当に確かめてほしい読み方は 5 章の 6 つ。限界は 6 章。
- 費用 $0。CI・PR・実のモデル・有料 API・外の VM・E-5/E-6 の実行・特権の試験は無い。subagent は使っていない。
- push したのは `dev/post-sg1` と、証拠の `claude/u29-evidence` だけ。A・B は触っていない。
- 受け取っていないもの：P130 と Q16 の点検者の会話そのもの（読んだのは、証拠の枝の報告と道具）。④の途中の作業（WIP の commit は無かった）。
