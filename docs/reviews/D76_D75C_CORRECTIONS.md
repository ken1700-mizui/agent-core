# D76：D75-C の必須の訂正（A と B）

> 文書の状態：**DRAFT**（開発者の記録。独立の受入ではない）　作成：2026-12-02
>
> 対象：D76 の指示（D75-C の 6 件の必須の訂正：D75C-01〜06）と、D76 の補足の要件（開発者の検証で見つけた追加の指摘、D73-03・04・06 の判断の突き合わせ）。
> E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。この文書は独立の PASS を宣言しない。

## 1. 起点と結果のコミット

| 項目 | 値 |
|---|---|
| A の起点 | `impl/phase-2-evaluation` @ `72d2d6fba41a29b516b9d1203770469b4e6d3a60` |
| B の起点 | `dev/weekend-e6-development` @ `1215b04b6f44921447c834321665aa2339e0c920` |
| 保存する参照 | `39d929f7906b9afecfac653718cd5003ff2886f4`（変更していない） |
| 証拠の資料 | `ken1700-mizui/agent-core-evidence` @ `cbf6b6018176ca3e8a0dd4dc4f69e5fca1a896fb` の `reviews/d75c/`（読み取りのみ）。`PROVENANCE.md` を読み、`SHA256SUMS` を全件照合した（すべて OK）。資料はすべて transcript からの **RECOVERED** の写しで、原本ではない |
| 結果のコミット | A：共有の訂正 `fdf1ab4d17674f9f0f6af40a376087a964217f04`（親 `72d2d6f`）と文書のコミット。B：共有の訂正の `cherry-pick -x` `e3cac3db2fb3a8208d7132e9264ba8bd28cbcd5a`（親 `1215b04`）、B 固有 `e7351c6ce7594d703b0e8bd098b8091f62f62ea7`、その後にこの文書のコミット。push はしていない |

## 2. 6 件の指摘と補足の要件の状態

状態の区分：「実装で訂正し、合成の回帰で確認」＝この記録の範囲での開発者の確認。独立の確認（Claude Code B の再審査）は済んでいない。

| 指摘 | 重さ | 枝 | 状態 |
|---|---|---|---|
| D75C-01 lifecycle の位相の検証 | HIGH | B | 実装で訂正し、合成の回帰で確認 |
| D75C-02 VerifiedRun の証拠の寿命と束縛 | HIGH | A（共有）＋ B | 実装で訂正し、合成の回帰で確認。合成の由来は正式の受入に決して届かない（変えていない） |
| D75C-03 認可の寿命 | MEDIUM | A（共有）＋ B | 実装で訂正し、合成の回帰で確認 |
| D75C-04 累積の容量 | MEDIUM | A（共有）＋ B | 実装で訂正し、合成の回帰で確認 |
| D75C-05 最終の読み取りの包含 | MEDIUM | B | 実装で訂正し、合成の回帰で確認 |
| D75C-06 進む時計 | MEDIUM | A（共有）＋ B | 実装で訂正し、進む時計での PASS を合成で確認 |
| 補足：認可の不変性と呼び出しの一意の所有 | — | A（共有） | 実装で訂正 |
| 補足：合成の fixture での認可の要件の一貫性 | — | A（共有）＋ B | 実装で訂正 |
| 補足：観測の予約の累積の計上 | — | A（共有） | 実装で訂正 |
| 補足：snapshot の構文解析の上限と制御された誤り | — | A（共有） | 実装で訂正 |
| 補足：承認された入力と検証された証拠の対応 | — | A（共有） | 実装で訂正 |
| 補足：正規の符号化での型の意味の明示 | — | A（共有） | 実装で訂正 |
| SQLite の ResourceWarning | — | A（共有）＋ B | 本物の fixture の寿命の欠陥と判定し、接続を閉じて訂正（6章） |

既存の回帰テストが通ることだけで解決とは扱っていない。各項目に、レビューの反例（またはその合成の同等物）を負の回帰として入れ、正の場合も入れた。

## 3. 根本原因と訂正

### D75C-01（B）`tests/support/e6_lifecycle.py`

