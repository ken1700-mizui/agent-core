# U21 試行の作業ツリーの置き場と、採点し直しの道

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U20 の後の `482c833`。code と試験の commit は `5b9c986` と `85b0c40`（変異 C3 を殺す試験）。
> - 出どころ：設計担当の U21 の指示と、作業の前の短報への決定（原文は証拠の `U21_U23_INSTRUCTION.md` と `U21_DECISIONS.md`）。U20 3 章の 1 位。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

- **新しい file**：`src/agent_core_eval/artifacts.py`（`FileArtifactStore`）。試行の終わりの作業ツリーを、内容のアドレスで保管する。
- **閉じた穴**：U18 2.3。点数を書けなかった試行を、別の process から再開すると、`SCORE_MISSING` で止まっていた。今は、結び付けた artifact を読み、digest を照らしてから、同じ `trial_id` で採点し直して書く【確認済み：試験、両 UID】。
- **置き場は評価の側だけ**：port（`ArtifactStorePort`）は `agent_core.evaluation.ports`、実装は `agent_core_eval` にある。Agent の側（runtime ほか）からは、今の import の契約（`evaluation-side-off-the-agent-path`）で import できない。植えた import で BROKEN になることを試験で示した。
- **変えた既存の src**（足すだけ。今の振る舞いは変えない。作業の前の短報で認められた）：
  - `evaluation/ports.py`：`ArtifactStorePort`。
  - `evaluation/controller.py`：任意の `artifacts`、T6 の前の結び付け、`_regrade`。
  - `agent_core_eval/loop_executor.py`：`LoopTrialRun.snapshot`、`LoopTrialExecutor.store`。
  - `agent_core_eval/compose.py`：任意の `artifacts`。
- **tests/support**：`loop_runner_world.py`（U17 の file）に、`snapshot`、`artifacts`、置き場を読む採点器の形を足した（足すだけ）。
- **記録の形式は変えていない。** 照らす相手は、Controller が評価の側の置き場に書いた結び付き。記録の形式 v2 の案に、`TrialRecord` の artifact の欄を足した（4 章）。

## 2. 置き場

