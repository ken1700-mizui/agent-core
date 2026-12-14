# S4：最初のジャンル「実用的な AI の小技」に合わせた SNS の骨組み

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`c43fd80` から。元は S4 の指示（その中の SNS_HARNESS_DESIGN v1.1 の要点）。**SNS_HARNESS_DESIGN v1.1 の本文は受け取っていない**：指示にある要点だけから作った。要点に無い細かい所（一覧の中身・値の範囲・印の文）は、この骨組みの最初の値で、設計の値ではない（9 章）。

## 1. 要約

- 確かめ係：小技の下書きに「確かめた記録」（`tips.Verification`：使ったツールの名前・版・確かめた日・手順の結果・通ったか）を付ける。小技のアカウント（帳の欄 `tips`）で記録の無い下書き、通っていない記録、空の欄、今日より後の日の記録は、検査係が `NOT_VERIFIED` で拒み、承認の机は提案を作らない（承認の画面に出ない）。
- 古い印：確かめた日から帳の欄 `verify_days`（既定 90、1〜3650）を過ぎた記録は `STALE`。承認の画面には「古い：確かめ直しが要ります」の印と一緒に出るが、承認できず、送る前の検査でも拒む。再投稿（新しい下書き）と有料記事が引く小技（`Draft.quotes`）も同じ：確かめ直した新しい記録が要る。
- 検査係を強めた：(a) 大げさな表現（`HYPE`）。既定の一覧 `tips.HYPE_WORDS` に帳の欄 `hype_words` を足す。NFKC・大小を無視し、空白を除いて比べる（「１００％」「絶対 に 稼げる」も拒む）。すべてのアカウントに効く。(b) 宣伝の URL（`PROMO_WITHOUT_PR`）：決めた query の名前（`tips.PROMO_QUERIES` と帳の `promo_queries`）か、帳に登録した domain（`promo_domains`、その下の host も）を含む URL があり、PR の表示（`tips.PR_MARKS`「#PR」「#広告」「【PR】」「【広告】」「[PR]」と帳の `pr_marks`）が無ければ拒む。
- 無料から有料への流れ：計画係 `Planner.pair` が、無料の小技（Threads のアカウント）と有料記事（そのアカウントが帳の欄 `note_account_id` で指す note のアカウント）の組 `TipPair` を作る。書き手 `Writer.write_pair` が両方の下書きを作る。無料の投稿の終わりの note への案内は、帳の欄 `note_guide_percent`（0〜100、既定 0）の割合の組にだけ付く。有料記事の本文には「――― ここから有料 ―――」の行（`PAID_MARK`）が 1 つ入り、note の貼り付けページに値段の欄が付く（値段はオーナーが手で `with_price`）。
- AI ラベル：帳の欄 `ai_label_choices` に既定の候補 3 つ（「この投稿は AI の手を借りて作っています」「AI で下書きし、人が確認しています」「#AI生成」）。`ai_label` は既定で空。空の間は、候補のどれかが本文にあれば検査を通り（書き手は 1 つめを仮に使う）、承認の画面は「文がまだ選ばれていません」と警告する。オーナーは帳の `LABEL` の記録（オーナーの署名、候補のどれかだけ）で選ぶ。
- 変えた所：S の package（`agent_core_harness` の `tips.py`（新）・`accounts.py`・`posts.py`・`checks.py`・`approval.py`・`roles.py`・`note.py`・`web.py`）と `tests/sns_support/world.py`、新しい試験 `tests/unit/test_s4_tips_genre.py`。Phase 2 までの src・型、守る部品、`c6_foundation`、`e6_c6.py` は変えていない。

## 2. 確かめた記録と古い印

- `Verification(tool, version, checked_on, steps, passed)`。`record_ok`：`passed` が真、`checked_on` が `date` で今日より後でない、3 つの文の欄が空白だけでなく 2000 字以内。
- 検査係 `PostChecker(today=)`：時計（UTC の日）を受け取る。小技のアカウントでは、下書きの記録と引く小技の記録（`quotes`）のどれかが `record_ok` でなければ `NOT_VERIFIED`、どれかが `verify_days` を過ぎていれば `STALE`。時計の無い検査係では小技の下書きは `NO_CLOCK`（閉じる側に倒す）。
- 承認の机 `propose`：`NOT_VERIFIED`・`NO_CLOCK` の下書きは提案にしない（例外。`pending` に入らない）。`STALE` は提案になり画面に出るが、`accept` の検査で拒む。
- 送り手 `publish` は送る前に検査係を通すので、承認の後で古くなった小技（承認の時は 90 日目、送る時は 91 日目）も送らない（`test_t05`）。
- 承認の画面：記録（ツール・版・日・手順の結果）を見える形（S3 の `visible`）で出す。`STALE` なら「古い」の印。引く小技の数も出す。
- 小技でないアカウント（`tips` が偽、既定）は記録が要らない（S1〜S3 の試験はそのまま通る）。

