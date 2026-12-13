# G17：落ちても残る保存（G11-plan の案 B、P1 の folder）

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`9b3002e` から。元は G17 の指示（設計担当の技術の決定つき）。G11-plan の文書そのものは受け取っていない。案 B の中身は指示に書かれた所だけを元にした。

## 1. 要約

- P1 専用の folder（`P1Folder`、新しい module `agent_core/adapters/p1_folder.py`）に、4 つを保存する：台帳（G02 以降の記録すべて）、結び付けの帳（G03）、P1 の証人の先頭の印（G10）、P1 の印（G06e の checkpoint、P1 の MAC つき）。
- process を作り直しても読み直せる。読み直した台帳は、メモリの中の台帳と同じ答えを返す（状態の全部が同じ）。
- 読み直した folder は、空でなければ必ず再起動（`LedgerStart.restart()`）で開く。復元の関門と `RESTORE_APPLIED` を通る（G16 の決まりのまま）。最初の起動は、folder が空の時だけ。
- 落ちる場面（書き込み・fsync・rename の前後のどこで止まっても。process が終わった場合と、電源が切れた場合）は、どれも「変える前」か「変えた後」で読み直せる。行を消す・並べ替える・書き換える、古い写しや別の台帳の file を置く、hard link・symlink は拒む。捨てるのは、途中で切れた最後の 1 行だけ。
- folder の中身を全部まとめて古い写しに戻すと、folder だけでは見分けられない。この場合は復元の関門が証人で見つけ、月の使用を証人の額まで上げる（試験で確かめた）。
- G11 の通しの試験に場面 8 を足した：call の後に process を作り直し、folder から読み直して続ける（2 回）。
- EXT は作っていない。写しを渡す口だけを用意した。置き場はオーナーの判断の後。

## 2. 変えたもの

| 所 | 中身 |
|---|---|
| `src/agent_core/adapters/p1_folder.py`（新） | `P1Folder`、`LedgerFileStore`（`SpendLedgerStore` の形）、`DurableBindingBook`（`BindingBook` の子）、`CheckpointFile`（`SpendCheckpointStore` の形）、`HeadMark`、`FileOps`、`FolderCopy`・`ExternalCopyPort` |
| `tests/pre3a_support/crash_ops.py`（新） | 落ちる場面と電源断を作る `CrashOps` |
| `tests/pre3a_support/chain.py` | `Chain(folder=...)`、`seen_head()`、`restart_from_folder()`。`restore` の後半を `_carry_out` に分けた（動きは同じ） |
| `tests/unit/test_g17_p1_folder.py`（新） | 88 本 |
| `tests/unit/test_g11_chain.py` | 場面 8 を 1 本足した |

既存の src（Phase 2 まで、pre-3a で足した module も）と型は 1 つも変えていない。新しい module だけを足した。spend の package は、今までどおり file を扱わない（adapter の側に置いた）。import の契約は変えていない（adapter は spend を読むだけ。runtime は adapter を読まない）。

## 3. 置き場（folder）

開く時（`P1Folder(path, ledger_id=...)`）に確かめる。

- 道は絶対の形で、`..` を含まない（`BAD_PATH`）。道の途中にも最後にも symlink が無い（`os.path.realpath` と字面が同じ。`SYMLINK_IN_PATH`）。folder は symlink を辿らずに開く。
- folder は今の実効 UID の物で、mode がちょうど 0700（`DIR_NOT_PRIVATE`）。
- 実の親（開いた folder の `..`。字面の親ではない）は、P1 か root の物。group・other が書けない。sticky でも、P1 と root 以外の物は拒む（`PARENT_NOT_PRIVATE`。G06g-add1 と同じ確かめ）。
- 1 度に 1 つの `P1Folder` だけが folder を持つ（`.lock` の排他 lock、`FOLDER_IN_USE`）。process が終われば lock は外れる。
- folder の中は決まった名前だけ（`UNKNOWN_ENTRY`）：`ledger.jsonl`・`ledger.head`・`bindings.jsonl`・`bindings.head`・`witness_head.json`・`checkpoint.json`・`folder.json`・`.lock`、それと一時の file。
- `folder.json` は台帳の id を持つ（`OTHER_LEDGER`）。空の folder を初めて開いた時、2 つの先頭の印（seq 0）の後、最後に書く。`folder.json` が無いのに記録の file があれば拒む（`NOT_MADE`）。
- file はどれも symlink を辿らず、待たずに開く。今の実効 UID の普通の file で、`0o077` の bit が無く、link が 1 つ（`NOT_A_FILE`・`NOT_PRIVATE`・`LINKED`）。大きさに上限がある（`TOO_LARGE`。256 MiB、PROVISIONAL）。開く時に全部の file を確かめる。

