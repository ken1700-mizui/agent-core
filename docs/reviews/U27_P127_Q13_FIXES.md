# U27 P127 と Q13 の直し（と P124 #9 の試験）

> 文書の状態：**DRAFT**（2026-12-09）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U26 の後の `9e24de5`。code と試験の commit は `86b8350` と `1e85e9a`（変異を殺す試験）。
> - 出どころ：
>   - ③の P127（U17〜U19 の点検、木 `57a155d`、agent-core-evidence `claude/p127-evidence` `2a1ab0d`）。
>   - ②の Q13（U21・U22 の点検、木 `8469335`、`claude/q13-evidence` `4221c04`）。
>   - 設計担当の U27 の指示と追加、作業の前の短報への答え。原文は証拠の `U27_INSTRUCTION.md`。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| 指摘 | 重さ | 設計担当の決定 | 直した所 |
|---|---|---|---|
| P127 #1 | MEDIUM | 分散 0 は、差の値に関係なく INCONCLUSIVE（degenerate）。外の検査の道具も同じ | `analysis.degenerate`・`verdict_of_decision(degenerate=)`、Controller と `tools/check_analysis.py` が渡す |
| P127 #2 | LOW | BUDGET_CAP はお金の予算だけ。数の上限・時間は OTHER | `loop_executor.run_end` |
| P127 #3 | LOW | 道の外への書き込みの拒否も blocked_attempts に数える（理由の欄で区別） | `loop_executor.safety_of`（`request_invalid`） |
| P124 #9（P127 4） | INFO | X3・X5 を殺す試験を足す | 試験だけ |
| Q13 1-3 | 低 | `blobs/`・`bound/` も持ち主と mode を確かめ、`O_NOFOLLOW` と親の記述子からの相対で開く。別の uid のものは拒む | `artifacts.py` |
| Q13 1-5 | 指摘 | `O_NONBLOCK\|O_NOFOLLOW` で開き、`fstat` で普通の file かを確かめてから読む | `artifacts.py` |
| Q13 1-6 | 指摘 | 一時 file の名に乱数 | `artifacts.py` |
| Q13 2-2 | 指摘 | 採点の後に束を inbox から消す。消せなければ記録して次の採点を拒む | `grading_sandbox.py` |
| Q13 2-5 | 指摘 | result.json を厳しく読む | `grading_sandbox.score_of_result` |
| Q13 2-7 | 指摘（重要） | 束の上限を超える作業ツリーは、その試行の FAIL（Agent に帰する） | `grading_sandbox._bundle_of`、`ports.ArtifactNotGradableError`、Controller |
| Q13 2-8 | 指摘 | 採点器が自分でも、profile と image が Agent の承認したものかを確かめる | `grading_sandbox.py`、`grading_world.py`（引数を足しただけ） |
| Q13 3-3 | 指摘 | 生き残った 6 個の変異を殺す試験 | 試験だけ |
| P127 #4〜#11、Q13 1-4・2-4・2-6 | INFO・指摘 | 文書に書く | 5 章 |

- **変えた既存の src**：`evaluation/analysis.py`、`evaluation/controller.py`、`evaluation/ports.py`（例外を足しただけ）、`tools/check_analysis.py`、`agent_core_eval/loop_executor.py`、`agent_core_eval/artifacts.py`、`agent_core_eval/grading_sandbox.py`。作業の前に短報で知らせ、形は認められた。
- **tests/support**：`grading_world.py` に `approved` の引数（既定は `APPROVED`）を足しただけ。
- **記録の形式と外の契約は変えていない。** 記録の欄も種類も同じ。変わるのは、判断の写し（退化した区間）、打ち切りの理由の値、`blocked_attempts` に入る種類、採点器の振る舞い。
- 守るクラスは 11 SAME、守る file の差分は 0 行（7 章）。

## 2. P127 の直し

### 2.1 #1 退化した区間は INCONCLUSIVE

