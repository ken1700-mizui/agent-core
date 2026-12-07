# W61：W-C14 E-6 を実行する対象の枝と、A・B の合わせ方（検討。文書だけ）

> 文書の状態：**DRAFT（検討の案）**。オーナーの承認ではなく、独立の審査でもない。作成：2026-12-07（②、pre-dev）
>
> - W49 の計画書の 6.1 にある **W-C14**（担当は設計担当。②が案を書く）にあたる。
> - 調べた先頭（2026-12-07 の `git ls-remote` で確かめた値）：
>   - A `impl/phase-2-evaluation` `369f182b050c69b6b6bf88e2003537062d20acd7`、書いている間に①が D118 を足して **`20bfaceaafbaaf17191944669e5c2b4e6abcc0fe`**
>   - B `dev/weekend-e6-development` `daac738053b8e374f83746367754196c2e05f9e3`、同じく D118 で **`eb1df0c99cec39e5ba5c80ad13bc43794490f3f9`**
>   - 2 章の数と結論は、新しい先頭（A `20bface`・B `eb1df0c`）で確かめ直した（2.8）。2.7 の試しの木だけは古い先頭（`369f182`・`daac738`）で作った。
>   - 判定器 `dev/w-c6-judge` `1249a11df2b97ce4190a3b48ec4fb1a2132e5718`（W61 の注記の commit `0e519df` は文書の 1 行だけ）
>   - `main` `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c`、`impl/phase-1-foundation` `cfb31bf`
> - この文書で変えたもの：この 1 ファイルの追加だけ。`src/`・`tests/`・既存の文書は変えていない。A・B には push していない。
> - ラベルは W49 の 0.2 と同じ（【確認済み】【提案】【推測】【未確認】）。ほかに【実験】を使う：この container で走らせた結果（2.7）。

## 0. 要約

- **A と B の `src/`・`pyproject.toml`・`uv.lock` は同じ**。B は「A の全部（docs を除く）＋ E-6 を走らせる部品」で、A の commit を `cherry-pick -x` で追っている（2 章）【確認済み】。
- B だけにあるのは、`tests/support` の 15 のモジュール（coordinator・collect・tracefs・capabilities・export・replay・environment など）、`tests/unit` の 38 ファイル、`tools/e6` の 2 つ、`deploy/e6` の 1 つと、`test_wp10_cli_process.py` の D116 F9 の直し（2.2）【確認済み】。
- **E-6 の実行の対象【提案】：案 1（B の commit）**。条件は、その commit の `src/` などが追っている A の commit と同じで、A との差が決めた path の一覧の中だけであること（3.3）。B5（Codex）はその A の commit と、A→B の差を審査する。
- **SG-1 の後【提案】：案 R3**（承認した B の commit を A に merge し、B は凍結して終える）。E-6 が合格した commit が A の祖先になり、A の中で E-6 の回帰を続けられる。`main` は SG-1 と切り離し、Phase 2 の終わりに別に決める（4 章）。
- **順番【提案】**：W-C14 の決定 → 判定器を A に（①）→ B に `cherry-pick -x` し、B の部品を合わせる（`image_id` など）→ W-C3（A → B）→ W-C4 → B5。判定器の取り込みは文字の上では A・B とも衝突しない（merge-tree で確認）。試しの木では、A＋判定器は E-6 の試験が全部通り、B＋判定器は B だけの試験 114 件が閉じた側（UNCONFIRMED）に倒れる（2.7【実験】）。
- オーナーの判断が要る点は 6.1、設計担当が決めてよい点は 6.2。

## 1. 調べ方

- 先頭は `git ls-remote origin` で確かめた。比べるのは `git merge-base`、`git rev-list --count`、`git cherry`（patch-id の同じ commit を見つける）、`git diff --name-status`、`git merge-tree --write-tree`（作業の木を変えない試しの merge）。
- B の部品の依存は、各モジュールの `from support.e6_… import` の行を読んだ。
- 試験は 2.7 だけ（試しの merge の木を手元の clone で走らせた。push していない）。

## 2. A と B が持つもの、違うもの

2.1〜2.6 の数は A `369f182`・B `daac738` で数えた。新しい先頭での違いは 2.8。