## 4. 台帳と結び付けの帳（追記の file）

- 1 行 1 記録の JSON（並びの決まった形、canonical）。台帳の行は `SignedEntry` そのもので、`prev_hash` が前の記録の hash（台帳の連鎖そのもの）。帳の行は `{"v","seq","prev","op","args"}` で、`prev` は前の行の hash（帳だけの domain の sha256）。
- 書く時：行を足し、file を fsync する。file を作った時は folder も fsync する。その後に先頭の印を置き換える（下）。
- 開く時：頭から全部の行を確かめる。形（canonical JSON、余分な欄なし、型）、seq が 1 から隙間なく、前の行への連鎖、台帳は同じ key が 2 度無い。違えば `CHAIN_BROKEN`。
- 途中で切れた最後の 1 行（行末が無い）だけは捨てる。file はその前の行末まで切り詰め、fsync する。
- **先頭の印（`ledger.head`・`bindings.head`）**：最後の記録の seq と hash（と台帳の id）。一時の名で書き、fsync、rename、folder の fsync。開く時、印は最後の行を指すか、その 1 つ前を指す（記録を書いた後、印を書く前に落ちた場合。この時は印を上げる）。それ以外は `HEAD_MISMATCH`。
  - 指示に無い足し物（判断点 1）。連鎖だけでは、最後の行を消した file や、1 つの file だけを古い写しにした file が正しい連鎖に見える。印があれば file だけで見分けられる。
- 結び付けの帳は、変更（`register`・新しい Run の `start`・`consume`・`allocation_refused`・`void_approval`・`advance_epoch`）を引数ごと記録する。開く時は行を順に当て直す。変更は写しの帳で確かめ、拒まれれば何も書かない。書けてから効く。続き（`start` の resume）・`retry`・`check_call` は何も変えないので書かない。当て直しで帳が拒む行は、P1 が書いた物ではないので拒む（`CHAIN_BROKEN`）。引数の型は厳しく読む（数は `int` だけで `true` は拒む、時刻はそれ自身の `isoformat` の形だけ。offset の無い時刻は帳そのもの（`NAIVE_TIME`）が拒む）。
- 書けなかった時：台帳の store は、何も書いていなければ `StoreWriteError`、書けたか分からなければ `StoreOutcomeUnknownError`（ledger が読み直して確かめる）。帳は `P1FolderError`（`WRITE_FAILED`・`WRITE_OUTCOME_UNKNOWN`）で、メモリの帳は変えない。どちらも、次の答えの前に file を読み直す。読んだ後に file が変わっていれば（大きさが違う）書かない（`CHANGED`）。
- 次の記録でない記録（seq か連鎖が合わない）は書かない（`NOT_NEXT`）。

## 5. 印

- **証人の先頭の印**（`witness_head.json`）：P1 が知る最新の証人の記録の seq と hash（と台帳の id）。上げるだけ：小さい seq は `MARK_LOWERED`、同じ seq で違う hash は `MARK_FORKED`。同じ印はもう 1 度書かない。MAC は無い（今までどおり。folder に書けるのは P1 だけ）。
- **P1 の印**（`checkpoint.json`）：G06e の checkpoint。P1 の MAC は今までどおり（中身は spend の `make_checkpoint`・`read_checkpoint` のまま）。ledger は印が動くたびに保存し、再起動の後は印から先だけを読む。
- どちらも一時の名で書き、fsync、rename、folder の fsync。前の保存で残った一時の file は、先に消す。

## 6. 起動の種類

- `P1Folder.start` は、開いた時に folder が空なら `LedgerStart.first()`、そうでなければ `LedgerStart.restart()`。空とは：台帳にも帳にも記録が無く、checkpoint も証人の印も無いこと。
- 空でない folder から読み直した台帳は、再起動の取っ手で開くので、`RESTORE_APPLIED` までお金を使う記録を拒む（`RESTORE_NOT_APPLIED`）。「最初」と名乗る取っ手も拒む（`NOT_FIRST_START`、G16）。
- `folder.json` の前で落ちた初めての作り（先頭の印だけがある）は、まだ空の folder として扱う。
- chain の glue（`restart_from_folder`）は、folder の中身を backup として関門に渡す：台帳の記録、帳の承認、P1 の証人の印（backup の見た証人の先頭として）。

## 7. 落ちる場面

`CrashOps`（試験の部品）は、folder を変える呼び出し（open・write・fsync・folder の fsync・rename・truncate・unlink・close）を数え、k 番目の直前で process を終わらせる（`BaseException`。src のどこも捕まえない）。最後の呼び出しの後も 1 回試す。それぞれを 2 通りで読み直す：

