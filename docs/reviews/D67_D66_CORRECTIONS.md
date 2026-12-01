# D67：D66 の指摘（D66-01〜10）の訂正と、環境に依存しない I-2 の残り

> 文書の状態：**DRAFT**（独立の審査を待つ）　作成：2026-12-01　根拠：D67（オーナーの指示）
>
> **主張しないこと：**
> - D66 の指摘が解消したとは、この文書では判定しません。独立の再審査とオーナーの判断を待ちます。
> - 実環境での実行はしていません。合成の入力から実環境の確認を主張しません。
> - 信頼された起動の部品（trusted launcher）はありません。実の E-6 の入口は明示的に拒否します。
>
> **資料：** D66 の指摘は D67 の指示文が直接定めます（別の添付はありません）。反例は記述と source から再構成し、修正の前の HEAD（`0bf3778`）で再現しました。
>
> **この文書の範囲：** D67-A（`impl/phase-2-evaluation` の共通の証拠の層。D66-01〜04 の共通の部分）。D67-B（ブランチ `dev/weekend-e6-development` の harness・書き出し・設定・統合。D66-04 の tracefs の部分と D66-05〜10）は、そのブランチの `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md` に記録します。
>
> **変わらないこと：**
> - E-5 の正式な受入。D64-01・02・04・05・06 の確認された範囲。
> - DL-1（厳密な B と H、B より前に通常の強制の終了をしない）、識別に結び付いた強制、永続の登録と開始の確認、永続化の失敗の後も続く強制、未確認の終了の間の受付の拒否、OUTCOME_UNKNOWN と費用の保留、最初の試みを証明できない J2 の UNCONFIRMED、過去の時間と記録の互換、L1・L2・L3 の分離。
> - SC-1・SC-2 は保留。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実行はない（承認の一覧は空）。
> - 製品のコード（`src/`）は変えていません。

## 1. 開始と終了

| 項目 | 値 |
|---|---|
| 開始の HEAD | `0bf3778c871eeb2bb14398899649a6b7459d006d`（手元とリモートが一致、作業ツリーはきれい。`dev/weekend-e6-development` の `d3bfe1e` の祖先） |
| D67-A1 | `7d06860`（D66-01：信頼された承認と実行の識別） |
| D67-A2 | `5d69ffd`（D66-02：母集団の照合、D66-03：kill の帰属） |
| D67-A3 | `1a3ef61`（D66-04：signal の意味、一つの時系列、SV-02 の主体） |
| D67-A4 | この報告のコミット（文書だけ） |

D65 のコミット（`82d7be5`、`0bf3778`）は変えていません（履歴として残す）。

## 2. 指摘ごとの対処

| 指摘 | 修正の前（`0bf3778` で再現） | 対処 | 回帰試験 |
|---|---|---|---|
| D66-01 HIGH 信頼された承認と実行の識別 | (1) 手元で作った承認のコミット V が受け入れられた。(2) 無視された `.pyc`・`.zip` が通った。(3) モジュールの `__file__` が追跡されたパスなら通った。(4) 承認のファイルの余分な文が無視された | 実行の主体の外の信頼された起動の部品が渡す `TrustAnchor`（V、E、RunSpec の正準の digest）だけを権威とする。checkout は V そのもの。V の承認の一覧がその digest を含む。承認のファイルは AST 全体を検査（docstring、`from __future__ import annotations`、一つの `frozenset[str]` のリテラルだけ）。閉じた入力の一覧（コードのパスの下に、追跡されていない・無視されたファイルが一つもない。bytecode を書かない。`sys.path` に archive と承認されていない根がない）。読み込まれたモジュールは source の loader で、E の木のパスで、内容が E の blob と一致し、bytecode の cache がない。後の import は `ImportGuard` が拒否して記録する。実の入口は `E6_NO_TRUSTED_LAUNCHER` で拒否 | `test_d67_a_identity.py`（34 件） |
| D66-02 MEDIUM 母集団の完全さと重複 | (1) 同じ受付の実行の重複が `{x.case_id ...}` で一つに潰れ PASS。(2) 同じ id の trace の窓の差し替えが `{w.window_id: w}` で黙って置き換わり PASS | `accept_e6` の中で、辞書・集合にする前に照合（`reconcile_population`）。重複した受付は FAIL で、その実行はどれも判定しない。manifest の外・別のケース・別の実行は FAIL。承認された受付の実行がない、承認されたケースに受付がない場合は UNCONFIRMED。trace の窓の id の重複（実行の全体、一つの実行の中）は FAIL。一つのケースの複数の受付、試みと kill の繰り返しは正当な多重度として保つ | `test_d67_a_population.py` の `test_d66_02_*`（11 件） |
| D66-03 MEDIUM 重なった承認済みの停止 | 別の承認された受付の正当な停止でも、記録した対象と違う kill は一律に FAIL。帰属の情報がなく、無視するか FAIL にするかしかなかった | `KillObservation`（実行、対象と inode、受付、停止の episode、主体、操作、記録の位置）。自分の記録した対象、または承認された受付の自分の停止の episode の中での supervisor の `cgroup.kill` は受け入れる。承認されていない対象・受付・主体・操作・識別・時刻は FAIL。帰属が分からない場合は UNCONFIRMED。無視はしない | `test_d67_a_population.py` の `test_d66_03_*`（16 件） |
| D66-04 MEDIUM signal の意味と生存期間の再生（共通の部分） | (1) `res=2`（既に保留中）の signal も停止の証拠として PASS。(2) SV-02 でハーネスを作業の停止の送り手として要求（誤り）。(3) 移動した後に終了したメンバーの移動が消え、作業の終了が PASS。(4) 矛盾する TID→TGID が黙って上書き | 4 章 | `test_d67_a_trace.py`（20 件） |
| D66-05〜10 | — | D67-B（別のブランチ）で対処。そのブランチの記録を参照 | — |

