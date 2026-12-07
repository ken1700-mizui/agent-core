# Q04：C02 の LOW・INFO の所見の一覧と、WP2-08 の対応表（文書だけ）

> 文書の状態：**DRAFT（一覧と案）**。オーナーの受入ではなく、独立の審査でもない。作成：2026-12-07（②、pre-dev）
>
> - 出どころ：C02 の夜間の監査の証拠（agent-core-evidence `claude/agent-core-overnight-audit-2tye3n` `ff5f11b`、`audits/c02-overnight-audit-20261205/C02_agent-core-audit-evidence_20261205.tar.gz` の中の `audit/FINDINGS_INDEX.md` と `audit/reports/`）。監査の対象は凍結の A `099006f`、B `e97726b`、P `20c7028`（`dev/parallel-wp2-15-prototype`、`tests/prototypes/wp2_15`・`wp2_10` の試作）。
> - 照らした STATUS：A `impl/phase-2-evaluation` `c15d399` の `docs/STATUS.md`。B `1c0304a` の `docs/STATUS.md` も見た（1 章）。
> - この文書で変えたもの：この 1 ファイルの追加だけ。A・B・`dev/w-c6-judge` には push していない。
> - ラベル：【確認済み】【提案】【推測】【未確認】は Q03 と同じ。【決定】は設計担当かオーナーの決定。

## 0. 要約

- C02 の LOW と INFORMATIONAL は **69 本**（LOW 56、INFO 13）。A の STATUS に ID が出てくるのは **12 本**（ID のそのままが 8 本：T01-F2、T02-F1、T10-F1、T15-F1、C4-N1、T22-F1、C5-N2、T23-F3。範囲の書き方「T18-F1〜F6」で 4 本：T18-F3〜F6）。**残りの 57 本（LOW 44、INFO 13）を 2 章に並べた**【確認済み】。
- 直す期限の案【提案】：**E-6 の前 4 本**、WP2-12 の前 25 本、Phase 3A の前 15 本、Phase 4 の前 13 本（2.5）。
- E-6 の前とした 4 本：
  - **T11-F3・T11-F4**【決定（設計担当）：D120 で①が直す】：T11-F3 は、コンテナの開始の前の閉じ込めの検査が、読み込み専用のホストの bind（docker.sock）などを見ないこと。T11-F4 は、inbox がないと承認していない入力で走ること。どちらも隔離の箱の境界そのもの。
  - **T17-F5**：E-6 の判定器が、箱の資源の上限（tmpfs・pids）の値に非 ASCII の数字（`'١٦'`）を受け付けて PASS にする。箱の境界の判定を誤って通す。W49 の W-C6 にすでに入っており、`dev/w-c6-judge` の `b8808bc` で直してある（取り込みは D120）。
  - **T17-F6**：判定器の要件の追跡の穴。箱の境界の所見ではないが、W49 の W-C4 にすでに「追跡の穴（T17-F6）の追記」として入っている（文書の追記だけ）。境界の規則だけで決めるなら Phase 4 の前になる。**設計担当の確認が要る**（4 章の 2）。
- 今の A で 57 本を走らせ直してはいない【未確認】。判定は C02 の時点のまま（ほとんどが UNCONFIRMED）。T17-F5 だけは B の D117 の文書で「再現した（凍結と今の木で同じ）」とある【確認済み：文書を読んだ】。
- WP2-08 の対応表（3 章）で**試験が無い**とした項目：BillingScheme（キャッシュ・推論の区分）、照合のうち説明できる差額を許容誤差で分けること、打ち切りの処理（12.2）、0 の扱いのうち比の分母 0 と成功 0 件、費用の状態遷移のうちキャンセルとタイムアウトを名指した二重・漏れの確認、実験の全体の再現性、D.V14（試験用の価格表を本番のモードで使わない）。

## 1. 調べ方