### 2.1 歴史の関係【確認済み】

| 項目 | 値 |
|---|---|
| A と B の分かれ目（merge-base） | `0bf3778`（`fix(e6): D64-02, 03, 04, 07 corrections …（D65-B）`） |
| A だけの commit | 95。うち **66 は B に patch-id の同じ commit がある**。残り 29 はすべて docs の commit（STATUS・記録の文書）で、B には B 用の別の docs の commit がある |
| B だけの commit | 137。うち 66 は A と同じ patch-id。残り 71 は、docs 以外が 36（B の部品と B 側の直し）、docs が 35 |
| 取り込みの流れ | A で直し、B に `cherry-pick -x`（A が先）。D117 の 11 章：`99b12cf`＝`398b41f`（patch-id `f48666bb…`） |
| `main` | `aa089ae`（空の最初の commit）＋ `d0b8635`（`.github/workflows/ci.yml` だけ。D6 の例外）。**製品のコードは無い** |
| Phase 1 | `impl/phase-1-foundation`（`cfb31bf`）。A の祖先。`main` には入っていない |

B だけで docs 以外の 36 の commit：週末の W2〜W12（暫定の部品）、D66〜D87 の B 側の直し、`37b0222`（D114 B：起動器の作る実の bundle での正式な受入）、`7b7593f`（D116 F9）、`276ffae`・`dbd169e`・`d07ac93`・`04a157b`（D117：C02 の T18-F1〜F6・C5-N1・C5-N2）。

### 2.2 木の差（A `369f182` → B `daac738`）【確認済み】

| 区分 | 差 |
|---|---|
| `src/`、`pyproject.toml`、`uv.lock`、`.python-version`、`.github/`、`evaluation/`、`tools/`（`tools/e6/` を除く） | **差なし** |
| `tests/support` の共通の 14 モジュール | **同じ blob**：`e6_approved_runs`・`e6_c6`・`e6_cases`・`e6_cpu_fixture`・`e6_evidence`・`e6_harness`・`e6_identity`・`e6_independent`・`e6_launcher`・`e6_observations`・`e6_p1_journal`・`e6_spec_fixture`・`e6_trace`・`e6_trust` |
| B だけ：`tests/support` の 15 モジュール | `e6_adapters`・`e6_artifacts`・`e6_capabilities`・`e6_collect`・`e6_coordinator`・`e6_environment`・`e6_export`・`e6_fakes`・`e6_fc08`・`e6_judged`・`e6_lifecycle`・`e6_probes`・`e6_replay`・`e6_requirements`・`e6_tracefs` |
| B だけ：`tests/unit` の 38 ファイル | `test_weekend_*`（10）、`test_d67_b_*`〜`test_d87_b_*`、`test_d114_b_launcher_formal.py`、`test_d116_f9_release.py`、`test_d117_*`（4） |
| B だけ：道具と設定 | `tools/e6/prepare_check.py`・`tools/e6/prepare_vm.sh`（先頭に「NOT EXECUTED, NOT VERIFIED」）、`deploy/e6/environment.example.json` |
| 両方にあり中身が違う（docs 以外） | `tests/unit/test_wp10_cli_process.py` だけ。B は D116 F9 で読み手を `select.select` から `selectors.PollSelector` に変え、fd 1024 以上の試験を足した。A は元のまま |
| docs | 両方にあり違う：`STATUS.md`、`OWNER_DECISIONS.md`（**B には D72・D74 の行が無い**）、`D76_D75C_CORRECTIONS.md`・`D78_D77_CORRECTIONS.md`。A だけ：`D72_D71_CORRECTIONS.md`・`D74_D73_CORRECTIONS.md`。B だけ：`docs/e6/` の 2 つ、`D79F_D79_CORRECTION.md`、`D117_B_E6_PARTS.md`、`WEEKEND_DEVELOPMENT_REPORT.md` |

A の `STATUS.md` は「進捗の正本」と書いている。B の `STATUS.md`・`OWNER_DECISIONS.md` は正本ではないと読むのが自然だが、そう書いた記録は見つからない【未確認】。

