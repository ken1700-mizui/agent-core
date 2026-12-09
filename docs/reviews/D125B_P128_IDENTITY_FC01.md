# D125b：P128 #1 の直し（材料の file）、identity、W-C4 の残り、FC-01 の偽の drive、構造の基準

> 文書の状態：**DRAFT**（開発の側の記録。独立の審査は受けていない）。D125 の文書（`docs/reviews/D125_P128_AND_WC4.md`）の続き。
> 作成：2026-12-09（Claude Code ①、main-dev）
> 対象：A `impl/phase-2-evaluation`、B `dev/weekend-e6-development`
> 凍結の木：A `8f4b7ce`、B `a9a3dd7`（始める前に remote の A・B がこの SHA のままであることを確かめた）
> 入力：D125b の指示文（`evid/instruction/D125b_instruction.txt`）、D125 の文書の 1・5・6.3・8 章、OWNER_DECISIONS の D125b-1
> 費用 $0。CI・有料 API・本物のモデル・外部 VM・E-5/E-6 の実行・特権の試験・PR はしていない。秘密は書いていない。守る部品・`tests/prototypes/c6_foundation` は変えていない。`e6_c6.py` は D125b-1 1 の `Layout` の材料の file の件だけ変えた（6.2）。

確かめた事実と推測を分けて書く。推測や未確認のものは、そう書く（10 章）。

> **D126 の訂正**（P132 の指摘、`docs/reviews/D126_P132_FIXES.md`）：1.2 の表の V-1〜V-10 の赤の数、4 章の `e6_c6.py` の行の書き方、1.1 の A の decoder の説明、7.1 と 11 章の MB-9 の扱いを直した。直した所には「D126」と書いた。

## 0. まとめ

- **P128 #1**（D125b-1 1）：正式の判定に使う値は、権威が export から決まった decoder で作る `run-evidence.json`（C6 の `Layout` の材料の file）を `Lease.bytes` から作り直したものになった。replay の値は照らすだけで、違えば FAIL。D125 1.1 の表の 6 行は、凍結の木で赤、今は緑（1 章）。
- **identity**（D125b-1 2）：診断の source の identity に domain（`agent-core/e6-diagnostic-source/v2`）と収集の id（`.diag` の genesis の `diag_id`）が入った。正式の使用は、C4 が確かめた lease の `.diag` のバイトの genesis から id を読む（守る部品の C4 は変えていない）（2 章）。
- **W-C4 の残り**：正式の使用が判定する source は、確かめた写しの run の値の中の source（path を開かない）。N2-1〜N2-7 を書いた（N2-2 は PASS にならない。N2-8 は段階 3）（3 章）。
- **D122 の走査**（D125b-1 4）：行の始まりが `POP_EXCEPT` の LINE の事象では割り込まない。狭まるのはちょうど 1 か所（`Pipeline._dispose.<locals>.step` の `return False, None`）であることを試験で固定した（4 章）。
- **FC-01 の偽の drive**（D125-1 1）：形 (d) は C-01・FC-01・FC-08 の 3 つの実行の run になり、正式の受入が FC-01 の `removal` の読み手（W62 U5）まで届く（5 章）。
- **構造の基準**：形 (a)・(a1)・(b)・(c)・(d) のどれでも、使用の段の証拠の file への操作は 0。`run-evidence.json` は記録と同じ扱い（descriptor からの名前で開くのは段 5 と 12 の 2 回）（6 章）。
- 変異・全体の回帰・静的な検査は 7・8 章。commit と patch-id は 9 章。判断を仰ぐ点は 11 章。

## 1. P128 #1：判定は確かめた写しの値だけから【確認済み】

### 1.1 形

