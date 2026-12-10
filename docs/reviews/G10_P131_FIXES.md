# G10：P131 の直し、G06g-add1、G06g の残り

> 文書の状態：**DRAFT**（2026-12-10 UTC）。書いたのは Claude Code ①（main-dev）。⑤（pre-3a）が止まったので、①が⑤の枝 `dev/pre-3a` で残りを仕上げた。
> 元：設計担当の指示「G10」（証拠の `instruction/G10_instruction.txt` に全文）。
> 点検の報告：`agent-core-evidence` の `claude/p131-evidence` `b47f592`（P131）と `claude/q15-evidence` `7aba2c9`（Q15）。指摘の節だけを読んだ。
> 始めの木：`dev/pre-3a` `70ba7e3`。終わりの木：5.1。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【未確認】** は受け取っていない、または確かめられなかったこと。

## 1. 要約

- P131 の 5 つの指摘（中 1・低 4）と G06g-add1 を直した。G06g の文書の空いていた章（1・5.4・5.5 と、add2 の変異の数）は 6 章に書いた。
- 直し（3 章）：
  - **C-1（中）失効**：`close_failed` を挙げた PEP に印を付け、その PEP の ack は以後どれも数えない。`EGRESS_BLOCKED` はその世代まで、`PROCESS_STOPPED` は全部を確かめる。
  - **B（G06g-add1）**：印の folder の実際の親は、sticky でもそうでなくても、持ち主が P1 の uid か root でなければ `PARENT_NOT_PRIVATE`。
  - **C-2（低）**：G05 は孤立したサロゲートを G08 と同じに読む（`surrogatepass`）。`inspect` は `UnicodeEncodeError` を上げない。
  - **C-3（低）**：base64 は、並びごとに 2 つの字の集まり × 始まり 4 か所で戻し、空白を除いた文でも戻す。P131 の生き残り P04〜P06 を殺す試験を足した。
  - **C-4（低）復元**：`decide_restore` に、P1 が backup の外に持つ「証人の先頭の印」を必須の入力として足した。証人が印より後ろ・印と違えば止める（目録の位置が 0 でも）。印が無い・印が backup の位置より古い時は `WITNESS_HEAD_UNCONFIRMED` で止める。復元した世代が証人の floor を越えていれば `WITNESS_ROLLED_BACK`。
  - **C-5（低）復元**：復元した台帳を、届くすべての checkpoint で比べる。月の `confirmed` が前の checkpoint より下がれば（月が消えた時も）、また同じ台帳の seq に 2 つの hash があれば `WITNESS_INVALID`。
- C-4 と C-5 は、直し方が複数あり安全の強さが変わるので、指示のとおり止めて相談した。オーナーが両方とも「おすすめ（一番強い形／`confirmed` だけ）」を選んだ（2026-12-10、「よくわからないのでおすすめで」との答え）。設計担当の確認を 7 章に挙げた。
- 赤（`7fa07cc` の凍らせた木、両 UID で同じ）：C-1 10 failed、B 7 failed、C-2・C-3 94 failed、C-4 65 failed、C-5 22 failed（5.2）。
- 変異：71 個（C-1 11、B 11、C-2・C-3 20、C-4・C-5 29）が両 UID ですべて KILLED（5.4）。
- 回帰（git clone の中、両 UID）：`tests` 全体で UID 1000・UID 0 とも 8062 passed、141 deselected、失敗 0（5.5）。
- 静的な検査はすべて rc 0。lint-imports 14 kept。守る定義 11 SAME。A の既存の file・`tests/support`・`tests/prototypes`・`docs/decisions` は変えていない（5.6）。
- 外部の契約と記録の形式：既にある記録（証人の記録、目録、印の file、台帳）の形式は変えていない。新しく要るのは P1 側の「証人の先頭の印」の置き場所と形式で、取り込みの時に決める（9 章）。理由の名は `WITNESS_HEAD_UNCONFIRMED` を 1 つ足した。

## 2. 受け取ったもの・受け取っていないもの

