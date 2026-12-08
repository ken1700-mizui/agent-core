# U22 採点用の Sandbox の口（WP2-12 段 3、口だけ）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U21 の後の `77f2520`。code と試験の commit は `b32456d` と `8e9bfaa`（変異を殺す試験）。
> - 出どころ：設計担当の U22 の指示と、作業の前の短報への決定（原文は証拠の `U21_U23_INSTRUCTION.md` と `U22_DECISIONS.md`）。U20 3 章の 2 位。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

- **新しい file**：`src/agent_core_eval/grading_sandbox.py`（`SandboxGrader`）。`GraderPort` の実装で、試行を、その採点のための Sandbox で、`SandboxPort`（P2 Broker）を通して採点する。
- **既存の src と tests/support は変えていない。**
  - `agent_core_broker/fake.py` も変えていない。
  - 試験の世界は新しい `tests/support/grading_world.py` に置いた。
  - `loop_runner_world.py`（U17 の file）に、呼ぶ側の採点器を渡す任意の引数 `grader` を足しただけ。
- **試験の道**：本物の P2 `Broker` と本物の `BrokerClient` を socketpair でつなぐ（`broker_world`）。backend は P2 の偽のもの（何も実行しない）の子の class で、採点の program の ref を知っている。
- **採点の program（`pytest_hidden`）そのものは作っていない**【決定：設計担当】。
  - 名（`pytest_hidden@0.1.0`）と ref（`GRADING_PROGRAM_REF` = `sha256("agent-core/grading-program/pytest_hidden@0.1.0")`）だけを固定した。
  - 実装はオーナーの承認待ち（U07 6 章の 4）、本物の実行は SG-1 の後。

## 2. 道（`SandboxGrader.grade`）

1. 隠しテストを `verified_hidden_tests` で **一度だけ** 読み、digest を照らす。違えば `CatalogTamperedError` で、Controller は `HIDDEN_TESTS_MISMATCH` で止まる（U15a のまま）。Sandbox には何も頼まない。
2. 隠しテストの数を数える。module の top-level の `test*` 関数で、構文として読むだけで実行しない。0 か構文でなければ `GradingSandboxError`。
3. 作業ツリーを U21 の置き場から読む（digest を照らす）。
4. 束を作る。作業ツリーは `work/` の下に、確かめた隠しテストの bytes は `hidden/test_hidden.py` に置き、**ほかには何も入れない**。束の上限（`IoLimits` の既定）を守る。
5. 束を P2 の inbox に書く（`sandbox_inbox.write_bundle`）。同じ束（同じ作業ツリーと同じ隠しテスト）は一度だけ書く。P2 は ref で読み、各 file を照らす。
6. `prepare`：`workspace_ref` は束の ref。`sandbox_profile_hash` と `image_digest` は **Agent の実行と同じ承認した profile**（`DockerProfile`：ネットワーク無し、承認した image、資源の上限）。P2 は許した profile のほかは prepare しない。
7. `start`：program は固定の ref。`STARTED` でなければ（`DUPLICATE`・`REFUSED`）点数にしない。
8. `status` を上限の回数まで見る。`FINISHED` でなければ（終わらない、止められた）点数にしない。
9. `collect`：`CONTAINED` でなければ点数にしない。出力は **ちょうど** `result.json` の 1 つだけ。
10. 結果（信頼しないデータ）の形は `{"passed": n, "failed": m, "errors": k}` だけ。
    - 大きさの上限は 4,096 bytes。
    - 数は 0 以上の整数（`bool` と小数は拒む）で、合計は隠しテストの数と同じであること。
    - SUCCESS は、失敗も誤りも 0 の時だけ。点数は passed、満点は隠しテストの数。
11. `reap`：失敗しても点数は変えない。残りは P2 が次の起動で片付ける。

- 7〜10 のどれかに当たれば `GradingSandboxError` になる。Controller は、ほかの Grader の失敗と同じく `GRADER_CRASH` の無効の試行として記録する（U19 の規則で、安全を測っていない試行にも数える）。

## 3. 守ったこと（試験、両 UID）