- 原因：`lifecycle_verdict` は、位相の値（`"case"` など）で検査を選んでいた。位相を承認されていない値（例 `"x"`）に書き換えると、保護・token・作業の期限・母集団の検査がすべて外れ、PASS になった（Claude B の反例 `r_d73_03.py`）。
- 訂正：`run` 以外の位相を `{case, judged, final_reading, finalization}` に限る。名前は位相に属すること（`case:`・`judged:` の接頭辞、`final_reading`・`finalization` は同名）。逆転した区間（`started_ns > completed_ns`）は FAIL。保護の欠落は従来どおり（UNCONFIRMED 以上、PASS にならない）。

### D75C-05（B）`tests/support/e6_lifecycle.py`

- 原因：最終の読み取り（`final_reading` の lifecycle と、`final` の `p1_outcome`）が finalization の区間の中にあること、finalization がすべての case・judged の実行の後に始まることを検査していなかった（反例 `r_final.py`：読み取りを finalization の完了の後へ移して、case・lifecycle・全体がすべて PASS）。
- 訂正：`_finalization_order` を加えた。finalization の開始の前に終わらない case・judged の lifecycle は FAIL。最終の読み取りの観測はすべて `[finalization.started, finalization.completed]` の中になければ FAIL。

### D75C-02（A 共有＋ B）証拠の寿命と内容での束縛

- 原因：`replay_export` は私的な写しを `mkdtemp` に作り、`finally` で `rmtree` していたのに、その消えたパスを指す証拠を返していた。束ねた digest はパスを含むが内容を含まず、同じパスを別の内容で作り直しても一致した（反例 `r_vtu.py`）。
- 訂正（A、共有）：`SyntheticLauncher` が証拠の置き場（`evidence_root`、`max_retained`）、ledger、記録の鍵を自分で持つ。`verify_run(grant, *, run_id, input_root, export_dir)` だけを受け付ける。replay を自分の作業ディレクトリ（0o700）で行い、記録と snapshot がその下にあることを確かめ、ファイルを 0o400 にし、各ファイルの SHA-256（`retained`）を束に入れる。`formal_acceptance` は、まず保持された証拠を内容で照合し（欠落・変更・解放は FAIL）、その後に合成の由来の扉（UNCONFIRMED「synthetic provenance never qualifies」）を通す。`release()`・`close()` で寿命を閉じる。失敗した検証は何も残さない。
- 訂正（B）：`replay_export(..., workdir=None)` を加えた。`workdir` は呼び出し側が持つ空の 0o700 のディレクトリで、写しはそこに残り、証拠が返る。`workdir` がないときは従来どおり消すが、**証拠は返さない**（消えたファイルを指す参照を決して返さない）。

### D75C-03（A 共有＋ B）認可の寿命

- 原因（A、共有）：`DispatchAuthorization` が可変で、開いた後に plan・targets を書き換えられた。同じ認可を二度開けた。閉じる処理が経路によって抜けた。
- 訂正（A、共有）：認可を frozen にし、plan を tuple、targets を読み取り専用の写しにした。monitor は開いた時点の snapshot から消費する。一つの認可は一度だけ開け、一つの呼び出し id は一つの認可だけが持つ。`TrustedCollector.call` は空・拒否・失敗・放棄のどの終わり方でも閉じる。
- 原因（B）：coordinator は、drive の前（fault adapter の `apply` など）で失敗すると、開いた認可を閉じなかった。後の認可のない予約がその認可の下で dispatch された（反例 `r_leak.py`）。
- 訂正（B）：`collect_case_execution` を `try/finally` で包み、観測がまだなく認可がまだ開いていれば `flush()` で閉じて観測する。走行の後に開いた認可は残らない。

### D75C-04（A 共有＋ B）累積の容量

- 原因（A、共有）：容量の検査が、未観測の予約を数えていなかった。失敗した観測が予約を失った。
- 訂正（A、共有）：`_admit` が、ストリームの数・未決の予約・seal の分を合わせて数え、バイト数も予約の分を見込む。予約は追記に成功したときだけ解放する。seal の時点で残った予約は `unobserved` として記録し、`verify_stream` は contrary とする。
- 原因（B）：`AllocationProber.probe` は、dispatch（実の副作用）の後に観測を試み、容量がなければ観測だけが拒否された（反例 `r_probe_cap.py`）。monitor がないとき、認可なしで dispatch した。
- 訂正（B）：dispatch の前に `collector.reserve(...)` で予約し、観測は `reserved=True`。monitor がなければ、何もせずに `ProbeAuthorizationError` で拒否する。coordinator は、probe を持つ case に dispatch monitor を必須にした（なければ BLOCKED）。

