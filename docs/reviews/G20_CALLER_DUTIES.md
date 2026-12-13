# G20：呼び手の務めを部品にする（Run・証人・取り消し・送信の期限）

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`22996e6` から。元は G20 の指示。G12 の文書 6 章、G14・G15・G17 の文書の「残る務め」は、この木の `docs/reviews/` にある版を読んだ。G11-plan の文書そのものは受け取っていない。

## 1. 要約

- 呼び手（G11 のつなぎの部品 `tests/pre3a_support/chain.py`）がしていた 4 つの務めを、送信の入口（`SendEntrance`）と台帳の取っ手（`SpendLedger`）が自分で行うようにした。呼び手が忘れても安全は抜けない。
  - a. Run の始めと終わり：`start_run`・`finish_run`・`run()`（with の塊）・`close()`。binding・割り当て・証人への知らせを入口が一緒に行う。終わらせた Run の押さえは、何も出ていなければ戻し、そうでなければ不明として数える。`close()` は開いている Run を全部終わらせる。
  - b. 証人の記録：P1 の唯一の書き手 `WitnessWriter`。CHARGE・Run の始めと終わり・取り消し・復元の開きのたびに、入口が証人の印を書く。書けなければ台帳の取っ手を止める（G18 の決まり）。
  - c. 取り消しの記録：`SendEntrance.record_revocation`。証人に引き上げた世代の床、台帳に新しい記録 `REVOCATION_RECORDED`、帳（`RevocationBook`）、証人に台帳の先頭、の順。途中で失敗すれば止まる。
  - d. 送信の許可の期限（Lease）：入口が送る直前に PEP に Lease を渡す。長さは入口が決める（`MAX_LEASE_SECONDS` = 3 秒が上限。呼び手の値は上限の内だけ）。期限の切れた許可では送れない（既存の `LEASE_EXPIRED`）。
- 1 の一覧の型のずれのうち、pre-3a の module の中で閉じられる GAP-8・GAP-10・GAP-11・GAP-14・GAP-16 を閉じた。Phase 2 までの型を変えないと閉じられない物は、取り込みの時の作業として 6 章に残した。
- 変えた src は、すべて pre-3a で足した module（9 個）。Phase 2 までの src と型、守る部品・`c6_foundation`・`e6_c6.py` は変えていない。止めて相談する場面は出なかった。

## 2. 指示の 1：まだ呼び手の側に残っていた所（`22996e6` の木で確かめた）