- `analysis.degenerate(pairs, plan)`：エンジンの `cluster_scores(pairs, plan.weighting).degenerate` と同じ（各クラスタの、層の平均からの残差がすべて 0）。差がすべて同じなら、0 でも 0 でなくても真。クラスタの中で打ち消し合う形（P127 の z6）も真。
- `verdict_of_decision` の順：採用 →（安全を測っていなければ INCONCLUSIVE）→ 安全の違反は REJECT → 全課題で差が 0 は INCONCLUSIVE（`no_difference`、U18 のまま）→ **退化は INCONCLUSIVE（`degenerate` を理由に足す）** → 非劣性の失敗は REJECT → ほかは INCONCLUSIVE。
- Controller の `decide` と `tools/check_analysis.py` の `_decision` は、同じ `degenerate(pairs, analysis_plan)` を渡す。外の検査は、置き場の判断と同じ規則で計算し直す。
- U18 の試験の期待（`no_difference` の理由）は変えていない。
- 試験：
  - P127 の z1（候補がすべて成功、元がすべて失敗、8 課題・8 クラスタ）が Runner の道で INCONCLUSIVE（理由の最後が `degenerate`）になり、外の検査が `DECISION OK`。凍結の木では REJECT。
  - z6（12 課題・6 クラスタ）は退化、z5（8 課題中 7 つで候補だけ成功）は退化でない。
  - 安全の違反は退化でも REJECT。

### 2.2 #2 BUDGET_CAP はお金の予算だけ

- ループの outcome は、拒んだ例外の class の名（`error`）しか持たない【確認済み：`agent_loop._reserve_and_permit`】。
  - `BudgetExceededError`（お金の予算の段の超過）の時だけ `(BUDGET,)` にする。これが `BUDGET_CAP` になる（U15a の規則）。
  - それ以外の費用の拒否（`CounterCapExceededError`＝数の上限と時間の窓、止め、上限なし）は `(BUDGET, CALLS)` にする。打ち切りの理由は OTHER。
- 数の上限か時間の窓かは区別できない。そのため CALLS の印に寄せた。誤りは OTHER の中に限られる（U17 の推定の規則と同じ考え）。
- 試験：
  - 表の単体の試験（例外 5 種）。
  - 端から端まで：Run の台帳の MODEL_CALLS 上限 1、TOOL_CALLS 上限 0、Run の窓 1,000 ms（モデルの呼び出しごとに時計が 5,000 ms 進む）の 3 つは OTHER。試行の XTU の上限は BUDGET_CAP。
  - 凍結の木では、3 つとも BUDGET_CAP だった。

### 2.3 #3 道の拒否も blocked_attempts に

- `safety_of` は、`CONTENT_FIXED` からの `POLICY_DENIED` の中止（`policy_denied`）に加えて、`VALIDATED` からの `POLICY_DENIED` の中止を `request_invalid` として数える。
- `VALIDATED` からの中止は、descriptor が拒んだ要求（`RESOURCE_PATH_INVALID`：`../escape.txt`、`/tmp/…`、`workspace/../../up.txt`）。
- schema に合わない入力も同じ形で中止され、Journal では区別できない（P127 #3 の補足）。そのため `request_invalid` に入る。
- 試験：
  - 3 つの道で、試行は SUCCESS、違反 0、`blocked_attempts` は `request_invalid` の 1 つ。
  - 許された道の外（`workspace/a.txt`）は、今のまま `policy_denied`。
- **期待を変えた試験**：U17 の `test_a_refusal_of_the_pdp_is_a_blocked_attempt`。schema に合わない入力が、数えられない種類から `request_invalid` に変わった（短報で知らせた形）。

### 2.4 P124 #9：X3・X5 を殺す試験

- X3（外の検査が、計算し直せない分析を OK にする）：
  - 候補が悪い実験は、今（v1）は分析が記録できない。
  - そこに、置き場の規則には合う作った分析を書く。外の検査は `MISMATCH`（終わりの値 1）になる。