## 3. 修正の前の再現の詳細

再現の script はセッションの一時領域に置きました（リポジトリには入れていません）。D66-04 は `0bf3778` の一時的な worktree で実行しました。

| 指摘 | 再現の出力（`0bf3778`） |
|---|---|
| D66-01 | `1 self-made V accepted`、`2 ignored pyc and zip accepted: True`、`3 path membership only: True`、`4 extra statements parse: frozenset()` |
| D66-02 | `dup execution: PASS`、`dup window: PASS` |
| D66-03 | kill なし：`PASS`。承認された別の受付 `q` の停止で対象 `t-q` が kill された場合：`FAIL ('a cgroup other than the recorded one was killed',)`。`KillObservation exists: False`（帰属を表す型がない。回帰試験は新しい API で書いたため、修正の前は収集の時点で失敗） |
| D66-04 | `res=2 harness SV-02: PASS`、`harness as SV-02 workload stopper: PASS`、`move-out then exit -> moved_out: set() termination: PASS`、`contradictory TGID silently overwritten: 777` |

すべての反例は、修正の後に恒久の回帰試験として残し、敵対的な条件をそのまま保っています。

## 4. D66-04（共通の部分）の詳細

**SV-02 の二つの主体（D55 の 7.3、E-5 の crash case A：`E5_RUN_46296763971.md` の 6.1）：**
- ハーネスは古い Supervisor の異常な終了を起こすだけ。作業を止めるのは systemd。
- 同じ主体を両方に要求しない。作業への最初の**効果のある**停止の signal が systemd のもので、SV-02 では古い Supervisor のプロセス（開始の時のものとその子）がすべて終了した**後**であること。その後に作業の全体が終了すること。
- SV-03（unit 全体の `systemctl kill`、crash case B）は systemd を要求し、順序は要求しない。

**signal の意味：**
- `signal:signal_generate` の `sig`・`pid`・`code`・`grp`・`res` を保つ（`SignalObservation`）。欠けていれば `malformed`。
- 結果の名前は、**与えられた**対応（`signal_results`）だけで決める。上流のカーネルの source の `TRACE_SIGNAL_*`（0 delivered、1 ignored、2 already_pending、3 overflow_fail、4 lose_info）は `KERNEL_SOURCE_SIGNAL_RESULTS` として用意したが、E-6 のカーネルでは**未検証**。環境の適格の確認で確かめた対応を渡すまで、どの signal も効果があるとはしない。
- 効果があるのは `delivered` だけ。作業のメンバーへの停止の signal のうち、最初の効果のあるものを探す。その前に結果の分からない停止の signal があれば UNCONFIRMED。

**一つの時系列（`TraceCollector.timeline`）：**
- fork・exit・cgroup の移動を、時刻の順（同じ時刻は読んだ順）に一度に処理する。
- 識別ごとの在籍の区間と、`member_at(pid, ts)`（PID の再利用で後のプロセスがメンバーにならない）。
- 生きている pid への fork（解決しない再利用）、二重の exit、開始を見ていないメンバーのスレッドの exit（fork の欠け）は矛盾。
- 移動した後に終了しても、移動（moved_out）は残る。作業の全体の終了は示せない。
- `note_tgid`：同じ TID の別の TGID と、上限を超える関係は、窓を不完全にする。最初の関係は上書きしない。
- 入力の上限：事象の数（`max_events`）、TID→TGID の数（`max_tgids`）。tracefs の読み取りの上限は D67-B。

## 5. 変更した試験と置き換え