1. `FINDINGS_INDEX.md` の表から、重さが LOW か INFORMATIONAL の行をすべて取った（69 行）。
2. 各 ID を A の `docs/STATUS.md` で探した（ID の文字のそのまま）。ほかに、STATUS の範囲の書き方（`T13-F1〜F4`、`T17-F1〜F3`、`T18-F1〜F6`）を見て、範囲に入る LOW を「ある」に数えた（T18-F3〜F6。STATUS では「D117 の作業 2（C02 の T18-F1〜F6・C5-N1・C5-N2）は B だけ」）。
3. B の STATUS では、ほかに T17-F5 が出てくる（「T17-F5 は判断待ち」）。A の STATUS には無いので一覧に入れた。
4. A の `docs/reviews/` で ID を探すと、T09-F1 が `D113_RETRY_BUDGET_AND_RECORDS.md` 4.2 に「別に追跡している箇所」として出てくる（STATUS には無い）。W49 の計画書には T17-F5（W-C6）と T17-F6（W-C4）が出てくる。
5. 期限の案の決め方【提案】：
   - **E-6 の前**：隔離の箱の境界（閉じ込め、入力の経路、箱の上限の判定）にかかわるもの。それと、W49 の計画で E-6 までの作業にすでに入っているもの（T17-F6。4 章の 2）。
   - **WP2-12 の前**：評価の基盤（WP2-01・05・07・08・11）と、WP2-09〜15 の試作（P）。製品の WP2-12 以後を作る前に直すか、設計に入れるか、捨てるかを決める。
   - **Phase 3A の前**：Phase 1 の Runtime・費用・CLI の回復・P1 の監視など。実 API とつなぐと、結果の不明や費用の保留が本物の費用になるため。
   - **Phase 4 の前**：DS と P2 の頑丈さ（長い運用）、E-6 の部品の偽と実の違い、型のない例外のような閉じた側の振る舞い。T07-F2 の残り（STATUS 146 行、Phase 4 の前）と同じ扱い。
   - E-6 の攻撃者は sandbox の中の作業で、P1 は試される側の Agent Core 自身（STATUS 150 行、D118）。このため、P1 の利用者が前提の所見（例：T11-F2）は E-6 の前にしない。

## 2. 一覧（57 本）

場所：A＝`impl/phase-2-evaluation`、B＝`dev/weekend-e6-development`、P＝`dev/parallel-wp2-15-prototype` の試作。「A＋B」は C02 の対象の `src/` が A と B で同じだったもの。

### 2.1 E-6 の前（4 本）

| ID | 重さ | 場所 | 中身 | 関わる WP | 期限 | 理由 |
|---|---|---|---|---|---|---|
| T11-F3 | LOW | A＋B | 開始の前の閉じ込めの検査が、読み込み専用のホストの bind（docker.sock）、DeviceCgroupRules、DeviceRequests、MaskedPaths、Sysctls、Runtime、VolumesFrom を見ない | WP2-03 | E-6 の前 | 箱の境界そのもの（読み込み専用でも docker.sock が見えれば脱出の道になる）。【決定】D120 で①が直す |
| T11-F4 | LOW | A＋B | inbox が無いと、`prepare` が任意の `workspace_ref` を受け付け、承認した入力なしで走る | WP2-02・S-R04 | E-6 の前 | 箱への入力の境界。【決定】D120 で①が直す |
| T17-F5 | LOW | B（W49 では A＋B の `tests/support`） | tmpfs・pids の判定が、形の不正な値で ValueError、非 ASCII の数字（`'١٦'`）で PASS | E-6 の判定器（W-C6） | E-6 の前 | 箱の資源の上限の判定を誤って PASS にする。W49 の W-C6 に入っている。`dev/w-c6-judge` の `b8808bc`（W59 の追記。`written_mib`・RES-PIDS・PF-01 の 3 か所を ASCII の 0〜9 に限る）で直してあり【確認済み：commit を読んだ】、取り込みは D120。B の D117 の 9 章の「`written_mib` はまだ」は、それより前の `48eb24f` の時点の記述 |
| T17-F6 | LOW | B | 判定の項目（DIAG-01、DQ-8-TMPFS、DQ-8-NOEXEC、IB-01）が要件に対応しない。RES-4・DQ-8 の行にケースが無い | E-6 の判定器（W-C4） | E-6 の前 | 境界の所見ではない（追跡の文書）。W49 の W-C4 にすでに入っているので、その予定に合わせた。4 章の 2 |

