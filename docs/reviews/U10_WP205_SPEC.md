# U10 WP2-05 の仕様の実装（U09 の決定：T14-F3・T14-F6・T14-F7）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。
> - 枝：`dev/post-sg1`。凍結の木は U09 の後の `8c66686`。
> - 決定：設計担当の U09 への決定（原文は証拠の `U10_INSTRUCTION.md`）。U09 の推奨をすべて採った。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】【決定】は U07 と同じ。

## 1. 要約

| 所見 | 直したこと | 記録の形式 |
|---|---|---|
| T14-F3 | 承認した規則の digest を、改行を LF にそろえた文で取る。そろえる関数は engine の `normal_text` 1 つで、承認の側（`context_assembly`）と照合の側（engine）が同じものを使う | 変えていない（`ApprovedRule.digest` の型と意味は同じ。計算の入力だけ） |
| T14-F6 | 圧縮の hash を v2 にした。残った項目の全体（正準の JSON：出どころ、優先度、種類、seq、組、文）と、方針と記録を縛る。選択の同点は `item_id` で決める。`CompactionResult.hash_version` が規則の版を名指す。`check_compaction_hash` は v1 と v2 の両方を、それぞれの規則で確かめる | **版を上げた**（v1 → v2）。v1 の値は v1 の規則で確かめ続けられる（試験で示した）。圧縮の hash は保存されていない（U07 の 5.2） |
| T14-F7 7a | 要約の命令の口調の検査を、正規化（NFKC、書式と制御の字の除去、空白の詰め、`:` の前の空白の除去、小文字）の後の文で行う。印の一覧を足した（`ignore all`・`disregard`・`you are now` など）。この検査は補助だと文書に書いた（権限の守りは D4 に置くこと） | 変えていない |
| T14-F7 7b (i) | 開いた誤り（`OPEN_ERROR` の ProtectedFact）がある間、目的・決定・変更したファイル・次の作業の主張が成功を述べれば拒む（未解決の項目は名指してよい） | 変えていない |
| T14-F7 7b (iii) | Journal に判断（`KEY_DECISION` の ProtectedFact）がある時、要約の判断は、そのどれかと正規化した文で一致しなければ拒む。記録された判断が無ければ、比べるものが無いので通す | 変えていない |
| T14-F7 7b (ii)・7c | Phase 3A の前の条件として `WP2-05_CONTEXT_V1.md` に書いた【決定】 | — |
| UNEXPLAINED の再開 | 決定どおり、U02 のまま（上限を超えない範囲では、オーナーの再開で解ける）。U08 の文書と WP2-08 3.1 に文を足した | — |

- code の commit：`9e1a032`。
- 試験：`tests/unit/test_u10_wp205_spec.py` 43 件。既存の試験は変えていない。
- 変異：16 件、両 UID で KILLED 16。
- 回帰：両 UID で 6610 passed（U08 の後の 6567 に、43 件を足した数）。

## 2. 再現・赤・試験【実験】

### 2.1 C02 の script（直した木、両 UID）

| script | 凍結の木（U08 の木と同じ） | 直した木 |
|---|---|---|
| `T14/repro_rules.py` R1 | CRLF の承認した規則は `tier=D2 section=RETRIEVED` | CRLF も `tier=I2 section=PROJECT` |
| `T14/repro_compaction.py` C4 | 項目の書き換えの後も `compaction_hash` が同じ（True） | 違う（False） |
| `T14/repro_compaction.py` C5 | 入力の順で `doc.x` と `doc.y` が入れ替わり、hash も違う | どちらの順でも `doc.x`、hash も同じ（True） |
| `T14/repro_isolation.py` H10 | 2 つの命令の文が受け入れられる | 受け入れは 0（`accepted=[]`） |

### 2.2 凍結の木での新しい試験

`8c66686` の clone で走らせた。両 UID とも 33 failed、10 passed で、結果は同じ。

緑の 10 件は、前からの振る舞いを確かめるもの：

- LF の規則が I2 になる。
- 承認と違う文は D2 になる。
- 前から一覧にあった命令の文 2 つ。
- 普通の要約が通る。
- 未解決の項目の名指し。
- 開いた誤りが無い時の成功。
- 記録された判断の述べ方 2 件。
- 判断が記録されていない時。

### 2.3 試験の中身

- **T14-F3**：
  - CRLF・CR・LF の同じ規則が、どれも I2 になる。
  - 承認と違う文は D2 になる。
  - 正規化の関数が 1 つ（`context_assembly.normal_text is engine.normal_text`）。
