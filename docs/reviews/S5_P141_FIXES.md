# S5：P141 の直し（SNS の小技のジャンル）

状態：**DRAFT**（独立の点検はまだ）。枝 `dev/pre-3a`、`0d45058` から。元は S5 の指示と P141 の報告（`claude/p141-evidence` `9a572c0` の `reviews/p141/P141_REPORT.md`）。**SNS_HARNESS_DESIGN v1.1 の本文は受け取っていない**（S4 と同じ）。一覧の中身・最小の長さ・値段の上限は、この骨組みの値で、設計の値ではない（11 章）。

## 1. 要約

| 指示 | P141 | 直した形 |
|---|---|---|
| 1 | 低 1 | 検査係は、PEP が送る前に行うのと同じ正準化（`strip_format_chars`：見えない字を除く）の後の文で、AI ラベル・禁止語・大げさな表現・宣伝の URL・PR の表示を見る。承認の画面に「送る時に除く字」を出す。 |
| 2 | 低 2 | PR の表示は、その platform に送る文の中だけで探す（Threads と Instagram は本文と hashtag。note は貼り付けページに題も出るので題も数える）。 |
| 3 | 低 3 | 記録の確かめ（`NOT_VERIFIED`・`STALE`・`NO_CLOCK`）は、記録がある・小技を引く・組に入る下書きなら、アカウントの `tips` によらず行う。組を作るのは同じ持ち主（帳の `owner`）のアカウントどうしだけ。 |
| 4 | 指 1 | 大げさな表現は、句読点・記号・結合記号を除き、「パーセント」「٪」を `%` に、`%` の前の漢数字（「百」「一〇〇」）を数字にし、「る」で終わる語は語幹で見る（「必ず稼げます」）。語幹のすぐ後が打ち消し（な・ず・ぬ・らな など）の時は数えない。 |
| 5 | 指 2 | 宣伝の URL の形を広げた：`tag[]`・`tag[0]`・`tag%5B%5D`、IP の host（v4 は scheme 無しも、v6 は scheme 付き）、punycode の最後の label、「。」「｡」「．」・`%2e` を点として読む、`#` の後の query。登録した domain は punycode にして比べる。URL の中の `#PR` は PR の表示に数えない。 |
| 6 | 指 3 | 組の id は帳の `PAIR` の記録（オーナーの署名）にある物だけ送る（出し係、`PAIR_UNKNOWN`）。案内の行は、組の id があり、帳の `note_account_id` の note のアカウントが同じ持ち主で、URL がそのアカウントの `note_url` の時だけ（検査係、`BAD_GUIDE`）。案内の割合は保存された投稿の記録で数える（検査係、`GUIDE_RATE`）。`write_pair` は id が accounts と題から作った物と違う組を拒む。 |
| 7 | 指 4 | note の貼り付けページの値段は、帳の `PRICE` の記録（オーナーの署名、記録された組の有料記事）からだけ出す。無ければ空欄。`NotePage.with_price` は無くした。「ここから有料」と読める行が 1 つでもあれば、組でなくても有料のページとし、その行がちょうど 1 つで、`PAID_MARK` そのものでなければ `NO_PAID_MARK`。 |
| 8 | 指 5 | 記録の hash（`tips.records_sha256`：自分の記録と引く小技の記録）を、送る本文の `check_sha256` に入れる。本文は ExactApproval の `action_hash` に結ばれるので、承認の後に記録を差し替えると本文が変わり、送る前に `BODY_MISMATCH`。記録の日は Asia/Tokyo の日で数える。 |
| 9 | 指 6 | AI ラベルの候補と選んだ文は、NFKC の後、見えない字と空白を除いて 4 字以上（`tips.MIN_LABEL_CHARS`）。登録（`ACCOUNT`、`Account` の model）と `LABEL` の両方で確かめる。 |