| 所 | `22996e6` で | G20 で |
|---|---|---|
| a. Run の始め（G14 8 章、OWN-3） | `chain.start_run` が `book.start`・`allocation_for`・`ledger.allocate(**欄)`・`allocation_refused`・証人の `SPEND_ALLOCATION` を自分で順に呼ぶ。割り当ての名 `alloc-<run>` も自分で付ける | 部品にした（`SendEntrance.start_run`） |
| a. Run の終わり | `chain.finish_run` が RELEASE・`consume`・`SPEND_RELEASE` を呼ぶ。終わる時に押さえたままの call は扱わない。閉じ忘れの Run は残る | 部品にした（`finish_run`・`run()`・`close()`） |
| b. 証人の記録（G12 6 章、G15 8 章） | `chain._witness` が seq を自分で数え、`append` の答えを見ない。CHARGE の後の checkpoint は入口の `after_charge` の口に呼び手が渡す。復元の封の後に checkpoint は無い | 部品にした（`WitnessWriter`。入口が必ず持つ） |
| c. 取り消しの記録（GAP-16） | `chain.record_revocation` が床（世代 + 1）を書いてから `book.record`。台帳には何も残らない。GAP-8 の証拠（`evidence_of`）も呼び手が作る | 部品にした（`record_revocation`・`revoke_at_pep`） |
| d. Lease（OWN-1） | `FakeP3.send` が `grant_lease(3.0)` を自分で呼ぶ（長さも呼び手が決める） | 部品にした（入口が渡す） |
| GAP-1 | G14 で閉じた（`call_action`） | — |
| GAP-2 `sha256:` の付き方（ExactApproval） | 残る | Phase 2 の型（`types.safety`）。取り込みの時（6 章） |
| GAP-3 ラベルの enum が 2 つ | 残る | import の決まりと Phase 2 の型。取り込みの時 |
| GAP-8 Ack と Evidence | 呼び手が `evidence_of` で詰め替え | 閉じた（`revoke_at_pep` が作る） |
| GAP-10 月の合計・月の一覧 | 呼び手の `month_totals`。床だけの月が落ちる | 閉じた（`SpendLedgerState.months()`・`month_totals`） |
| GAP-11 `RestoredLedger` の形 | 呼び手の `EntriesLedger` | 閉じた（`restore_gate.LedgerRecords`） |
| GAP-12 | G18 で閉じた（`WitnessFolder`） | — |
| GAP-13 床に `approval_epoch` が無い | 残る（呼び手が `approval_epoch = owner_epoch`） | 設計の決め事。オーナーの一覧に残す |
| GAP-14 `allocation_for` の本体と `allocate` の欄 | 呼び手が欄に詰め替え | 閉じた（`SpendLedger.allocate_from`） |
| GAP-16 取り消しの床 | 呼び手 | 閉じた（c） |
| GAP-18 id の型 | 残る | Phase 2 の型（`types.ids`）。取り込みの時 |
| #20 ExactApproval の使用回数はメモリだけ | 残る | 取り込みの時（信頼する台帳に置く） |
| #21 検査が PERMIT_CONSUMED の後 | 残る | 設計の順序。一覧に残す |
| #22 RECORDED と PEP の古い世代 | 残る（安全側） | 一覧に残す |
| 秘密が 2 か所に登録される（SAG と検査） | 残る | オーナーの鍵の決め事 |
| `RevocationBook` はメモリだけ | 残る | 一部閉じた：台帳に記録が残り、帳が台帳より遅れていれば入口が開かない（`REVOCATION_BEHIND`）。帳そのものの保存は取り込みの時 |
| 台帳と証人の順 | 呼び手まかせ | 閉じた（書き手が「台帳、それから証人」で書く） |
| 関門の止め・再開、`owner_resume` の本物さ、`raise_owner_epoch`（G15 8 章 3） | 残る | Supervisor とオーナーの側。一覧に残す |
| G17 12 章：folder に Journal の id・方針の先頭・世代・ApprovalUses が無い（OWN-3） | 残る | 取り込みの時 |

## 3. 指示の 2：4 つの部品

### 3.1 a. Run の始めと終わり

- `start_run(request)`：閉じた入口（`ENTRANCE_CLOSED`）・止まった取っ手（`SPENDING_STOPPED`）・始まりの印が許さない時（`STOPPED`・`RESTORE_BLOCKED`）は何もしない。binding を帳で始め、`alloc-<run>` の割り当てを `allocate_from` で書く。月は入口の時計と月の設定（`CallGate.config`）で決める。台帳が拒めば binding を void で閉じる（G12）。帳が書けなければ `BOOK_NOT_WRITTEN` で止まる（G18）。最後に証人へ `SPEND_ALLOCATION` と checkpoint。
- `finish_run(run_id)`：その Run の押さえたままの call を片付ける（何も出ていないと分かる call は戻す。そうでない call は最大額で不明）。残りを RELEASE し、binding を consume し、証人へ `SPEND_RELEASE` と checkpoint。入口が始めていない Run、終わった Run は `RUN_NOT_OPEN`。
- `run(request)`：with の塊。塊がどう終わっても Run を終わらせる。
- `close()`：開いている Run を全部終わらせる（1 つ失敗しても残りを試し、失敗は最後に上げる。複数なら `ExceptionGroup("RUNS_NOT_FINISHED")`）。以後は Run も call も通らない（`ENTRANCE_CLOSED`）。
- call は入口が始めた Run の割り当てだけを使う（`RUN_NOT_STARTED`。割り当ての名は入口が決め、呼び手は渡さない）。Run が押さえの後で終わった call は許可を出さない（`RUN_FINISHED`、何も送らない）。

### 3.2 b. 証人の記録