## 3. 大げさな表現と宣伝の URL

- `HYPE`：既定「誰でも必ず」「絶対に稼げる」「100%」「必ず稼げる」「確実に稼げる」「絶対に儲かる」「必ず儲かる」＋帳の `hype_words`。本文・hashtag・題を合わせて見る。
- URL の見つけ方：NFKC の後で、`https://` の有る無しによらず「名前.名前…/…」の形（URL の字だけ。後ろに日本語が続いても host に混ざらない）。host は `@` と port を除き、小文字にする。query の名前は `%xx` を戻してから比べる。
- 既定の query の名前：`tag`・`a8mat`・`aff`・`aff_id`・`affid`・`affiliate`・`affiliate_id`。domain は既定で無い（帳で登録）。登録した domain は、その domain とその下の host（`www.` など）に効き、`notaff.example` や `aff.example.other.test` には効かない。
- PR の表示：本文・hashtag・題のどこかにあればよい。英数字で終わる印（`#PR`）は、すぐ後ろに英数字が続く時は印と見ない（`#PROMPT` は PR の表示ではない）。
- S1 の境界（harness は `urllib` などの通信の module を import しない）を守るため、URL は自前の小さな読み方で読む。

## 4. 無料と有料の組

- `TipPair(pair_id, free_account_id, paid_account_id, topic, guide)`。`pair_id` は 2 つのアカウントと題の SHA-256 から（同じ組は同じ id）。
- `Planner.pair(free, paid, topics, count, start=0)`：`free` が Threads、`paid` が note、`free.note_account_id == paid.account_id` でなければ `BAD_PAIR`。題の選び方は `plan` と同じ。`guide` は `guide_due(start + i, note_guide_percent)`：`(i+1)*p//100 > i*p//100`（100 本のうち p 本、均して並ぶ）。`start` は前の計画までの無料の小技の数（負・bool は `BAD_PAIR`）。
- `Writer.write_pair(pair, free, paid, verification)`：組と違うアカウントは `BAD_PAIR`。無料の下書き：小技の文、（案内の組なら）「▶ 本格のやり方は note の有料記事「題」で」＋帳の `note_url`、AI ラベル。有料の下書き：前置き、`PAID_MARK` の行、本格のやり方、AI ラベル、題。両方に同じ記録と同じ `pair_id`。
- `note_page`：組の下書き、または `PAID_MARK` を含む下書きは有料記事。印がちょうど 1 つ、行そのものでなければ `NO_PAID_MARK`。ページは `pair_id`・`paid`・`price`（既定 None）を持ち、本文の終わりに「値段: 未設定(オーナーが手で決めます)」。`with_price(円)` はオーナーの手の値段（1 以上の整数だけ。bool・小数・文字は `BAD_PRICE`、無料のページは `NOT_PAID`）。ハーネスは値段を決めない。

## 5. AI ラベルの候補

- 帳の欄 `ai_label`（空でよい、200 字まで）・`ai_label_choices`（既定の 3 つ、1 つ以上）。`Account.labels()`：選んだものがあればそれだけ、無ければ候補すべて。
- 検査係：`labels()` のどれも本文に無ければ `NO_AI_LABEL`。重なり（`OVERLAP`）と空（`EMPTY`）は、`labels()` を除いた本文で比べる。
- `AccountBook.choose_label`（記録の種類 `LABEL`、文書 `label_document`）：知らないアカウントは `UNKNOWN_ACCOUNT`、候補に無い文は `BAD_LABEL`、オーナーの署名でなければ `OWNER_SIGNATURE`。folder の帳では開き直しても残る。
- 選んだ後は、選んだ文だけが通る（ほかの候補は `NO_AI_LABEL`）。

## 6. 帳の欄の追加と古い記録

- 足した欄はすべて既定値を持つ。S1〜S3 の書式で書かれた帳の `ACCOUNT` の記録（新しい欄が無い）も、そのまま読めて署名も合う（署名は書かれた文書そのものに対する）。
- `note_account_id` は Threads のアカウントだけ（ほかは組み立てで拒む）。

## 7. 試験の一覧

`tests/unit/test_s4_tips_genre.py`（22 の試験関数、parametrize で 39 件）：