### D75C-06（A 共有＋ B）進む時計

- 原因：ストリームの単調性の検査が `started_ns` に掛かっていた。lifecycle の開始は終了の時点で遡って記録されるため、時計が本当に進むと正しい走行が FAIL になった（反例 `r_clock.py`、1 ms ごと）。
- 訂正（A、共有）：記録の順序（chronology）は `completed_ns` で検査する。collector は `began <= done <= now` でない観測、記録済みより前の `completed_ns` を拒否する。遡った区間（lifecycle の開始）は許すが、検査は弱めていない。
- 訂正（B）：lifecycle の開始と保護の時刻（arm・cleanup・disarm）を collector の時計で読む（以前は run の時計）。

### 補足の要件（A、共有）

- 合成の fixture の認可：`harness.probe` は monitor が必須。`SyntheticRun.setup()` で fixture の予約を明示的に認可する。B では `FakeE6World` に境界（`boundary()`・`setup()`）を加え、協調の走行では境界を通す。fake の prober は記録から位相を読む（`events()`）。
- snapshot の構文解析：`MAX_SNAPSHOT_DEPTH = 8`。文字列の中の括弧を無視する線形の走査で、`json.loads` の前に深さを拒否する。`RecursionError` は `P1EvidenceError` に変換する。
- 入力と証拠の対応：授与する入力は `runspec.json` ちょうど一つで、承認された RunSpec そのもの（`runspec_input(spec)`）。replay の観測の (spec_digest, run_id) は授与の値と一致しなければならない。
- 正規の符号化：`CANONICAL_TYPES` で対応する型を宣言した。list/tuple、set/frozenset は JSON の往復のために同値と明示。enum とスカラーの派生型は拒否。dataclass と identity の型名は module で修飾。内部の形は入力から作れない。

## 4. 加えた回帰テスト

| ファイル | 枝 | 件数 | 内容 |
|---|---|---|---|
| `tests/unit/test_d76_a_shared.py` | A（共有、B にも同じもの） | 33 | 認可の不変性・一度だけ・終わり方 4 種・fixture の境界、容量（バイト・数・失敗した観測・seal の未観測・認可の終了＋容量）、時計（遡った開始の受理、遡った記録の拒否、不可能な時刻）、snapshot（深い入れ子、文字列の中の括弧、SQLite の接続が閉じる）、正規の型、authority（署名、承認された RunSpec、他の spec の証拠、内容での束縛、欠落・解放、寿命の上限、使う証拠＝検証した証拠） |
| `tests/unit/test_d76_b_corrections.py` | B | 26 | D75C-01（改名＋保護なし＋遅い終了、名前と位相の 5 種、保護の欠落 2 種、逆転した区間、組み合わせ）、D75C-05（finalization の後の読み取り、finalization の早い開始）、D75C-06（1 ms ごとに進む時計で PASS、進む時計＋遅い読み取りで FAIL）、D75C-03（drive の前の失敗で認可が閉じ、後の予約は境界で拒否、観測は残る）、D75C-04（満杯のストリームで副作用なし、予約して一度だけ観測、境界なしで拒否）、01d（fake の協調の走行の境界、境界なしは BLOCKED）、D75C-02（workdir なしは証拠を返さない、実の replay の証拠が保持され synthetic で止まる、改変・削除・解放で FAIL、途中の失敗で何も残らない）、ResourceWarning（FC-08 の走行で接続が閉じる） |

指示の組み合わせとの対応：認可の終了＋容量（A `test_d76_authorization_termination_plus_capacity`、B D75C-04 の満杯の場合）、lifecycle の位相＋保護＋区間（B `test_d75c_01_phase_plus_protection_plus_interval`）、証拠の寿命＋受入（A・B の D75C-02）、進む時計＋finalization（B `test_d75c_06_advancing_clock_plus_a_late_final_reading`）、例外での完了＋片付け（B `test_d75c_02_exceptional_completion_cleans_up`、D75C-03 の drive の前の失敗）。

### 変えた既存のテストの期待（理由つき）