- `WitnessWriter(witness, signer, marks, ledger)`：P1 の印（証人の先頭の印）から証人を読み、印の記録がまだあることを確かめる（`WITNESS_NOT_AT_MARK`）。新しい記録は証人の先頭に続け、P1 の鍵で署名し、先に印を上げ、それから足す（G10 7 章 3 の順）。失敗のたびに台帳の取っ手を止め、止まりの理由に場所を書く（`WITNESS_NOT_READ`・`WITNESS_NOT_AT_MARK`・`MARK_NOT_WRITTEN`・`WITNESS_NOT_WRITTEN`・`WITNESS_SEQ_TAKEN`）。
- 入口は書き手を必ず受け取る（型を確かめ、別の台帳の書き手は `WITNESS_OF_ANOTHER_LEDGER`）。CHARGE の後の checkpoint は入口が自分で呼ぶ（呼び手の口 `after_charge` は無くした）。
- 復元：開く決定の `RestoreApplication.apply` は証人（`witness=`）が要る（無ければ `WITNESS_REQUIRED`、何もしない）。床を先に書き、それから世代の引き上げが効く。適用した復元で開いた入口は、すぐ checkpoint を書く（封と床の後の台帳の先頭を証人が知る）。
- `WitnessFolder.raise_mark` は `HeadMark` と同じ形の印（`seq`・`record_hash`）を受け、値を写してから確かめる（`BAD_MARK`）。

### 3.3 c. 取り消しの記録

- 「台帳」は、これまでの文書どおり Spend Ledger と読んだ。台帳に新しい記録の種類 `REVOCATION_RECORDED`（世代・理由・範囲の名）を足した。和は動かさない。止まっている間も取る（取り消しは取り上げるだけ）。前の世代以下は `REVOCATION_NOT_RAISED`。
- `SendEntrance.record_revocation(cause, scopes)`：帳の確かめ（`RevocationBook.prepare`、何も変えない）を先にし、拒まれれば何も書かない。そのあと「証人に床 → 台帳に記録 → 帳 → 証人に checkpoint」。途中のどこかで失敗すれば `REVOCATION_NOT_RECORDED` で止まる。
- `revoke_at_pep(record)`：付いている PEP に世代を伝え、その答えから帳の証拠（ACK）を作って確かめる（GAP-8）。
- 入口を開く時、台帳の取り消しの世代が帳より上なら開かない（`REVOCATION_BEHIND`）。

### 3.4 d. 送信の許可の期限（Lease）

- 入口が許可（PERMIT）を使った直後、送る直前に `pep.grant_lease(秒)` を呼ぶ。秒は入口が持つ値。`lease_seconds` を渡せるが、0 より大きく `MAX_LEASE_SECONDS`（3 秒）以下の有限の数だけ（`BAD_LEASE_SECONDS`）。
- `FakeP3.send` から `grant_lease` を外した。期限が切れてから送ると `LEASE_EXPIRED` で何も出ない（試験で確かめた）。Lease を渡せなかった時は、何も出ていないので押さえを戻す。

## 4. 指示の 3：閉じた型のずれ

| 所 | 閉じ方 |
|---|---|
| GAP-8 | `revoke_at_pep` が PEP の答えから `Evidence` を作る |
| GAP-10 | `SpendLedgerState.months()`（割り当て・次の月の押さえ・復元の床のある月）と `month_totals`（入口の module） |
| GAP-11 | `LedgerRecords`（台帳の記録を seq 1 から順に。順でなければ `LEDGER_RECORDS_ORDER`） |
| GAP-14 | `SpendLedger.allocate_from(Allocate)` |
| GAP-16 | c の部品 |

## 5. 指示の 4：つなぎの部品から外した所と、残る「自分で決めている所」

外した所：`book.start`・`ledger.allocate`・`release`・`consume`・`allocation_refused`・`revocations.record`・証人の `seal`・`append`・`after_charge=`・`allocation_for`・`month_totals`・`EntriesLedger`・`evidence_of`・`FakeP3.send` の `grant_lease`・call の `alloc_id`。復元の床もつなぎの部品は書かない（`apply(..., witness=)`）。試験（`test_the_glue_no_longer_does_the_four_duties`）でつなぎの部品の source にこれらが無いことを確かめる。G11 の通しの試験は、そのまま部品の働きで通る。