- `tests/support/e6_run_evidence.py`（新しい）：run の値の型つきの JSON（`agent-core/e6-run-evidence/v1`）。
  - 閉じた型の一覧（22 の dataclass）だけを書く。path の欄（`RunEvidence.record_path`・`DiagnosticSource.record_path`・`P1Snapshot.path`）と鍵の欄（`key`）は書かない。
  - 大きさ・深さ・数の上限、有限の数、型の取り違えの拒否。
  - `decode(data, key=, place=)` は、path の欄を開けない場所（`/nonexistent/...`）に、鍵の欄を権威の鍵にして作り直す。
  - `differences(verified, replayed, key=)`：照らす欄ごとの違い（`facts` はキーごと）。replay の鍵の欄が権威の鍵でなければ `"key"`。
- `e6_c6.Layout` に `material`（1 つの名前。記録・`.head`・`.diag`・`.diag.head`・`.lock`・journal と重ならない）。`files()` の最後に足す。段 5・6・7・12 は `files()` を回すので、読み・digest・目録・一覧・再確認に自動で入る。段 7 は閉じた側のまま。
- `e6_launcher.acceptance_pipeline` は `material=run-evidence.json` の `Layout` を作る。
- 権威（`e6_trust._bundle`）：
  1. replay の export の検査と再構成（今までどおり）の後に、replay の module の決まった decoder（`decode_export`）で export から値を作る。decoder が無い module は拒む。decoder の失敗は `TrustError`。
     - D126 の補い（P132 #5）：A の `e6_formal_world.install_replay` の `decode_export` は**試験の世界の代わり**（state の evidence に権威の preflight の記録を入れて返すだけで、export を読まない）。export を検査して読む本物の decoder は B の `e6_replay.decode_export` だけ。A の V の試験は「権威が書いた file を `Lease.bytes` から読んで判定する」作りを確かめたもので、本物の decoder の確かめは B の R の試験による。
  2. 値を書けなければ `TrustError`。
  3. replay が `run-evidence.json` を置いていたら拒む。`O_EXCL|O_NOFOLLOW`、0600 で書き、他と同じく 0400 にする。
- 使用（`e6_cases._accept_verified`）：
  1. `Lease.bytes("run-evidence.json")` から値を作り直す（無い・読めないは FAIL）。
  2. replay の値と照らす。違いがあれば FAIL「the replay's evidence is not the verified evidence: …」。
  3. 作り直した値を判定する。
- B：本物の replay（`e6_replay`）に決まった decoder `decode_export` を足した（export の検査を `_checked`、値の組み立てを `_evidence` に分け、`replay_export` の振る舞いは変えていない）。decoder は path を持たない値を返し、作業の一時ディレクトリを残さない。

### 1.2 赤から緑【確認済み、`evid/red/`・`evid/green/`】

凍結の木（A `8f4b7ce`、B `a9a3dd7`）に新しい試験を置いて走らせ、赤を記録した。どの走りも UID 0 と UID 1000 の両方。

| 試験 | 凍結の木 | 今 |
|---|---|---|
| A `test_d125b_verified_values.py` V-1〜V-10 | 36 failed、6 passed（V-1 の対照 ×3 と V-8 ×3 は held）。D126 の訂正：前は「35 failed」と書いていた。初めの記録 `evid/red/values_frozenA_uid*.txt` は V-10 を足す前の file のもので、V-10 を含めた記録が無かった。D126 で今の file を凍結の A `8f4b7ce` で走らせ直した（両 UID、D126 の証拠 `evid/red/values_v1_v10_frozenA8f4b7ce_uid*.txt`。V-11・V-12 も合わせると 41 failed、6 passed） | 緑 |
| A 同 V-11（判定する値が replay の object でない。変異 MB-1 で足した） | 3 failed | 緑 |
| A 同 V-12（replay が置いた `run-evidence.json` を拒む。変異 MB-9 で足した） | 2 failed（DID NOT RAISE） | 緑 |
| A `test_d125b_run_evidence_codec.py` C-1〜C-9 | import error（module が無い） | 緑 |
| B `test_d125b_real_replay.py` R-1〜R-5（本物の replay、形 c・d） | 15 failed、2 passed | 緑 |