| ファイル | 変更 | 理由 |
|---|---|---|
| `test_d74_a_shared.py`、`test_d72_a_p1.py`、`test_d68_a_population.py` | P1 の世界を `with` で使い、終わりに閉じる | ResourceWarning の訂正（接続を閉じる） |
| `test_d61/63/65_corrections_b.py` | `harness.probe(x, monitor=harness.monitored(x))` | probe は境界が必須（fixture の認可の一貫性） |
| `test_d72_a_formal.py`、`test_d70_a_independent.py` | 新しい `verify_run` の引数、授与する入力は `runspec_input(spec)`、collector の検査は他の authority の授与で行う | ledger・鍵・collector を呼び出し側から渡せなくした（05a）、授与する入力を承認された RunSpec にした（05b） |
| `test_d74_b_lifecycle_formal.py`（B） | 同上（D73-05 の 4 件） | 同上 |
| `test_d67_b_harness.py`（B、2 件） | probe の前に停止の位相へ進める | fake の世界の境界が、承認された位相（during_stop）を強制するようになった。検査の意図（回数・操作の予算）は同じ |
| `test_d67_b_probes.py`（B、1 件） | 早い probe は「new work was admitted」ではなく、境界での拒否（during_stop）で FAIL | 予期しない受付そのものが起こらなくなった（dispatch の前に拒否）。走行は引き続き FAIL で、slot に結び付く |

テストを削除・skip・無効にしたものはない。閾値・判定の基準は下げていない。

## 5. 実行したコマンドと結果

環境：Python 3.12.3、実効 UID 0、pytest 9.2.0、pydantic 2.14.4、uv 0.11.32。`uv lock --offline --check`：Resolved 23 packages（一致）。依存とロックは変えていない。

マーカーの除外（UID 0 のため常に付ける）：`-m "not privileged and not sandbox and not simulation and not e5 and not e6"`。

| 枝 | コマンド | 結果 |
|---|---|---|
| A | `uv run --offline python -B -m pytest -q -p no:cacheprovider -m "<除外>" tests/unit/test_d6*_*.py tests/unit/test_d7*_*.py tests/unit/test_weekend_*.py tests/unit/test_e6_real_env*.py tests/unit/test_d59*.py -W error::ResourceWarning`（A に存在する 24 ファイル） | **775 passed, 3 deselected** |
| A | 同じ形で `tests/unit/test_d76_a_shared.py` | **33 passed** |
| B | 同じ形（B に存在する 49 ファイル。`test_d76_a_shared.py`・`test_d76_b_corrections.py` を含む） | **1171 passed, 3 deselected** |
| B | `tests/unit/test_d76_b_corrections.py` のみ | **26 passed** |
| A・B | `uv run --offline ruff check .` | All checks passed |
| A・B | `uv run --offline ruff format --check .` | A：344 files already formatted／B：384 files already formatted |
| A・B | `uv run --offline mypy` | A：no issues in 344 source files／B：no issues in 384 source files |
| A・B | `PYTHONPATH=src uv run --offline lint-imports` | A・B とも 10 kept, 0 broken |
| A・B | `uv run --offline python tools/secret_scan.py --mode worktree` | 検出なし |

テストを先に書き、訂正の前に失敗することを確かめた（B：21 failed, 4 errors → 訂正後 26 passed）。

実行していないもの（指示どおり）：リポジトリ全体のテスト、インフラの操作、実の環境での実行、有料 API、CI、holdout、正式の受入。

## 6. SQLite の ResourceWarning の調査

- 診断：Python 3.12 で、閉じられていない SQLite の接続を追う診断用の pytest plugin（scratchpad の `sqltrack.py`、コミットしない）を使った。13 か所から 98 の未閉鎖の接続があり、すべて fixture が開いた P1 の `SqliteJournal`（A の `SyntheticP1.make`、B の FC-08 の世界の `sw.setup`）で、閉じられていなかった。
- 判定：**環境の非互換ではなく、本物の fixture の寿命の欠陥**。Python 3.13 の sqlite3 は未閉鎖の接続に ResourceWarning を出すため表に出た（3.12 は出さない）。
- 訂正：A は `SyntheticP1.close()` と文脈管理を加え、harness の走行の最終の読み取りの後と、テストの fixture で閉じる。B は FC-08 の `finish()` で P1 の journal を閉じる。警告を抑える設定は加えていない。
- 確認：接続を数える回帰（A・B 各 1 件）で、走行の後に開いた接続が 0。**未確認**：このコンテナに Python 3.13 の環境がないため、3.13 での警告の消滅は直接は確かめていない。