- process が終わっただけ：書いた物は残る。
- 電源が切れた：fsync していない書き込みは消え、folder を fsync していない rename と新しい名前は戻る。

場面：台帳の記録の追記（file を作る最初の記録と、後の記録）、ledger の `charge`（checkpoint の保存を含む）、帳の `consume`、証人の印と checkpoint の置き換え、空の folder の初めての作り、切れた最後の行の切り詰め、先頭の印の引き上げ。どれも「変える前」か「変えた後」で読み直せた。使用済みの額は下がらない。`CONSUMED` が `AVAILABLE` に戻ることは無い（`BOUND` に戻るのは、consume が書けなかった時だけ）。

## 8. 変えられた file

| 場面 | 答え |
|---|---|
| 最後の行を消す | `HEAD_MISMATCH`（印が指す行が無い） |
| 途中の行を消す・並べ替える・2 度置く・最初の行を消す | `CHAIN_BROKEN` か `HEAD_MISMATCH` |
| 最後の行を書き換える | `HEAD_MISMATCH`（hash が印と違う） |
| 途中の行を書き換える | `CHAIN_BROKEN`（次の行が前の hash を持つ） |
| canonical でない行・余分な欄・空の行・seq の飛び・同じ key | `CHAIN_BROKEN` |
| 台帳の file だけ古い写し | `HEAD_MISMATCH` |
| 台帳の file と印を古い写し | 開けるが、ledger が `MARK_MISSING`（P1 の checkpoint の方が先） |
| 同じ台帳 id の別の folder の file | `HEAD_MISMATCH`。印ごとなら ledger が checkpoint と合わずに拒む |
| 別の台帳 id の印 | `OTHER_LEDGER` |
| hard link・symlink・他人が読める mode・file でない物 | `LINKED`・`OPEN_FAILED`・`NOT_PRIVATE`・`NOT_A_FILE` |
| 先頭の印が無い・形が違う | `HEAD_MISSING`・`HEAD_BROKEN` |
| 印より 2 つ以上先の行、印より短い file | `HEAD_MISMATCH` |
| 帳の行を消す・並べ替える・形を変える | `HEAD_MISMATCH`・`CHAIN_BROKEN` |
| 帳が拒む変更の行（例：bound でない run の consume） | `CHAIN_BROKEN` |
| folder の全部を古い写しに | folder は開く（見分けられない）。関門が証人で見つけ、`ledger_rolled_back`、月を証人の額へ上げる |

## 9. G11 の場面 8

`test_s8_p1_is_made_anew_and_reads_its_folder_back`：folder の上の P1 が起動し、承認・封筒・Run・call・答えまで進む。process を作り直し（folder を手放し、新しい `P1Folder` で開く）、関門を通す。

- 新しい P1 は再起動の取っ手。関門は開き、台帳は戻っていない（`ledger_rolled_back` でない）。
- 読み直した記録は前と同じで、その後に `ALLOCATION_SEAL`・`ENVELOPE_CLOSE`・`RESTORE_APPLIED` が続く。
- 月の使用は下がらない。読み直した帳の Run の結び付けは、関門で `VOID`。
- オーナーが再開するまで止まる（`RESTORE`・`STOPPED`）。再開の後も、前の承認の call は `BINDING`・`BINDING_VOID`。新しい承認・封筒・Run の call は通る。
- もう 1 度作り直しても同じ（3 つ目の process）。

## 10. EXT

作っていない。`P1Folder.copy_to(external)` が、全部の file の写し（`FolderCopy`：台帳の id と、名前から bytes への変えられない表）を `ExternalCopyPort.keep` に渡すだけ。**写しをどこに置くか（EXT）は、オーナーの判断の後。** いつ渡すか（毎回の書き込みの後か、決まった時か）も決めていない。

## 11. 判断を仰ぐ点

G18 で 2・3・6・7 に答えがあった（15 章）。

1. **先頭の印の file を足した**（4 章）。指示は「連鎖を頭から確かめる」で、印は無かった。印が無いと、最後の行を消す・1 つの file だけ古い写しにする、を file だけでは拒めない（台帳は P1 の checkpoint で見つかるが、帳には checkpoint が無い）。
2. **folder ごとの古い写しは、folder では見分けられない**。関門と証人に任せた（試験で確かめた）。G10 の設計では、P1 の証人の印は「backup が戻す物の外」に置く。この folder に置くと、folder ごとの backup に印も入る。backup を取る時は `witness_head.json` を外すか、別の置き場を決める必要がある（運用の決まり、または置き場の判断）。
3. **証人の先頭の印に MAC を付けていない**（指示は「印の MAC は今までどおり」。今まで MAC は無かった）。
4. **結び付けの帳は変更の記録（当て直し）**にした。状態の写しではない。当て直しは同じ引数で同じ答えになる（時刻も記録する）。
5. **一度に 1 つの holder（flock）**を足した。2 つの P1 が同じ folder に書くのを防ぐ。
6. **folder.json の前で落ちた初めての作りは空の folder**として扱う。
7. **帳の書き込みの失敗は `P1FolderError`**（入口などの呼び手は変えていない。例外は外へ出て、止まる側になる）。