- 受け取った：G10 の指示、`docs/reviews/STATUS_G06g.md`、`docs/reviews/G06G_Q15_FIXES.md`、P131 と Q15 の報告、P131 の probe と変異の script。
- **受け取っていない**【未確認】：
  - G06g-add1 の元の指示の文（G10 の指示の B の文だけで作った）。
  - ⑤の変異と赤の log（⑤の会話の中だけにある）。6 章の⑤の数は、⑤の報告のままで、①は確かめていない。
  - ②・③（点検の会話）の作業の中身。報告と証拠の枝だけを読んだ。

## 3. 直し

### 3.1 C-1：`close_failed` の後の ack（P131 #1、中）

- 前：`close_failed` を挙げた ack は数えない（`counted=False`）。しかし、同じ PEP の次の ack（次の失効のもの、または同じ世代の素のもの）は数え、確かめた世代を `max` で上げるので、前の失効まで `ENFORCED` になり、新しい Permit が出た。閉じられなかった接続は、まだ送れる。
- 後（`src/agent_core/safety/revocation.py`）：`RevocationBook` が、`close_failed` を挙げた PEP の実体を覚える（`_unclosed`）。
  - その PEP の ack は、世代を問わず数えない（理由は既にある `ACK_CLOSE_FAILED`。新しい理由の名は足していない）。
  - `EGRESS_BLOCKED` は、その世代までの失効を確かめる。印は残るので、その後の失効はまた (b) か (c) を待つ。
  - `PROCESS_STOPPED` は実体ごと外す（印も消える）。同じ役の新しい実体には印が無い。
  - 数えない ack の `started_before`・`close_failed` は、今までどおり照合の一覧に入る。
  - 印の前に `ENFORCED` になった失効は、そのまま。ほかの PEP の ack は今までどおり数える。
- 検証を通さない証拠（P131 6.1、INFO）は、この直しと重なる所だけ閉じた：印のある PEP では、`EGRESS_BLOCKED` でも `PROCESS_STOPPED` でもない種類は数えない。印の無い PEP では今までどおり（配線で `model_validate` を必ず通す。G09 の文書の 10 章）。
- 試験：`tests/unit/test_g10_p131_revocation.py`（13 件）。1 件目は P131 の場面そのもの（G06 の実の `SendGate`、閉じられない接続）。

### 3.2 B：G06g-add1（Q15 2-2・2-3・2-4）

- 後（`src/agent_core/adapters/spend_checkpoint_file.py` の `_check_dir`）：印の folder の実際の親（開いた folder の `..`）について、
  1. 持ち主が P1 の uid（`geteuid`）でも root でもなければ `PARENT_NOT_PRIVATE`（sticky の 1777 でも、0755 でも同じ）。
  2. sticky でなく、group か other が書ければ `PARENT_NOT_PRIVATE`（G06f のまま）。
- `..` を含む path は、何も開く前に `BAD_PATH`（G06g で入っていた）。
- Q15 の場面と、守っている試験：

| Q15 | 場面 | 守る試験 | G10 の前 |
|---|---|---|---|
| 2-2 | 相対の path | `test_g06g_q15_fixes.py::test_q15_2_2_a_relative_path_is_checked_against_the_real_parent`、`test_g10_add1_parent_owner.py::test_q15_2_2_a_relative_path_is_checked_against_the_real_parents_owner` | 前者は G06g で緑。後者（持ち主）は赤 |
| 2-2 | `..` を含む path | `test_g06g_q15_fixes.py::test_q15_2_2_a_path_with_dot_dot_is_refused`、`test_g10_add1_parent_owner.py::test_q15_2_2_a_path_with_dot_dot_is_refused_before_anything_is_opened`（3 通り、何も開かないことも見る） | 緑（G06g で入っていた） |
| 2-2 | symlink を通った path | `test_g10_add1_parent_owner.py::test_q15_2_2_a_symlinked_way_is_checked_against_the_real_parents_owner` | 赤 |
| 2-3 | sticky の親の持ち主が別の uid | `test_g06g_q15_fixes.py::test_q15_2_3_a_sticky_parent_of_another_uid_is_refused` ほか 2 件、`test_g10_add1_parent_owner.py::test_q15_2_4_a_parent_of_another_uid_is_refused_sticky_or_not[1777・1755]` | 緑（G06g で入っていた） |
| 2-4 | 0755・0700・0555 の親の持ち主が別の uid | `test_g10_add1_parent_owner.py::test_q15_2_4_a_parent_of_another_uid_is_refused_sticky_or_not[755・700・555]`、`test_q15_the_other_uid_owns_the_parent_really`、`test_root_is_not_p1_when_p1_is_another_uid` | 赤（G06g は限界として通していた） |

