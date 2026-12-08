# U16 P123 の点検の結果の直し（U10・U11・U14）と、ホームの早めの切り替え

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U15b の後の `0bacfaa`。
> - 出どころ：
>   - ③の P123（agent-core-evidence `claude/p123-evidence` `a7baf1b`、`reviews/p123/P123_REPORT.md`）。点検した木は `2291d38`。
>   - 設計担当の決定（原文は証拠の `U16_INSTRUCTION.md`。U15b への決定を含む）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| P123 | 重さ | 直したこと【決定：設計担当】 | 記録の形式・外部の契約 |
|---|---|---|---|
| #1 | MEDIUM | 7b を、次の文脈が読む要約の文の上で照らす。主張の文に、区画の見出し（`Goal:`・`Decisions:`・`Changed files:`・`Open issues:`・`Next steps:`）に当たる行があれば拒む。運ぶ文では、各主張を 1 行にする | 変えない（要約の文の形は、主張の中の改行が空白になる） |
| #2 | LOW | 開いた誤りがある間は、未解決の欄の成功の語も拒む。決定の欄の外で判断を述べる主張（`decide`・`decided`・`decision`・`chose`・`agreed` などの語）は、記録された判断を含まなければ拒む | 変えない |
| #3 | LOW | 検査で消す字を、運ぶ要約の文からも消す：書式の字（Cf。tag の字、ZWSP、SHY ほか）と制御の字。ZWSP・SHY・語結合子・BOM・モンゴル語の母音区切りは、語の区切り（空白）にする。指示の口調の印は、区切りの形と、それを取り除いてつないだ形の両方で照らす（U10 の語の中の SHY も拒まれたまま） | 変えない |
| #4 | LOW | Results Store は、分析が数える値（試行の枠・有効さ・結果・採点の状態・違反・未解決・終わり方、精算の額）の digest を分析ごとに持つ。最新の分析と同じなら、新しい分析を拒む。判断は、最新の分析で、その数える値が変わっていない時だけ | 変えない（store の記録の形は同じ。開く時に同じ規則で計算し直す） |
| #5 | LOW | `admit_trial` は、オーナーが実験の範囲に置いた MODEL_CALLS・TOOL_CALLS・RETRIES の上限も見る。余りが `trial_event_cap` 以上でなければ `EXPERIMENT_COUNTER_BELOW_TRIAL_EVENTS` | 変えない |
| #6 | LOW | 実験の `resume` は、各ホームに EXPERIMENT の範囲の `SetBudgetStop(stopped=False)` を 1 つ当てるだけ。台帳がその取引の中で、その実験だけの TENANT・USER・PERIOD の止めを読んで解く | 変えない（op の形は同じ。EXPERIMENT の範囲の再開の働きが広がった） |
| #8 | INFO | 文書：v1 の圧縮の hash は、古い記録を確かめる時だけ受ける。新しく作る記録は v2 だけ（`compact` は v2 を書く） | 変えない |
| #9 | INFO | Controller は、次の試行の範囲（`TrialScopes`）を設定（テナント、利用者、オーナーの今の期間）から作る。呼び出す側が試行ごとに渡す値ではない。grant はそれと同じでなければ拒む（U15a の T3） | 変えない |
| #10 | INFO | 記録だけ（`StopScope` は予約の検査ではなく、方針の検査で止まる。U16 では変えない） | — |
| #11 | INFO | U14 で記録済み | — |
| U15b への決定 | — | ホームを早めに切り替える：次の試行の分に加えて、閉じる操作の分の余り（`CLOSE_RESERVE_EVENTS` = 16。U24 で 32 に直した）が残っているうちに切り替える。決 9 の上限の意味を文書に書いた | 変えない |

- 凍結の木 `0bacfaa` で、新しい試験は両 UID で 27 failed、3 passed。通った 3 本は、変えない振る舞いを確かめる試験。
- 変異：16 件が両 UID で KILLED。
- 回帰：両 UID で 6756 passed、141 deselected、2 xfailed、rc 0。6758 ＝ 6728 ＋ 30。2 つの xfail は U15b の決 4・決 6 の印。
- 守るもの：11 SAME。守る file の差分は 0 行。

## 2. 直しの中身

### 2.1 要約の検査（#1〜#3）