### 2.2 WP2-12 の前（25 本）

| ID | 重さ | 場所 | 中身 | 関わる WP | 期限 | 理由 |
|---|---|---|---|---|---|---|
| T04-F3 | LOW | A＋B | `check_chain` が合計を実験の上限と比べず、OVERRUN・UNEXPLAINED を見ない。上限を超えた実験が「完了できる」になる | WP2-08 | WP2-12 の前 | T04-F1・F2（MEDIUM、WP2-12 の前）と同じ直しで扱う |
| T13-F5 | LOW | A＋B | 同じ run_id・journal の参照を、両方の構成を含む複数の試行に記録できる | WP2-01 | WP2-12 の前 | Runner が Results Store に書く前。T13-F3・F4 と一緒に |
| T13-F6 | LOW | A＋B | 登録の設定を検査しない（alpha ≥ 0.5、負の幅、維持する指標が空） | WP2-07・WP2-01 | WP2-12 の前 | C3-N1（MEDIUM）と同じ直し |
| T13-F7 | LOW | A＋B | 17〜29 クラスタの符号の反転が、事前登録の 9999 ではなく plan.iterations（2000）を使う | WP2-07 | WP2-12 の前 | `decide()` を使う前。17〜29 クラスタのシミュレーション（未検証の事項、D20）と一緒に |
| T12-F2 | LOW | A＋B | 始めの変更・リポジトリのファイル・版が変わっても `task_ref` が変わらない。ExperimentSpec が始めの状態を固定しない | WP2-11 | WP2-12 の前 | 固定の承認の前に直す（Q03 の WP2-11 の基準 3） |
| T12-F3 | LOW | A＋B | `TaskCatalog.load` の版の引数を検査せず、`'../..'` や絶対パスで `root/dev/` の外を読む | WP2-11 | WP2-12 の前 | ホストの側の読み込み（箱の外）。Runner が版を受け取る前に |
| T12-F4 | LOW | A＋B | 重複した task_key を受け付ける。型のない例外。壊れた `tasks.json` の中身が例外に出る | WP2-11 | WP2-12 の前 | 固定の前 |
| T12-F5 | INFO | A＋B | 0.2.0 を求めたときに 0.1.0 の `frozen.json` が FROZEN として読まれる | WP2-11 | WP2-12 の前 | 固定の前 |
| T25-F4 | LOW | A＋B（試験） | catalog の試験 3 件が T12-F1 の振る舞いを前提にしており、直すと落ちる | WP2-11 | WP2-12 の前 | T12-F1（MEDIUM、固定の前）と一緒に書き直す |
| T14-F3 | LOW | A＋B | CRLF の承認した規則が、黙って I2 から D2 に下がる（承認の digest は生の文、engine は LF に直した文で照らす） | WP2-05 | WP2-12 の前 | 圧縮・Context v1 を Agent のループに入れる前（Q03） |
| T14-F4 | LOW | A＋B | `*` を含む規則のパスで型のない検証のエラー、大小文字だけ違うパスが同じ id で衝突 | WP2-05 | WP2-12 の前 | 同上 |
| T14-F5 | LOW | A＋B | 切り詰めで文が長くなる（100→266、負の省略の数）。`[` で始まる tool の結果が消されない | WP2-05 | WP2-12 の前 | 同上 |
| T14-F6 | LOW | A＋B | compaction の hash が出どころ・優先度・種類を見ない。同点の順が入力の順に依る | WP2-05 | WP2-12 の前 | 同上（Q03 の WP2-05 の基準 3） |
| T14-F7 | INFO | A＋B | 要約の命令の除去を抜けられる（要約は D4 のまま）。B1 5.2 の矛盾の確認が無い。C2 のラベルが無い | WP2-05 | WP2-12 の前 | 同上 |
| T25-F5..F9 | LOW | A＋B／B（試験） | 試験の穴（まとめ）：trace の解析の時刻と CPU の一覧、統計の E2・E3 と L＝0、Results の分析と判断の追記、Context の derived_from・MUST の組・余裕、catalog の境界 | WP2-05・07・01・11、E-6 の部品 | WP2-12 の前 | ほとんどが WP2-12 の前の所見（T13・T14・T12）の試験。trace の解析の部分は E-6 の部品だが、境界の判定そのものではない【推測】 |
| T19-F2 | LOW | P | 観測の順を確かめず、逆順の観測が verified として出る | WP2-15（試作） | WP2-12 の前 | 製品の WP2-12〜15 を作る前に、試作の扱い（直す・設計に入れる・捨てる）を決める |
| T19-F3 | LOW | P | `lifecycle_xtu.settled_xtu` が W26 で拒否したケースの XTU を落とす（300 と 200）。文書は「そのまま写す」 | WP2-15（試作） | WP2-12 の前 | 同上 |
| T19-F4 | LOW | P | W39 の受け付けが凍結の入力の dataclass の派生を受け付け、読むと呼び出し側のコードが走る | WP2-15（試作） | WP2-12 の前 | 同上 |
| T20-F3 | LOW | P（W27） | 登録した構成の `safety_declarations` が登録の後も変えられ、digest が変わらない | WP2-13（試作） | WP2-12 の前 | 同上（製品の ConfigSpec は凍結） |
| T20-F4 | LOW | P（W26） | `BenchmarkSuite.suite_digest` を計算し直さない。外したケースが古い digest のまま評価される | WP2-12（試作） | WP2-12 の前 | 同上 |
| T20-F5 | LOW | P（W26） | `ScoringPolicy.outcome_points` が検証の後も変えられる。[0,1] の外の点を受け付ける | WP2-12（試作） | WP2-12 の前 | 同上 |
| T20-F6 | INFO | P（W28） | 両側に同じ runtime の宣言を求めない | WP2-14（試作） | WP2-12 の前 | 同上 |
| T20-F7 | INFO | P（W28） | Fake の MemoryPort の scope の hash に鍵が無く、context のラベルから scope を偽れる | WP2-14（試作） | WP2-12 の前 | 同上 |
| T21-F3 | LOW | P（W25） | 計画の digest と空でない基準を確かめ直さない。基準を消した計画が空の証拠で完了する | WP2-10（試作） | WP2-12 の前 | WP2-10 は WP2-12 の前（計画 2.5 の Batch 3） |
| T21-F4 | LOW | P（W24） | 可用の報告が無い時だけ閉じる。未知の値や文字の `"UNAVAILABLE"` を可用に数える | WP2-09（試作） | WP2-12 の前 | WP2-09 は SG-1 の後、WP2-12 の前 |