| 項目 | 振る舞い |
|---|---|
| 形 | file の組（相対の path → bytes）を、1 つの正準の形に直列化する。形式の名、path の順の各 file の長さつきの UTF-8 の path と長さつきの bytes。名は SHA-256 の digest（`sha256:<64 桁>`） |
| path | 相対で、`.`・`..`・空の区間・`\`・NUL の無いものだけ。ほかは `ArtifactError` |
| 書き込み | 一時 file（`O_EXCL`・`O_NOFOLLOW`、0600）に書き、fsync、`link` で名を付ける。既にある名は置き換えない。同じ digest の 2 回目は、読んで同じことを確かめる |
| 読み込み | `O_NOFOLLOW` で開き、普通の file だけを読む（link は `ArtifactMismatchError`）。大きさの上限は 64 MiB。**読むたびに digest を計算し直し**、名と違えば `ArtifactMismatchError`。正準の形でない bytes も拒む |
| 権限 | 置き場は 0700（この利用者の directory でなければ拒む）、file は 0600 |
| 結び付き | `bind(trial_id, digest)`：artifact が置き場にあり、壊れていない時だけ書く。**一度だけ書け**、同じ結び付きの 2 回目は何もしない。別の digest への書き換えは `ArtifactMismatchError`。file は 0600。中の `trial_id` が違えば拒む |

## 3. 道

1. `LoopTrialExecutor` は、置き場を持ち、site が `snapshot`（作業ツリーの file の組）を出す時、完了した Run の作業ツリーを置き場に入れ、その digest を `artifact_hash` にする。置き場が無い時は、今までどおり `artifact()`。
2. Controller は、置き場を持つ時、採点の前（T6 の前）に `bind(trial_id, artifact_hash)` する。置き場に無い artifact は、止まった試行（`RUNNER_FAILURE`）として記録してから `RunnerError` にする（採点しない）。
3. 採点器は、置き場から artifact を読んで採点する（試験の世界の採点器。段 3 の本物の採点は U22 の口から）。
4. 再開の時（`_rescore`）、点数の無い採点済みの VALID な試行で、Controller が点数を持っていなければ（別の process）、次の順で採点し直す。
   - 結び付きの digest を読む。無い、または置き場に無い → `ARTIFACT_MISSING`。
   - bytes を読み、digest を照らす。違う、または読めない → `ARTIFACT_MISMATCH`。
   - 同じ `trial_id` で採点の求めを作り、採点し直す。採点器の失敗 → `REGRADE_FAILED`。
   - 点数が、その試行の採点であり、記録の結果と同じであること。違う → `REGRADE_MISMATCH`。
   - 点数を書く。2 回目の `run` では書かない（冪等）。
   - 置き場を持たない Controller は、今までどおり `SCORE_MISSING` で止まる。

## 4. 限界と記録の形式 v2 の案

- 結び付きは評価の側の置き場だけにある。置き場ごと（artifact と結び付きを合わせて）書き換えられると、照らす相手も変わる。
  - 守れているのは、次のものだけ。
    - 内容の書き換え（digest が合わない）。
    - link への差し替え。
    - API からの結び付きの書き換え。
    - 結び付きの file の別の試行への書き換え。
  - 守れていないのは、別の正しい artifact を指す、正しい形の結び付きの file を直に書くこと【確認済み：試験は API の書き換えと別の試行の名を拒むことだけを確かめる】。
- **記録の形式 v2 の案に足した**【決定：設計担当】：`TrialRecord` に artifact の digest の欄を足し、採点し直しは、記録（置き場とは別の、Results Store の鎖）の digest と照らす。U17 の文書の v2 の案の節に 1 行を足した。決 4・安全の欄と一緒に、オーナーに出す。
- 置き場の片付け（古い artifact を消すこと）は作っていない。実験の後の扱いはオーナーの運用【提案】。

## 5. 試験（`tests/unit/test_u21_artifact_store.py`、24 件）

| 中身 | 試験 |
|---|---|
| 置き場 | 同じ file の組は同じ artifact で、順に依らない。path の拒否（8 通り）。0700 と 0600（結び付きの file も）。書き換えた bytes、link への差し替え、知らない digest、形の悪い digest は拒む。結び付きは一度だけで、別の digest への書き換えを拒む。置き場に無い artifact は結び付けない。結び付きの file の試行の名の書き換えを拒む |
| Runner | 完了した試行は、すべて置き場に入り、結び付けられ、採点器は置き場から読んだ。別の process で失った点数は、結び付けた artifact から採点し直され、記録の結果と同じで、2 回目は書かない。書き換えた artifact は `ARTIFACT_MISMATCH`、消した artifact は `ARTIFACT_MISSING`、違う結果の採点し直しは `REGRADE_MISMATCH`。置き場に無い artifact は、採点の前に拒み、止まった試行として記録する。置き場の無い Controller は `SCORE_MISSING` のまま。置き場の `has` が名だけを見る形でも、Controller は bytes を読んで照らす |
| import の契約 | `agent_core/runtime` に植えた `agent_core_eval.artifacts` と `agent_core.evaluation.ports` の import は、lint-imports で BROKEN |

## 6. 赤・変異・回帰【実験】

- **赤**：凍結の木 `482c833` に、新しい試験と `loop_runner_world.py` だけを入れた。両 UID で rc 2（`agent_core_eval.artifacts` が無い）。
- **変異**：`muts_u21.py` の 13 個（置き場 7、Controller 5、実行者 1）。`85b0c40` で、両 UID とも KILLED 13。
  - `5b9c986` では C3（採点し直しの前に bytes を照らさない）が両 UID で生き残った（`mut_5b9c986/`）。
  - わけ：`FileArtifactStore.has` が中で `get` を呼び、照らしていた。
  - port の `has` は名だけを見る実装でもよいので、そういう置き場でも Controller が照らすことを確かめる試験を足して殺した。
- **回帰**：`85b0c40` の clone で、既定の集まりを両 UID で走らせた。両 UID とも 6877 passed、141 deselected、2 xfailed、rc 0。U20 の後の 6853 に、U21 の試験の 24 を足した数。
- **静的検査**：ruff format、ruff check、mypy（444 file）、lint-imports（16 kept）、secret_scan の worktree・index・commit。すべて rc 0。
- **守るもの**：守るクラスは 11 SAME。守る file の差分は 0 行。既存の試験の file は変えていない。tests/support の差分は `loop_runner_world.py` だけ（足しただけ）。

## 7. 取り込みの章

- A（`impl/phase-2-evaluation` `1a51f1b`）と⑤（`dev/pre-3a` `f0baf1c`）は、`c15d399` の後で U21 の file に触れていない【確認済み】。
- `git merge-tree`：A とは衝突しない。⑤とは `pyproject.toml` が衝突する（U18 7 章と同じ。U15a から。U21 は `pyproject.toml` を変えていない）。