D125 1.1 の表の 6 行（V-1・V-2、形 a・a1・b。B は R-1・R-2、形 c・d）：

| replay が返す値の変え方 | 凍結の木 | 今 |
|---|---|---|
| 変えない（対照） | UNCONFIRMED（synthetic） | UNCONFIRMED（synthetic）：同じ |
| `facts.timing.load` を範囲の外に | FAIL（timing） | FAIL（the replay's evidence is not the verified evidence） |
| `facts.uncertainty` を消す | UNCONFIRMED | FAIL（同上） |
| `executions` を消す | UNCONFIRMED | FAIL（同上） |
| `traces` を消す（B では「実行の state を変える」。下） | UNCONFIRMED | FAIL（同上） |
| `preflight_ledger` を空に | UNCONFIRMED | FAIL（同上） |

- B の R-2 では、形 c・d で `traces` は元から空なので「消す」は何も変えない。代わりに「最初の実行の `state` を変える」を使い、変えが値を本当に変えることも試験の中で確かめた。
- V-3：保持の 1 つの写しに対して 2 つの replay（範囲の中と外の facts）。保持の digest は同じで、どちらも同じ確かめた値で判定される。
- V-4：PASS の側に偽った replay は PASS に届かない。

### 1.3 変えた既存の試験と理由

| 試験 | 変えたこと | 理由 |
|---|---|---|
| `test_d76_a_shared.py` の stub の replay | `decode_export` を足した | 決まった decoder の無い replay の module は拒まれる（D125b-1 1） |
| `test_d85_a_diag.py` の `_inner` | 判定の呼び出しが無い場合を許す | 照らしで FAIL になると判定は呼ばれない（違えば FAIL） |
| `test_d121`（FC-08 の再構成の無い場合） | 期待は変えていない | decoder を replay の再構成の検査の後に置いて、元の拒否の文言を保った（A `878e194`） |

## 2. identity：domain と収集の id【確認済み】

- `DIAGNOSTIC_IDENTITY_DOMAIN = "agent-core/e6-diagnostic-source/v2"`。
- `evidence_identity` は domain・record_id・scope・run_id・collection_id・required・approved_empty。
- `genesis_collection_id(data)`：`.diag` の 0 行目が genesis（`seq` 0、`kind` genesis）で、`diag_id` が 32 桁の 16 進であること。そうでなければ `EvidenceError`。
- `DiagnosticSource.collection_id`：作り手（coordinator、`path_inputs`）は run の `.diag` の genesis から名づける。path の判定（`verify`）は、source の名づける収集と record の genesis が違えば、または読めなければ、完全でない。
- 正式の使用（`_verified_inputs`）：承認された identity の収集の id は、lease の `.diag` のバイト（段 8 で C4 が鎖と MAC を確かめた）の genesis から読む。source が名づける値は使わない。
- B：export の codec（`e6_artifacts._encode`・`e6_replay._decode`）が `collection_id` を運ぶ。

変えた既存の試験と理由：

| 試験 | 変えたこと | 理由 |
|---|---|---|
| `test_d123_wc3a.py` D-3 | 固定の digest を新しい値にした（古い値も残し、違うことを確かめる） | identity に domain と収集の id が入った（D125b-1 2）。別の path と鍵でも同じであることは保った |
| `test_d72_a_diag.py` の `_diag_run` | source に `collection_id` を与える | 収集を名づけない source は完全でない（D125b-1 2） |
| `test_d65_corrections_b.py` D64-07 | 同上。名づけない source が完全でないことも確かめる | 同上 |
| B `test_d67_b_i2.py` D66-10(c) | 同上。名づけない source が UNCONFIRMED であることも確かめる | 同上（D125b の B の回帰で見つけた） |

## 3. W-C4 の残りと N2 の表【確認済み】