- T25-F5..F9 は C02 の索引で 1 行（まとめた試験の穴）なので 1 本に数えた。

### 2.3 Phase 3A の前（15 本）

| ID | 重さ | 場所 | 中身 | 関わる WP | 期限 | 理由 |
|---|---|---|---|---|---|---|
| T02-F2 | LOW | A＋B | `create_synthetic_workspace` が作る前に確かめない。manifest の無い途中の木が残る。1 MiB を超える manifest は作られてから常に拒否 | Phase 1 WP-08 | Phase 3A の前 | ホストの側の作業ツリーの作成。実 API の前に |
| T05-F01 | LOW | A＋B | P1 の監視の鮮度と CANCELLING・RECOVERING の期限が壁時計に依り、時計を戻すと止まる | WP2-04（P1 の監視） | Phase 3A の前 | 箱を止めるのは P2 と DS（boot の時計、S-R02）で、P1 の監視は補助【推測：S-R02 が P1 の監視の側に効くかは確かめていない】 |
| T06-F1 | LOW | A＋B | Agent のループが ModelNotSentError だけを未送信とみなし、ほかの 4 つの未送信の型を OUTCOME_UNKNOWN にする（安全な向き。WP-05・06 と WP-15 の仕様の食い違い） | Phase 1 WP-05・06・15 | Phase 3A の前 | 実 API では保留が本物の費用になる。仕様の食い違いを先に決める |
| T10-F2 | INFO | A＋B | 照合に違う型の証拠を渡すと AttributeError（閉じた側） | Phase 1 WP-09・12 | Phase 3A の前 | 照合の型のある失敗。実の費用の照合の前に |
| T11-F2 | LOW | A＋B | inbox の束のパスに FIFO を置くと、P2 が lock を持ったまま `open()` で止まり、期限の tick も止まる | WP2-02・S-R04 | Phase 3A の前 | 前提は inbox に書ける者（P1 の利用者）。E-6 の攻撃者（sandbox の中の作業）は置けない。Agent が選んだ入力を P2 に渡す前に直す |
| T16-F3 | LOW | A（C6-A の試作） | 解放の commit の直後の中断で、所有者が DISPOSED でなく DISPOSING のまま記録されない（D99 7 章の表と食い違う） | C6（`tests/prototypes/c6_foundation/`） | Phase 3A の前 | 試作の守るクラスは変えない。C6-B 以後の製品の設計で扱う。C4-N2 として C02 で確認済み |
| T16-F4 | INFO | A（C6-A の試作） | `with self._lock` の出口への行単位の注入で lock が漏れる（実の信号では届かない） | C6 | Phase 3A の前 | 同上 |
| T16-F5 | INFO | A（C6-A の試作） | 公開の `__reduce__` による複製が一回だけの処分の門を共有する（D99 9 章で範囲の外。締め出しが文書に無い） | C6 | Phase 3A の前 | 同上 |
| T21-F5 | LOW | P（phase3a_p0） | P0-03 の中止が APPROVED と書かれているが、規則は提案 W22 5.3 から。結果は未決の幅に依る | Phase 3A の準備 | Phase 3A の前 | Phase 3A の準備の文書の承認の状態の訂正 |
| T22-F2 | LOW | A＋B | 結果不明の止まった Run の `recover` が冪等でない。declare-unresolved の後、Run が FAILED で Step が IN_PROGRESS のまま | Phase 1 WP-12・10 | Phase 3A の前 | 結果不明の回復。実 API では本物になる |
| T22-F3 | LOW | A＋B | COMPLETED の Attempt で予約が UNKNOWN のものを CLI から確定できない。回復の画面が開いた費用を隠す（Phase 1 の Fake では届かない） | Phase 1 WP-12・10 | Phase 3A の前 | 同上 |
| T23-F2 | LOW | A＋B | 65536 バイトの上限の中の UTF-8 のファイルの `read_file` が、JSON の escape で 70000 バイトを超えて失敗し、receipt を使う | Phase 1 WP-08 | Phase 3A の前 | T02-F1（STATUS にある）の読みの側の兄弟 |
| T23-F4 | LOW | A＋B | Context の予算（UTF-8 のバイト／3）と ModelContent の 1,048,576 文字の上限が食い違い、200k の窓で MODEL_CALL の後に検証のエラー（CLI の 30k の窓では潜在） | WP2-05・Phase 1 WP-14 | Phase 3A の前 | 実のモデルの大きな窓で表に出る |
| T24-F8 | LOW | A＋B（試験） | 試験の穴：複数の Run をまたぐ Task の壁時計 | Phase 1 | Phase 3A の前 | 実 API の前に試験を足す |
| T24-F9 | LOW | A＋B（試験） | 試験の穴（まとめ）：古い所有者の報告、期限と TTL の境、stop_seq を無視する再開、journal の小さな検査 | Phase 1 | Phase 3A の前 | 同上 |

