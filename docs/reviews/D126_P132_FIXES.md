# D126：P132 の直し（kill の窓、材料の file の作り方、文書の訂正、FC-01 の早い状態）

> 文書の状態：**DRAFT**（開発の側の記録。独立の審査は受けていない）。D125b の文書（`docs/reviews/D125B_P128_IDENTITY_FC01.md`）の続き。
> 作成：2026-12-09（Claude Code ①、main-dev）
> 対象：A `impl/phase-2-evaluation`、B `dev/weekend-e6-development`
> 凍結の木：A `59cd592`、B `be411ff`（始める前に remote の A・B がこの SHA のままであることを確かめた）
> 入力：D126 の指示文（`evid/instruction/D126_instruction.txt`）、P132 の報告（`claude/p132-evidence` `e2999df` の `reviews/p132/P132_REPORT.md` と `scripts/`）
> 費用 $0。CI・有料 API・本物のモデル・外部 VM・E-5/E-6 の実行・特権の試験・PR はしていない。秘密は書いていない。守る部品・`tests/prototypes/c6_foundation`・`e6_c6.py` は変えていない（6 章）。

確かめた事実と推測を分けて書く。推測や未確認のものは、そう書く（8 章）。

## 0. まとめ

| 指示 | したこと | 結果 |
|---|---|---|
| 1. P132 #1（中）：kill の窓 | case の窓を prepare の前からにした。どの窓にも入らない kill を記録し、判定が FAIL にする。J・C の case の窓の kill も分類する（調べて分かった穴） | 1 章。試験 W-1〜W-6、K-1〜K-4 |
| 2. P132 #2（低）：MB-9 | `run-evidence.json` を `O_CREAT\|O_EXCL` の 1 回で作り、既にあれば `TrustError`。`lexists` の確認はやめた | 2 章。試験 R-1〜R-3。MB-9 を殺す |
| 3. 文書だけ | V-10 の赤、行の番号を qualname に、A の `decode_export` の説明 | 3 章 |
| 4. できれば：FC-01 の CONFIRMED・ATTACHED | 偽の世界の supervisor の上で走らせ、`removal` の行が無いことを確かめた。coordinator を通す形は作らなかった（理由は 4 章） | 4 章。試験 E-1 |

- 変異：A 6 個、B 9 個。両 UID で全部殺した。P132 の生き残り K1・MB-9 を含む（5 章）。
- 全体の回帰と静的な検査は 6 章。判断を仰ぐ点は 9 章。

## 1. P132 #1：case の窓と、case の間・最後の case の後の kill は、どれかの case が読むか、run を落とす【確認済み。run の両端の幅は D127 で直した】

> D127 の訂正（P133 #1・#4）：この章の題は、D126 の時点では「どの kill も、どれかの case が読むか、run を落とす」だった。言い過ぎだった。D126 の木で読んでいたのは、coordinator が数え始めた時（run 自身の準備の後）から、run の終わりの読み取り（`finish` の前）まで。run の始まりから数え始めるまでの幅と、`finish` の中の幅は誰も読んでいなかった。D127 で、`run_e6` の最初から `finish` の後までを読むようにした（`docs/reviews/D127_P133_FIXES.md`）。下の 1.2 の表は D126 の時点の作り。

### 1.1 何が開いていたか

- D125b で、B の偽の kill の観測（`e6_fc08.CgKills`）を、聞かれた時間の幅だけ答えるようにした。
- case の窓は収集（`collect_case_execution`）の始めからで、prepare はその前だった。FC-01 の receipt を止める supervisor の kill は FC-01 の prepare の中で起きるので、どの case の窓にも入らなかった（P132 #1）。
- case と case の間の余計な kill は、誰も読まなかった。D125b の前の木（`a9a3dd7`）では、後の FC-08 が世界の全部の kill を見て FAIL にしていた。
- 調べて分かったこと（P132 に無い）：判定（`e6_cases._judge`）は、group が J・C の case（C-01 など）の実行の `kills` を読んでいなかった。population の側で判定するので `_evaluate_case` を通らないため。窓を case ごとにすると、C-01 の窓の中の余計な kill は誰も FAIL にしない。凍結の B `be411ff` で確かめた（W-3 の C-01 の 2 行が赤）。