- 正式の使用が判定する source は、`run-evidence.json` から作り直した値の中の source で、path は開けない場所を指す（`_relocated` は無い）。
- 承認された収集との照合は、lease の確かめたバイトだけで決まる（2 章）。

| N2 | 内容 | 場所 | 種類 | 結果 |
|---|---|---|---|---|
| N2-1 | 同じ証拠を別のディレクトリ（深い所、別の名前、tmpfs）で replay・保持 | A `test_d125b_identity.py` | held | DIAG-01 が合い、clean の終わり |
| N2-2 | 収集の中身を 1 バイト変える | A 同 | held | PASS にならない（clean でもない） |
| N2-3 | identity の欄を 1 つ入れ替える（scope・run_id・record_id・collection_id） | A 同 | collection_id は new、他は held | FAIL（承認された収集でない） |
| N2-4 | 同じ record・scope・run の別の収集を名づける | A 同 | new | FAIL（D125b の前は合っていた） |
| N2-4b | 別の run の record の file を置く | A 同 | held | 段 8 で C4 が拒む。PASS にならない |
| N2-5 | 別の鍵を名づける | A 同 | held | FAIL |
| N2-6 | 保持の外の source | A 同 | held | 保持の時に権威が拒む（bundle が無い） |
| N2-7 | export の codec と本物の replay を通しても identity・中身・clean の終わりが同じ | B `test_d125b_identity_b.py` | new | 同じ |
| N2-8 | 本物の収集 | — | 段階 3 | しない |

赤：A は凍結の木で 6 failed、9 passed（I-1〜I-4、N2-3[collection_id]、N2-4 が赤）。B の N2-7 の 2 件は凍結の B で 2 failed（`collection_id` が無い）。UID 0・1000 とも同じ（`evid/red/identity_*`）。

## 4. D122 の割り込みの走査：`POP_EXCEPT` の行（D125b-1 4）【確認済み】

- 理由（D125 6.3 の再掲）：`e6_c6.py` の `Pipeline._dispose.<locals>.step` の `except BaseException` の中の `return False, None` の行（D126：行の番号ではなく qualname と行の文で書く。番号は D125b の `Layout` の変更で動いた）の LINE の事象は、最初の命令が `POP_EXCEPT`（offset 170）で、例外の表は 170〜178 を覆っていない。そこで callback が例外を起こすと、`POP_EXCEPT` が走らないまま frame を出て、thread の「処理中の例外」が後の試験に残る。
- 直し（試験の側、`tests/unit/test_d122_c6_interrupt.py`）：行の始まりの命令が `POP_EXCEPT` の LINE の事象では割り込まず、数えるだけ（`_with_exits` と同じ扱い）。
- **走査の範囲は 1 か所狭まる**。`test_d125b_the_scan_skips_exactly_one_pop_except_line` が、`e6_c6.py` の全部の code object で該当する所が `[("Pipeline._dispose.<locals>.step", "return False, None")]` だけであることを固定する。
- `test_d125b_the_scan_leaves_no_handled_exception`：`release-fails` の走査の各走りの後で `sys.exception()` が空であること。
- 赤：凍結の A で、古い注入（`POP_EXCEPT` を飛ばさない）のまま新しい試験を走らせ、272 番目（`Pipeline._dispose.<locals>.step` の `return False, None` の行）で例外が残ることを記録した（`evid/red/popexcept_frozenA_old_injector_uid0.txt`）。
- D122 の file の全部：A で 24 passed（389 秒）。
- 本物の signal がこの命令の所で届かないことは推測で、確かめていない（10 章）。

## 5. FC-01 の偽の drive：形 (d) が U5 に届く（D125-1 1）【確認済み】

### 5.1 形