## 12. 残る務め・限界

- folder が持たない物：Journal の run id・封筒の id、方針の先頭、世代（generations）、ExactApproval の使用の数（`ApprovalUses`）。glue は前の process から引き継ぐ（OWN-3）。ExactApproval は、再起動で owner epoch が上がるので生き返らない（G13）。
- 本物の電源断は試していない。fsync の意味は `CrashOps` の模型で試した（Linux の普通の file system で fsync と rename が約束どおり働く前提）。
- 1 つの host、1 つの P1。root は何でもできる（folder の確かめの外）。
- 開く時に file を全部読む（大きさに比例）。256 MiB の上限は PROVISIONAL。
- EXT は無い。host ごと失うと、証人の他には何も残らない。
- 独立の点検はまだ。全部 Fake の上の試験（証人・PEP・時計）。

## 13. 試験

`tests/unit/test_g17_p1_folder.py`（88 本）と `test_g11_chain.py` の場面 8：

- folder：道（相対・`..`・symlink 2 通り・無い folder）、mode、実の親（持ち主と mode の 10 通り、字面でない親）、1 つの holder、閉じた後、決まった名前だけ、`folder.json`、`NOT_MADE`、先頭の印が要ること。
- 読み直し：14 種の記録すべて、メモリの台帳と同じ状態、checkpoint から先だけ読む、帳の全部の変更、拒まれた変更と resume を書かない、証人の印（上げるだけ、形、別の台帳）。
- 起動の種類：4 つのどれか 1 つでもあれば再起動、`RESTORE_NOT_APPLIED`・`NOT_FIRST_START`、作りの途中。
- 変えられた file：8 章の表の全部。
- 書けない時：`NOT_NEXT`・`HEAD_MOVED`・`DUPLICATE`、`CHANGED`、どこで失敗したかで `StoreWriteError` と `StoreOutcomeUnknownError` が分かれる、帳の失敗はメモリを変えない、checkpoint・印の失敗。
- 落ちる場面：7 章の全部。
- EXT の口。folder ごとの古い写しと関門。

## 14. 結果

- 赤：9b3002e に新しい試験だけを置いた木で、両 UID とも集める時に `ImportError`（`p1_folder` が無い）。赤は集めの失敗の形だけで、歯は変異で示す。
- 緑：`tests/unit -k "g0 or g1"`、両 UID で 2223 passed（G16 の 2134 + 89）。SigIgn は走りの中で 0000000001001000（SIGINT・SIGHUP は既定）。
- 変異（変えた所だけ、両 UID）：
  - 1 回目（76 個）：uid0 62・uid1000 63 を殺し、残りを見て試験を足した（帳の seq と連鎖、`true` の epoch、書けたか分からない帳の読み直し、印が file より先、切り詰めの fsync、symlink を後から置く、他の uid の folder、別の台帳の `folder.json`、台帳の seq）。
  - 2 か所は src から外した：読み込みの中の大きさの検査（開く前の `fstat` の検査と重複）、時刻の offset の検査（帳そのものが拒む）。どちらも変異で外から見えないと分かった物で、外した後は残る 1 つが試験で殺される。外した検査を狙った変異（B07）は 2 回目の一覧から除いた（2 回目の記録には「NOT APPLIED」と残る）。C02 は 1 回目の変異の書き方が元と同じ意味だったので書き直した。
  - 2 回目（75 個）：uid0 73・uid1000 74 を殺した。残り：
    - B10（変更を写しでなくメモリの帳に直に当てる）：両 UID で残る。書けなかった時は必ず file から読み直す（`_stale`）ので、外からは同じに見える。写しは「帳の操作が途中まで変えてから拒む」時の守りで、今の `BindingBook` の操作は拒む前に何も変えない。同値として扱う。
    - F09（親の持ち主に root を許さない）：uid0 だけで残る（uid0 では root が P1 自身）。uid1000 では殺される。