- 変えた所：S の package（`agent_core_harness` の `tips.py`・`checks.py`・`posts.py`・`accounts.py`・`roles.py`・`note.py`・`publisher.py`・`web.py`）と `tests/sns_support/world.py`。新しい試験 `tests/unit/test_s5_p141_fixes.py`。古い試験 `tests/unit/test_s4_tips_genre.py` の t15 の期待を変えた（9 章）。PEP（`agent_core_egress`）・`agent_core_textscan`・Phase 2 までの src・守る部品・`c6_foundation`・`e6_c6.py` は変えていない（`agent_core_textscan.text` の `strip_format_chars`・`is_format_char` を読むだけ）。

## 2. 正準化した文で見る（指示 1）

- `tips.canonical(text)` は `agent_core_textscan.text.strip_format_chars` そのもの。PEP の `canonicalize` も JSON の文字列にこれを使う（`strip_json_format_chars`）。同じ規則なので、検査係が見る文と platform に届く文が揃う。
- 検査係（`checks.py`）：AI ラベル（ラベルも正準化して比べる）、`EMPTY`（ラベルを除いた残りが見えない字だけなら空）、禁止語、大げさな表現、宣伝の URL、PR の表示、`OVERLAP` を正準化の後の文で見る。`BIDI_CONTROL` は今までどおり拒む（向きの字も PEP が除くが、画面の並びが変わるので拒むまま）。
- 画面（`web.py`）：送る時に除く字を「送る時に除く字: U+200B x1、U+FE0F x1(送る本文はこの字を除いた文です)」の形で出す。無い時は「送る時に除く字: なし」。字の目印 `⟨U+XXXX⟩` は、Cf などに加えて variation selector・Hangul の filler など PEP が除く字すべてに付く。本文の SHA-256 は今までどおり見せた文そのものの hash。
- 正準化で文が変わることは拒まない（絵文字の variation selector など、普通の文にもある）。変わる所を画面に出し、検査は変わった後の文で行う。

## 3. 送る文の中の PR の表示（指示 2）

- 大げさな表現と宣伝の URL は、今までどおり本文・hashtag・題のどこにあっても数える（安全側）。
- PR の表示は「送る文」の中だけ：Threads・Instagram は `full_text()`（本文と hashtag）、note は題と本文と hashtag（貼り付けページに出る）。
- 送る文から URL を除いてから PR の表示を探す（`tips.without_urls`）。`...?tag=abc#PR` の `#PR` は URL の一部で、読む人には PR の表示に見えない。

## 4. 引いているかどうかで確かめる・同じ持ち主（指示 3）

- 検査係は `account.tips`、`draft.verification`、`draft.quotes`、`draft.pair_id` のどれかがあれば記録を確かめる。`tips` が偽の note のアカウントの有料記事でも、古い小技を引けば `STALE`、通っていない記録なら `NOT_VERIFIED`、時計が無ければ `NO_CLOCK`。日数はそのアカウントの `verify_days`。
- 組：`Planner.pair`・`Writer.write_pair` の `_check_pair` と帳の `PAIR` の記録は、Threads と note のほかに、`free.owner == paid.owner` を要る形にした。

## 5. 大げさな表現の見つけ方（指示 4）

- 比べる形（`tips._hype_form`）：正準化 → NFKC → 大小を無視 → 「パーセント」「percent」「٪」「‰」を `%` に → 空白・句読点（P）・記号（S）・区切り（Z）・結合記号（Mn・Me）を除く（`%` は残す）→ `%` の直前の漢数字の並びを数字に（「百」は 100、「一〇〇」は 100）。一覧の語も帳の語も同じ形にしてから比べる。
- 語幹：一覧の語が「る」で終わり 3 字以上なら、最後の「る」を除いた語幹で探す（「絶対に稼げ」「必ず儲か」）。語幹のすぐ後が「な」「ず」「ぬ」「らな」「らず」「らぬ」なら数えない（「絶対に稼げないとは言いません」は通る）。
- 試験で拒む形：中黒・読点・斜線・点を挟む形、「絶対に稼げます」「必ず稼げます」「必ず儲かります」「確実に稼げます!」、「百パーセント」「100パーセント」「１００％」「100٪」「百%」「一〇〇%」、数字に結合記号、「誰でも・必ず」。通す形：「稼げるかは人によります」「100円で買えます」「百人に聞きました」。