- `e6_fc08.fc08_run(fault_case=True)`：C-01 の閉じと FC-08 の間に、固定の FC-01 の instance を足す。
  - 承認：`FC-01` の bounds（`fault_injection`）、manifest の receipt（`expect` は `fault_case`）、母集団の固定の instance（receipt 1 つ、割り当て 1）、承認された拒否の slot（`s-fc01-probe`、`during_stop`、`refused`）、`diag_required` に FC-01 の target の `removal`（site `closed_target`）。
  - prepare（設定、明示の許可の下）：reserve・create・register・confirm_start・start、`started`。期限を過ぎさせ、supervisor が kill を求める（KILL_REQUESTED）。
  - fault：coordinator の fault の adapter（`StartFault`）が、target の分かっている場合はその parent をすぐ消す（`remove_parent`）。何も構えたまま残さない。
  - drive：止めの間の受付を承認の slot で調べ（拒まれる）、supervisor が止めを確かめる（KILLED、`ended_namespace_init`）。supervisor は閉じた target の parent を片付け、その receipt と target の `removal` の行（site `closed_target`、結果 `absent_before`）を書く。
  - FC-01 の判定：KILL_REQUESTED → (U, K) の K、`basis` と `removal` の証拠。
- 試した形と、とらなかった理由【確認済み：試して見た】：
  - CONFIRMED（期待は U だけ）：parent を消すと KILL_UNCONFIRMED になるが、`removal` の行は書かれない（行は release と閉じた target だけ）。release すると最後の state が RELEASED になり期待に合わない。
  - ATTACHED：EXPIRED_UNSEEN になり、やはり `removal` の行が無い。
- `e6_real_world.run_of("d")` はこの run を使い、C-01 と FC-01 の実行が診断を運ぶ。
- 偽の kill の観測（`CgKills`）：今までは window に関わらず世界の全部の kill を返していた。FC-08 が前の FC-01 の止めを「帰属の無い kill」として見て UNCONFIRMED になった。成功した checked kill に collector と同じ時計（`time.monotonic_ns`）で時刻をつけ、case の window の中だけを返すようにした（adapter の約束どおり）。

### 5.2 試験【確認済み、`evid/red/fc01_frozenB_uid{0,1000}.txt`】

`tests/unit/test_d125b_fc01_form_d.py`（B だけ）。凍結の B で 4 failed、今は緑。

| 試験 | 内容 |
|---|---|
| F-1 | 形 (d) の実行は C-01（CONFIRMED、診断あり）・FC-01（KILL_REQUESTED、診断あり）・FC-08（CONFIRMED、診断なし） |
| F-2 | 正式の受入が FC-01 の `removal` を読み（U5 の読み手が確かめた source で呼ばれ、行を見つける）、clean の終わり |
| F-3 | 読み手の verdict から FC-01 の行を除くと、正式の判定は UNCONFIRMED「no removal observation of the case's target」 |
| F-4 | 偽の kill の観測は case の window だけを答え、拒まれた kill には時刻をつけない |

変えた既存の試験と理由（どちらも「(d) に FC-01 の実行が加わり、それも診断を運ぶ」ため）：

- `test_d124_wc3b.py` S-1 (d)：診断を運ぶ実行の並びを `[True, False]` から `[True, True, False]` に。
- `test_d125b_identity_b.py` N2-7：source が 2 つ（同じ source）になった。

## 6. 構造の基準：使用の段の証拠の file への操作は 0【確認済み、`evid/structure/struct_B_uid0.json`】

### 6.1 計測

- `tests/unit/test_d125b_structure.py` T-1（A では形 a・a1・b、B では c・d も）：
  - `run-evidence.json` は保持の file の 1 つ。
  - 正式の受入の全部で、`run-evidence.json` への操作はすべて保持のディレクトリの descriptor からの名前で、記録への操作と同じ（開くのは段 5 と 12 の 2 回）。
  - 使用の段の証拠の file への操作は 0（S-1 と同じ計測、path で絞らない）。
  - 使用が decoder に渡したバイトは、保持の file のバイト（trace の前に読んだもの）。