## 7. D73-03・04・06 の判断の突き合わせ

| 項目 | Claude B | 開発者（D75-C） | 証拠に基づく結論 |
|---|---|---|---|
| D73-03 | 未解決（HIGH） | ほぼ解決 | **Claude B が正しい**。`r_d73_03.py`（位相の改名で PASS）と `r_final.py`（読み取りの並べ替えで PASS）は起点の B で再現した。開発者の判断は、位相が `case` の既存のテストだけに依っていた。D76 で D75C-01・05 として訂正 |
| D73-04 | 解決（SQL の構造上の安全を確認） | 欠陥（深い入れ子で RecursionError） | **両方とも正しく、別の性質**。SQL の構造の訂正は有効なまま。深い入れ子の制御されない例外は、構文解析の上限の欠陥で、D76 で訂正（上限 8、事前の走査、誤りの変換） |
| D73-06 | 解決（反例は解消） | 欠陥（型の衝突が文書にない） | **反例は解消、ただし型の意味が暗黙だった**。D76 で対応する型を宣言し、衝突は拒否するか、同値を明示した |

## 8. 残る制約

1. 境界は合成で、同じプロセスの中にある。実の起動器・実の境界・別プロセスの collector は実装していない。
2. 保持された証拠の内容の照合と、`_accept` の読み取りの間に TOCTOU の隙がある（fixture は 0o400 と所有者のみのディレクトリで狭めるだけ）。実の authority では、照合した内容そのものを渡す必要がある。
3. 実の launcher はない。合成の由来は、正式の受入に決して届かない（変えていない）。
4. DIAG-01 の再配置の隙（以前からの既知の制約）は、この作業の範囲外で、変わっていない。
5. Python 3.13 での ResourceWarning の消滅は、直接は確かめていない（6章）。
6. `FakeE6World` の境界は、協調の走行（`coordinated_run`）で入れる。`collect_case_execution` だけを直接試すテストは、境界のない世界を使う（収集の単体の検査であり、認可は coordinator と `AllocationProber` が担う）。

## 9. 共有の修正の対応（A ↔ B）

共有の修正は A で先に作り、B に同じ内容を適用した。B の作業ツリーの次の共有ファイルは、A と**バイト単位で同一**（`cmp` で確認）：`tests/support/e6_harness.py`、`e6_observations.py`、`e6_p1_journal.py`、`e6_trust.py`、`tests/unit/test_d76_a_shared.py`、`test_d61/63/65_corrections_b.py`、`test_d68_a_population.py`、`test_d70_a_independent.py`、`test_d72_a_formal.py`、`test_d72_a_p1.py`、`test_d74_a_shared.py`。

B 固有の修正は B だけのファイルに閉じている（A にこれらのモジュールはない）：`e6_coordinator.py`、`e6_fakes.py`、`e6_fc08.py`、`e6_lifecycle.py`、`e6_probes.py`、`e6_replay.py`、`test_d67_b_harness.py`、`test_d67_b_probes.py`、`test_d74_b_lifecycle_formal.py`、`test_d76_b_corrections.py`。

コミットの順序（D76 のローカルのコミットの許可による）：A に共有の 1 コミットと文書の 1 コミット。B には A の共有のコミットを `cherry-pick -x` し、B 固有の 1 コミットと文書の 1 コミット。push・merge はしない。

## 10. コミットの状態と Claude Code B の再審査への準備

- D76 のローカルのコミットの許可（オーナー）により、A に共有の訂正 `fdf1ab4` と文書、B に `cherry-pick -x` の `e3cac3d`・B 固有の `e7351c6`・文書のコミットを作った。最初の試みは権限の判定で拒否されたため、許可を得るまで作業ツリーに残し、パッチを保存していた
- 再審査の準備：6 件と補足の要件に、反例に基づく負の回帰と正の回帰がある。下のコミットの SHA で Claude Code B（D77）の再審査を受けられる。push は別の許可を待つ。**独立の PASS は宣言しない**。