- `test_q15_the_other_uid_owns_the_parent_really` は、root で走る時は実際に `chown` する（Q15 の走らせ方と同じ）。root でない時は `chown` できないので、持ち主を差し替えて同じことを確かめる（skip はしない）。
- G06g の文書の 7 章の 1・8 章の 4（sticky でない親の持ち主は見ない、という限界と差）は、この直しで無くなった。親より上の folder を見ないこと（7 章の 2）は残る（preflight、G06g の 9 章の 1）。

### 3.3 C-2：孤立したサロゲート（P131 #2、低）

- 前：JSON の文字列に孤立したサロゲート（`\ud800` など）があると、G05 の `inspect` が窓を `encode()` して `UnicodeEncodeError` を上げた。G08 は `surrogatepass` で読んで落ちない。
- 後（`src/agent_core_egress/inspector.py`）：窓の hash と登録（`_keyed`）を、G08 と同じ `encode("utf-8", "surrogatepass")` にした。「拒む」ではなく「安全に扱う」を選んだ（指示はどちらでもよい。G05 と G08 の読み方を 1 つにそろえるため）。
- サロゲートの隣の canary・登録した秘密は、今までどおり見つかる。孤立したサロゲートを含む秘密も、G05 と G08 の両方で登録でき、見つかる。
- 試験：`tests/unit/test_g10_p131_textscan.py` の #2 の節（P131 の 3 つの本文を含む）。

### 3.4 C-3：base64 の前の字と途中の改行（P131 #3、低）

- 前：`base64_texts` は `[A-Za-z0-9+/_-]{12,}` の並びをそのまま 1 回だけ戻し、UTF-8 にならなければ捨てた。前に字が付くと 4 字の区切りがずれ、改行で切れると半分ずつになり、見つからなかった。
- 後（`src/agent_core_textscan/text.py`。G05 と G08 で同じ module）：
  1. **字の集まりごと**：標準（`+/`）と URL-safe（`-_`）の並びを別々に探す。前は、両方の字が混じる並び（`files/<url-safe の base64>` など）を捨てていた。
  2. **始まり 4 か所**：並びの 1〜4 字目から、それぞれ戻す。base64 の文がどこから始まっていても、どれかが 4 字の区切りに合う。
  3. **空白を除いた文でも**：空白らしい字（改行・空白・tab・U+2028・U+00A0 など、`drop_spaces` と同じ）を除いた文の並びも戻す。書いたままの文も今までどおり戻す（次の語をつなぐと、並びの最後の区切りが変わるため）。
  4. **UTF-8 でない所**：全部が UTF-8 なら、今までどおり全体を渡す。そうでなければ、UTF-8 でない byte で切った片のうち、8 字以上（`MIN_BASE64_TEXT`。canary と登録した秘密の下限と同じ）のものを渡す。
- P131 の表（前に付けたもの × canary・登録した秘密・`sk-ant-` の形）は、すべて G05 が拒み、G08 が `base64` の view で見つける。改行は、base64 のどの位置で切っても見つかる。
- P131 の生き残りの変異 P04〜P06 を殺す試験を足した（`test_p04_…`、`test_p05_p06_…`）。P07（G05 が戻した文のエントロピーも測る）は、P131 が同値に近いとしたもので、試験は足していない。
- 費用【実験：`green/c3_cost_{before,after}.txt`、256 KiB の合成の文、3 回の最小、1 台の上】：