- 凍結の A では import error（module が無い）。

| 形 | 使用の段に入った回数 | 使用の段の証拠の操作 | 保持の file の数 | `run-evidence.json` への操作（正式の受入の全部） | 記録と同じ |
|---|---|---|---|---|---|
| a | 1 | 0 | 7 | descriptor からの名前で open 2、`os.stat(dir_fd)` 5 | 同じ |
| a1 | 1 | 0 | 7 | 同上 | 同じ |
| b | 1 | 0 | 7 | 同上 | 同じ |
| c | 1 | 0 | 7 | 同上 | 同じ |
| d | 1 | 0 | 7 | 同上 | 同じ |

- 既存の S-1・S-2（D123・D124）は保持の file の全部を数えるので、新しい file も含めてそのまま緑。

### 6.2 守る部品と `e6_c6.py`【確認済み】

- 凍結の木からの diff：守る部品（`src/agent_core/types`・`src/agent_core/runtime`・`src/agent_core_supervisor`・`e6_harness.py`・`e6_observations.py`・`e6_evidence.py`・`tests/prototypes`）は A・B とも 0 行。
- `e6_c6.py` は A・B とも `Layout` の材料の file の件だけ（14 行足し、2 行消し）。
- 名前 `Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation` を含む変えた行は 0。

## 7. 変異【確認済み、`evid/mutants/`】

走らせ方：D125 の走らせ方（`mutate.py`）を写したもの。1 つの変異ごとに木の写し（`/tmp/d125b/mut/u<UID>/`、親は root 0755、UID ごとに 0700）と新しい basetemp。sigdfl の下で UID 0 と UID 1000 の両方。どの pytest の process も SigIgn は `0000000001001000`。

### 7.1 A（`muts_a.py`、最後の走り：`muts_a_uid{0,1000}.txt`）

| 変異 | 内容 | 結果（両 UID） | 殺した試験 |
|---|---|---|---|
| MB-1 | 照らしの後に replay の値を判定する | 殺した | V-11 |
| MB-2 | 照らしをしない | 殺した | V-2 ほか |
| MB-3 | 鍵の照らしをしない | 殺した | C-9、N2-5 |
| MB-4 | `facts` のキーの違いを数えない | 殺した | C-8、C-9 |
| MB-5 | 材料の file を `Layout.files()` に入れない | 殺した | T-1、V ほか |
| MB-6 | pipeline が材料の file を名づけない | 殺した | T-1、V ほか |
| MB-7 | 材料の file を replay の値から作る | 殺した | V-2 ほか |
| MB-8 | decoder の失敗を無視する | 殺した | V-10 |
| MB-9 | `O_EXCL` を `O_TRUNC` にする | **生き残った**（D126：同じ意味の変異ではなかった。D126 で作り方を直し、R-1 が殺す） | — |
| MB-10 | replay が置いた材料の file を拒まない | 殺した | V-12 |
| MI-1 | identity から domain を除く | 殺した | I-1、D-3 ほか |
| MI-2 | identity から収集の id を除く | 殺した | I-1、D-3 ほか |
| MI-3 | source の収集を照らさない（path の判定） | 殺した | I-4 |
| MI-5 | genesis の id の形を調べない | 殺した | I-2 |
| MI-6 | genesis の行であることを調べない | 殺した | I-2 |
| MP-1 | `POP_EXCEPT` の行でも割り込む | 殺した | `test_d125b_the_scan_leaves_no_handled_exception` |

- MB-9：`O_EXCL` の直前に `lexists` の拒否（MB-10・V-12 で固定）があるので、1 つの thread の試験では違いが出ない。`O_EXCL` は、その間に別の手が file を置く競りへの 2 つ目の守りで、試験では作っていない。同じ意味の変異として残す。
  - **D126 の訂正**：この判断は誤りだった（P132 #2）。`lexists` の直後に別の手が file を置くと、元の木は `FileExistsError` で拒み、MB-9 は bundle を作る。D126 で `lexists` の確認をやめ、`O_CREAT|O_EXCL` の 1 回の作成だけにして、既にあれば `TrustError` にした。MB-9 は D126 の R-1 が両 UID で殺す。