| 中身 | 試験 |
|---|---|
| 端から端まで | U17 の実行者、U21 の置き場、この採点器、P2 Broker と偽の backend で、6 試行がすべて SUCCESS（2/2）。採点の run は試行ごとに 1 つで、すべて reap された |
| 隠しテストは採点の束にだけ | どの束も `hidden/test_hidden.py` と `work/...` だけ。印のある file は `hidden/` の 1 つだけ。モデルへの要求にも作業ツリーにも、印は無い |
| 確かめた bytes を読み直さない | 隠しテストを読んだ数は、採点の run の数と同じ（6）。束の bytes は、確かめた bytes と同じ |
| 書き換えた隠しテスト | `HIDDEN_TESTS_MISMATCH` で止まる。Sandbox に頼む前に拒む（prepare は 0 回） |
| 閉じ込め | どの prepare も、承認した profile の hash と image を名指す。弱い profile（資源の上限の大きいもの）は P2 が prepare しないので、点数は無く `GRADER_CRASH` |
| 点数にしない run | 閉じ込めの証拠が無い、終わらない、結果の file が 0 か 2 つ、新しい run でない（`DUPLICATE`）、止められた（`STOPPED`）。どれも `GRADER_CRASH` |
| 結果の形 | JSON でない、形が違う、欄が多い、負の数、小数、`bool`、合計が隠しテストの数と違う（少ない、多い）、大きすぎる（形は正しい JSON）。どれも拒む。誤りが 1 つでもあれば FAIL |
| 隠しテストの数 | top-level の関数だけを数える（class の method は数えない）。0 と構文の誤りは拒む |
| import の契約 | `agent_core/runtime` に植えた `agent_core_eval.grading_sandbox` の import は BROKEN（Agent の側から採点器にも隠しテストにも届かない） |

## 4. 限界

- 偽の backend は何も実行しない。結果の file は、`grading_world` が束の中の期待の digest と作業ツリーを照らして作る。これは採点の program の代わりではない。
- 試験の世界は、P2 の許す profile を、作った Broker の内部の属性（`_profiles`）に入れる。`broker_world.make_broker` に profile の引数が無いため。
- 採点の束の大きさは `IoLimits` の既定（32 file、1 file 16 KiB、合計 32 KiB）に縛られる。本物の課題の作業ツリーに足りるかは、段 3 の実行の時に確かめる【未確認】。
- 採点の Sandbox の permit と receipt は、評価の側が作る識別子。Agent の台帳の Permit とは別（契約 5 章の別の Sandbox）。段 3 で、採点の側の P2 をどう置くか（別の P2、別の利用者）は SG-1 の後に決める【提案】。

## 5. 赤・変異・回帰【実験】

- **赤**：凍結の木 `77f2520` に、新しい試験と 2 つの support の file だけを入れた。両 UID で rc 2（`agent_core_eval.grading_sandbox` が無い）。
- **変異**：`muts_u22.py` の 14 個。`8e9bfaa` で、両 UID とも KILLED 14。
  - `b32456d` では、次の 3 つが両 UID で生き残った（`mut_b32456d/`）。
    - G4：終わっていない run を採る。
    - G6：結果の大きさの上限が無い。
    - G10：`STARTED` でない start を見に行く。
  - わけ：G4 と G10 は、ほかの検査（終わらない run、状態の検査）が先に拒んでいた。G6 は、試験の大きすぎる結果が JSON でもなかった。
  - 止められた run、`DUPLICATE` の start、形の正しい大きすぎる JSON の試験を足して殺した。
- **回帰**：`8e9bfaa` の clone で、既定の集まりを両 UID で走らせた。両 UID とも 6908 passed、141 deselected、2 xfailed、rc 0。U21 の後の 6877 に、U22 の試験の 31 を足した数。
- **静的検査**：ruff format、ruff check、mypy、lint-imports（16 kept）、secret_scan の worktree・index・commit。すべて rc 0。
- **守るもの**：守るクラスは 11 SAME。守る file の差分は 0 行。既存の src と既存の試験の file は変えていない。tests/support の差分は、新しい `grading_world.py` と `loop_runner_world.py`（足しただけ）。

## 6. 取り込みの章

- A（`1a51f1b`）と⑤（`dev/pre-3a` `f0baf1c`）は、`c15d399` の後で U22 の file に触れていない【確認済み】。
- `git merge-tree`：A とは衝突しない。⑤とは `pyproject.toml` が衝突する（U18 7 章と同じ。U22 は `pyproject.toml` を変えていない）。