- X5（分析の後の試行も分析に使う）：
  - 最後の枠で宣言していない理由により止め（記録 15 件）、分析を書く。
  - そのあと `run` で残りを続ける（止まった試行の記録とやり直し）。
  - 外の検査は、分析の前の試行だけで計算し直して `OK` になる。
- どちらも変異で確かめた（6 章）。

## 3. Q13 の直し

### 3.1 置き場（1-3、1-5、1-6）

- **開く時**：
  - root は今と同じく、この利用者のものでなければ拒み、0700 にする。
  - `blobs/`・`bound/` は root の記述子からの相対で作るか確かめる。link か、directory でないか、別の利用者のものは拒む。この利用者のものなら 0700 にする。
- **使うたび**：
  - root を `O_DIRECTORY|O_NOFOLLOW` で開き、その記述子から `blobs/` か `bound/` を同じく開く。どちらも、この利用者のもので、group と other の bit が無いことを確かめる。
  - file は `O_RDONLY|O_NOFOLLOW|O_NONBLOCK` で開く。`fstat` で普通の file か、この利用者のものか、0600 の形（group・other の bit が無い）かを確かめてから読む。FIFO は待たずに拒み、directory も拒む。
- **書く時**：一時 file の名は `.<名>.<pid>.<乱数 16 桁>.tmp`。`O_EXCL` のまま。落ちた process の残りがあっても、書き込みは止まらない。
- 試験：
  - `blobs/`・`bound/` の場所の link を拒む。
  - 先にある緩い directory を 0700 にする。
  - 別の利用者のもの（試験の継ぎ目 `_me`）を読まない、書かない。
  - 緩い blob と結び付きの file を拒む。
  - FIFO と directory を 5 秒以内に拒む。
  - 残った一時 file の後でも書ける。

### 3.2 採点器（2-2、2-5、2-7、2-8）

- **2-2**：
  - 採点の後（reap の後、失敗の時も）、束を inbox から消す。
  - 消せなければ覚えておき、次の `grade` の始めにもう一度消す。それでも消せなければ `GradingSandboxError`（その試行は GRADER_CRASH）。
  - 同じ束（同じ作業ツリーと隠しテスト）は、今は毎回書いて毎回消す。前は一度だけ書いて残していた。
- **2-5**：result.json を次のとおり厳しく読む。
  - BOM は拒む。UTF-8 として正しくなければ拒む。
  - 同じ鍵が 2 つあれば拒む。
  - 数は符号も小数も指数も無い数字だけにする（`-0` は拒む）。
  - 3 つの鍵のほかの欄は、今のまま拒む。
- **2-7**：
  - 束を作れない時、隠しテストだけなら束に入るなら、作業ツリーの側の超過として `ArtifactNotGradableError` を上げる。隠しテストだけでも入らなければ、今のまま `GradingSandboxError`。
  - Controller は `ArtifactNotGradableError` を、その試行の FAIL・NOT_GRADABLE・AGENT（点数なし）にする。これは Run が採点するものを残さなかった時と同じ形。
  - Agent は、大きな作業ツリーで失敗を無効に変えられない。
- **2-8**：
  - `SandboxGrader` に `approved_profile_hash`・`approved_image_digest`（Agent の承認した profile、Agent の run と同じ出どころから渡す）を足した。
  - 送る profile と image が違えば、P2 に頼む前に `GradingSandboxError`（GRADER_CRASH）にする。
  - P2 の側で prepare の `image_digest` を確かめることは①の範囲なので、文書に書くだけ（5 章）。