- 静的検査：ruff・ruff format・mypy（470 file）・lint-imports（14 kept）・守る部品の AST（9b3002e と同じ）すべて通る。src の変更は新しい module 1 つだけ。
- 全体の回帰（61bf5eb の `tests` 全部、1 回、その UID が持つ git clone の中、SIGINT・SIGHUP の wrapper 経由）：uid1000・uid0 とも 8477 passed、141 deselected、失敗 0、rc 0（G16 の 8388 + 89）。SigIgn 0000000001001000。`/tmp` は 1777 のまま。1 回目の起動は補助の script を写し忘れて clone の直後に止まった（rc 127、試験は 1 本も走っていない。証拠の `work/reg_attempt1/`）。写してから回し直した物が上の結果。
- 秘密の検査（`tools/secret_scan.py`）：index・commit を 3 回ずつ、worktree を 1 回、すべて rc 0、指摘 0。
- 証拠：`agent-core-evidence` の `claude/g17-evidence`（main cbf6b60 から）、`reviews/g17/`。


## 15. G18：判断点への答え（追記）

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`cb6eb4d` から。元は G18 の指示（G17 の判断点 2・3・6・7 への答え）。判断点 1・4・5 は答えに無いので今のまま。

### 15.1 証人の印の置き場（判断点 2）

- P1 の証人の先頭の印（`witness_head.json`）を P1 の folder から外した。P1 の folder は 3 つ（台帳・結び付けの帳・checkpoint）だけを持ち、`witness_head.json` を見つけると `UNKNOWN_ENTRY` で拒む。
- 印は別の folder `WitnessFolder`（同じ module）に置く。確かめは P1 の folder と同じ：0700、実の親の持ち主（自分か root、他の人が書ける親は sticky の時だけ）、symlink と `..` と相対の道を拒む、1 つの holder（flock）、決まった名前だけ。印は上げるだけ（`MARK_LOWERED`・`MARK_FORKED` は何も書かず、folder も止めない）。
- P1 の folder は、印を置く口 `WitnessMarkStore`（`mark()`・`raise_mark()`）を受け取る。起動の種類を決める時に印も見る（15.3）。
- 試験：P1 の folder だけを古い写しに戻すと、証人の folder の印は戻らず（印の seq は戻した台帳の先頭より大きい）、関門が `ledger_rolled_back` で止め、次の call は `RESTORE`／`STOPPED` で 1 byte も出ない。P1 の folder を空にして印だけ残った時も、初めての起動にはならず関門が止める。
- **本番の置き場（別の機械・外部）は口（`WitnessMarkStore`）だけ。どこに置くかはオーナーの判断の後。** 今の `WitnessFolder` は同じ host の別の folder で、host ごと失う・host ごと古い写しに戻すことは防がない。

### 15.2 印の MAC（判断点 3）

今のまま（MAC は無い）。**鍵の決定（0.2-2）の時に決める。**

### 15.3 作りの途中の folder（判断点 6）

- 空として扱う（`LedgerStart.first()`）のは、P1 の folder に記録の行も印も 1 つも無く（`.lock` と一時の file は数えない）、証人の folder にも印が無い時だけ。
- 1 つでもあれば再起動（`LedgerStart.restart()`）。`folder.json` が無く先頭の印だけがある folder（作りの途中で落ちた）は、無い方の印（seq 0）と `folder.json` を書いて作りを終え、再起動として開く。今ある印は書き直さない（seq 0 でない印が残っていれば、その印のまま拒まれる）。
- `folder.json` が無く、記録の file（台帳・帳・checkpoint）がある時は `NOT_MADE`。`folder.json` だけの時は `HEAD_MISSING`。
- 試験（境）：何も無い・一時の file だけ → FIRST。`ledger.head`・`bindings.head`・両方 → RESTART（作りは最後まで終わる）。`folder.json`・checkpoint・台帳・帳のどれか 1 つだけ → 拒む。seq 3 の印だけ → 拒み、印は書き直されない。

### 15.4 書けなかった時（判断点 7）

決まり：**帳に書けなかった記録は、メモリの中でも効かない。書けなかった後、その取っ手と送信の入口は止まり、再起動して読み直すまで、以後の `CALL_HOLD`・`ALLOCATE`・送信を拒む。**