### 2.3 E-6 の部品が何に依るか【確認済み】

| 層 | モジュール | どこにあるか |
|---|---|---|
| 受入の経路（DR-1・DR-2、起動器） | `e6_trust`（`formal_acceptance`）、`e6_c6`（W-C2）、`e6_launcher`（W-C5）、`e6_identity` | A・B（同じ） |
| 判定器 | `e6_evidence`、`e6_cases`、`e6_harness`、`e6_spec_fixture` | A・B（同じ。`dev/w-c6-judge` の前の版） |
| 実行と収集 | `e6_coordinator`・`e6_collect`・`e6_adapters`・`e6_lifecycle`・`e6_probes`・`e6_tracefs`・`e6_judged` | B だけ |
| 能力の検出と準備 | `e6_capabilities`・`e6_environment`・`tools/e6/*`・`deploy/e6/*` | B だけ |
| 書き出しと再生 | `e6_export`・`e6_artifacts`・`e6_replay` | B だけ |
| 合成の試験の部品 | `e6_fakes`・`e6_fc08`・`e6_requirements` | B だけ |

- B だけのモジュールは、どれも判定器（`e6_evidence`・`e6_cases`）を import する（`e6_coordinator` は `e6_evidence`・`e6_cases`・`e6_harness` など 11 を、`e6_capabilities` は `e6_evidence` を、`e6_replay` は `e6_evidence`・`e6_cases` など 10 を）。
- **E-6 を走らせるには、A の受入の経路と判定器、B の実行・収集・検出・書き出しが、1 つの木にそろう必要がある**。そろっている枝は今は B だけ。

### 2.4 判定器の枝（`dev/w-c6-judge`）と A・B【確認済み】

- 分かれ目は A の `dfe1e09`（D111 の記録）。判定器の枝が自分で変えたのは、`tests/support` の 4 ファイル（`e6_evidence.py`・`e6_cases.py`・`e6_harness.py`・`e6_spec_fixture.py`）、古い試験 3 ファイル（`test_d59_e6_evidence.py`・`test_d61_corrections_b.py`・`test_d65_corrections_b.py`）、新しい試験 9 ファイル、`docs/reviews/W53_WC6_JUDGE_FIXES.md`。
- **A も B も、`dfe1e09` の後にこの 7 つの既存ファイルを変えていない**（`git diff --stat dfe1e09 A／B -- <7 ファイル>` が空）。
- 試しの merge（`git merge-tree --write-tree --merge-base=dfe1e09 <A|B> dev/w-c6-judge`）は、A・B とも衝突なし（rc 0）。木は A＋判定器 `d8105260…`、B＋判定器 `4921700e…`。
- 判定器の入口の形：`judge_preflight(facts, expected=None, *, ledger=None)`、`judge_qualification(facts, spec, *, ledger=None)`。足した引数はどれも省略できるので、B の呼び出し（`e6_cases.py:1779`、`test_weekend_capabilities.py` の `judge_preflight(facts)`）は文字の上では壊れない。ただし `expected` が無いと、承認の値の要る項目は UNCONFIRMED になる（W53〜W60 の決まり）。
- 決定 5（W60）：B の能力の検出が `image_id` を出すのは、①が判定器を取り込む時。D117 の 9 章の判断 2（PF で保存した format の配線）と、VM の外の記録の受け渡し（preflight_ledger、PF-11 の運用者の記録）も、同じ時に行う予定（B の `STATUS.md` 17 行）。

### 2.5 B を A に merge した時の衝突【確認済み】

`git merge-tree --write-tree A B` の衝突は **docs の 4 ファイルだけ**（`STATUS.md`、`OWNER_DECISIONS.md`、`D76_D75C_CORRECTIONS.md`、`D78_D77_CORRECTIONS.md`）。コードと試験は衝突しない（A の docs 以外の commit がすべて B に入っているため）。

### 2.6 E-6 の手順が commit をどう使うか【確認済み】

