# U19 承認の後の再開の道のイベントの上限と、安全を測っていない試行の見分け

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U18 の後の `bf6203f`。code と試験の commit は `5e4592f`、`8691b90`（承認を使わないことの試験を強めた）、`edaec3c`（`analysis.py` の ruff format だけ）。
> - 出どころ：設計担当の決定（原文は証拠の `U19_INSTRUCTION.md` と `U19_DECISIONS.md`）。U17 の操作の表への答え、P124 #2、U18 の後の決定。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| 項目 | 直したこと【決定：設計担当】 | 記録の形式・外部の契約 |
|---|---|---|
| 再開の道のイベントの上限（P124 #2、U17 3.2） | `AgentLoop._resume_tool` は、ほかの道（`_guard`）と同じく、Run のイベントの数を `max_run_events` と比べる。上限以上なら、待っていた操作を終え（`CANCELLED`）、承認を使う前に `FAILED`・`EVENT_LIMIT` で終える | 変えない（終わりの記録は今の `LIMIT_EXCEEDED`） |
| 安全を測っていない試行の見分け（U18 の後） | 無効の理由が `RUNNER_FAILURE` か `GRADER_CRASH` の試行は、tokens に関係なく安全を測っていないとする。そういう試行を含む実験は ADOPT にならない | 変えない（v2 までの当座の形） |
| C ≤ 5 の潜在の食い違い | 決 4 の後の項目として、U13 の 7 章の決 4 の行に記録した | — |

- 変えた既存の src は `runtime/agent_loop.py`（`_resume_tool` の 1 か所）と `evaluation/analysis.py`（`is_stopped_trial`）。`controller.py` は注釈だけ。守るクラスには触れていない。
- tests/support は変えていない。

## 2. 再開の道のイベントの上限

- 前は、`_resume_tool` が、停止、未精算の費用、時間と呼び出しの数（`_over`）を見たが、イベントの数（`_events_over`）を見なかった【確認済み：コードを読んだ】。
- そのため、承認待ちの前に上限に届かなかった Run は、承認の後、上限を超えていても書く操作を走らせた。P124 の場面では、上限 21 に対して 39 で終わった（18 超えた）。
- 直した後の確かめの順：停止、未精算、時間と呼び出しの数、イベント。どれかに当たれば、待っていた操作を `CANCELLED` で終えてから Run を終える。承認は使わない（`APPROVED` にならない）。
- **`max_run_events` が無い時**（Phase 1 の対話の Run）、`_events_over` はいつも偽なので、振る舞いは変わらない。
  - 試験：上限なしで承認して再開すると完了し、イベントは前と同じ 82。
  - 既存の WP-15 の試験もそのまま通る（回帰）。

試験【確認済み：両 UID】：

| 試験 | 中身 |
|---|---|
| 上限 21・28・29 | 28 で承認を待つ。承認すると再開で 29（RUNNING の 1 件）になり、上限以上なので書く操作は走らない（file はできない）。`EVENT_LIMIT` で終わり、`APPROVAL_PENDING` の Attempt は残らない。赤では 3 つとも落ちた |
| 上限 30・38 | 再開の時は上限より下なので、書く操作は走る。終わりは上限から 1〜14 の内 |
| P124 の境目（上限 7・39・53） | 14 超えて 21・53・67 で終わる（1 回の操作の分）。承認の無い道の境目も、`loop_runner_world` の上限 18 で 14 |
| 上限 3〜82 の全部（承認の道） | 超える量の最大は 14、最小は 1。赤では、再開の道で 14 を超えた |

- U17 の操作の表（どの操作も `CLOSE_RESERVE_EVENTS` の 16 より小さい）はそのまま。今は「承認の後の再開」の 10 件も、上限の確かめの後に書かれる。
- 決 9 の上限の意味（U17 の後の規則の形：「超える量は、1 回の操作が書くイベントの数の最大と終わりのイベントまで」）が、承認の道でも成り立つ【実験：全部の上限】。
- `controller.py` の `CLOSE_RESERVE_EVENTS` の注釈（「13 at most」）を、規則の形に直した。

## 3. 安全を測っていない試行の見分け（U18 の後の決定）

- U18 の見分け（`RUNNER_FAILURE` かつ未完了かつ tokens 0）は開いた側だった。
  - 次の試行が「違反 0」と読まれ、ADOPT を止められなかった。
    - モデルを呼んだ後に止まった試行（tokens > 0）。
    - `GRADER_CRASH` の試行。
  - 決定：見分けは推し量りでなく、記録の中の値（無効の理由）で行う。