- **T14-F6**：
  - `compact` は v2 で hash し、`check_compaction_hash` が通る。
  - v1 の値（凍結の木の式を試験の中で書き下したもの）は、`compaction_hash(version="v1")` と一致する。v1 として確かめると通り、v2 や未知の版としては通らない。
  - v2 の式を書き下した値と一致する。記録を足すと v1・v2 とも値が変わる。
  - v2 は次のどれか 1 つが変わっても値が変わる：出どころ（channel・provenance_class・source_ref・derived_from）、優先度、種類、seq。v1 はこれらで変わらない。
  - 同点の 2 文書（C02 の C5）は、入力の順によらず `doc.x` が残る。hash も同じ。
- **T14-F7 7a**：C02 の H10 の 4 つの文と、次の変種を拒む。普通の要約は通る。
  - 全角
  - soft hyphen を挟んだもの
  - word joiner を挟んだもの
  - `you are now`
- **T14-F7 7b**：
  - 開いた誤りがある時、成功を述べる 3 つの文 × 4 つの区画を拒む。
  - 未解決の項目で誤りを名指すのは通る。開いた誤りが無い時と、解決済みの誤りだけの時の成功の文も通る。
  - 記録された判断と一致する判断は通る（大文字小文字と空白の違いを含む）。違う判断と、置き換えられた（SUPERSEDED）判断は拒む。判断が記録されていない時は通る。

## 3. 変異の試験【実験】

`mut/muts_u10.py` の 16 件を、両 UID で走らせた（`nohup`）。仕様の 16 件に対し、各 UID で KILLED 16 だった。

| 名 | 弱め方 | 名 | 弱め方 |
|---|---|---|---|
| L1 | 承認の digest を生の文で取る | L9 | 書式の字を残す |
| L2 | v2 が ID と文だけを縛る | L10 | 生の小文字の文で照らす |
| L3 | v2 を v1 の領域の文字で作る | L11 | 開いた誤りがあっても成功を許す |
| L4 | 読み手がどの版も v2 として確かめる | L12 | 未解決の項目も成功の検査にかける |
| L5 | 読み手が未知の版を通す | L13 | 判断を記録と比べない |
| L6 | 同点を入力の順のままにする | L14 | 判断が記録されていなくても求める |
| L7 | 記録を hash から外す | L15 | 解決済みの誤りでも成功を拒む |
| L8 | NFKC をしない | L16 | 置き換えられた判断も数える |

途中の確かめ（UID 0 の probe）では、L3・L7・L16 が生き残った。L12 は当てる場所の書き方が違っていた。そこで次の手当てをして、全部を殺した。

- v2 の式を書き下す試験を足した。
- 記録の有無で値が変わる試験を足した。
- 置き換えられた判断の場面を直した。
- L12 の当てる場所の書き方を直した。

最終の回は上の通り。

## 4. 回帰と静的な検査【実験】

- 木：`9e1a032` の git clone を 2 つ使った。変異の後に、同じ `nohup setsid` の script（`scripts/u10_long.sh`）で回帰を走らせた。
- 結果：
  - UID 0：6610 passed、141 deselected（489.43 s）、rc 0。
  - UID 1000：6610 passed、141 deselected（483.71 s）、rc 0。
  - JUnit は両 UID とも tests 6610、failures 0、errors 0。`test_u10_wp205_spec` は 43 件。
  - `SigIgn` は `0000000001001001`。
- 静的な検査（`9e1a032` の clone）：
  - ruff format --check（420 files already formatted）
  - ruff check
  - mypy（420 source files）
  - `PYTHONPATH=src lint-imports`（10 kept）
  - `secret_scan` の worktree・index・commit
  - すべて rc 0。
- 守るもの【確認済み】：
  - 守るクラスは 11 SAME。
  - c6_foundation と、tests/support の e6 の 7 file は、`git diff c15d399` で差分なし。

## 5. 範囲と残り

- 7b (ii)（変更したファイルと Journal の照合）と 7c（C2 のラベル）は、Phase 3A の前の条件【決定】。
- 7b (i) は決まった語の照合なので、害の無い文を拒むことがある（閉じた側。B1-R08 の「構造の食い違いしか規則では見つけられない」の範囲）。
- 7b (iii) の照合は、正規化した文の一致だけ。言い換えた同じ判断は拒まれる（閉じた側）。
- `compaction_policy@version` を manifest に入れる案（U09 の 2.3 の案 3）は、WP2-12 で決める。

## 6. 外部の契約

- 記録の形式：
  - 圧縮の hash の版を v2 に上げた。v1 の値の意味は変えていない。v1 の規則で確かめ続けられる。
  - 圧縮の hash は Journal にも Results Store にも保存されていない（移行の作業は無い）。
  - ほかは変えていない。
- 内部の API に足したもの：
  - `compaction.compaction_hash`・`check_compaction_hash`・`HASH_VERSIONS`。
  - `CompactionResult.hash_version`。
  - `engine.normal_text`（前の `_normal_text` を公開にした）。

## 7. 判断を仰ぐ点

1. 7b (iii) を「記録された判断がある時だけ比べる」とした。記録された判断が無い時に、要約の判断をすべて拒む厳しい形にするか。