- W50 の 6 章 #27：「承認した commit の SHA（40 桁）」は、「E-6 の実行の対象の branch への取り込み（W49 の W-C14）の後の commit」。
- W50 の BC-2a：VM の外でその commit に `tools/secret_scan.py --mode commit` を走らせ、`/opt/agent-core` に置き、`git rev-parse HEAD` が承認した SHA と同じことを確かめ、`uv sync --locked` で `.venv` を作る。
- したがって、実行の対象は **1 つの commit の木**で決まる。枝の名前と歴史は、その commit をどう作り、どう審査し、後でどう戻すかに効く。

### 2.7 判定器を入れた試しの木での試験【実験】

- 作り方：2.4 の試しの merge の木から、手元だけの commit を作った（A＋判定器 `458c034`、B＋判定器 `b05df0d`。親は A か B と判定器。push していない）。それぞれの `git clone` で、`grep -l "e6_" tests/unit/test_*.py` に当たる試験のファイルを、既定の印の集合で **UID 0 だけ**走らせた（判定器の環境の確認の回帰の後。並行させていない）。UID 1000 では走らせていない。

| 木 | 試験のファイル | 結果 |
|---|---|---|
| A＋判定器（`458c034`） | 41 | **1686 passed**、3 deselected（rc 0） |
| B＋判定器（`b05df0d`） | 77 | **2128 passed、25 failed、89 errors**、3 deselected（rc 1） |

- B＋判定器の 114 件は、**すべて B だけの試験のファイル**（`test_weekend_capabilities`・`test_weekend_coordinator`・`test_weekend_integrated`、`test_d67_b_*`〜`test_d87_b_*`、`test_d114_b_launcher_formal`。A にあるファイルは 0）。
- 中身：111 件は `assert 'UNCONFIRMED' == 'PASS'`（合成の正しい run が PASS でなく UNCONFIRMED になる。errors は fixture の中の同じ assert）。残り 3 件も同じ向き：PF-05 が PASS でなく UNCONFIRMED（`test_discovered_facts_satisfy_the_first_five_items`）、userns の無い PF-05 が FAIL でなく UNCONFIRMED（`test_text_from_adapters_is_checked_too`）、`outcome.accepted` が False（UNCONFIRMED のため）。例外（`ValueError` など）で落ちたものは 0。
- **つまり、判定器を入れると B の部品は閉じた側に倒れる（誤った PASS は出ない）が、B の合成の正しい run が PASS に届かない**。原因は、B の合成の fixture・能力の検出・coordinator が、判定器が W53〜W60 で新しく求める承認の値（`PreflightExpected`：役と UID の配置、`docker_socket_roles` など、`work_image_id`）と事実（PF-05 の AppArmor・seccomp・`daemon.json`、PF-06 の `image_id`、PF-07 の group と ACL など）を渡していないことだと見込む【推測。1 件ずつの切り分けはしていない】。
- 出力は証拠の枝の `out/AJ_e6_uid0.txt`・`out/BJ_e6_uid0.txt`。

### 2.8 新しい先頭（A `20bface`・B `eb1df0c`）での確かめ直し【確認済み】

- 足されたのは D118（P2 の時間の上限、C6 の後始末、起動器の確かめ）。A は `232e2db`・`54f127f`＋docs 2、B は `6516465`・`68f1066`＋docs 2。`src/agent_core_broker/{docker_api,server}.py`、`tests/support/e6_c6.py`・`e6_launcher.py`・`slow_docker.py`、試験を変えた。
- A と B の `src/`・`pyproject.toml`・`uv.lock`・`.python-version`・`.github`・`evaluation`：差なし。共通の `tests/support` の e6 のモジュール：すべて同じ blob。docs 以外の差：B だけの 56 ファイルと `test_wp10_cli_process.py`（2.2 と同じ）。
- 歴史：A だけ 99（68 が B と同じ patch-id。残り 31 のうち docs 以外は `232e2db` の 1 つで、B の `6516465` との差は `test_wp10_cli_process.py` の文脈だけ）、B だけ 141。merge の commit は A・B とも 0。
- 判定器の 7 つの既存ファイルは、A・B とも `dfe1e09` から変わっていない。判定器の試しの merge は、新しい A・B でも衝突なし（rc 0）。B を A に merge した時の衝突は、同じ docs の 4 ファイルだけ。
- **この文書の推奨と条件は、新しい先頭でも変わらない**。D118 の例は、`test_wp10_cli_process.py` の A・B の違いが patch-id の比較を乱すことを示す（3.4 で A にも入れることを勧める理由が 1 つ増えた）。