| 文 | G05 前 → 後（秒） | G08 前 → 後（秒） |
|---|---|---|
| 普通の文 | 0.76 → 1.06 | 0.38 → 0.60 |
| 2 進の base64 | 0.91 → 1.42 | 0.44 → 0.65 |
| 文の base64 | 1.37 → 1.75 | 0.73 → 0.99 |
| 改行つきの文の base64 | 1.50 → 2.59 | 1.14 → 1.72 |

### 3.5 C-4：証人が backup の見た位置以上に巻き戻った時（P131 #4、低）

- 前：判定は「backup が見た位置」より下の巻き戻りしか見つけられなかった。証人だけが後ろを失うと（P131：backup は seq 5 まで、証人が 10 → 8・6・5）、使用済みの予算の下限が下がり（650 → 350 → 100）、失われた期間の世代の Permit を受けた。目録の位置が 0 の時は何も比べなかった。
- backup の中の情報だけでは、これは見つけられない。相談の結果（オーナーの選択、2026-12-10）、次の形にした（`src/agent_core/runtime/restore_gate.py`）：
  1. **P1 側の先頭の印**：`WitnessHeadMark{seq ≥ 1, record_hash}`。P1 が、backup で戻されない所に持ち、上げるだけの印（置き場所と形式は取り込みの時）。`decide_restore(…, seen_head=…)` の必須の引数（既定の値なし）。P1 が印を持たない時は `None` を渡す。
  2. 証人の先頭 < 印の seq → `WITNESS_ROLLED_BACK`。印の seq の記録の hash が違う → `WITNESS_FORKED`。目録の位置と印の両方を下限として比べる（目録の位置が 0 でも、印で比べる）。巻き戻りと分かれの両方が当たれば、両方を挙げる。
  3. 印が無い（`None`）、または印が目録の位置より古い → `WITNESS_HEAD_UNCONFIRMED`（新しい理由の名。E 21.4「最新を確かめられない時は止める」）。印と目録の位置が同じなら通る。古い印でも、hash の比べは行う。
  4. **世代**：復元した世代のどれかが証人の最後の `GENERATION_FLOOR` を越えていれば `WITNESS_ROLLED_BACK`（floor は世代を上げる前に証人に書く。G09 の 9.1 の 3 で承認済み）。印も一緒に巻き戻った時の、もう 1 つの手がかり。
  5. 新しい世代は「証人の floor + 1」（前は `max(復元, floor) + 1`。4 により、通る時は復元 ≤ floor なので同じ値）。
- 「使用済みの予算の下限を下げない」：巻き戻った証人では止まり、下限は渡さない（止めた時は直しの値を出さない、という G09 の決まりのまま）。
- 試験：`tests/unit/test_g10_p131_restore.py` の #4 の節（P131 の B2b・B3・B9 の場面を含む）。

### 3.6 C-5：短い台帳の分かれ・checkpoint の額（P131 #5、低）

- 前：台帳の hash を比べるのは、証人の最後の checkpoint の seq の 1 か所だけ。復元した台帳がそれより短いと、前の checkpoint で分かれていても「巻き戻り」として通した。checkpoint の月の額は、単調かを見なかった。
- 後（`restore_gate.py`）：
  1. **分かれ**：証人のすべての checkpoint のうち、復元した台帳が届く seq（≤ 先頭）で hash を比べる。1 つでも違えば `LEDGER_FORKED`（巻き戻りより先に見る）。台帳に無い seq は聞かない。
  2. **額**（`_holds_together` → `WITNESS_INVALID`）：月ごとの `confirmed` が、前の checkpoint より下がってはならない。前にあった月が後の checkpoint に無い時は 0 として数える（`confirmed` が 0 の月は消えてよい）。`held` は下がってよい（押さえ 400 を 80 で清算すると、`confirmed + held` は正しく下がる）。オーナーの選択（2026-12-10）。
  3. 同じ台帳の seq に hash の違う 2 つの checkpoint → `WITNESS_INVALID`（P131 6.3 の INFO。指示には無いが、同じ所なので入れた）。