### 2.4 Phase 4 の前（13 本）

| ID | 重さ | 場所 | 中身 | 関わる WP | 期限 | 理由 |
|---|---|---|---|---|---|---|
| T05-F02 | INFO | A＋B | 取り消していない Run の RECONCILIATION_REQUIRED→CANCELLED が、型のある遷移のエラーでなく pydantic の ValidationError | Phase 1 WP-05 | Phase 4 の前 | 閉じた側。型を合わせるだけ |
| T07-F3 | LOW | A＋B | 「読むだけ」の遷移の確認が、MAC は正しいが再生できない記録で `cgroup.kill` を書く | S-R01（DS）・WP2-04 | Phase 4 の前 | 止める向きの副作用。T07-F2 の残りと同じく長い運用の前 |
| T07-F4 | LOW | A＋B | FAIL_SAFE で一覧の途中に cgroup が消えると、その周期の kill がすべて取り消される | S-R01（DS）・WP2-04 | Phase 4 の前 | FAIL_SAFE の時だけ、1 周期の遅れ。sandbox の中の作業からは FAIL_SAFE を起こせない【推測】 |
| T09-F1 | LOW | A＋B | DS の記録の形の不正な行（`event` の欠け、非 ASCII の mac）で KeyError・TypeError、FAIL_SAFE でなく serve が落ちる | S-R01（DS） | Phase 4 の前 | 記録を書けるのは DS の利用者。A の D113 の文書 4.2 で「別に追跡」とあるが STATUS に行が無い |
| T09-F2 | LOW | A＋B | DiagnosticWriter が head と最後の行の食い違うファイルを続け、head を書き直す（尾の切り詰めが見えなくなる） | S-R01（DS） | Phase 4 の前 | 記録の破損の扱い。期限の強制そのものではない |
| T09-F3 | LOW | A＋B | Record.open が検査していない整形し直した最後の行の hash に head を進める | S-R01（DS） | Phase 4 の前 | 同上 |
| T09-F4 | INFO | A＋B | 記録の検証がバイトでなく内容で照らす（UTF-16、CRLF、鍵の並べ替え・重複が通る） | S-R01（DS） | Phase 4 の前 | 同上 |
| T15-F2 | LOW | A＋B | CLI：UTF-8 でない標準入力の 1 バイトで shell が INTERNAL_ERROR で終わる | Phase 1 WP-10 | Phase 4 の前 | 使い勝手。閉じた側 |
| T15-F3 | LOW | A＋B | CLI：拒否された init が空の 0700 のディレクトリを残し、やり直すと HOME_EXISTS | Phase 1 WP-10 | Phase 4 の前 | 同上 |
| T15-F4 | INFO | A＋B | CLI の注記：status・recovery が lock の pid の行を書き直し WAL・SHM を作る、journal のファイルが umask に従う、`--help` に `\x0a`、WP-11 の logger が未使用 | Phase 1 WP-10・11 | Phase 4 の前 | 同上 |
| T17-F7 | INFO | B | 試験で「権威が保持した」とする export の digest が export 自身の digest（真正性が書き手のバイトに依る） | E-6 の部品 | Phase 4 の前 | 境界の所見ではない。ただし E-6 の証拠の真正性にかかわるので、W-C3（DR-1）・W-C9 の審査で見ることを勧める【提案】 |
| T18-F7 | INFO | B | 偽と実の 7 つの違い（偽の後始末が何もせず True、fork・attach・rmdir の trace が無い、時計の領域など） | E-6 の部品 | Phase 4 の前 | 偽の上の試験の限界の記録。E-6 の後に B を A に merge する時に、偽の試験の扱いを決める |
| T26-N1 | INFO | A＋B | 承認の画面が書き込みの中身でなく digest と大きさだけを見せる（WP-10 の設計として文書化） | Phase 1 WP-10 | Phase 4 の前 | 設計の注記。オーナーの承認の画面を見直す時に |