## 3. E-6 をどの枝のどの commit で実行するか

### 3.1 実行の対象の木に要るもの【確認済み＋提案】

1. A の `src/`（W-C6c・D112〜D116 を含む。今は A＝B）。
2. 受入の経路：`e6_trust`・`e6_c6`・`e6_launcher` を W-C3・W-C4 の後の版で。
3. 判定器：W53〜W60 の版（`dev/w-c6-judge`）と、その後の直し。
4. B の実行・収集・検出・書き出し・再生の部品と `tools/e6`・`deploy/e6`、判定器に合わせた直し（`image_id`、format の配線、VM の外の記録）。
5. B5（Codex）の審査に通った同じ commit であること。BC-2a で SHA を照らす。

### 3.2 選択肢

| 案 | 中身 | 良い点 | 悪い点 |
|---|---|---|---|
| **1. B の commit** | 今の流れのまま。A で直し B に `cherry-pick -x`。B の部品の直しは B で。そろった B の commit `T` を承認する | 今そろっている唯一の枝。新しい作業が要らない。A の歴史と記録は製品の線のまま | B の歴史に週末の暫定の commit を含む。docs は A と別に分かれている（2.2）。A と B の二か所の回帰が続く |
| 2. A に B の部品を取り込み、A の commit | B だけの 36 の commit（docs 以外）を A に `cherry-pick -x` するか、path を限った 1 つの commit で写す | 枝が 1 つになる。記録の正本と実行の木が同じ枝 | E-6 の前に A に大きな取り込みが要る（`tests/support` 15・試験 38・道具）。A の内部受入と Phase 2 の Codex の審査の範囲が広がる。取り込みの点検が 1 回増える |
| 3. 実行のための新しい枝 | A の先頭から作り、B だけの部品の path を B の決めた commit から写す | 木が小さく、何が入ったかが path の一覧で分かる | 3 つ目の線を合わせ続ける規則が要る。木は B とほぼ同じ（docs だけ違う）で、得るものが少ない |
| 4. A に B を merge し、A の commit | merge の commit を A に作る | 歴史に B がそのまま残る。コードは衝突しない（2.5） | E-6 の前に A の歴史の形を変える（A・B とも merge の commit は 0：`git rev-list --merges --count`【確認済み】）。B の暫定の commit が A の歴史に入る |

### 3.3 推奨【提案】：案 1（B の commit）と、それを確かめる条件

案 1 を推奨する。A と B の `src/` が同じで、B は A を追い、E-6 の部品は B にしか無い（2.2・2.3）。今の流れ（A が先、B に `cherry-pick -x`）を変えずに済み、E-6 の前の作業が最も少ない。

承認する B の commit を `T`、それが追う A の commit を `A_T` とし、次をすべて満たすことを承認の条件にする（設計担当が決めてよい技術の点。6.2）：

1. **A の docs 以外の commit が、すべて B に入っている**：`git cherry T A_T` の `+` の行が docs の commit だけか、B の対になる commit との差が名指しした例外の path の中だけ（2.8：D118 の `232e2db` と `6516465` は `test_wp10_cli_process.py` の文脈だけで patch-id が違う）。
2. **製品のコードが同じ**：`git diff A_T T -- src pyproject.toml uv.lock .python-version .github` が空。
3. **共通の `tests/support` が同じ**：2.2 の 14 モジュール（W-C3・判定器の後の版）が A_T と T で同じ blob。
4. **A との差は決めた path の中だけ**：`git diff --name-only A_T T` から `docs/` を除いたものが、B だけの部品の一覧（`tests/support` の 15、`tests/unit` の B の試験、`tools/e6/`、`deploy/e6/`）と、名指しした例外（今は `tests/unit/test_wp10_cli_process.py`）に収まる。
5. **審査**：B5（Codex）は `A_T` の全体と、`A_T`→`T` の差を審査する。承認の記録には `T` と `A_T` の両方の 40 桁の SHA を書く（W50 #27 は `T`）。
6. **凍結**：`T` の承認から E-6 の終わり（B10）まで、B に push しない。