- folder：書き込みが失敗すると（台帳・帳の行、印、checkpoint、証人の印。`CHANGED`・I/O・印を上げられない、を含む）folder は止まる（`stopped` に最初の理由）。止まった後は、台帳の読み・書き、帳の操作、checkpoint、写し、証人の印の読みすべてが `STOPPED`。書けたか分からない行をメモリに取り込むこともしない（G17 の `_stale`・読み直しは外した）。止まらないもの：`NOT_NEXT`・`HEAD_MOVED`・`DUPLICATE`・拒まれた帳の変更・checkpoint の `TOO_LARGE`・印の `MARK_LOWERED`（どれも何も書いていない）。
- 台帳の取っ手（`SpendLedger`）：記録を店に渡した後に `SpendStoreError` で終わると、自分で止まる（`spending_stopped`）。止まった取っ手は `ALLOCATE`・`CALL_HOLD`・`HOLD_NEXT_MONTH` を `SpendRefusedError("SPENDING_STOPPED")` で拒み、何も書かない。他の書き込みの失敗を見つけた者は `stop_spending(reason)` で止める（最初の理由を残す）。渡す前の読みの失敗では止まらない（呼び手が止める）。
- 送信の入口（`SendEntrance`）：止まった取っ手の入口は、何かを聞く前に `STOPPED` で終わる（押さえも作らない）。各段の失敗で取っ手を止めて、失敗を外へ出す：帳が答えられない `BOOK_UNAVAILABLE`、押さえ `HOLD_NOT_WRITTEN`、承認の使用 `USE_NOT_WRITTEN`、`CHARGE` `CHARGE_NOT_WRITTEN`、証人の印 `MARK_NOT_WRITTEN`。拒まれた `CHARGE`（何も書いていない）では止まらない。
- glue（試験の支え `Chain`）：Run を始める時の帳の失敗 `BOOK_NOT_WRITTEN`、証人の印の失敗 `MARK_NOT_WRITTEN` で取っ手を止める。
- 試験（各段で 1 byte も出ない）：押さえ（行を開けない・fsync できない）、承認の使用（使用を書けない偽物）、`CHARGE`（答えの記録）、印の書き込み（`CHARGE` の後と Run を始める時）。どれも、失敗の後に送信の数・受けた bytes が変わらず、次の call は `STOPPED`（call id も無い）、新しい Run は割り当てられない。再起動して読み直した新しい取っ手は止まっていない。
- 読み方：押さえ・使用は送る前の段なので、その call が送らない。`CHARGE`・印は送った後の段なので、以後の call が送らない（その call はもう出ている）。

### 15.5 変えた古い試験（期待を変えたもの）

- `test_g06d_hold_send.py`（止めの記録の失敗の後）：同じ取っ手は `SPENDING_STOPPED`。新しい取っ手（再起動の読み直し）で、元の「送れない同じ記録」を確かめる。
- `test_g06d_q09_fixes.py`（書けなかった後の `ALLOCATE`）：古い取っ手は `SPENDING_STOPPED`（理由 `WRITE_FAILED`）。新しい取っ手で元の `MONTH_STOPPED`。
- `test_g17_p1_folder.py`：証人の印の試験を `WitnessFolder` へ移した。作りの途中は再起動（`test_an_init_cut_short_is_a_restart`）。`CHANGED`・書き込みの失敗・帳の失敗・checkpoint の失敗は、読み直しでなく止まりを期待し、読み直しは開き直した folder で確かめる。落ちる場面の「印の置き換え」は checkpoint の置き換えにした。88 本から 91 本。
- `test_g11_chain.py` 場面 8：証人の folder を別に作って `Chain` に渡す。

### 15.6 限界

- 承認の使用の数（`ApprovalUses`）は今もメモリだけ（folder に無い）。使用の失敗は、失敗する偽物で試した。（G23 で P1 の folder に入れた。`docs/reviews/G23_P139_FIXES.md` 3 章）
- fsync が失敗した後、再起動せずに開き直すと、耐久が分からない行を読むことがある（本物の電源断は試していない）。
- 止まった取っ手でも、送った call の `CHARGE`・`RELEASE`（起きたことの記録）は試みる。見つかった支出の記録を聞き直すことも `SPENDING_STOPPED` で拒む。
- 帳の変更は今も写し（deepcopy）に当ててから書く（G17 の B10 と同じく、今の操作では同値と思われる）。

### 15.7 試験と結果

