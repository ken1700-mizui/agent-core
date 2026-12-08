# U14 Q08 の点検の結果の直し（U08 の Q06-1 と WP2-05）と、長い走りの wrapper

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U13 の後の `4af4ac6`。
> - 出どころ：
>   - ②の Q08（agent-core-evidence `claude/q08-evidence` `4223e53`、`reviews/q08/Q08_REPORT.md`）。点検した木は `d01d75f`（U08）。
>   - 設計担当の決定（原文は証拠の `U14_INSTRUCTION.md`）。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| # | Q08 | 直したこと | 記録の形式・外部の契約 |
|---|---|---|---|
| 1 | 1 番（期間が替わった後も古い期間の止めで拒む） | `admit_trial(chain, home, spec, *, scopes)` にした。`scopes` は次の試行の grant の TENANT・USER・PERIOD（新しい型 `TrialScopes`）。`admit_trial` はこれらの止めを見る。前の grant からは読まない。期間が替われば、古い期間の止めは次の試行を止めない。新しい期間の止めは、grant がまだ無くても見える（Q08 2 番 a） | 変えていない（`TrialScopes` は記録しない値。`ExperimentHomePort.shared_blocks` の引数が増えた。内部の API） |
| 2 | 2 番（`admit_trial` が通るのに台帳が拒む） | `admit_trial` は、共有の範囲（TENANT・USER・次の期間）にオーナーの上限があり、余りが `trial_cap_xtu` 以上であることも見る。無ければ `SHARED_CAP_MISSING`、足りなければ `SHARED_REMAINING_BELOW_TRIAL_CAP`（範囲は例外の `scopes`）。WP2-08 の文を、これに合わせて書き直した | 変えていない |
| 3 | 3 番（grant が無い時、再開が別の範囲の止めまで解く） | 実験の `resume` が解くのは、その実験の止めだけ：EXPERIMENT の範囲と、止めがすべてその実験の予約の超過・説明のつかない差額である TENANT・USER・PERIOD（新しい読み取り `experiment_blocks`）。オーナーが TENANT・USER・PERIOD に付けた旗や、ほかの仕事の止めがある範囲は解かない。オーナーがその範囲を名指す `SetBudgetStop(stopped=False)` で解く。U08 の決定 A の文書に、これを書き足した | 変えていない（台帳の再開の op は U08 のまま） |
| 4 | 4 番（ST2 が守る組を切り詰める） | ST2 も守る組（今の組と結果待ちの呼び出し）を飛ばす | 変えていない |
| 5 | 5 番（引き継ぎで古い最新の入力を引くと組み立てが拒む） | `make_handoff` は最新の入力を運ばない。要約が最新の入力を出典にすれば `SummaryRejectedError` で拒む。呼び出す側の決まり（前の最新の入力は、履歴の利用者の発言として渡す）を WP2-05 に書いた | 変えていない |
| 6 | 6 番（生き残りの変異 5 件） | X2・Y7・Y8 を殺す試験を足した。X6・X8 が変える所（直近の grant を読む所）は 1 で無くなった。同じ意図の変異（X6n・X8n）を今の code に当てて殺した（4 章） | — |
| 7 | 7 番（長い走りが SIGHUP を無視） | 長い走りは `nohup` を使わず、`scripts/bg.sh` で起こす。`setsid` と、SIGINT・SIGQUIT・SIGHUP を既定に戻す `scripts/sigdfl.py` を通す。記録の `SigIgn` は `0000000001001000`（5 章）。U08〜U12 の記録の `1001` は 5 章 | — |
| 8 | 8 番（検査の文が逆） | 「truncate_over_chars must be above twice truncate_keep_chars」にした | 変えていない（例外の文だけ） |

- 凍結の木 `4af4ac6` で、新しい試験は両 UID で 18 failed、4 passed【確認済み】。
  - 通った 4 本は、穴を埋める試験：X2、Y7、Y8 と、呼び出す側の決まりの試験。凍結の木の振る舞いのままで正しく、変異だけを殺す。
- 変異：U14 の 15 件が両 UID で KILLED（4 章）。
- 回帰：`dd80cb6` で両 UID 6661 passed（6638 ＋ 23）、141 deselected、rc 0（6 章）。
- 守るもの：11 SAME。守る file の差分は 0 行。

## 2. 直しの中身

### 2.1 `admit_trial` と次の試行の範囲（Q08 #1・#2）【決定：設計担当】

