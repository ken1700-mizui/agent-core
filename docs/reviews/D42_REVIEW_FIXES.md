# D42独立再審査の指摘対応

> 状態：DRAFT（再レビュー待ち）。2026-11-30（Asia/Tokyo）。
> 今回のオーナー指示による限定修正。製品コードの変更はPlannerだけ。

## 開始状態

対象ブランチ `impl/phase-2-evaluation` を新しい作業ディレクトリに取得した。開始HEADと取得したリモートHEADはともに `381c78105490a3ff6049f94fcfbb6413159b97e0`。ahead/behindは0/0、未コミット変更なし。
既存のPhase 1、D30、D39、D42の審査用ディレクトリは変更していない。E-5の試験対象は `893f4e64195df7d731fd60db331ed09986e9f721` であり、今回の修正をその成功結果に含めない。

## D42-IR01：実行での再現と修正

`write -> verify` の計画に次のProgressを渡した。

```python
done_keys = frozenset({"write", "verify"})
order = ("write", "verify")
failures = (("write", 2),)
failed_keys = frozenset()
```

修正前の実行結果：`check_against()`は正常終了、`status(..., revisions_left=0)`は`DONE`。静的な予測だけでなく実行で再現した。
先に回帰試験6件を追加し、修正前は2失敗・4成功だった。失敗は未解消キーの欠落（通常の失敗履歴、同じ位置の重複失敗履歴）を拒否できない2件。

修正：各失敗 `(key, at)` に対して `order[at:]` に同じkeyの完了がなければ未解消とし、そのキー集合と `failed_keys` の完全一致を要求する。既存の「解消済みなのに失敗集合に残る」検査も保持した。
`at`は失敗前の完了数。同じ位置で複数回失敗した場合、各失敗記録は削除せず、後の同じ工程の完了で解消する。履歴形式や正規APIは変えていない。

修正後の指定Progress：`check_against()`と`status()`の両方が `PlanRejectedError: unresolved failures disagree with failed_keys` で拒否。
正規APIで失敗→再完了だけなら旧検証は無効でRUNNING、下流の再検証後にDONEとなることを確認した。

## D42-IR02：報告の訂正

`E5_RUN_46296763971.md` の5.2・5.4およびSTATUSを訂正した。
- 当時の報告は、停止要求の書込み成功とKILLEDの記録を示す。
- `confirmed_by`なしのKILLEDはEMPTYの読取りとABSENT後の `_ended(...)` 成立の両方で作られるため、どの経路で停止を確認したかは特定できない。
- namespace init終了の推論を使わなかったとは断定しない。
- 今回は元ZIPを取得できていないため、追加の識別証拠があるともないとも独立に断定しない。元報告の観測値を今回の測定値とは扱わない。

今後の根拠・対象・観測時刻・inode・関連連番を結び付ける短い記録案を同報告16章に追記した。Supervisor製品コード、当時の成果物、過去の試験結果は変更していない。

## 元ZIPの引き渡し状況

このCodex環境の `/workspace`・`/tmp` で元ZIPを探したが、当時Claude Codeが保存したと報告する実体は見つからなかった。`/tmp/d42-evidence` の同名ファイルは前回の取得失敗でできた空ファイルであり、元ZIPではない。保持し、再圧縮していない。

|対象|Run / Artifact|手元の実体|今回の取得結果|
|---|---|---|---|
|D42|46296763971 / 15323849764|元ZIPなし。失敗時の空ファイル0バイト|GitHub API `/actions/artifacts/15323849764/zip` がForbidden|
|D38|46278579653 / 15316418985|元ZIPなし。失敗時の空ファイル0バイト|GitHub API `/actions/artifacts/15316418985/zip` がForbidden|

空ファイルの実測SHA-256は両方 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。以下の期待値と一致せず、ダウンロード可能な元ZIPとして渡さない。

- D42期待値：`8bc7668c71056e8dc39bd678d42bbf8d88d5f190abb4f147d40b02370f2df4a6`
- D38期待値：`699d9a53cc6cd01c11ef91ead4a244d9b128e6718569dd580f0bf667545c75a4`

受け渡しに必要なもの：元ZIPを保管した開発環境からそのままダウンロードするか、オーナーがGitHubの各run画面のArtifactsから `e5-results` を取得し、元ZIPをチャットに添付する。再圧縮しない。展開して保存する `gh run download` は元ZIPのdigest照合の代用にしない。この環境からの取得は成功していない。

## ローカル検査

既存のPython 3.12.14と依存環境を使用。新規依存の取得なし。
- Planner関連4ファイル：35成功、失敗・error・skip 0（新規6件を含む）。
- 新規6件は、未解消失敗の欠落2件、解消済み失敗の残存1件、正規APIの再完了と再検証2件、再完了より後の新しい失敗1件。
- Secret scan（worktreeおよびcommit前のindex）：成功。
- `uv lock --check --offline`、`uv sync --locked --offline --check`：成功、依存変更なし。
- ruff check、ruff format check（305ファイル）、mypy（305ファイル）：成功。
- import-linter：10契約維持、違反0。
- `git diff --check`：成功。
- 全pytest、特権、Sandbox、simulation、E-5は今回は再実行していない。

## Gitと再レビュー

`.github/workflows/ci.yml` はworkflow_dispatchのみで、push起動は定義されていない。今回はローカルcommitまでとし、pushもActions実行も行わない。
再レビュー項目：履歴の未解消集合との双方向一致、同位置複数失敗の意味、正規APIでの再検証、停止確認経路の断定撤回、元ZIP未取得の区別。
SG-1・Phase 2の正式完了は保留。E-6、外部VM、追加課金、実API、Batch 3は行っていない。