- 下限に使うのは、今までどおり最後の checkpoint。
- 試験：同じ file の #5 の節（P131 の B4・B5 の場面を含む）。

## 4. 期待を変えた既存の試験（理由つき）

試験を外したり、弱めたりはしていない。変えたのは次の所だけで、どれも試験の中に理由を書いた。

| file | 試験 | 前 → 後 | 理由 |
|---|---|---|---|
| `test_g06g_q15_fixes.py` | `test_q15_2_4_a_closed_parent_of_another_uid_is_not_checked` → `…_is_refused` | 読める → `PARENT_NOT_PRIVATE` | B：限界を記していた試験。add1 で拒む |
| `test_g09_restore_gate.py` | helper `_decide`、`test_a_rolled_back_or_forked_witness_stops` | 印を渡さない → 証人の先頭を印として渡す | C-4：必須の引数 |
| 同 | `test_generations_take_the_restored_value_when_it_is_larger` → `test_a_restored_generation_larger_than_the_floor_stops` | 新しい世代 (51, 7, 10, 71) → `WITNESS_ROLLED_BACK` | C-4 の 4：復元の世代が floor を越えるのは、証人の巻き戻り |
| 同 | `test_the_generation_ceiling`、`test_every_reason_is_listed` | 上限を復元の世代で作る → 証人の floor で作る | C-4 の 4：復元の世代は floor を越えられない |
| 同 | `test_an_empty_witness_with_an_empty_backup` | 理由 2 つ → `WITNESS_HEAD_UNCONFIRMED` を加えた 3 つ | C-4 の 3：空の証人には印が無い |
| 同 | `test_equal_and_growing_values_hold_together`、`test_the_latest_checkpoint_is_used` | 後の checkpoint が 11 月を落とす → 11 月を残す（落とした形は `WITNESS_INVALID` を確かめる行を足した） | C-5 の 2：`confirmed` のある月が消えるのは、下がったことになる |
| `test_g06g_add2.py` | helper | 印を渡さない → 渡す | C-4 |

## 5. 結果

### 5.1 commit

- `7fa07cc`：C-1（src 1 file、試験 1 file）。push 済み（`70ba7e3 → 7fa07cc`）。
- `ca4aed4`：B・C-2〜C-5（src 4 file、試験 7 file）。
- 文書の commit と push の後の先頭は、証拠の `PROVENANCE.md` に書く。
- CI は走らせていない。PR は作っていない。

### 5.2 赤

- C-1：`70ba7e3` の src に試験だけを置いて、両 UID で **10 failed・3 passed**（通った 3 は対照）【確認：`red/c1_red_uid*.txt`】。
- B・C-2・C-3・C-4：`7fa07cc` の凍らせた木（離した checkout）に、終わりの形の試験の file だけを置いた。両 UID で同じ【確認：`red/`】。
  - B：**7 failed・25 passed**。
  - C-2・C-3：**94 failed・51 passed**。
  - C-4：**65 failed**（file の全部。前の関門には `seen_head` の引数が無いので、どの試験も `TypeError`）。
  - C-5：上の理由で中身の赤が見えないので、試験の file から印の引数だけを機械的に除いた写し（`sed` で 2 行を変える。手順は証拠の `README.txt`）で #5 の節を走らせた。**22 failed・9 passed**（31 件。通った 9 は、前から守られていた所と対照）。

### 5.3 緑

- G の試験の全部（26 file）：両 UID で **1805 passed**（`ca4aed4` の直前の木。その後の変更は試験の型の注釈だけ）【確認：`green/all_g_green_uid*.txt`】。

### 5.4 変異（変えた所だけ、両 UID）

`ca4aed4` の木で走らせ直した結果【確認：`mutants/*_mut_uid*.txt`】。commit の前の走りは `mutants/before_commit/`、その前の走りは `mutants/first/` に残した。