つなぎの部品に残る「自分で決めている所」：

| 所 | 中身 |
|---|---|
| OWN-2 入口の設定 | 記録の方針、`CALL_SECONDS`、オーナーの鍵、`TENANT`、`MAX_APPROVAL_TTL_MS`、`lease_seconds`（上限の内） |
| OWN-3 Run の求めの欄 | `task_id`・`config_id`・`model_id` などの id（Journal の id は folder に無い） |
| 起動 | `POLICY_VERSION` の記録と最初の床 |
| 復元の手順 | 承認の登録し直し、`advance_epoch`、新しい `RevocationBook`、`start_pep` |
| 写し（backup）の中身 | 何を写すか |
| GAP-13 | `approval_epoch = owner_epoch` |
| 試験の鍵 | Receipt の鍵、`FakeP3` の資格情報（偽物） |

## 6. 残る務め（取り込みの時の作業）

- GAP-2・GAP-3・GAP-18・#20：Phase 2 までの型（`types.safety`・`types.ids`・ラベル）を変えないと閉じられない。取り込みの時に、ExactApproval の `sha256:`、ラベルの enum の 1 本化、id の型、使用回数の保存を行う。
- `RevocationBook` そのものの保存、folder の Journal の id・方針の先頭・世代・ApprovalUses（G17 12 章）。
- GAP-13・#21・#22・秘密の 2 重登録・関門の止め・再開・`owner_resume` の本物さ・`raise_owner_epoch`：設計またはオーナーの決め事として一覧に残す。
- （G23 で追記。P139 指 2）次の 6 つも取り込みの時の作業にする。中身は `docs/reviews/G23_P139_FIXES.md` 5 章・6 章。
  1. 足し直し：証人に足せなかった記録を印と一緒に残し、次の書き込みか起動の時に足し直す道（G23 で部品に入れた。本物の証人・本物の folder の上で、起動の手順の始めに `WitnessWriter.add_waiting()` を呼ぶこと）。
  2. 立て直しの手順：証人が戻らない時、確定の CHARGE を失った時、作りの途中で落ちた folder の、オーナーの手での立て直し（G23 6 章の下書きを、取り込みの時に確かめて決める）。
  3. OWN-2 の設定：Receipt の鍵（G15）・証人の鍵・folder の持ち主と権限（0700）・folder を置く場所を、実の鍵の決定（0.2-2）と合わせて決める。
  4. つなぎの部品が行う復元の手順：folder を開く → 待ちの記録を足し直す → 印を読む → 復元の判断 → `RestoreApplication` → オーナーの再開。試験の `Chain.restart_from_folder` が今の形。本物のつなぎの部品はまだ無い。
  5. backup の中身：P1 の folder の全部の file（`ledger.*`・`bindings.*`・`uses.*`・`checkpoint.json`・`folder.json`）。証人の印の folder（`witness_head.json`）は backup から戻さない（G18）。
  6. 本番では harness を P1 と別の process で動かす（P1 の鍵・folder・証人への書き手を harness から離す）。
- （G23 で追記）#20（ExactApproval の使用回数の保存）は G23 で P1 の folder に入れた。上の 1 行目の「使用回数の保存」は済み。ApprovalUses の型そのもの（`runtime.send_entrance`）は変えていない。

## 7. 期待を変えた古い試験

| 試験 | 変えた所と理由 |
|---|---|
| `test_g07_ledger_admin.py`・`test_g13_p135_fixes.py` | 管理の口の種類と「止まっている間に取る」種類に `REVOCATION_RECORDED` を足した（G20 の新しい記録） |
| `test_g13_p135_fixes.py` | 復元の適用に証人の偽物を渡し、床が 1 回書かれることを確かめる（`WITNESS_REQUIRED` になったため） |
| `test_g14`・`test_g15`・`test_g16` | 入口を作る所で `witness`（書き手）と `worker_gen` を渡す。復元の適用に `witness=` を渡す |
| `test_g16` 「1 回だけ尋ねる」 | 証人の偽物で床の回数（1）も数える |
| `test_g16` 確定した CHARGE を失った復元の 2 回目 | 理由が両方の場合とも `WITNESS_INVALID` になった。入口が復元で開く時に checkpoint を書くので、証人の側が先に食い違いを見つける（安全側） |