- 新しい `tests/unit/test_g18_answers.py`（35 本）。G17 の file は 91 本。
- 赤：cb6eb4d に変えた試験と支えだけを置いた木で、両 UID とも G18/G17/G11 は集める時に `ImportError`（`WitnessFolder` が無い）、g06d の 2 本は失敗（57 passed）。加えて cb6eb4d の API だけで書いた証拠用の 6 本（repository には入れない）で、両 UID とも 5 failed・1 passed（対照）：証人の印が P1 の folder で受け入れられる（`NOT_MADE` で、`UNKNOWN_ENTRY` でない）、書けなかった後も `CALL_HOLD` を受ける、使用を書けなかった後も次の call が `SENT`、作りの途中が `FIRST`、書けなかった後も読める。
- 緑：`tests/unit -k "g0 or g1"`、両 UID で 2261 passed（G17 の 2223 + 38）。SigIgn 0000000001001000。
- 変異（変えた所だけ、両 UID）：1 回目 50 個、両 UID とも 41 を殺した。残った 9 個（印を書き直す B03、最初の理由 S03、入口の止め所 N02・N03・N04・N06・N07、拒まれた `CHARGE` で止める N08、glue の帳 G02）は、他の止め所が先に止めて隠れていた。それぞれの段を単独で失敗させる試験を足し、2 回目（9 個）で両 UID とも 9 を殺した。
- 静的検査：ruff・ruff format・mypy（478 file）・lint-imports（14 kept）・守る部品の AST（cb6eb4d と同じ）すべて通る。
- 全体の回帰（904a143 の `tests` 全部、1 回、その UID が持つ git clone の中、SIGINT・SIGHUP の wrapper 経由）：uid1000・uid0 とも 8515 passed、141 deselected、失敗 0、rc 0（G17 の 8477 + 38）。SigIgn 0000000001001000。`/tmp` は 1777 のまま。
- 秘密の検査（`tools/secret_scan.py`）：src・試験の commit（904a143）と文書の commit の前後で index・commit、すべて rc 0。
- 証拠：`agent-core-evidence` の `claude/g18-evidence`（main cbf6b60 から）、`reviews/g18/`。

## 16. G19：P137 の直し（追記）

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`12140d8` から。元は G19 の指示と P137 の報告（`agent-core-evidence` の `claude/p137-evidence` f5ced4d、`reviews/p137/P137_REPORT.md`）。

### 16.1 低 1：close の失敗

- 台帳・帳の行を足す所（`_append_line`）で、`close` を `except OSError` の内に入れた。行を書き始めた後の close の失敗は「書けたか分からない」（`StoreOutcomeUnknownError`）、書き始める前なら「書けなかった」（`StoreWriteError`）。どちらでも folder は止まる（15.4）。
- 印の file（`.ledger.head.tmp`・`.bindings.head.tmp`・`.witness_head.json.tmp`）の close と folder の fsync は、前から `_replace` の `except OSError` の内にあり、folder が止まる（試験で確かめた）。
- 試験：P137 の場面（run 1 を終える時の `bindings.jsonl` の close の失敗の後に、前から結ばれていた run 2 の call）をそのまま赤にした。`bindings.jsonl`・`ledger.jsonl`・3 つの印の file のどれで close が失敗しても、その folder・台帳の取っ手・入口が止まり、run 2 の call は `STOPPED` で 0 byte。close が失敗した行はメモリに取り込まず、folder を開き直した時に読む。

### 16.2 低 2：止まりは folder（store）の単位

- 止まりを取っ手でなく store が持つ。止まりを持てる store（`SpendingStopStore`：`spending_stopped`・`stop_spending`）は P1 の folder の台帳（`LedgerFileStore` → `P1Folder.spending_stopped`）。folder 自身が止まった時（書き込みの失敗）も、その理由が止まりになる（最初の理由を残す）。
- 同じ folder から作った取っ手、これから作る取っ手（同じ start でも、後で作った別の start でも）は、`ALLOCATE`・`CALL_HOLD`・`HOLD_NEXT_MONTH` を `SPENDING_STOPPED` で拒み、何も書かない。この理由を、復元の前の `RESTORE_NOT_APPLIED` より先に言う。
- 止まりが解けるのは、新しい `P1Folder` を開いた時だけ（process を作り直して folder を開き直す＝再起動の道。開いた folder は必ず `RESTART` で、復元が当たるまで支出は無い）。
- 止まりを持たない store（偽物、P3 の store）は、1 つの start（`LedgerStart`）の取っ手が止まりを分け合う。次の start は台帳を読み直し、止まっていない。
- 止まりの理由：folder が先に止まった時は folder の理由（例 `OPEN_FAILED`）。glue や入口の理由（`BOOK_NOT_WRITTEN` など）は start に残るが、表に出るのは store の最初の理由。

### 16.3 指摘 ⑤：同時に 1 つ

- 同時に 1 つの決まりを、folder そのもの（`O_DIRECTORY` で開いた fd）への `flock` にした。証人の folder も同じ。`.lock` の file はもう作らない。残った `.lock` は決まった名前でないので `UNKNOWN_ENTRY`。
- 試験：folder を持っている間に `.lock` を消しても（そもそも無い）、別の process は `FOLDER_IN_USE` で開けない。持ち主が閉じれば開ける。P1 の folder と証人の folder の両方で確かめた。