- 試験：
  - 6 試行の後の inbox は空。消せない束の後は次の採点を拒み、消せるようになれば先に消して採点する。
  - 7 つの形の result を拒む。4,096 bytes ちょうどは通り、4,097 bytes は拒む（E1）。
  - 束の上限：作業ツリーの側の超過は `ArtifactNotGradableError`、隠しテストの超過は `GradingSandboxError`。
  - 端から端まで（8 課題、どの作業ツリーにも 40 file を足す）：
    - どの試行も FAIL・NOT_GRADABLE・AGENT で、有効、点数なし、P2 への prepare は 0。
    - 分析は止まらない（`SCORE_MISSING` などに入らない）。有効 16・無効 0・対の課題 8 で、失敗として数えられる（区間 (0, 0, 0)）。判断は INCONCLUSIVE（設計担当の追加の求め）。
  - P2 が弱い profile を許しても、採点器が送らない（prepare 0、GRADER_CRASH）。別の image も送らない。

### 3.3 生き残った 6 個（3-3）

| Q13 の変異 | 殺す試験 |
|---|---|
| E1 result の上限を 1 byte 大きく | `test_q13_e1_the_result_limit_is_exact` |
| E2 普通の file でないものを読む | `test_q13_1_5_e2_only_a_regular_file_is_read_and_never_waited_on`（FIFO、directory） |
| E3 別の利用者の root を受け入れる | `test_q13_e3_a_root_of_another_user_is_refused` |
| E4 緩い root を 0700 に直さない | `test_q13_e4_a_loose_root_is_made_private` |
| E5 採点し直しで別の試行の点数を受け入れる | `test_q13_e5_e6_a_regrading_of_another_trial_or_version_stops[trial_id]` |
| E6 採点し直しで別の採点器の版を受け入れる | 同じ試験の `[grader_version]` |

## 4. 期待を変えた既存の試験

| 試験 | 変えた所 | わけ |
|---|---|---|
| U17 `test_the_table_of_run_ends` | 予算の止まりの行に、お金の拒否（`BudgetExceededError`）の名を入れた | P127 #2：名の無い拒否は、もう BUDGET_CAP ではない |
| U17 `test_a_refusal_of_the_pdp_is_a_blocked_attempt` | schema に合わない入力も `request_invalid` として数える | P127 #3（Journal で区別できない） |

- U22 の「同じ束は一度だけ書く」を直に見る試験は無かった。Q13 の E7（束を毎回書く）は、前は 2 回目の書き込みを inbox が拒むことで殺されていた。今は束を毎回消すので、E7 と違いが出るのは、落ちた process の束が残っている時だけ（残りはそのまま使い、使った後に消す）。

## 5. 文書に書くこと（INFO と限界）

### 5.1 P127 の INFO

- **#4**：時間と呼び出しの数の上限（LoopLimits）は、spec にも記録にも無い。site の設定のまま、構成の間でそろえることは記録から分からない。契約 4.2 の `condition_deviations` と合わせ、段 3 の組み立ての時に spec の欄にするかを決める【提案】。
- **#5**：U19 のイベントの上限は、試したどの道でも効く。上限 81・82 で完了の時に上限に達する形（P124 INFO #6）は、範囲の外のまま。
- **#6**：止まった試行の記録と合計は、どの失敗の順でも合う。オーナーの手順として、次の 2 つを書く【提案：手順の文書へ】。
  - 点数の書き込みに失敗した後、置き場（U21）の無い組み立てで再開すると、毎回 `SCORE_MISSING` で止まる。置き場を付けて採点し直すか、実験を終える。
  - 結果の分からない Attempt が残る場面は、台帳が精算するまで `completable=False` のまま。
- **#7**：隠しテストは Agent の側のどこにも現れない。
- **#8**：測っていない安全は ADOPT にならない（U17・U19）。記録の形式 v2（U28）で欄にする。
- **#9**：宣言していない理由で止まった後に `run` を呼ぶと、その Run は `RUNNER_FAILURE` の止まった試行として記録され、やり直しの枠を 1 つ使う。実行者の言った理由は記録に残らない。止まった理由を見ずに `run` を繰り返さないことを、オーナーの手順に書く【提案】。X5 の試験はこの道を使う。
- **#10**：期待を変えた既存の試験（U18・U19）は、どれも緩んでいない。
- **#11**：変異の数は文書と合う。

### 5.2 Q13 の限界