### 1.2 直し

| 所 | 木 | 中身 |
|---|---|---|
| `e6_coordinator._run_one` | B | case の窓の始まり（`window_ns`）を prepare の前にとり、収集に `since_ns` で渡す |
| `e6_coordinator._run_e6` | B | 「まだどの case も読んでいない最初の時刻」（`kills_unread`）を持つ。収集した実行が読んだ所まで進める（実行が残らない case の分は進めない） |
| `e6_collect.collect_case_execution` | B | `outside_since_ns` から窓の始まりの直前までの kill を、窓の外の kill として同じ実行に記録する（`outside_kills`） |
| `e6_coordinator._read_final` | B | 最後の case の後の kill を、run の終わりの読み取り（finalization の `p1_final_reading` の段）で 1 回読み、最後に収集した実行に記録する。読めなければ run は UNCONFIRMED（受入の結果を使わない） |
| `e6_cases.kill_problems` | A → B | `operation` が `KILL_OUTSIDE_EVERY_WINDOW` の `KillObservation` は、target や帰属が何でも FAIL（「a kill outside every case's window (target)」） |
| `e6_cases._judge`・`_window_kills` | A → B | group J・C の実行の `kills` にも D66-03 の分類（`kill_problems`）をかける |

- 窓の外の kill の記録は `KillObservation(run_id, target, None, None, None, None, KILL_OUTSIDE_EVERY_WINDOW, 0)`。帰属（receipt・episode・actor・inode）は作らない。型は今ある `KillObservation` のままで、`run-evidence.json` の符号化（閉じた型の集まり）は変えていない。
- 窓の中の kill の扱いは D66-03 のまま：自分の記録の target は受け入れ、ほかの承認済みの receipt の target は帰属が無ければ UNCONFIRMED、どの receipt のものでもない target は FAIL。
- `CgKills` 自体は変えていない（聞かれた幅を答えるだけ。docstring に、run の全部を読むのは coordinator の役目と書いた）。

### 1.3 「FAIL」が 3 つの所でどう見えるか【確認済み、W-3 の `_fails`】

余計な kill がある run では：

1. run 自身の受入（`RunReport.acceptance`）が FAIL で、理由に case の名と kill の理由が入る。P132 が「凍結の B では FAIL」と書いたのはこの結果（`make_real_world` の `report.verdict`）。
2. 権威の独立の replay（`bundle.replay`）が FAIL で、同じ理由を持つ。
3. 正式の判定（`formal_acceptance`）は、replay が PASS でない bundle を受け入れない今までの決まりのとおり、UNCONFIRMED「the independent replay is not complete」に replay の FAIL の理由を付けて返す。**きれいな終わり（理由が合成の 1 つだけの UNCONFIRMED）ではない**が、結果の語は FAIL ではなく UNCONFIRMED。これは D126 の前からの作りで、変えていない（9 章の 2）。

### 1.4 試験と赤