### 2.5 数

| 期限 | 本数 | うち LOW | うち INFO |
|---|---|---|---|
| E-6 の前 | 4 | 4 | 0 |
| WP2-12 の前 | 25 | 21 | 4 |
| Phase 3A の前 | 15 | 12 | 3 |
| Phase 4 の前 | 13 | 7 | 6 |
| 計 | **57** | **44** | **13** |

## 3. WP2-08 の対応表：D 16.1 の費用の項目と D.V14

- 調べ方：A `c15d399` の `tests/unit` の試験の名を、各項目の言葉（billing、reconcile、explained、censor、zero、stream、timeout、cancel、non_monetary、round、integer、concurrent ほか）で探し、当たった試験の中身を必要なだけ読んだ。**名で探したので、別の名の試験が受け持つ場合を見落としうる**【未確認】。
- 「試験が無い」は、この探し方で見つからなかったという意味。
- 試験の結果：下の試験はすべて今の A の既定の集合に入り、両 UID で成功した（Q03）【確認済み】。

| D 16.1 の項目（合格の目安） | 確かめている試験 | 判定 |
|---|---|---|
| 事前登録の固定（変えた実行の拒否 100%） | `test_wp2_01_results_store`：`test_a_changed_spec_is_refused_after_freezing`、`test_records_need_a_frozen_spec_and_its_rules` | 試験がある（WP2-01 の範囲） |
| 予約の階層（同時・障害でも、どの階層も上限の超過 0） | `test_budget_ledger`：`test_activation_reserves_in_every_scope`、`test_every_level_is_checked_in_the_same_transaction`、`test_experiment_scope_is_checked_when_present`、`test_concurrent_activations_on_separate_connections_serialize`、`test_overrun_is_recorded_in_full_and_stops_new_reservations`。`test_wp2_08_experiment_budget`：`test_the_experiment_cap_is_enforced_by_the_ledger`、`test_the_trial_cap_is_enforced_by_the_ledger`、`test_switching_homes_never_raises_the_experiment_cap` | 試験はあるが、**反例を今の A で再現**（T03-F1、T04-F1・F2、T08-F2。Q03） |
| 費用の台帳の状態遷移（10.2）：タイムアウト、キャンセル、障害、ストリーミングの途中の切断、使用量の報告の重複で、二重の計上も漏れも 0 | 重複：`test_duplicate_usage_reports_are_refused`、`test_reconciling_again_never_counts_the_cost_twice`（`test_qr01_reconcile`）、`test_no_double_release_and_no_double_count`（`test_wp12_recovery`）。障害：`test_unknown_outcome_holds_until_reconciled`、`test_restart_keeps_holds_and_recovers_in_flight_as_unknown`、`test_a_crash_inside_the_reconciliation_leaves_no_half_state`。ストリーミング：`test_stream_interruption_reports_partial_usage`（`test_fake_provider`）と `test_unknown_or_partial_usage_keeps_the_hold` | 一部に試験がある。**キャンセルとタイムアウトの場合の二重・漏れを名指して確かめる試験は無い**（`test_cancelling_a_run_stops_it`・`test_timeout_is_decided_from_synthetic_elapsed_time` は停止と判定だけ） |
| BillingScheme（入力・キャッシュ・推論・出力を二重に数えた件数 0） | `test_the_cost_comes_from_the_synthetic_billing`（`test_wp09_execution`）、`test_r02_the_cost_comes_from_the_trusted_billing`（`test_wp12_fixes`）は合成の請求から費用を取るだけ | **試験が無い**。合成の価格表（`types/cost.py` の `PriceItem`）は入力と出力の 2 区分だけで、キャッシュ・推論の区分を持つ BillingScheme の型が無い |
| 金額の計算（整数と丸めが規則どおり 100%） | `test_model_estimate_rounds_up_with_integers_only`（`test_cost_rules`）、`test_invalid_budget_amounts_are_rejected`（`test_types_records`）、`test_overflowing_totals_are_refused_and_nothing_is_stored`（`test_budget_ledger`） | 試験がある |
| 金銭以外の上限（各上限と合計の上限で止まる 100%） | `test_counters_stop_new_reservations`、`test_retries_are_counted_per_run`、`test_elapsed_time_limit`（`test_budget_ledger`）、`test_task_non_monetary_caps_bound_the_ledger`（`test_wp09_binding`）、`test_the_experiment_work_cap_is_a_non_monetary_limit`・`test_closing_refuses_new_trials_even_at_zero_cost`（`test_wp2_08_experiment_budget`） | 試験がある |
| 照合（説明できる差額と説明のつかない差額を正しく分ける 100%） | `test_unexplained_differences_block_new_spending`（説明のつかない差額で新しい支出が止まる）、`test_a_report_below_the_known_lower_bound_is_refused`（`test_qr01_reconcile`） | 一部。**説明できる差額を許容誤差（D 12.4、PROVISIONAL）で分ける試験は無い** |
| 打ち切りの処理（12.2：打ち切りを扱う推定が正しい） | — | **試験が無い**（打ち切りの推定の実装も見当たらない。D 17 章では Phase 1〜2 の必須） |
| 0 の扱い（12.3：未定義になるべき場合に未定義 100%） | 対数で 0 の試行を外して数える：`test_zero_costs_are_left_out_of_the_log_ratio_and_counted`（`test_wp2_07_fix`）。不明は 0 でない：`test_unknown_cost_is_never_a_known_zero`（`test_cost_rules`）、`test_unknown_cost_is_not_zero`（`test_wp2_01_evaluation_types`） | 一部。**比の分母が 0 の時と成功が 0 件の時に未定義にする試験は無い** |
| 再現性（同じ仕様と種で、ScriptedProvider の結果が完全に一致） | `test_same_script_and_inputs_give_identical_results`（`test_fake_provider`）、`test_results_are_reproducible_from_the_seed`（`test_wp2_07_statistics`） | 部品だけ。**実験の全体（Runner）の再現性の試験は無い**（Runner は WP2-12） |
| D.V14・D 16.2：試験用の価格表を本番のモードで読み込もうとすると拒否 100% | — | **試験が無い**。本番のモードがまだ無い（価格は合成の XTU だけ。`types/cost.py` の `PriceItem` の docstring「Synthetic test prices only」） |