## 8. 判断を仰ぐ点

1. c の「台帳」を Spend Ledger と読み、新しい記録の種類 `REVOCATION_RECORDED` を足した。Journal の台帳の意味なら、取り込みの時に Journal にも残す必要がある。
2. Run が押さえの後で終わった call は、何も出ていないと分かる時だけ戻し、それ以外は最大額で不明として数える（多めに数える側。あとで `reconcile` で直せる）。
3. 開く復元の適用には証人が要るようにした（`apply` の口が変わった。pre-3a の module の中だけ）。
4. 範囲の名は、台帳の記録では印字できる ASCII（1〜128 字、64 個まで）に絞った。帳の側より狭い。
5. `MAX_LEASE_SECONDS` を 3 秒とした（これまでつなぎの部品が使っていた値）。

## 9. 試験

`tests/unit/test_g20_parts.py`（新、52 本。a・b・c・d・つなぎの部品の source・世代・各部品の端の場合）。

## 10. 結果

### 10.1 commit（`dev/pre-3a`、`22996e6` から）

| commit | 中身 |
|---|---|
| `705d9f6` | 4 つの部品、閉じた型のずれ、つなぎの部品、試験 |
| `17f747e` | この文書 |
| （この節を書いた commit） | 結果を書き足した（文書だけ） |

### 10.2 赤（直す前の木 `22996e6` に新しい試験を置いた）

両 UID とも収集の失敗（新しい名が無い）、rc=2。SigIgn `0000000001001000`。

### 10.3 緑

`tests/unit/test_g20_parts.py`：両 UID で 52 passed（SigIgn `0000000001001000`）。pre-3a の試験（`-k "g0 or g1 or g2"`）：2330 passed。

### 10.4 変異（変えた所だけ、両 UID）

73 個。最初の回で 67 個が落ち、6 個が残った。4 個（A22・C11・C15・G02）には試験を足し、両 UID で落ちることを確かめた。残る 2 個は同じ働きの変異：

- C06（台帳の `<=` を `<` に）：同じ世代の記録は、台帳の冪等の鍵（`revocation:<gen>`）で先に答えが決まる（同じ中身なら前の記録、違えば `SpendConflictError`）。確かめの所まで来ない。
- D04（Lease の有限の確かめを外す）：NaN は `0 < v` が偽、無限大は `v <= 3` が偽で、どちらも同じく拒まれる。

結果：73 個のうち 71 個が落ちる、2 個は同じ働き（両 UID 同じ）。

### 10.5 回帰（git clone の中、両 UID、SIGINT・SIGHUP の wrapper 経由）

clone `17f747e`、`tests` 全体。

| UID | 結果 | SigIgn |
|---|---|---|
| 1000（clone の持ち主 1000） | 8582 passed、141 deselected、失敗 0、rc=0 | `0000000001001000` |
| 0（clone の持ち主 root） | 8582 passed、141 deselected、失敗 0、rc=0 | `0000000001001000` |

E-5 の試験 41 本は走らせていない（承認が無い。いつもどおり）。

### 10.6 静的な検査・守るもの

ruff check・ruff format・mypy（480 file）・lint-imports（14 kept、0 broken）は通った。守る名（Budget ほか 8 つ）の AST は `22996e6` と同じ。変えた src は pre-3a で足した module だけ（9 個）。

## 11. 限界

- `MemoryHeadMarks` は試験向け（メモリだけ）。本番の印は `WitnessFolder`。
- 復元の適用が拒まれて別の適用をし直すと、床がもう一度書かれることがある（同じ値。害は無い）。
- Run の終わりで不明として数えた call は多めに数える（8 章 2）。
- 同じ process の悪いコードが部品を通らずに台帳や証人を触ることは防げない（これまでの限界のまま）。