### 3.4 案 1 を採る時に合わせておくこと【提案】

- `test_wp10_cli_process.py` の D116 F9 の直し（poll の読み手）を A にも入れ、4 の例外を無くす（試験だけの直しで、A にも同じ制限がある：`select.select` は fd 1024 以上を拒む）。
- B の `OWNER_DECISIONS.md` に D72・D74 の行が無い。決定の記録の正本は A とし、B の docs は正本でないことを B の `STATUS.md` に書くか、B の表を A に合わせる。

## 4. SG-1 の後に、E-6 の部品と結果をどう戻すか

### 4.1 戻すものの区分【提案】

| 区分 | 中身 | 置き場 |
|---|---|---|
| 部品（コード） | B だけの `tests/support` の 15、試験、`tools/e6`、`deploy/e6` | 4.2 の選択肢 |
| 結果（証拠） | bundle、PF の事実、運用者の記録、照合の出力 | repository には入れない。保管先は OD-W49-8 の決定による。agent-core-evidence には digest と記録だけ |
| 記録 | SG-1 の受入の記録（`T`・`A_T`、bundle の digest、1.3 の範囲の限定の文） | A の `docs/`（正本）。`OWNER_DECISIONS.md` の新しい行 |

### 4.2 部品の選択肢

| 案 | 中身 | 良い点 | 悪い点 |
|---|---|---|---|
| R1. 戻さない | B を凍結して残す。A は製品の線のまま | 作業なし | A の `src/` を後で変えると、E-6 の受入の経路と判定器の回帰を A で走らせられない。Batch 3（WP2-09 以後、SG-1 の後に信頼しないコードを実行する）で、SG-1 の根拠の部品が A から離れていく |
| R2. A に `cherry-pick -x` で取り込む | B だけの docs 以外の commit を A に写す（または path を限った 1 つの commit） | A の歴史は一本のまま | 合格した `T` そのものは A の祖先にならない。「A は E-6 に合格したコードを含む」を patch-id と木の比較で示す必要がある |
| **R3. `T` を A に merge する** | SG-1 の後、承認した `T` を A に merge する（docs の 4 つの衝突は A の側を正本として解く）。B は凍結して終える | **E-6 に合格した commit が A の祖先になる**（`git merge-base --is-ancestor T A` で示せる）。コードは衝突しない（2.5） | A に merge の commit が 1 つ入る。B の暫定の歴史が A の歴史に入る |
| R4. `main` に戻す | — | — | `main` には Phase 1 も Phase 2 も無い（D6 の例外の CI の 1 ファイルだけ）。SG-1 の部品だけを `main` に入れる意味が無い。`main` への取り込みは Phase 2 の終わりの判断に回す |

### 4.3 推奨【提案】

- 部品：**R3**。SG-1 の根拠になった commit を A の歴史に残し、以後の変更で E-6 の回帰を A で走らせられるようにする。merge の commit を A に許すかはオーナーが決める（6.1）。許さないなら R2。
- 結果：repository に入れない。記録だけを A の `docs/` に置く。
- `main`：SG-1 とは切り離し、Phase 2 の終わりに別に決める。

## 5. 判定器の取り込み（W53〜W60）と W-C3 の順番への影響

### 5.1 今の予定【確認済み】

- A の `STATUS.md` 17 行：「W-C6（②の判定器の直し）を A に入れ、W-C3 で受入の経路を付け替える」。
- W49 の 6.2：W-C3 は W-C6 の後（同じ受入の経路）。W-C14 は先に決めるのが望ましい。

### 5.2 案 1 の時の順番【提案】

```
W-C14 の決定（この文書。③の点検 → 設計担当・オーナー）
  ↓
① 判定器を A に（dev/w-c6-judge の commit を cherry-pick -x。2.4 で衝突なし）→ A の回帰（両 UID）
  ↓
① B に cherry-pick -x ＋ B の部品を判定器に合わせる（image_id、PF の format の配線、VM の外の記録、PF-05・PF-07 の検出）→ B の回帰
  ↓（③ の取り込みの点検）
① W-C3（受入の経路の付け替え）を A で → B に cherry-pick -x ＋ B の試験の追従（test_d114_b_launcher_formal など）
  ↓
① W-C4 → 3.3 の条件で T を作る → W-C9（B5、Codex）
```