## 6. 宣伝の URL の形（指示 5）

- URL を探す形（`tips._url_form`）：正準化 → NFKC → 「。」（U+3002）・「｡」（NFKC で「。」）・「．」を点に → `%2e` を点に。
- URL の正規表現に、IPv4 の host（scheme の有る無しとも）、scheme 付きの IPv6 の host（`[...]`）、`xn--` で始まる最後の label を足した。
- query の名前：`?` の後と `#` の後の両方を読む。名前の `[...]` は除く（`tag[]`・`tag[0]`）。名前は `%` を戻してから比べる（`tag%5B%5D` も `tag`）。
- 登録した domain と host は、標準の library の IDNA codec（IDNA 2003）で punycode にして比べる（「例え.jp」を登録すると `xn--r8jz45g.jp` も拒む）。外の library は足していない。

## 7. 組・案内・割合（指示 6）

- 帳の `PAIR` の記録：`{"pair_id","free_account_id","paid_account_id","title"}`、オーナーの署名。帳は、両方のアカウントがあり、Threads と note、`free.note_account_id == paid`、同じ持ち主、`pair_id == tips.pair_id(free, paid, title)` の時だけ受ける（`BAD_PAIR`）。同じ id の 2 度目は `PAIR_TAKEN`。読み戻す時も同じ規則で確かめる。
- 出し係：`pair_id` のある投稿は、帳にその組があり、組の無料の側がそのアカウント、有料の側がそのアカウントの `note_account_id` の時だけ送る（`PAIR_UNKNOWN`）。承認の机は組の記録を見ない（記録の前に画面で見て直せるように）。送る直前に止まる。
- 案内の行（`tips.guide_lines`：正準化し空白を除いて「noteの有料記事」を含む行）がある Threads・Instagram の下書きは、次の全部を満たさないと `BAD_GUIDE`：`pair_id` がある、アカウントに `note_account_id` があり、その note のアカウントが同じ持ち主、行の中の URL がどれもそのアカウントの `note_url`。note のアカウントの下書き（有料記事）は案内を出す側でないので見ない。
- 割合（`GUIDE_RATE`）：そのアカウントの数える投稿（`SENT`・`STARTED`・`UNKNOWN`）の記録の文を投稿の記録から読み、案内の行のある数を数える。もう 1 本案内つきを送ると、案内つきの数が「(投稿の数 + 1) × 割合 ÷ 100 の切り上げ」を超える時に拒む。50 % なら 1 本目は案内つきでもよく、2 本続けては送れない。`start` を何度渡しても、計画ごとに案内が付いても、送れるのは割合の分だけ。
- 検査係は承認の時と送る直前（出し係が検査係をもう一度呼ぶ）の両方で割合を見る。同時に承認した案内つき 2 本は、2 本目が送る直前に止まる。

## 8. 値段と有料の印（指示 7）・記録の hash と日（指示 8）・ラベルの長さ（指示 9）