| 試験 | 中身 | 凍結の木での結果（両 UID） | 今 |
|---|---|---|---|
| B `test_d126_kill_windows.py` W-1 | 形 (d) の kill は FC-01 の止めの 1 つで、FC-01 の実行がそれを持つ（指示の (a)。変異 K1 を coordinator 経由で殺す（指示の (c)）） | B `be411ff`：赤 | 緑 |
| 同 W-2 ×2 | 形 (c)・(d) で、どの kill もちょうど 1 つの実行にある。窓の外の印は無い。きれいな終わり | (d) が赤、(c) は held | 緑 |
| 同 W-3 ×11 | 余計な kill（承認の無い cgroup）を、窓の中（C-01・FC-01・FC-08 の prepare と drive）と窓の外（case の間、最後の case の後）に入れる。どれも FAIL（指示の (b)） | 窓の外 4 件と、C-01 の 2 件、FC-01・FC-08 の prepare の 2 件が赤。FC-01・FC-08 の drive の 3 件は held | 緑 |
| 同 W-4 | 窓の外では、承認済みの target（FC-01 自身の target）の kill も FAIL | 赤 | 緑 |
| 同 W-5 | `outside_kills` の幅と印。空の幅では観測に聞かない | 赤（関数が無い） | 緑 |
| 同 W-6 | run の終わりに観測が答えられない時、run は UNCONFIRMED（理由つき） | 赤 | 緑 |
| A `test_d126_kill_outside_windows.py` K-1 ×3・K-2・K-3 | 判定：窓の外の印は target・帰属が何でも FAIL。対照は窓の中の同じ target（PASS・UNCONFIRMED・FAIL） | A `59cd592`：赤（印の定数が無い） | 緑 |
| 同 K-4 ×2 | 判定：C-01・J-01 の実行の `kills` に承認の無い target があれば FAIL | 赤 | 緑 |

- まとめ：B `be411ff` で `test_d126_kill_windows.py` は 13 failed・4 passed。A `59cd592` で `test_d126_kill_outside_windows.py` は 7 failed（`evid/red/kill_windows_frozenB_uid*.txt`、`kill_rule_frozenA_uid*.txt`）。
- 既存の試験の期待は変えていない。coordinator を使う B の 34 file（477 件）は直しの後も緑（`evid/green/kill_windows_B_uid*.txt`）。
- 直しの途中で落ちた既存の試験 2 件と、その対応（期待は変えていない）：
  - `test_d121_b_run_returns.py`（`_run_e6` の return の数）：入れ子の関数に `return` を足したため。module の関数（`_read_final`）に出した。
  - `test_d70_b_mutations.py`（どの境で失敗しても PASS にならない）：run の終わりの kill の読み取りが失敗すると PASS のままだった。失敗を記録して UNCONFIRMED にした（W-6）。

## 2. P132 #2：`run-evidence.json` は 1 回で作る【確認済み】

- 直し（A `e6_trust`、B へ cherry-pick）：`lexists` の確認をやめ、`os.open(…, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)` の 1 回だけにした。`FileExistsError` は `TrustError`「the replay wrote run-evidence.json into the retained evidence」にして出す（ほかの拒否と同じ型。文言は D125b の V-12 と同じ）。
- 設計担当の前の判断（D125b 11 章の 2「MB-9 は同じ意味の変異として残す」）は取り消し。D125b の文書の 7.1 と 11 章に訂正を書いた。
- 試験（A `test_d126_material_race.py`）：
  - R-1 ×3（new）：権威が作成の `os.open` を呼ぶ直前に、別の手が同じ名前に file を置く（ただの file、外の file への hard link、外の file への symlink）。どれも `TrustError`、bundle は無し、外の file は書き換わらない、保持は残らない。
  - R-2（held）：別の手が無ければ bundle ができる（作成の `os.open` は 1 回）。
  - R-3（new）：source の上で、作成は 1 回の排他の open で、その前に `lexists` が無い。
- 赤：凍結の A `59cd592` で 4 failed・1 passed（両 UID、`evid/red/material_race_frozenA_uid*.txt`）。R-1 の 3 件は `FileExistsError` が外に出る。
- 場面の作り方：指示は「`lexists` の直後に別の手が file を置く場面」。`lexists` をやめたので、同じ場面を「権威の作成の `os.open` の直前」として作った（P132 の `test_p132_item3_mb9.py` は `lexists` を包むので、今の木では場面が起きない）。

## 3. 文書の訂正（指示の 3）【確認済み】