- 最初の走り（`muts_a_uid{0,1000}_first.txt`）で MB-1・MB-3・MB-4・MB-9 が生き残り、MI-1・MI-2 は試験の名前の誤りで何も走らなかった。
  - MB-1 は V-11、MB-9 の調べから V-12 と MB-10 を足した。
  - MB-3・MB-4 は、変異の試験の選び方が V の file だけだった（鍵と facts の照らしは C と N2 の file が固定する）。選び方を直した。
  - MI-1・MI-2 は D-3 の試験の名前を直した。
  - 最初の走りの途中で V-11・V-12 を足したので、最初の走りの後半の行は足した後の木を写している。最後の走りは全部を同じ木（A `a87cf1e`）で走らせた。

### 7.2 B（`muts_b.py`、`muts_b_uid{0,1000}.txt`）

| 変異 | 内容 | 結果（両 UID） | 殺した試験 |
|---|---|---|---|
| MF-1 | kill の観測が世界の全部の kill を返す（前の形） | 殺した | F-1〜F-4 |
| MF-2 | 拒まれた kill にも時刻をつける | 殺した | F-4 |
| MF-3 | target の分かっている fault も構えるだけ | 殺した | F-1〜F-3 |
| MF-4 | FC-01 の実行が診断を運ばない | 殺した | F-1〜F-3 |
| MF-5 | 形 (d) に FC-01 が無い（D124 の形） | 殺した | F-1〜F-3 |
| MC-1 | export の codec が収集の id を書かない | 殺した | N2-7 |
| MC-2 | replay の decode が収集の id を読まない | 殺した | N2-7 |
| MC-3 | coordinator が収集を名づけない | 殺した | N2-7（形 d） |
| MD-1 | 本物の replay の decoder が preflight の記録を使わない | 殺した | R-1 ほか |

## 8. 回帰と静的な検査

### 8.1 全体の回帰【確認済み、`evid/regression/`】

走らせ方：D125 と同じ（UID ごとにその UID が持つ git clone の中で `tests/` 全体、worktree の locked venv、`-p sigplug -rfE`、走りごとに自分専用の深い basetemp、終わったら消した）。sigdfl の下。

| 木 | HEAD | UID 1000 | UID 0 |
|---|---|---|---|
| A | `a87cf1e` | 7442 passed、**失敗 0** | 7442 passed、**失敗 0** |
| B | `926ecca` | 8237 passed、**失敗 0** | 8237 passed、**失敗 0** |

- どの pytest の process も SigIgn は `0000000001001000`。
- 最初の走らせ方（後ろの走りの 30 分の上限）で A の UID 0 の走りが途中で止められた。その記録は `a_whole_uid0_stopped_at_limit.txt` に残した（失敗ではない）。残りの 3 つを nohup で走らせ直した（RULE-LIGHT-1）。nohup の下の runner は SIGHUP を無視して始まった（`0000000001001001`）。sigdfl が既定に戻した（`0000000001001000`、`runner.txt`）。
- 途中の B の広い走り（D125b の試験と e6 の試験、2927 件）で、`test_d67_b_i2.py` の D66-10(c) が 1 件失敗した。収集を名づけない source が完全でなくなったため（2 章の表、B `55347f2` で直した）。その traceback にも D122 の走査の「処理中の例外」の連なりが出ていた（4 章の直しの前の B）。

### 8.2 静的な検査【確認済み、`evid/static/`】

- A `a87cf1e`・B `926ecca`：ruff check、ruff format、mypy（strict。A 440・B 509 の file）、lint-imports（10 kept、0 broken）がどれも通る。
- 守る部品の diff は 0 行。`e6_c6.py` は `Layout` の件だけ（6.2）。