- `TrialScopes(tenant_id, user_id, period_id)` は、Runner がこれから入れる次の試行の grant の値。`types/experiment_budget.py` に置いた。記録には書かない。
- 指示は「次の試行の期間を受け取る」。TENANT と USER も一緒に受け取ることにした。
  - grant が無い時に「止まっている範囲をすべて数える」閉じた側の推し量りが要らなくなる。
  - U08 の 16 通りの一致の試験は、そのまま通る。
- 台帳の読み取り `shared_blocks(cur, experiment_id, tenant_id, user_id, period_id)` は、渡された 4 つの範囲のうち止まっているものを返す。直近の grant を読む処理は消した。
- 余りの検査（`_check_shared_room`）：
  - TENANT・USER・PERIOD のそれぞれで、`scope_usage` の上限が無ければ `SHARED_CAP_MISSING`。台帳の `BudgetCapMissingError` に当たる。
  - 上限 −（保留＋確定）が `trial_cap_xtu` より小さければ `SHARED_REMAINING_BELOW_TRIAL_CAP`。試行の予約は合わせて `trial_cap_xtu`（Run の上限）までなので、台帳の `BudgetExceededError` に当たる。
  - 余りがちょうど `trial_cap_xtu` なら通る（試験で確かめた。台帳も 2,000 の予約を通す）。
- 逆の向き（台帳が通すのに `admit_trial` が拒む）は残る。例：余りが 1,999 で、次の試行が 1,000 しか予約しない時。閉じた側なので、指示の範囲の外。
- 共有の範囲には counter の上限が無い（台帳は RUN・TASK・EXPERIMENT だけを数える）【確認済み：`_check_counters`】。だから counter の検査は足していない。
- 試験の世界（`tests/support/experiment_world.py`）：
  - ホームを作る時に、TENANT・USER・今の期間の上限を 100,000 にする。どの試行も同じ値を入れるので、試験の意味は変わらない。
  - `next_scopes`・`shared_caps`・`in_period`・`admit` と、`trial(levels=)` を足した。
  - 既存の試験の `admit_trial` の 27 か所に `scopes=ew.next_scopes()` を足した。

### 2.2 実験の `resume`（Q08 #3）【決定：設計担当】

- 新しい読み取り `experiment_blocks(experiment_id)`（台帳、Journal、`ExperimentHomePort`）は、実験の再開で解いてよい範囲を返す：
  - EXPERIMENT の、その実験の範囲。止めがあれば、旗も止めも解く（U08 の決定 A のとおり）。
  - TENANT・USER・PERIOD のうち、止めがすべて「その実験の予約の超過か、説明のつかない差額」である範囲。止めの行の `reservation_id` から予約の `experiment_id` を読んで決める。
- 解かないもの：
  - オーナーの旗（`OWNER_STOP`）がある範囲。
  - ほかの仕事（ほかの実験、実験でない Run）の予約の止めがある範囲。
- `resume` は、各ホームでこの範囲に `SetBudgetStop(stopped=False)` を当てる。台帳の再開の op は U08 のまま（合計が上限を超えた範囲では旗だけを消す）。だから、決定 A の「上限を超えた範囲の止めは残す」は保たれる。
- 指示の「その範囲の ResumeScope で解く」は、予算の範囲の止め（`budget_blocks`）については、その範囲を名指す `SetBudgetStop(stopped=False)` のこと。台帳の `ResumeScope` は実行の止め（`stop_state`）の再開で、予算の止めには当たらない【確認済み：`_resume_scope` は `stop_state` だけを変える】。文書ではこう書いた。
- 試験：
  - オーナーの TENANT・USER・PERIOD の旗が実験の再開の後も残り、オーナーが各範囲を再開すると通る。
  - grant が無い時、別の TENANT・USER・期間と、別の実験の旗を消さない（Q08 S3）。
  - 予約の超過の PERIOD・EXPERIMENT の止めは解く。
  - オーナーの旗と超過が同じ PERIOD にあれば、両方とも残り、オーナーの PERIOD の再開で解ける。
  - 実験でない Run の超過が同じ PERIOD にあれば、実験の再開は解かない。

### 2.3 文脈（Q08 #4・#5・#8）