| 試験 | 変更 | 理由 |
|---|---|---|
| `test_d65_corrections_b.py` の `test_d64_03_*`（6 件） | `verify_execution` の呼び出しを `TrustAnchor` に変更。「E そのものの checkout」は「起動の部品が名付けた V でない」と「V と E が同じ anchor」の両方で拒否。モジュールは source の loader 付きで作る | D66-01 の API の変更。性質は削除していない |
| `test_d65_corrections_b.py` の `_window` | `harness.stop_window("systemd")` で作る | D66-04：作業の停止の送り手は systemd |
| `test_d63_corrections_b.py` の `test_d62_08_sv02_*` | PASS は systemd、FAIL はハーネス（以前は逆） | D66-04：以前の試験が誤った要件を表していた |
| `test_e6_real_env.py` | 識別の前に `E6_NO_TRUSTED_LAUNCHER` で拒否 | D66-01 |

削除・skip した試験はありません。

## 6. 実行の種類の区別

| 区別 | 内容 |
|---|---|
| A. 偽の部品での製品の実行 | D67-A では製品を変えていない。合成の実行（`harness.synthetic_run`）は本物の Supervisor と診断の writer を偽の cgroup の上で動かす |
| B. 合成の証拠の判定器の試験 | 一時的な git のリポジトリと合成の anchor、母集団の照合、kill の帰属、signal と時系列の窓 |
| C. 環境に依存する部分 | 信頼された起動の部品、検証された signal の結果の対応、実の tracefs |
| D. 未検証 | E-6 のカーネルの `res` の値の意味、record-tgid の実の振る舞い |
| E. オーナーの判断が要る | 7 章 |

## 7. 限界とオーナーの判断が要る事項

- 信頼された起動の部品は未実装。どこで動き、どう anchor を渡すか（VM の外、オーナーの管理）は、環境と承認が決まってから。それまで実の入口は拒否する。
- 識別の検査は OS・interpreter・git を信頼する。検査の時のファイルの内容を E に結び付けるが、interpreter が以前に実行したものを証明はしない。検査と使用の間の変更は、guard が見る経路以外は前提に置く。
- signal の結果の対応は未検証。環境の適格の確認で確かめる必要がある。
- kill の主体と操作の承認の集合は `deadline_supervisor` と `cgroup.kill` だけ。他の正当な操作が要るなら、オーナーの判断が要る。
- 古い systemd の配置の可用性の限界（D64-01 の保守的な規則）は、引き続き暫定的に受け入れる。再起動で復元した受付の停止は、同じ識別の cgroup の EMPTY（A1）、新しい boot、unit の停止（新しい invocation）のどれかでだけ確認できる。それまで受付は拒否され続ける。確認を弱めない。
- D66 の指摘の受入、D67-B の結果を含む独立の再審査。

## 8. 手元の確認（非 root。Docker・systemd・ネットワークなし）

| # | 命令 | 結果 |
|---|---|---|
| 1 | 修正の前の再現（`0bf3778` の worktree と元の木） | 3 章のとおり |
| 2 | `uv run --offline python -B -m pytest -q -p no:cacheprovider tests/unit/test_d67_a_identity.py tests/unit/test_d65_corrections_b.py tests/unit/test_d63_corrections_b.py tests/unit/test_d61_corrections_b.py tests/unit/test_d59_e6_evidence.py tests/unit/test_e6_real_env.py`（A1 の木） | 305 成功、3 除外（e6） |
| 3 | 同じ組と `test_d67_a_population.py`（A2 の木） | 332 成功、3 除外 |
| 4 | 同じ組と `test_d67_a_trace.py`（A3 の木） | 352 成功、3 除外 |
| 5 | `tests/unit/test_d65_corrections_a.py`（製品の D64-01・05・06） | 28 成功 |
| 6 | `AGENTCORE_E6=1 AGENTCORE_E6_RUN_SPEC=/dev/null pytest -m e6 tests/unit/test_e6_real_env.py` | 3 件とも `E6_NO_TRUSTED_LAUNCHER` で失敗。skip なし |
| 7 | `uv run --offline ruff check .`、`ruff format --check .` | 合格（328 ファイル） |
| 8 | `uv run --offline mypy` | 合格（328 ファイル） |
| 9 | `PYTHONPATH=src uv run --offline lint-imports` | 10 契約を維持 |
| 10 | `python3 -I tools/secret_scan.py --mode index` / `--mode commit --rev HEAD`（各コミット） | 0 件 |

件数は実行した試験の数で、要件の行の数ではありません。**全件の pytest は実行していません。** 最終の正式な試験の数は決めていません。

## 9. 再開のための要点

- D67-A の 3 つのコードのコミットは、D67-B で通常の cherry-pick をします（元と結果の SHA は D67-B の記録）。
- 次の作業：D67-B（tracefs の統合、D66-05〜10）。その後、D67 の全体の独立の再審査。