| 所 | 訂正 |
|---|---|
| D125b 1.2 の赤の表 | V-1〜V-10 は「35 failed」ではなく **36 failed・6 passed**。今の file を凍結の A `8f4b7ce` で走らせ直した（両 UID、`evid/red/values_v1_v10_frozenA8f4b7ce_uid*.txt`）。V-11・V-12 も合わせると 41 failed・6 passed（`values_all_frozenA8f4b7ce_uid*.txt`） |
| D125b 4 章、D125 6.3・8 章 | `e6_c6.py:1137` を、qualname と行の文（`Pipeline._dispose.<locals>.step` の `return False, None`）に書き直した |
| D125b 1.1 | A の `e6_formal_world.install_replay` の `decode_export` は試験の世界の代わりで、export を読む本物の decoder は B の `e6_replay.decode_export` だけ、と書いた |
| D125b 7.1・11 章 | MB-9 の判断の取り消し（2 章） |

- OWNER_DECISIONS の D125b-1 の行にも `e6_c6.py:1137` がある。決定の時の文言なので変えていない（AGENTS.md：この file は明示の承認なしに変えない）。9 章の 3。

## 4. FC-01 の CONFIRMED・ATTACHED の形（指示の 4）【確認済み、E-1】

- 試験 B `test_d126_fc01_early_states.py` E-1 ×3：`e6_fc08` の偽の世界（偽の sandbox と cgroup、本物の supervisor）で、FC-01 の receipt をその状態まで進め、fault（parent の消去）をかけ、期限と猶予を過ぎさせる。封じた diagnostic の記録を読む。

| 始めの状態 | 終わりの状態 | `removal` の行 |
|---|---|---|
| CONFIRMED | KILL_UNCONFIRMED | 無い |
| ATTACHED | EXPIRED_UNSEEN | 無い |
| KILL_REQUESTED（対照。D125b の形） | KILLED | `closed_target` の 1 行 |

- 終わりの状態は、どれも FC-01 のその状態の期待（`CASES`）に入っている。D125b の 5.1 で source から読んだこと（supervisor が `removal` の行を書くのは閉じた target を消す所だけ）と合う。
- 新しい試験だが、前からの事実を確かめるもので、凍結の木での赤は無い（補助の関数 `start_fault_receipt` が無いので、凍結の木では走らない）。
- **coordinator を通す形（run の全体で判定まで）は作らなかった。** 試して分かった理由：
  - CONFIRMED：FC-01 の receipt が KILL_UNCONFIRMED のまま残る。supervisor は止めが確かめられない間、新しい受付を拒むので、後の FC-08 が「not in the authorized phase during_stop」で走れない。FC-01 を最後に回すと、今度は FC-08 の止めが先に未確認になり、FC-01 の登録が拒まれる。
  - ATTACHED：receipt は止めを経ずに EXPIRED_UNSEEN になる。承認した probe の枠は「止めの間」（`during_stop`）なので、probe が境で拒まれる。別の枠と別の順の plan が要る。
  - どちらも、今の形 (d) の plan（C-01 → FC-01 → FC-08）とは別の run の形を 2 つ作ることになる。指示の「重ければ止めて理由を書く」に当たると判断し、supervisor の水準の試験にした。
- `e6_fc08` の直し：FC-01 の準備を module の関数 `start_fault_receipt(w, receipt, attempt, upto)` に出した（`fc08_run` の plan は今までどおり KILL_REQUESTED だけ）。

## 5. 変異【確認済み、`evid/mutants/`】

変えた所に関係するものだけ（RULE-LIGHT-1）。両 UID で同じ結果。どの pytest も SigIgn `0000000001001000`。

### 5.1 A（6 個、全部殺した）