- `_st2` は `_protected_pairs` を見て、守る組の項目を飛ばす。古い答え済みの結果は、これまでどおり切り詰める（Q08 P1 の場面で確かめた）。
- `make_handoff` は、要約の出典に LATEST の項目があれば `SummaryRejectedError("a summary cannot cite the latest input: it is not carried")`。
  - LATEST は、これまでどおり運ばない。
  - 拒む理由：運ばない出典を引く要約は、次の組み立てで `DERIVED_FROM_UNKNOWN` になる（`engine.py` の派生の検査）。引き継ぎの時に止める。
- 呼び出す側の決まり：前の最新の入力が次の文脈に要るなら、履歴の利用者の発言（`kind=HISTORY`、`channel=USER_MESSAGE`、新しい id）として項目に入れてから引き継ぐ。WP2-05 の「呼び出す側の決まり」に書いた。

## 3. 文書の直し

| 文書 | 直した所 |
|---|---|
| `WP2-08_COST_ENGINE.md` | 1 章の `admit_trial` の行。3.1 の `admit_trial` の行（次の試行の範囲、余り、「台帳が拒むのに通ることは無い」の範囲）。再開の文（その実験の止めだけ）。手順 4（期間の切り替え、オーナーの範囲の再開） |
| `U08_SMALL_FIXES.md` | 3 章の決定 A に、U14 の直しの注を足した |
| `WP2-05_CONTEXT_V1.md` | ST2 の行、引き継ぎの行、「呼び出す側の決まり：前の最新の入力」 |
| `U13_WP212_RUNNER_DESIGN.md` | 設計担当の決定（7 章）、決 8 の計画の直し |
| `U07_POST_SG1_INTEGRATION_PREP.md` | 6 章のオーナーの作業に 10（分析の計画の文書の置き場。U13 の決 3） |

## 4. 変異の試験【実験】

`scripts/bg.sh` で起こした（5 章）。仕様は `mut/muts_u14.py`。試験は U14 と U08・U02・U01・WP2-08・U04・文脈の 9 file。

| 変異 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| X2（Q08 と同じ文字） | 再開の上限の比べを `>= cap` に | KILLED | KILLED |
| Y7（Q08 と同じ文字） | ST2 が同じ長さの文を受け入れる | KILLED | KILLED |
| Y8（Q08 と同じ文字） | 引き継ぎで、引用された組を丸ごとにしない | KILLED | KILLED |
| X6n | `admit_trial` が、次の試行ではなく古い期間を見る | KILLED | KILLED |
| X8n | TENANT を共有の範囲から外す | KILLED | KILLED |
| N1 | 共有の範囲の余りを見ない | KILLED | KILLED |
| N2 | 上限の無い共有の範囲を通す | KILLED | KILLED |
| N3 | 余りがちょうど試行の上限の時に拒む | KILLED | KILLED |
| N4 | USER の余りを見ない | KILLED | KILLED |
| N5 | 再開がオーナーの旗も実験のものとして解く | KILLED | KILLED |
| N6 | 再開がほかの仕事の超過も解く | KILLED | KILLED |
| N7 | 再開がほかの実験の旗も解く | KILLED | KILLED |
| N8 | 実験の止めが 1 つでもある範囲を丸ごと解く | KILLED | KILLED |
| N9 | ST2 が守る組を切り詰める | KILLED | KILLED |
| N10 | 引き継ぎが最新の入力を引く要約を受け入れる | KILLED | KILLED |

- 穴が埋まったことの確かめ（`mut/muts_u14_gap.py`、両 UID で同じ結果）：X2・Y7・Y8 は、U14 の試験の file を除いた 8 file では SURVIVED（207 passed）。U14 の試験の file だけで KILLED。
- Q08 の X6・X8（`mut/muts_u14_q08orig.py`、Q08 と同じ文字）は、変える所が無くなったので、両 UID で NOT APPLIED。意図は X6n・X8n と、#1 の試験（別の期間・別の TENANT・USER・新しい grant）で確かめた。
- 記録は `out/mut/u14/`・`out/mut/u14_q08orig/`。各行の結果と、走らせた時の `SigIgn`。

## 5. 長い走りの wrapper と、U08〜U12 の記録の SigIgn（Q08 #7）

**直したこと**【決定：設計担当】：

- `scripts/sigdfl.py` は、SIGINT・SIGQUIT・SIGHUP を既定に戻してから exec する。前は SIGINT だけだった。
  - SIGQUIT も戻すわけ：shell は裏の仕事を SIGINT と SIGQUIT を無視した状態で起こす。手元で確かめると、`&` で起こした仕事は SIGQUIT（`0x4`）も無視していた。