| 組 | 数 | 結果 | 中身 |
|---|---|---|---|
| C-1（`muts_c1.py`） | 11 | 11 KILLED | 印を付けない、後の ack を数える、block を数えない、block で印を消す、ほか |
| B（`muts_b.py`） | 11 | 11 KILLED | 持ち主を sticky の時だけ見る（G10 の前の形）、root・P1 を拒む、字面の親、ほか |
| C-2・C-3（`muts_c23.py`） | 20 | 20 KILLED | T01〜T17、P131 の P04・P05・P06 |
| C-4・C-5（`muts_c45.py`） | 29 | 29 KILLED | G01〜G17（印・世代）、L01〜L12（checkpoint） |

- 途中の生き残りと直し：
  - C-2・C-3 の 1 回目：T17（ちょうど 8 字の片を渡さない）が両 UID で生き残り → 境界の試験を `test_the_shortest_text_that_can_be_found_is_given_after_a_prefix` に足した。
- 同値として一覧に入れなかったもの：C-5 の「月ごとの額を、前の checkpoint でなく今までの最大と比べる」（下がれば即 `WITNESS_INVALID` なので、通る履歴では同じ）。
- ⑤の前の変異の一覧（G02〜G09）は走らせ直していない（軽い形：変えた所だけ）。P131 の P08〜P16 のうち、P10 は書き換えた行なので当てはまらない（同じ中身を `muts_c45.py` の変異 G05 として入れた）。

### 5.5 回帰（git clone の中、両 UID）

`ca4aed4` を、それぞれの UID が持ち主の git clone の中で、`tests` 全体を 1 回ずつ走らせた（印は `not privileged and not sandbox and not simulation and not e5 and not e6`）。

| UID | clone の head | 結果 | rc | SigIgn | 時間 |
|---|---|---|---|---|---|
| 1000 | `ca4aed4`（持ち主 UID 1000） | 8062 passed、141 deselected、失敗 0 | 0 | `0000000001001000` | 629 秒 |
| 0 | `ca4aed4`（持ち主 root） | 8062 passed、141 deselected、失敗 0 | 0 | `0000000001001000` | 632 秒 |

- wrapper は SIGINT と SIGHUP を既定に戻す（前 `…1001`、後 `…1000`）。basetemp は走りごとに自分専用の深い folder（親は 0700）。走りの後の `/tmp` は 1777 のまま。
- E-5 の 41 試験は走らせていない（log の `E5_NOT_RUN`）。E-6、特権、sandbox、simulation の印の試験も外した（141 deselected）。
- ⑤のこれまでの回帰は file の一覧（既定の 68 file と G の試験）で、`tests` 全体ではなかった。この枝で `tests` 全体を走らせたのは今回が初めて。`70ba7e3` の時の全体の数は取っていない（比べる相手は無い）。
- この後の commit は文書だけ（`docs/reviews` の 4 file）。code と試験は `ca4aed4` のまま。

### 5.6 静的な検査・守るもの

`ca4aed4` で【確認：`static/`】：

- ruff rc 0、ruff format（464 file）rc 0、mypy（464 file）rc 0、lint-imports **14 kept・0 broken**、secret_scan（index・commit・worktree）rc 0。
- 守る定義 11 個（`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation`、`c6_foundation` を含む）：`70ba7e3` と AST が同じ（11 SAME）。
- `70ba7e3..ca4aed4` で変えた file は 12 個（src 5・試験 7）。A の元（`68d2f72`）にある file は 0 個。`tests/support`・`tests/prototypes`・`tests/pre3a_support`・`docs/decisions` の差は 0。
- A（`impl/phase-2-evaluation` `71805fe`）との `git merge-tree`：rc 0（衝突なし）。

## 6. G06g の残り（A）

`docs/reviews/G06G_Q15_FIXES.md` の空いていた章を、ここに書く（その文書の該当の所から、ここを指した）。**⑤の数は⑤の報告のまま**で、log は⑤の会話の中だけにあり、①は確かめていない【未確認】。①が確かめたものは、そう書いた。

### 6.1 G06g の要約（その文書の 1 章）