| 変異 | 中身 | 殺した試験 |
|---|---|---|
| MB-9（P132 の生き残り） | `O_EXCL` を `O_TRUNC` に | R-1 ×3、R-3、V-12 ×2 |
| MB-9n | `O_TRUNC` にして `O_NOFOLLOW` も外す | 同じ |
| MB-11 | 既にある file を `TrustError` にしない（`FileExistsError` のまま） | R-1 ×3、R-3、V-12 ×2 |
| MK-1 | 窓の外の印を読まない | K-1 ×3、K-2 |
| MK-2 | J・C の実行の kill を分類しない | K-4 ×2 |
| MK-3 | J・C の実行の反する kill で落とさない | K-4 ×2 |

### 5.2 B（9 個、全部殺した）

| 変異 | 中身 | 殺した試験 |
|---|---|---|
| K1（P132 の生き残り。試験の選びに F-4 を入れていない） | kill の観測が何も答えない | W-1、W-2 (d)、W-3 ×11、W-4（14 件） |
| MW-1 | 窓を prepare の後からに戻す | W-1、W-2 (d)、W-3 の prepare の 3 件 |
| MW-2 | 窓の前の幅を読まない | W-3 の case の間の 2 件、W-4 |
| MW-3 | 最後の case の後を読まない | W-3 の最後の後の 2 件、W-6 |
| MW-4 | 窓の外の kill を、ただの target として記録する | W-3 の窓の外の 4 件（理由の文が違う）、W-4、W-5 |
| MW-5 | 読んだ所まで進めない | W-1、W-2 (d)、W-3 の 2 件 |
| MW-7 | 終わりの読み取りの失敗を受け入れる | W-6 |
| MW-8 | J・C の実行の kill を分類しない（B の判定） | W-3 の C-01 の 2 件 |
| MW-9 | 窓の外の印を読まない（B の判定） | W-3 の窓の外の 4 件、W-4 |

- 入れなかった変異：窓の前の幅の終わり（`started_ns - 1`）を 1 ns ずらすもの。同じ ns の kill を試験で作れない【推測：実の差は出ない】。

## 6. 回帰と静的な検査

### 6.1 全体の回帰（git clone の中、両 UID、単位の最後に 1 回）

| 木 | commit | UID 1000 | UID 0 |
|---|---|---|---|
| A | `d89930a` | 7454 passed、失敗 0 | 7454 passed、失敗 0 |
| B | `2c066bc` | 8269 passed、失敗 0 | 8269 passed、失敗 0 |

- A の D125b の時（`a87cf1e`）は 7442。増えた 12 は D126 の試験（R ×5、K ×7）。
- B の D125b の時は 8237。増えた 32 は D126 の試験（R ×5、K ×7、W ×17、E ×3）。
- どの pytest も SigIgn `0000000001001000` を記録した。走りごとに自分専用の深い basetemp を使い、終わった後に消した。
- 1 回目の走りは、A の UID 1000 の途中で自分で止めた（mypy が新しい試験 2 件の書き方を指摘し、試験の file を直すことにしたため）。止めた走りの記録は `evid/regression/stopped/` に残した。上の表は、直した後の最後の commit での走り。

### 6.2 静的な検査と守る部品

- ruff、ruff format、mypy（strict）、lint-imports（10 kept）：A `d89930a`・B `2c066bc` とも通る（`evid/static/static_a.txt`、`static_b.txt`）。
- 守る部品（`src/agent_core/types`、`src/agent_core/runtime`、`src/agent_core_supervisor`、`e6_harness`・`e6_observations`・`e6_evidence`、`tests/prototypes`）と `e6_c6.py` の、凍結の木からの差分は A・B とも 0 行（`evid/static/protected.txt`）。

## 7. commit・SHA・patch-id