- `StructuredSummary.text()` は、各主張を `_clean`（運ぶ形）で書く。`_plain`（照らす形）は `_clean` の後に NFKC、空白、小文字。だから、照らした文と運ぶ文は同じ文から来る。
- `_clean`：
  - 語の区切りの字を空白にする。
  - そのほかの Cf・Cc を取り除く。
  - 空白（改行を含む）を 1 つにまとめる。
- 見出しの検査は、主張の元の文を行（`splitlines`：`\n`・`\r\n`・U+2028 ほか）に分け、各行の照らす形が見出しで始まれば拒む。
- 7b は欄の名ではなく、組み立てた文の区画ごとに照らす。見出しの行が主張に入らないので、区画は欄と 1 対 1。
  - (i) 開いた誤りがある間は、どの区画の行も成功の語を含めば拒む。
    - 未解決の区画も含む（設計担当の決定）。
    - U10 の試験「The check is not fixed yet.」は、今は拒まれる（語の規則。閉じた側）。誤りの名指しは「The synthetic check still fails.」で通る。U10 の試験をこれに合わせて直した。
  - (iii) 決定の区画の行は、記録された判断と同じ文でなければ拒む（U11 の厳しい形のまま）。ほかの区画の行が判断の語を含むなら、記録された判断の文を含まなければ拒む。
- 試験は P123 の probe の場面：
  - goal に改行で「Decisions:」を作る。
  - 未解決の成功。
  - 次の作業・goal・変更したファイルの判断（記録なし・別の記録）。
  - tag の字、ZWSP、SHY。

### 2.2 分析の数える値（#4）

- `_counted(exp)`：試行と精算の数える値の digest（domain `agent-core/results-store/counted/v1`）。
  - 点数の数える値（結果と採点の状態）は、試行と同じでなければ拒まれる（U05）。だから試行の値で数える。点数だけでは digest は変わらない。
- 分析の時：最新の分析があり、その digest と今の digest が同じなら拒む（「the experiment has its analysis already」）。
- 判断の時：名指す分析が最新で、その digest が今と同じでなければ拒む（「analyse again」）。
- U11 の試験「点数の後は新しい分析が要る」は、決定により「点数の後も分析は最新のまま判断でき、同じ数の分析は拒む」に直した。
- `exp.last`（最後の entry）は残しているが、規則には使っていない。

### 2.3 実験の counter（#5）

- 台帳は、実験の範囲の MODEL_CALLS・TOOL_CALLS・RETRIES を、オーナーが上限を置いた時だけ、予約ごとに 1 つ数える（`_experiment_counters`）【確認済み】。
- 試行の予約は work units の数（`trial_event_cap`）まで。だから、それぞれの上限に `trial_event_cap` の余りを求める（work units と同じ規則）。閉じた側。
- P123 の場面（TOOL_CALLS の上限 1）では、1 つ目の試行の前から拒む。台帳も 2 つ目の予約を `CounterCapExceededError` で拒む。

### 2.4 実験の resume（#6）

- 台帳の `_budget_stop` の再開：EXPERIMENT の範囲の時、同じ取引の中で `experiment_blocks` を読み、その実験だけの共有の範囲も、決定 A の規則（上限を超えた範囲は旗だけ）で解く。
- `experiment_budget.resume` は、各ホームで実験の止めがあれば、EXPERIMENT の op を 1 つ当てるだけ。
- P123 の f3（読みの直後のオーナーの期間の旗）と f4（読みの直後のほかの Run の超過）を、home を包む wrapper の試験にした。どちらも PERIOD の止めは残る。

### 2.5 試行の範囲（#9）と早めの切り替え