- 帳の `PRICE` の記録：`{"account_id","pair_id","yen"}`、オーナーの署名。note のアカウント（`BAD_PRICE`）、記録された組の有料の側（`UNKNOWN_PAIR`）、1〜100,000 円の整数（`bool` は数えない、`BAD_PRICE`）の時だけ受ける。後の記録が前の値段に代わる。`note_page` は組の値段を帳から読む。組でない有料のページの値段は空欄。
- 有料の印：「ここから有料」と読める行（`tips.paid_lines`：正準化・NFKC・空白を除いて「ここから有料」を含む行）が 1 つでもあれば有料のページ。有料のページは、その行がちょうど 1 つで、`PAID_MARK` と同じ行であること（em dash・長音符・`-` の印、見えない字を挟んだ印、CR や後ろの空白の付いた印、正しい印の横の似た印は、組でなくても `NO_PAID_MARK`）。
- 記録の hash：`records_sha256` は、記録（ツール・版・日・手順・通ったか）を決まった順の JSON にして、領域の札 `agent-core/v1/sns/records\x00` を前に付けた SHA-256。記録のある下書きの本文にだけ `check_sha256` が入る（記録の無い投稿の本文は前と同じ）。承認の画面にも出す。
- 日：検査係の時計は `tips.tokyo_today(wall)`（UTC+9、夏時間なし）。UTC 16:00 は東京の翌日で、その日付の記録が通る。東京で 91 日目の記録は `STALE`。日ごとの投稿の上限の数え方（出し係の UTC の日）は変えていない。
- ラベル：`label_chars` は NFKC・正準化・空白を除いた字の数。候補と選んだ文は 4 字以上（「#AI生成」は 5 字で通る。「AI」「 」「見えない字 4 つ + A」は拒む）。`Account` の model で拒み、帳の `ACCOUNT` は `BAD_ACCOUNT`。`LABEL` は候補の中かに加えて長さを別に確かめる（`BAD_LABEL`）。

## 9. 期待を変えた古い試験

- `tests/unit/test_s4_tips_genre.py::test_t15_the_price_is_the_owners`：署名の無い `page.with_price(980)` で値段が入ることを確かめていた。指示 7（値段はオーナーの署名つきの記録からだけ）と正面から食い違うので、オーナーが `PAIR` と `PRICE` を記録してから貼り付けページに 980 円が出る形に変えた。悪い値（0・-5・True・1.5・"980"）は `BAD_PRICE`、有料でないページに値段の行が無いこと、note でないアカウントへの値段は拒むこと（前の `NOT_PAID` の代わりに `BAD_PRICE`）は残した。署名が要る形になったので、弱めではない。指示の「変えてよい所」（S の package と `tests/sns_support`）の外の file なので、ここに記す（S3 の 4.3 と同じ扱い）。

## 10. 結果

### 10.1 赤（`0d45058` の木に試験を足しただけ）

- 両 UID（0・1000）とも、68 failed、8 passed（新しい名前は module から遅れて読むので、収集の誤りでなく試験ごとの赤）。通った 8 件は、前から拒んでいた形（「１００％」、`pair_id` があれば印の変形は前から `NO_PAID_MARK` など）と、打ち消し・普通の語を通す試験。

### 10.2 変異（変えた所だけ、両 UID）

- 51 個（`tips.py` 21、検査係 12、帳 8、note 3、計画係・書き手 2、出し係 1、本文 1、画面 3）。走らせた試験は S1〜S5 の SNS の試験 5 file（203 件）。
- 1 回目：両 UID とも 48 / 51。生き残り 3 つ（画面の「送る時に除く字」の行、画面の記録の hash の行、正しい印の横の似た印）は試験が弱かった（字の番号や hash が別の所にも出ていた）。試験を強めて 3 つだけ走らせ直し、両 UID とも 3 / 3 殺した。合わせて両 UID とも 51 / 51。SigIgn は wrapper の後で `0000000001001000`。

### 10.3 全体の回帰（clone の中、wrapper 経由、両 UID）

- code の commit `e514fbd` の clone（UID ごとに自分の clone と自分専用の深い basetemp）。SIGINT・SIGHUP を既定に戻す wrapper の後の SigIgn は `0000000001001000`（前は `0000000001001001`）。
- UID 1000：8872 passed、141 deselected、失敗 0。UID 0：8872 passed、141 deselected、失敗 0（S4 の 8796 に S5 の 76 件を足した数）。
- 文書を読む試験（docs を読む test file 41）は、文書の commit の後に両 UID で走らせた（`reviews/s5` の証拠の `docs_reg`）。

### 10.4 静的検査