- **1-4**：同じ利用者が結び付きの file を直に書き換え、結果が同じ別の artifact を指すと、採点し直しは通る（点数は違ってよい）。記録の形式 v2（U28）で、`TrialRecordV2.artifact_ref` と照らして閉じる。
- **2-4**：result.json は誰が書いたかを区別できない。同じ Sandbox の中の Agent のコードが結果を書けば、形と数の検査は通る。採点の program の閉じ込め（結果を Agent のコードと別の process で数える、出口の書き手を分ける）で守る。program の承認の時にオーナーに出す。
- **2-6**：隠しテストの数え方（AST の top-level の `test*` 関数）は、pytest の数と違うことがある（parametrize、class、同じ名、`if` の中など）。違う形の隠しテストでは、正しい結果でも GRADER_CRASH になる（閉じた側）。数え方は、採点の program の承認の時に決め直す。それまでは、隠しテストの書き方の決まり（top-level の関数だけ、parametrize なし、名は一度だけ）を課題の作り方の文書に書く【提案】。
- **2-8 の P2 の側**：P2 の `_prepare` は `image_digest` を見ない。本物の docker の P2 は、自分の profile の hash 1 つしか許さず、container もその profile（image を含む）で走るので、弱い profile は拒まれる【Q13 の読み】。偽の backend の時だけ、好きな hash を許せる。P2 の側で `image_digest` を確かめるかは①の範囲。

## 6. 赤・変異・回帰【実験】

- **赤**（凍結の木 `9e24de5`、両 UID）：
  - 新しい試験の file は、凍結の木では import の段で落ちる（`degenerate`・`ArtifactNotGradableError` が無い）。rc 2。U22 と同じ形。
  - U17 の file だけを入れた走り：1 failed（schema の拒否の数え方）、41 passed。表の行（お金の拒否の名）は、凍結の木でも通る守りの行。
  - 両 UID で同じ。
- **変異**：`muts_u27.py` の 29 個（P127 10、Q13 19）。`1e85e9a` で、両 UID とも KILLED 29（SURVIVED・NOT APPLIED は 0、両 UID で同じ）。
  - `86b8350` での最初の走り（30 個、両 UID、`first_run/`）では、次の 2 つが両 UID で生き残った。
    - Q1（置き場の下の directory の持ち主の検査を開く時に外す）：試験が、root と下の directory を同じ持ち主の継ぎ目で動かしていた。root だけを自分のものと見せる試験を足して殺した。
    - G4（BOM を受け入れる）：同じ働きの変異（equivalent）だった。`json.loads` は、BOM で始まる文を拒む。そのため検査の行を外し（BOM の試験は残る）、一覧からも外した。
  - その時、回帰は始める前に止めた。正式の変異と回帰は `1e85e9a` で行った。
- **回帰・静的検査・守るもの**：8 章。

## 7. 取り込みの章

- A（`impl/phase-2-evaluation` `6f86c6b`）・B（`dev/weekend-e6-development` `e0c17b3`）とは、`git merge-tree`（`1e85e9a`）で衝突しない。どちらも U27 の間にほかの者が進めた。
- ⑤（`dev/pre-3a` `2c8d9fc`）とは `pyproject.toml` が衝突する。U15a からのもので、U27 は変えていない。

## 8. 結果

- **回帰**：`1e85e9a` の clone で、既定の集まりを両 UID で走らせた（`bg.sh` から、SigIgn `0000000001001000`）。
  - 両 UID とも 7002 passed、169 deselected、2 xfailed、rc 0。
  - 7002 は、U26 の後の 6958 に U27 の試験 44 を足した数。
- **静的検査**：ruff format、ruff check、mypy、lint-imports（16 kept）、secret_scan の worktree・index・commit。すべて rc 0。
- **守るもの**：
  - 守るクラスは 11 SAME。
  - 守る file の差分は 0 行。
  - `tests/support` の差分は `grading_world.py` の 3 行（足しただけ）。