- **判定器を W-C3 より先に入れる理由は変わらない**：W-C3 は `e6_trust` の受入の経路を変え、判定器（`e6_evidence`・`e6_cases`）の出力を使う。逆にすると W-C3 の試験を判定器の後でもう一度直すことになる。
- 判定器の取り込みは A・B で文字の上の衝突は無い（2.4）。A は試しの木で E-6 の試験が全部通った。**手間は B の部品を合わせる所にある**：B だけの試験 114 件が、承認の値と新しい事実を渡さないために UNCONFIRMED になる（2.7【実験】）。したがって B への取り込みは、判定器の commit だけの `cherry-pick` では緑にならず、B の fixture・検出・coordinator の直しと同じ組で入れる必要がある。
- 取り込みの間、②は `dev/w-c6-judge` を変えない（判定器の版が二か所に分かれないように）。取り込みの後の判定器の直しは A で行う（①）か、A の先頭から新しい②の枝を作る。
- W-C3 が触る `e6_trust`・`e6_c6`・`e6_launcher` は A・B で同じ blob なので、B への `cherry-pick -x` は衝突しない見込み【推測】。B だけの試験 `test_d114_b_launcher_formal.py` は `formal_acceptance` を呼ぶので、B 側の追従が要る。

### 5.3 ほかの案の時の違い【提案】

- 案 2・4（A で実行）：B の部品を先に A に入れれば、判定器と W-C3 の取り込みは A の 1 回で済む。その代わり、B の部品の取り込みと点検が W-C6 の前に 1 回増える。
- 案 3（新しい枝）：判定器と W-C3 を A に入れた後、実行の枝を作り直す。B の部品の判定器への合わせは、どこかの枝で 1 回は要る。

## 6. 判断が要る点

### 6.1 オーナーの判断が要る点

1. **E-6 を実行する枝**：案 1（B の commit。推奨）、案 2（A）、案 3（新しい枝）、案 4（A に B を merge）。3.2・3.3。
2. **SG-1 の後に E-6 の部品を A に戻すか**：R3（`T` を A に merge。推奨）、R2（`cherry-pick -x`）、R1（戻さない）。A に merge の commit を入れてよいか。4.2・4.3。
3. **`main` を SG-1 と切り離すこと**：`main` への取り込みは Phase 2 の終わりに別に決める（D6 の方針のまま）。4.2 の R4。
4. **E-6 の結果（bundle）の置き場**：repository に入れないこと（4.1）。保管先そのものは OD-W49-8 で決める。

### 6.2 設計担当が決めてよい技術の点

1. 3.3 の承認の条件（1〜6）の中身と、path の一覧と例外の一覧。
2. 凍結のやり方（`T` の承認から B10 まで B に push しない、の確かめ方）。
3. `test_wp10_cli_process.py` の D116 F9 の直しを A にも入れるか（3.4）。
4. B の `OWNER_DECISIONS.md` に D72・D74 の行が無いことの扱い（3.4）。
5. 判定器の取り込みのやり方（commit ごとの `cherry-pick -x` か、まとめるか）、取り込みの間の `dev/w-c6-judge` の凍結、取り込み後の判定器の直しの置き場（5.2）。
6. 判定器の取り込みの時に B の部品で合わせる範囲（`image_id`、format の配線、VM の外の記録、PF-05・PF-07 の検出。D117 の 9 章の判断 2）。2.7 の結果を使う。
7. R3 を採る時の docs の衝突の解き方（A の側を正本とする）。

## 7. していないこと

- A・B・`main` には push していない。`dev/plan-c-sg1` にこの文書を足しただけ。
- 有料の API、実のモデル、外部の VM、E-5／E-6 の実行、`privileged` の試験、CI、PR、課金はしていない。
- 2.7 の試しの木は手元の clone だけで、push していない。
- 実装した agent 自身の検討であり、独立の審査ではない。③の点検を受ける。