- Q15（G08b・G06f の点検。中 0・低 0、指摘 5）の決定 1〜3 を直した：
  1. 印の置き場の親を、path の字面でなく実際の親（開いた folder の `..`）で見る。`..` を含む path は `BAD_PATH`。sticky の親は、持ち主が P1 か root でなければ `PARENT_NOT_PRIVATE`。
  2. 文字の種類が 2 つ未満の秘密は登録しない（`SECRET_TOO_WEAK`、G05 と G08）。
  3. 印の版 `v` を MAC の中に入れ、版 1 だけを読む。
- commit：直し `aa19ab0`、試験 `2d5dd45`・`69ae453`・`19eb09f`（新しい試験 34 件）。add2（G09 の台帳の直しの記録と報告）は `1ab7073` と試験 `ddae476`、文書 `3a85523`・`9924e0f`。
- 赤（⑤の報告）：Q15 は両 UID で 15 failed・13 passed。add2 は両 UID で 8 failed。
- 残っていた限界のうち、sticky でない親の持ち主（Q15 2-4）は G10 の B で閉じた（3.2）。
- 【確認：①】G06g と add2 の試験は、G10 の終わりの木でも通る（5.3 の 1805 件に入る。期待を変えた 1 件は 4 章）。

### 6.2 G06g の変異（その文書の 5.4）【⑤の報告、未確認】

- 両 UID、`-x` なし：G06g 17、写し 6、G06e 19、G08c 43 は、どれも KILLED。G06f は 15 KILLED（4 は当てはまらない）。
- ①は走らせ直していない（変異の定義の file を受け取っていない。その文書の 4.2・4.3 には名前の一覧だけがある）。
- G10 で `_check_dir` と `base64_texts` を書き換えたので、⑤の変異のうちこの 2 か所のものは、もう当てはまらない【推測】。G10 の変異（5.4 の B と C-2・C-3）が同じ所を覆う。

### 6.3 G06g の回帰と静的な確かめ（その文書の 5.5）

- ⑤の静的な検査は `19eb09f` まで（ruff・mypy・lint-imports 14 kept・守るクラス 11 SAME・merge-tree rc 0）【⑤の報告】。`ddae476` 以降と回帰は、⑤は走らせていない。
- ①は、G10 の直しの後にまとめて 1 回走らせた（指示のとおり）。G06g と add2 の commit を全部含む木なので、5.5 と 5.6 がその結果になる。

### 6.4 add2 の変異（⑤の言う「10.5」）【⑤の報告、未確認】

- `G06G_Q15_FIXES.md` に 10 章は無い（⑤は add2 の章を書く前に止まった）。add2 の決定は G09 の文書の 9.1 に、実装は `restore_gate.py` の `ledger_corrections`・`correction_record()`・`report()` にある。
- add2 の変異 13 個は、両 UID ですべて KILLED。前の試験だけで L01〜L04 を走らせると、L01・L03・L04 が生き残る（新しい試験 `test_g06g_add2.py` が埋めた穴）。
- 【確認：①】`test_g06g_add2.py` は G10 の終わりの木で通る（helper に印を足した。4 章）。

## 7. 確認してほしい読み（判断を仰ぐ点）