【提案】WP2-08 の記録（`WP2-08_COST_ENGINE.md` 4 章）にこの対応を足すのは①の作業。「試験が無い」の項目は、WP2-12 の前（Runner と照合）か Phase 3A の前（BillingScheme・D.V14、実の価格表は 3A）に足す。打ち切り（12.2）は D 17 章で Phase 1〜2 の必須なので、Phase 2 の完了（WP2-15）までに要る。

## 4. 設計担当とオーナーに確かめたい点

1. **T17-F5 の場所**：C02 の索引は「B」、W49 6.3 は「A＋B の `tests/support`」。直しは `dev/w-c6-judge` の draft にあり、取り込みは D120（①）。一覧では E-6 の前とした。
2. **T17-F6 を E-6 の前に置くか**：境界の規則だけなら Phase 4 の前だが、W49 の W-C4 に「追跡の穴（T17-F6）の追記」が入っている。W-C4 のまま E-6 の前とするか、W-C4 から外して Phase 4 の前とするか。【提案】W-C4 のまま（文書の追記だけで軽い）。
3. **T17-F7（export の digest の真正性）**：一覧では Phase 4 の前としたが、E-6 の証拠の真正性にかかわる。W-C3（DR-1）か W-C9 の審査の範囲に入っているかを確かめたい。
4. **STATUS への反映**：この 57 本を STATUS の追跡の行に足すか（①の作業）。【提案】期限ごとに 1 行ずつ（4 行）、この文書を指す。
5. **打ち切りの処理（12.2）**：実装も試験も見当たらない。D 17 章で Phase 1〜2 の必須なので、どの WP で作るかを決めたい（WP2-07 か WP2-12）。