- 記録：t01（記録無しは出ない）、t02（通っていない・未来の日・空の欄、8 通り）、t03（記録付きは画面に記録が出て送れる）、t04（91 日目は古い・画面に印・承認できない、90 日目は通る）、t05（承認の後で古くなったら送らない、確かめ直せば送れる）、t06（日数は帳の欄、範囲）、t07（有料記事が引く古い小技・通っていない小技）、t08（小技でないアカウント）、t22（時計の無い検査係は小技を出さない）。
- 検査：t09（大げさな表現 5 通り、全アカウント）、t10（帳で足した語）、t11（宣伝の query 7 通り、PR の表示、`#PROMPT`）、t12（登録した domain・query・印、他のアカウントには効かない）、t13（note の題の URL）。
- 組：t14（4 組、案内の割合 50%、同じ `pair_id`、記録、有料の印と値段の欄、続きの `start`）、t15（値段はオーナー）、t16（有料の印はちょうど 1 つ、行そのもの）、t17（組は決めたアカウントだけ、規則の部分ごと）、t18（割合の計算と範囲）。
- ラベル：t19（候補 3 つ、空の間の警告、選んだ後）、t20（オーナーだけ、候補だけ、開き直しても残る）。
- 全体：t21（記録無し・古い・大げさ・PR の表示の無い宣伝 URL のどれも送られない。PR の表示があれば送れる）。

## 8. 結果

### 8.1 赤（`c43fd80` の木に試験を足しただけ）

- 両 UID（0・1000）とも、収集で `ImportError`（`agent_core_harness.tips` と `label_document` が無い）：1 error、rc 2。新しい module を足す単位なので、関数ごとの赤ではなく収集の赤。

### 8.2 変異（変えた所だけ、両 UID）

- 59 個（`tips.py` 19、検査係 9、承認の机 3、帳 7、note 6、計画係・書き手 12、画面 3）。走らせた試験は S1〜S4 の SNS の試験 4 file（127 件）。
- UID 0：59 / 59 殺した。UID 1000：59 / 59 殺した。SigIgn は wrapper の後で `0000000001001000`。
- 変異を書く前に、規則の部分ごとに殺せるよう試験を足した（組の規則の 3 つの部分を別々に、有料の印の「行そのもの」と「ちょうど 1 つ」を別々に、時計の無い検査係の机）。

### 8.3 全体の回帰（clone の中、wrapper 経由、両 UID）

- code の commit `847b187` の clone（UID ごとに自分の clone と自分専用の深い basetemp）。SIGINT・SIGHUP を既定に戻す wrapper の後の SigIgn は `0000000001001000`。
- UID 1000：8796 passed、141 deselected、失敗 0。UID 0：8796 passed、141 deselected、失敗 0（S3 の 8757 に S4 の 39 件を足した数）。
- 文書を読む試験（docs を読む test file）は、文書の commit の後に両 UID で走らせた（`reviews/s4` の証拠の `docs_reg`）。

### 8.4 静的検査

- `ruff check src tests`：通った。`ruff format --check`：499 file そのまま。`mypy`：506 file、問題なし。`lint-imports`：14 kept、0 broken。守る部品（`ast_protected.py c43fd80`）：11 を確かめ、DIFF 0。

### 8.5 秘密の検査

- `tools/secret_scan.py --mode index`（commit の前）・`--mode commit`（後）：code の commit・文書の commit とも rc 0。証拠の archive も、展開したものを別の git の中で `--mode index` にかけて rc 0。

## 9. 限界

- SNS_HARNESS_DESIGN v1.1 の本文は受け取っていない。大げさな表現・宣伝の query の名前・PR の表示の一覧、日数と割合の範囲、案内と値段の行の文は、この骨組みの最初の値。帳の欄で足せるが、既定の一覧を減らすことはできない。
- 「確かめた記録」は、人か確かめ係が書いた記録をそのまま信じる。ツールを本当に動かしたかは見ていない（実のモデル・実の API は使わない約束）。
- 宣伝の見つけ方は字の形だけ：短縮 URL（中身が宣伝の先へ飛ぶ）、画像の中の URL、日本語の domain は見つけない。短縮 URL の domain は帳の `promo_domains` に登録すれば拒める。
- 古い印は下書きと送る前の検査で付く。もう送った投稿の一覧に「古い」を付ける画面は作っていない。
- note の値段の決まり（下限・上限など）は読んでいない：1 以上の整数かだけを見る。
- 案内の割合は計画の中の通し番号で数える。前の計画までの数（`start`）は呼び手が渡す（投稿の記録からは数えない）。
- 同じ小技の再投稿は、本文が同じなら今までどおり `OVERLAP` で拒む（再投稿の形は決めていない）。

## 10. 判断を仰ぐ点

1. 古い小技（90 日を過ぎた記録）は、再投稿・有料記事への引用だけでなく、最初の投稿でも拒む形にした（記録の日から日数を数えるので、古い記録の小技は何であれ確かめ直しが要る）。最初の投稿だけは通す形がよければ直す。
2. 大げさな表現と宣伝の URL の検査は、小技のアカウントだけでなく、すべてのアカウントに効かせた。
3. 記録の無い小技は「画面に出さない」を、承認の机が提案を作らない（例外）形にした。古い小技は印付きで画面に出し、承認だけ拒む。
4. AI ラベルを選ぶ帳の記録 `LABEL` は候補のどれかだけを受ける。候補にない自分の文を使う時は、アカウントを登録する時に `ai_label` か `ai_label_choices` に入れる形。
