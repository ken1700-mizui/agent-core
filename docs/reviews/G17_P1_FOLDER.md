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