- `ruff check src tests`：通った。`ruff format --check`：500 file そのまま。`mypy`：507 file、問題なし。`lint-imports`：14 kept、0 broken（harness が `agent_core_textscan` を読むのは、`agent_core` の中の規則の外）。守る部品（`ast_protected.py 0d45058`）：11 を確かめ、DIFF 0。

### 10.5 秘密の検査

- `tools/secret_scan.py --mode index`（commit の前）・`--mode commit`（後）：code の commit `e514fbd` とも rc 0。文書の commit も同じ（証拠に記録）。

## 11. 限界

- 大げさな表現は全部は防げない。見つけないもの：ふりがな（「絶対(ぜったい)に」）、ひらがなの読み、新しい言い方、語幹の別の活用（「稼げれば」は数えるが、一覧に無い動詞の言い方は数えない）、画像の中の文。一覧と帳の語で足すしかない。打ち消しの見分けも字の並びだけ。オーナーは画面で文そのものを読む。
- 宣伝の URL も字の形だけ：短縮 URL、日本語の host そのもの（punycode でない形）、画像の中の URL、URL を言葉で書く形（「shop ドット example」）は見つけない。IDNA は標準の library の 2003 版で、2008 版との違い（ß など）は見ていない。
- 案内の行は「noteの有料記事」の語で見分ける。その語を使わない案内（別の言い方、URL だけの行）は案内と見ず、`BAD_GUIDE` も割合も効かない。案内の先の URL は字の一致で、note の側の本当の持ち主は見ていない。
- 割合は投稿の記録の文で数える。記録の folder が消されれば数は戻る（S2・S3 の folder の守りの範囲）。
- **時計の巻き戻しは今は防げない。** 検査係の日は機械の壁の時計から作る。時計を戻せば、古い記録が古くなくなる。P141 の見たとおり、前からの Run は支出の承認の時間で止まるが、戻した時計の上でオーナーが新しく支出を承認した Run では送れる。防ぐには、時計の外の印（G 系の時計の前提）か、記録の日を承認の時に別の所と照らすことが要る。
- 確かめた記録の中身は、今までどおり人か確かめ係が書いた物をそのまま信じる。hash は「承認した記録と送る記録が同じ」ことだけを保つ。
- `check_sha256` は送る本文に入るので、platform の Fake には届く。本物の platform の形に直す時（Phase 3 以降の adapter）に、この欄を送る前に外すか、承認の別の所へ移すかを決める必要がある。ExactApproval の型（`agent_core.types.safety`）には自由な欄が無く、変えていない。
- 値段の上限 100,000 円と下限 1 円はこの骨組みの値。note の値段の決まりは読んでいない。
- ラベルの最小 4 字はこの骨組みの値。4 字の意味の無い文（「ああああ」）は防がない。
- 正準化は PEP の `strip_format_chars` と同じ関数を呼ぶ。PEP が規則を変えた時は、ここも同じ関数なので揃うが、PEP がほかの正準化（NFC など）を足した時は揃わない。

## 12. 判断を仰ぐ点

1. 組と値段を、帳のオーナーの署名つきの記録（`PAIR`・`PRICE`）にした。組を作るたびにオーナーの署名が要る。計画係が作った組を、承認の画面で 1 つずつ署名する形でよいか。
2. 組の記録が無い投稿は、承認の机ではなく送る直前（出し係）で止める形にした。承認の時に止める形がよければ直す（既存の S4 の試験は、記録の前の組の下書きを検査係に通している）。
3. 案内の割合は「切り上げ」にした（50 % なら最初の 1 本は案内つきでもよい）。切り捨て（最初の 1 本は案内なし、計画の `guide_due` と同じ）がよければ直す。
4. 記録の hash は送る本文に入れた（ExactApproval の `action_hash` に結ぶため。型は変えていない）。本物の platform では欄を外す必要がある（11 章）。
5. 古い試験 t15 の期待を変えた（9 章）。