| A | B | 中身 | patch-id |
|---|---|---|---|
| `e47016b` | `a95d948` | P132 #2：`run-evidence.json` を 1 回で作る、`TrustError`（R-1〜R-3） | 同じ |
| `bc97552` | `53bdb72` | P132 #1（判定）：窓の外の kill は FAIL（K-1〜K-3） | 同じ |
| `73fc6a5` | `a373e79` | P132 #1（判定）：J・C の case の窓の kill も分類（K-4） | 同じ |
| — | `bfd9789` | P132 #1（B）：窓は prepare の前から、窓の外の kill の記録（W-1〜W-6） | B だけ |
| — | `7842b2f` | 指示の 4（B）：FC-01 の早い状態（E-1）、`start_fault_receipt` | B だけ |
| `d89930a` | `688f6c5` | 試験だけ：R-1 の見張りの書き方（mypy） | 同じ |
| — | `2c066bc` | 試験だけ（B）：W-3 の見張りの書き方（mypy） | B だけ |
| `84550d6` | `6d8b152` | 文書だけ：この文書、D125b・D125 の記録の直し、STATUS | 違う（STATUS の文脈が A・B で違う） |
| その次の commit | 同（cherry-pick -x） | 文書だけ：B の回帰の結果をこの文書に足す | — |

- B への移しは `cherry-pick -x`。patch-id の一覧は `evid/static/patch_ids.txt`。
- push は A・B とも普通の push。push の前に remote の head が凍結の SHA のままであることを確かめる。
- 全体の回帰は、コードの最後の commit（A `d89930a`、B `2c066bc`）で走らせた。その後の commit は文書だけ。

## 8. 未確認のこと・推測

- 実の E-6 の kill の観測（tracefs か audit）が、run の終わりや case の間の幅を同じように答えられるか【未確認：E-6 の VM】。答えられない観測では、W-6 のとおり run は UNCONFIRMED になる。
- 実の run で、case の窓の外に正当な kill（例：case の後の supervisor の片付けの再試行）が起きるか【未確認】。起きれば、今の決まりでは FAIL になる（9 章の 1）。
- 収集に失敗した case（実行が残らない）の窓の kill は、次の case では「窓の外」として FAIL になる。その run は実行が欠けるので、もともときれいには終わらない【確認済み：作り。専用の試験は無い】。（D127：試験 S-4 を足した。）
- 1 つも case を収集できなかった run では、終わりの kill を記録する実行が無いので読まない。その run は受入できない【確認済み：作り】。（D127 で変えた：読む。見つかれば run を直接 FAIL にする。試験 S-6。）
- FC-01 の CONFIRMED・ATTACHED を coordinator で通した時の判定の語（UNCONFIRMED「no removal observation of the case's target」になるはず）は、run の形を作っていないので見ていない【未確認】。

## 9. 判断を仰ぐ点

1. **窓の外の kill は target が何でも FAIL**（1.2）：指示の文言どおりにした。D125b の前の木では、承認済みの target の帰属の無い kill は UNCONFIRMED、自分の target は受け入れだった（窓の外でも）。今は窓の外ならどちらも FAIL で、前より厳しい。判定の側に決まりを 1 つ足している（`KILL_OUTSIDE_EVERY_WINDOW`、A の `e6_cases`）。これでよいか。
2. **正式の判定の語**（1.3）：余計な kill のある run は、run の受入と replay が FAIL、正式の判定は UNCONFIRMED（replay が完全でない＋ FAIL の理由）。「きれいな終わりではない」は満たすが、正式の判定の語そのものは FAIL ではない。replay が FAIL の時に正式の判定も FAIL にするなら、`formal_acceptance` の決まりを変えることになる（今回は変えていない）。
3. **J・C の case の kill の分類**（1.1・1.2）：指示に無い直しを判定に足した（C-01 の窓の中の余計な kill が素通りするため）。これでよいか。
4. **OWNER_DECISIONS の D125b-1 の `e6_c6.py:1137`**（3 章）：決定の時の文言のまま残した。qualname に直すなら指示を。（D127：指示により、元の行は残し、qualname の注を 1 行足した。）
5. **FC-01 の早い状態**（4 章）：supervisor の水準の試験にとどめた。coordinator を通す 2 つの run の形が要るか。