- `Controller(tenant_id=, user_id=, period=)`：テナントと利用者は Runner の設定、期間はオーナーの期間の源（今の期間を返す）。試行ごとに `TrialScopes` をここで作る。`agent_core_eval.compose` も同じ引数にした。
- 早めの切り替え：T0 の水準を、`trial_event_cap + CLOSE_RESERVE_EVENTS` のイベントを足した形で見る。
  - 閉じる操作は Journal のイベントを書かない【実験：測った】。
  - 余り 16 は、試行の上限を超える量（1 回の操作が書くイベントの数の最大と終わりのイベントまで。U17 で測った今の値は 14。U15b で測った 13 は承認待ちのある台本）と予備。操作の種類ごとの数が 16 より小さいことは U17 の試験が確かめる。
  - **U24（P125 LOW 3、設計担当の決定）で 32 に直した**：16 には、試行が課題に書くイベント（1）と余裕の根拠がなかった。今は「1 回の操作のイベントの最大（`MAX_OPERATION_EVENTS` = 14）＋ 試行が課題に書くイベント（`TRIAL_TASK_EVENTS` = 1）＋ 余裕（`RESERVE_SLACK_MIN` = 8）以上」を満たす 32。試験がこの不等式と、二つの値を実測と照らす（`U24_P125_FIXES.md`）。
  - 試験：余りが 15 足りない時は、最初の試行の前に切り替わり、閉じられる。16 ちょうどなら切り替えない（U24 から：`CLOSE_RESERVE_EVENTS` − 1 足りない時と、ちょうどの時）。

## 3. 文書の直し

| 文書 | 直した所 |
|---|---|
| `WP2-05_CONTEXT_V1.md` | 7a・7b の U16 の形、v1 の hash の扱い |
| `WP2-08_COST_ENGINE.md` | `admit_trial` の実験の counter と範囲の作り方、`resume` の 1 つの取引 |
| `U11_P120_FIXES.md` | #2 の行に U16 の直しの注 |
| `U13_WP212_RUNNER_DESIGN.md` | 決 9 の上限の意味 |
| `U15B_RUNNER_STAGE1_ANALYSIS.md` | 早めの切り替え、決 9 の上限の意味 |
| `types/ledger.py` の `SetBudgetStop` の docstring | EXPERIMENT の範囲の再開の働き |

## 4. 取り込みの章

| 項目 | 中身 |
|---|---|
| tests/support | `runner_world.py` だけ。`Capacity.room`（足す形）と、Controller の新しい引数への配線（`scopes=` を `tenant_id`・`user_id`・`period` に）。既存の試験の振る舞いは同じ。**作業の前に短報で知らせなかった**（U15b で認められた「足す形の追加」の内と考えたが、配線は書き換え）。ここに書いて知らせる |
| 期待を変えた試験 | `test_u10_wp205_spec.py` の 1 本（未解決の「not fixed yet」は今は拒まれる）。`test_u11_p120_fixes.py` の 1 本（点数の後も判断できる）。`test_u15a_runner.py` の組み立ての根の試験（新しい引数）。どれも設計担当の決定による |
| ほかの枝 | A `9689597`・`dev/pre-3a` `1197626` は、U16 が変えた file を `c15d399` の後に変えていない（`out/other_branches.txt`） |

## 5. 赤・変異・回帰【実験】

- 赤：上の要約のとおり。
- 変異（`mut/muts_u16.py`、16 件、`scripts/bg.sh` から）：両 UID で KILLED 16。
  - 要約の 8 件：見出し、Decisions の見出し、未解決の成功、外の判断、記録された判断、運ぶ文、語の区切り、つないだ形。
  - store の 2 件。
  - counter の 3 件。
  - resume の 2 件。
  - 早めの切り替えの 1 件。
- 早めの切り替えの変異（余り 0）は、最初は生き残った。試験が余りを Controller の定数から計算していたため。試験に決まった値（16）を書いて、殺した。
- 回帰（`66a80b4` の clone）：6 章。

## 6. 回帰

- `66a80b4` の clone 2 つで、既定の集合の全部（`scripts/reg_all.sh`、`bg.sh` から）。
- 両 UID で 6756 passed、141 deselected、2 xfailed、rc 0。記録の先頭の `SigIgn` は `0000000001001000`。
- 静的な検査（UID 0 の clone）はすべて rc 0：ruff format（437 files）、ruff check、mypy（437 source files）、lint-imports（13 kept）、secret_scan の worktree・index・commit。

## 7. 確かめていないこと

- 【推測】判断の語の一覧（`_DECISION`）は補助。言い換え（「we went with」など）は通る。7a の印と同じく、守りの本体は要約を D4 に置くこと。
- 【未確認】#10（`StopScope`）は変えていない。予約の検査ではなく、方針の検査で止まる。