### 16.4 限界として書く指摘（①②④⑥）

- ① checkpoint の無い folder で、台帳の最後の行を消して先頭の印を合わせ、checkpoint も消すと、folder だけでは見分けられない。関門と封で安全側に止まる（使用は下がらず、早い call は `RESTORE`、古い Run は `BINDING`）。同じ uid で folder を書き換えられる者は、folder の確かめの外。
- ② 同じ ledger id の別の P1 の file 一式は開く（rolled_back、使用は下がらず安全側）。同じ id・同じ鍵の双子は `LEDGER_FORKED` で止まる。帳に MAC が無いので偽の登録行は読めるが、復元後の Run は `EPOCH_STALE` で拒まれる。帳の MAC は鍵の決定（0.2-2）の時に決める。
- ④ 言語の限界：`copy.copy(LedgerStart)` の写しは同じ start として振る舞える、`_restore_pending` は誰でも下げられる、`restore_gate._sealed` を直に呼べる。どれも同じ process の中の悪いコードで、Python の言葉では防ぎきれない（src から試験の支えを名指す file は 0）。この台帳では `RESTORE_ALREADY_APPLIED` などで止まる。G19 の止まりも同じで、`P1Folder._spending_stopped` を直に消せば解ける。
- ⑥ 床（floor）の数え方：floor を記録した時の差が残り、後の割り当てに上乗せされる。多めに数える向きで、下回りは無い（安全側）。意図した数え方かは、今の文書には書かれていない。

### 16.5 指摘 ③：手での立て直し

作りの途中や `FIRST_START` の前で落ちた folder は再起動として開き、関門が止める（送信は出ない）。そこから進めるには、folder を手で空からやり直す必要がある。**手での立て直しの手順はオーナーの作業**（手順は今は無い）。

### 16.6 変えた古い試験（期待を変えたもの）

- `test_g17_p1_folder.py`（`test_the_folder_holds_only_its_own_names`）：開いた後の名前の一覧に `.lock` が無い（16.3）。
- `test_g18_answers.py`（CHARGE が書けない、Run を始める時に帳が書けない）：表に出る止まりの理由が folder の最初の理由（`OPEN_FAILED`）になった。glue の `BOOK_NOT_WRITTEN` は start に残ることを確かめる。拒むこと自体は同じ。
- `test_g15_receipt_mark.py`（復元が途中で失敗した取っ手）：次の `ALLOCATE` の理由が `RESTORE_NOT_APPLIED` から `SPENDING_STOPPED` になった（止まりを先に言う。G18 からこの取っ手は止まっている）。復元がまだ当たっていないことも確かめる。

### 16.7 試験と結果

- 新しい `tests/unit/test_g19_p137_fixes.py`（15 本）。
- 赤：12140d8 に新しい試験と期待を変えた試験を置いた木で、両 UID とも 17 failed・193 passed（同じ 17 本）。G19 の試験のうち、ledger の印と証人の印の close（前から止まる）の 2 本だけが通る。
- 緑：`tests/unit -k "g0 or g1"`、両 UID で 2276 passed（G18 の 2261 + 15）。SigIgn 0000000001001000。
- 変異（変えた所だけ、両 UID）：1 回目 24 個、両 UID とも 22 を殺した。残り：
  - C02（close の失敗を「書けなかった」と取る）：試験に、close が失敗した時の答えの理由（帳は `WRITE_OUTCOME_UNKNOWN`、台帳は読み直して `UNAVAILABLE`）を足し、2 回目で両 UID とも殺した。
  - H09（`_write` の確かめを start の止まりだけにする）：両 UID で残る。支出の 3 つの操作は、`_write` の前に `_no_spending_before_the_restore` で同じ止まり（store と start の両方）を確かめて拒むので、外からは同じに見える。`_write` の確かめは後の呼び手への守りとして残し、同値として扱う。
- 静的検査：ruff・ruff format・mypy（479 file）・lint-imports（14 kept）・守る部品の AST（12140d8 と同じ）すべて通る。
- 全体の回帰（54e363d の `tests` 全部、1 回、その UID が持つ git clone の中、SIGINT・SIGHUP の wrapper 経由）：uid1000・uid0 とも 8530 passed、141 deselected、失敗 0、rc 0（G18 の 8515 + 15）。SigIgn 0000000001001000。`/tmp` は 1777 のまま。
- 秘密の検査（`tools/secret_scan.py`）：src・試験の commit（54e363d）と結果の commit の前後で index・commit、worktree、すべて rc 0。
- 証拠：`agent-core-evidence` の `claude/g19-evidence`（main cbf6b60 から）、`reviews/g19/`。