1. **C-1：`EGRESS_BLOCKED` の後も印を残す**。block はその世代までを確かめるだけで、次の失効ではまた (b) か (c) を待つ。緩い読み（block で印を消し、後の ack をまた数える）は採らなかった。閉じられなかった接続が、block の後に閉じたかどうかを帳簿は知らないため。
2. **C-4：印を必須にし、無ければ止める**（オーナーの選択）。host ごと失った復元では P1 側の印も無いので、オーナーが印を与える手順が要る（9 章）。印を任意にする形（無ければ今のまま進む）は採らなかった。
3. **C-4：印が目録の位置より古い時も止める**。印は「P1 が知る一番新しい先頭」なので、backup が見た位置より古ければ、最新を確かめたことにならない。これには、印を「証人に足す前に」上げる順（9 章）が要る。足した後に上げる順だと、その間の crash で印が 1 つ遅れ、正しい復元が止まる。
4. **C-4：復元の世代が floor を越えたら止める**。「floor は世代を上げる前に書く」（G09 9.1 の 3）が守られている前提。守られていなければ、正しい復元が止まる。
5. **C-5：`confirmed` だけを見る**（オーナーの選択）。**前にあった月が消えた時も下がったと数える**。checkpoint が古い月を落とす作りにすると、復元が止まる（9 章）。⑤の試験 2 件の data がこの形だったので、11 月を残すように変えた（4 章）。
6. **C-5：同じ台帳の seq の 2 つの hash を `WITNESS_INVALID` にした**（指示の外、P131 の INFO）。
7. **C-2：拒まずに、G08 と同じに読む**。孤立したサロゲートのある本文そのものは、G05 を通る（中身に見つかる物が無ければ）。
8. **C-3：空白はすべて除く**（改行だけでなく、空白・tab・ほかの空白らしい字）。指示は「改行」。広い方にした（費用は 3.4 の表）。
9. **C-3：UTF-8 でない byte で切り、8 字以上の片だけを渡す**。canary か登録した秘密の下限を 8 より下げる時は、`MIN_BASE64_TEXT` も下げる（試験 `test_the_shortest_text_…` が 3 つの下限の関係を見る）。

## 8. 限界・残ること

1. **C-1**：帳簿はまだメモリの中だけ（G09 の 8 章の 1）。P1 の再起動で `_unclosed` の印も消える。Journal に記録して読み戻す時に、この印も含める（9 章）。
2. **C-1**：`EGRESS_BLOCKED`・`PROCESS_STOPPED` の送り手は確かめていない（G09 の 8 章の 2 のまま）。
3. **B**：親より上の folder は見ない（preflight、G06g の 9 章の 1）。folder の確かめと file の開きの間（G06g の 7 章の 3）も残る。
4. **C-3**：見つけないもの【確認：読んだ。試験は足していない】。
   - base64 の文の後ろに字が付き、最後の区切りが 4 字に満たない時、端の 1〜2 字が壊れる（canary の最後の字が欠ける）。4 字の区切りで終わっていれば見つかる（試験あり）。
   - 空白でない字（`.`・`,` など）で切った base64。base64 の中の base64、16 進、base32、圧縮（G08c の 7 章のまま）。
   - 戻した文の中の書式の字（ゼロ幅の空白など）は除かない（前から）。
5. **C-4**：印そのものが、証人と一緒に、目録の位置以上の同じ所まで巻き戻った時は、世代が floor を越えていなければ見つからない。印の置き場所を証人とも backup とも別にすることが前提（9 章）。
6. **C-4**：証人の実の adapter はまだ無い。Fake で確かめた（G09 の 8 章の 5 のまま）。
7. **C-5**：`held` は比べない。`confirmed` が上がり `held` が下がる形で合計を下げる偽の checkpoint は通る（下限は、復元・最後の checkpoint・割り当ての和の最大なので、割り当てが証人にある限り予算は戻らない。P131 の B7）。
8. 変異と緑は `ca4aed4` の木。回帰は 5.5 の木。⑤の前の変異の一覧は走らせ直していない。

## 9. 取り込みの時にすること（G09 の 10 章に足す）

1. **P1 側の証人の先頭の印**：置き場所（backup で戻されず、証人とも別の所）、形式（seq と記録の hash）、上げる順（証人に足す前に、足す記録の seq と hash で上げる。足せなかった時は同じ記録を足し直す）を決める。印を失った時にオーナーが与える手順も決める（7 章の 2）。
2. `decide_restore` を呼ぶ所（Restore Manager）で、印を読んで渡す。印が無ければ `None`。
3. checkpoint は、`confirmed` のある月を落とさない（7 章の 5）。
4. `RevocationBook` を Journal に記録する時、`_unclosed` の印も記録し、読み戻す。IPC の証拠は必ず `model_validate` を通す（3.1）。
5. 印の folder の親の持ち主の条件（3.2）を、配備の文書と preflight に書く。