## 9. commit・SHA・patch-id

`patch-id --stable` で比べた（`evid/static/patch_ids.txt`）。B の commit はどれも A の commit の `cherry-pick -x`（B だけのものを除く）。

| A | B | patch-id |
|---|---|---|
| `f3a2be8` D125b-1（文書だけ） | `317ef5a` | 同じ |
| `75ce1dd` 材料の file と判定（P128 #1） | `3b96390` | 違う（B の D124 の `e6_formal_world` の文脈で解いた） |
| `671c900` decoder を replay の export の検査の後に | `4d890e6` | 同じ |
| `878e194` decoder を replay の再構成の後に | `35fa254` | 同じ |
| — | `634c9e9` 本物の replay の decoder（B だけ） | — |
| `1435f58` identity | `811dab1` | 同じ |
| — | `55347f2` identity の B の部分（codec・coordinator、B だけ） | — |
| `f5a7880` D122 の走査の `POP_EXCEPT` | `5b5bebd` | 同じ |
| — | `6d660da` FC-01 の偽の drive（B だけ） | — |
| `172c473` 構造の基準 | `6914c22` | 同じ |
| `4634e0b` V-11 | `b2b7310` | 同じ |
| `a87cf1e` V-12 | `926ecca` | 同じ |
| この記録と STATUS の commit（文書だけ） | その `cherry-pick -x` | 報告に書く |

## 10. 未確認のこと・推測

- 4 章の「本物の signal は `POP_EXCEPT` の所では届かない」は CPython の作りからの推測で、確かめていない。走査はその 1 か所を見なくなった。
- 5 章の FC-01 は偽の cgroup と偽の sandbox の上の形。本物の kernel で parent を消した時に supervisor が同じ `ended_namespace_init` と `absent_before` を書くかは、E-6 の VM で確かめる項目（段階 3）。
- 形 (d) の FC-01 は KILL_REQUESTED の行だけを作った。CONFIRMED・ATTACHED の行で `removal` の証拠を持つ形は、今の supervisor では作れなかった（5.1）。FC-01 の CONFIRMED の行（期待は U だけ）は、`removal` の証拠を構造として持てない。設計の確かめが要る（11 章の 2）。
- 凍結の木の赤のうち、C（codec）と T-1（構造）は module が無いための import error で、振る舞いの違いではない。

## 11. 判断を仰ぐ点

1. **FC-01 の CONFIRMED・ATTACHED の行と `removal` の証拠**（5.1、10 章）：今の supervisor は、`removal` の行を release と閉じた target（RELEASED・KILLED）の時だけ書く。
   - CONFIRMED（期待は KILL_UNCONFIRMED だけ）：parent を消すと KILL_UNCONFIRMED になり、`removal` の行は書かれない。FC-01 の証拠は `basis` と `removal` なので、この行は構造として UNCONFIRMED「no removal observation of the case's target」で止まる。
   - ATTACHED：偽の世界では EXPIRED_UNSEEN になり、やはり行が無い。
   - E-6 の FC-01 を KILL_REQUESTED の行で行うか、CONFIRMED・ATTACHED の行の証拠（または期待）を見直すか、設計担当の判断がほしい。D125b は KILL_REQUESTED の行で (d) を作った。
2. **MB-9 の扱い**（7.1）：`O_EXCL` は `lexists` の拒否の後の 2 つ目の守り（競りへの守り）で、試験では違いが出ない。同じ意味の変異として残してよいか。→ **D126 で取り消し**（同じ意味ではない。7.1 の訂正）。
3. **偽の kill の観測の window**（5.1）：`CgKills` を case の window だけを答える形に変えた（adapter の約束どおり。前は世界の全部の kill）。D124 までの (c)・(d) の結果は変わらない（全体の回帰で確かめた、8 章）。この変更でよいか。