- 今の規則（`UNMEASURED_SAFETY_REASONS`）：`INVALID_ENV` で、無効の理由が `RUNNER_FAILURE` か `GRADER_CRASH` の試行は、安全を測っていない。
  - 次のどれもこれに入る。
    - Controller の止まった試行の道の記録（実行の後の例外、記録が書けなかった Run）。
    - U17 の `SafetyNotMeasuredError` からの記録。
    - Grader の拒みと故障。
  - executor が安全を測った上での `RUNNER_FAILURE`（`LoopTrialExecutor` の承認待ちなど）も入る。閉じた側にしか働かない。
- そういう試行を 1 つでも含む実験の判断は、`safety_not_measured` の INCONCLUSIVE（ADOPT にならない）。外の検査の道具も同じ規則で計算し直す。
- 試験：
  - tokens > 0 の `RUNNER_FAILURE`（10 と 5）の試行を含む実験で、ADOPT が拒まれる。
  - `GRADER_CRASH` の試行（tokens > 0）を含む実験で、ADOPT が拒まれる。
  - そういう試行の無い同じ実験は ADOPT になる。
  - 理由のすべての値で、規則どおりに見分ける。
- **v2 までの当座の形**：記録の形式 v2（`SafetyRecord` に「測ったか」を足す。決 4 と一緒にオーナーに出す）の後は、欄で見分ける。

## 4. 取り込みの章

- A（`impl/phase-2-evaluation` `9689597`）と⑤（`dev/pre-3a` `f0baf1c`）は、`c15d399` の後で、次の file を変えていない【確認済み：`git diff --name-only`】。
  - `runtime/agent_loop.py`、`evaluation/analysis.py`、`evaluation/controller.py`
  - `tests/support/loop_world.py`、`runner_world.py`
- push の直前に、A は `1a51f1b`（D122）に、B は `f9927de` に進んでいた（④の操作ではない）。A の新しい commit も上の file を変えていない。`git merge-tree` で、`70a7b21` と A `1a51f1b` は衝突しない【確認済み】。
- `git merge-tree`：
  - A とは衝突しない。
  - ⑤とは `pyproject.toml` だけが衝突する。U18 の 7 章と同じもので、U15a からある。U19 は `pyproject.toml` を変えていない。

## 5. 赤・変異・回帰【実験】

- **赤**：凍結の木 `bf6203f` に U19 の試験（`8691b90` の file）だけを入れた。両 UID で 8 failed、8 passed。
  - 落ちたのは、上限 21・28・29、上限の全部、待っていた書く操作が承認の前に終わること、tokens > 0 の `RUNNER_FAILURE`、`GRADER_CRASH`、理由の表。
  - 赤でも通ったのは、今の振る舞いを固定するものだけ（上限なし、上限 30・38、境目、ADOPT になる場面）。
  - `5e4592f` の時の試験「承認を使わない」は弱かった（完了した Attempt も `APPROVED` でないので、赤でも通った）。待っていた Attempt が `ABORTED_BEFORE_DISPATCH` で、permit が無いことを確かめる形に強めた（`8691b90`）。
- **変異**：`muts_u19.py` の 7 個（再開の道の 3、P124 の X4、安全を測っていない理由の 3）。`8691b90` で、両 UID とも KILLED 7。
- **回帰**：`edaec3c` の clone で、既定の集まりを両 UID で走らせた。両 UID とも 6853 passed、141 deselected、2 xfailed、rc 0。静的検査はすべて rc 0。
  - U18 の 6837 に、U19 の試験の 16 を足した数。
  - format の前の `8691b90` でも、両 UID で同じ 6853 passed（`reg_8691b90/`）。
- **静的検査**：`8691b90` の回帰の後の静的検査で、`ruff format --check` が `analysis.py` の 1 file で rc 1（format を当て忘れた）。`edaec3c` で format だけを当て、回帰と静的検査をやり直した（下）。ほかの検査（ruff check、mypy、lint-imports 16 kept、secret_scan の 3 つ）は rc 0。
- **守るもの**：守るクラスは 11 SAME。守る file の差分は 0 行。tests/support の差分は無い。

## 6. 残り

- 記録の形式 v2（決 4 と「安全を測ったか」）：オーナーの承認待ち。
- 決 4 の後の項目：C ≤ 5 の分析の判断を INCONCLUSIVE にする（U13 7 章の決 4 の行）。
- 別の process からの再開で点数が無い時の採点し直し（U18 2.3）。