- 長い走りは `scripts/bg.sh` で起こす。`nohup` は使わない。
  - `setsid`（自分の session。制御端末が無いので、shell の hangup は届かない）の下で、`sigdfl.py` を通して script を exec する。
  - script の中の pytest も、`run_tests.sh`・`mutate.py` の経路で `sigdfl.py` を通る。
- 確かめたこと【確認済み】：
  - `bg.sh` で起こした script と、その中の `sigdfl.py` の後の `SigIgn` は、両方とも `0000000001001000`。
  - 比べとして、`nohup setsid` で起こした shell は `0000000000000007`（SIGHUP・SIGINT・SIGQUIT）。SIGINT と SIGHUP だけを戻す途中の版の後では `0000000001001004`（SIGQUIT が残る）。だから SIGQUIT も戻した。
  - U14 の長い走りの記録（`out/long.log`、`out/mut/*`、`out/reg/*`）の `SigIgn` は、すべて `0000000001001000`（6 章）。

**U08〜U12 の記録の `1001`**【確認済み：記録の grep】：

| U | `0000000001001001`（SIGHUP を無視）の記録 | `0000000001001000` の記録 |
|---|---|---|
| U08 | 変異の 3 集合（`u08`、`u08_q06`、`u08_t25`）と回帰の、両 UID の 8 つ | 赤の 2 つ |
| U09 | pytest を走らせていない（WP2-05 の仕様の案の文書と、再現の script だけ）【確認済み：U09 の証拠に `SigIgn` の行は無い】 | — |
| U10 | 変異（`u10`）と回帰の 4 つ | 赤の 2 つ |
| U11 | 変異（`u11`）・回帰・simulation の 6 つ | 赤の 2 つ |
| U12 | 回帰と simulation の 4 つ | — |
| U13 | 試験を走らせていない | — |

- どれも `nohup setsid` で起こしたため。U08 から U12 の文書は、この値を書いていたが、決まり（`0000000001001000`）と違うことに触れていなかった。
- 影響：
  - Q08 は、U08 の木（`d01d75f`）で SIGHUP を既定にして、変異 58 件と回帰（6567）を走らせ直し、同じ結果を得た。
  - U14 の回帰（6 章）は、U09〜U13 の変更をすべて含む木で、SIGHUP を既定にして走らせた。両 UID で失敗 0。
  - だから、U10〜U12 の結果が SIGHUP の無視に頼っていたことは無い【推測：U14 の回帰はそれらの試験をすべて含む。U10・U11 の変異そのものは走らせ直していない】。

## 6. 回帰と静的な検査【実験】

`dd80cb6` の git clone 2 つで、既定の集合の全部（`scripts/reg_all.sh`、`bg.sh` から）。

| 集合 | UID 0 | UID 1000 |
|---|---|---|
| 既定の集合 | 6661 passed、141 deselected、rc 0 | 6661 passed、141 deselected、rc 0 |

- 6661 ＝ 6638（U11 の後）＋ 23（`test_u14_q08_fixes.py`）。U08 の `test_q06_1_without_a_grant_any_blocked_period_refuses` は、同じ数のまま `test_q06_1_without_a_grant_the_next_trials_period_decides` に書き換えた（Q08 #1 で意味が変わったため）。
- 記録の先頭の `SigIgn` は、両 UID とも `0000000001001000`。
- 静的な検査（UID 0 の clone）はすべて rc 0：ruff format、ruff check、mypy、lint-imports、secret_scan の worktree・index・commit。
- 守るもの：守るクラスは AST で 11 SAME（`c15d399` と）。守る file の差分は 0 行（`c15d399` と、`4af4ac6` と）。tests/support で変えたのは `experiment_world.py` だけ（守る e6 の 7 file ではない）。

## 7. 確かめていないこと

- 【未確認】Q08 の場面の script（`q08_scen.py`）そのものは、`admit_trial` の形が変わったので走らせ直していない。場面 S2・S3・S4・S7・P1・P3 は、`test_u14_q08_fixes.py` に試験として入れた。
- 【推測】1 つのホームに 2 つの実験は入らない（`ChainConflictError`）。だから「ほかの実験の超過が同じ期間にある」場面は、実験でない Run の超過で試した。
- 【提案】逆の向きのずれ（2.1）は、WP2-12 の Runner が `trial_cap_xtu` で予約する限り起きない。U15 で Runner の試験に入れる。
