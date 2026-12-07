# G05 Gateway の要求の形と検査（C2 5.1〜5.3・5.6、C1 9.2・9.5）

> 文書の状態：**DRAFT**（2026-12-07 UTC）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- 新しい package `agent_core_egress` に、送信先の登録と `data_policy`、CanonicalRequest、鍵付きの `request_hash`、封をしたリクエスト、決定的な HTTP/1.1 の組み立て、EgressCheck（C2 5.2）、Final Egress Inspector（C2 5.3）を作った【確認】。socket も実の送信先も無い、純粋な論理。
- 同じ CanonicalRequest から同じバイト列（C2 14.1 の行）、拒否の表の各行（C2 14.2 の「重複したヘッダー、CR と LF、あいまいなパス、自動で付くヘッダー」の行）、`unverified` の送信先に `internal` 以上を送れないこと（C2 14.2）、登録した目印の検出（URL・クエリ・ヘッダー・本文、乱数の 600 件で 100%）を試験で示した【確認】。
- 試験 182 件（実装の前に書いて、両 UID で失敗を確認）。変異 36/36 KILLED（両 UID）。回帰は 6 章。
- import-linter：中心の package が `agent_core_egress` を import しない契約を `pyproject.toml` の末尾に足した（別の commit）。`agent_core_egress` 自身の import の禁止は、一時の設定で lint-imports を走らせる試験で守る（`root_packages` の行は変えていない。2.1）。
- 既存の本番のファイル、`tests/support/`、`c6_foundation`、守るクラスは変えていない【確認】。

## 2. 作るもの（設計）

### 2.1 置き場所と範囲

- 新しい package `agent_core_egress`（G01 の設計担当の決定 2：送信の関門の package。外とつなぐ層に置き、中心の部品から import できない）。新しい型はこの package の中に置く（決定 4）。
- この G で作るもの：`destination.py`（送信先の登録と `data_policy`）、`request.py`（CanonicalRequest、`request_hash`、封をしたリクエスト、決定的な HTTP/1.1 の組み立て）、`check.py`（EgressCheck、C2 5.2）、`inspector.py`（Final Egress Inspector、C2 5.3）、`errors.py`。
- 作らないもの：socket・TLS・DNS（C1 9.2 の 3）、送信の関門（G06）、認証情報の保管庫。実の送信先（プロバイダー）は登録しない。
- この package は `agent_core` の何も import しない。標準ライブラリと pydantic だけを使う【提案】。network（socket・ssl・http・urllib など）、provider SDK、process、sqlite3 も import しない。
- import-linter：
  - `pyproject.toml` の契約の節の末尾に「`agent_core`・`agent_core_cli`・`agent_core_broker`・`agent_core_supervisor` は `agent_core_egress` を import しない」を足す（別の commit。既存の行は変えない）。
  - `agent_core_egress` 自身の import の禁止は、`root_packages` の行を変えないと本物の設定に書けない（既存の行で、`tests/unit/test_import_contracts.py` が 4 つの package だけを写して本物の設定を走らせるので、足すとその試験が壊れる）【確認：`test_import_contracts.py` の `_copy_real_package`】。そこで、この G の試験の中で、`agent_core_egress` を root にした一時の設定で lint-imports を走らせて守る【提案】。取り込みの時に本物の設定へ移す（10 章）。

### 2.2 送信先（`destination.py`）

- `DataLabel`：`public`・`internal`・`confidential`・`personal`・`credential`・`unclassified`（C2 3.1・3.2）。
- `DataPolicy`：`status`（`verified`／`unverified`）、`verified_at`、`expires_at`、`evidence_ref`、`reviewer`。
  - `verified` は 4 つがすべて要る。`reviewer` は `owner` だけ（確認済みにできるのはオーナーだけ、C2 5.1）。確認には期限を設ける（`verified_at < expires_at`、時刻はタイムゾーン付き）。
  - `unverified` は 4 つとも空。
  - 有効：`verified` で `verified_at ≤ now < expires_at`。
- `Destination`（C1 9.1 と C2 5.1 を合わせたもの）：`destination_id`、`purpose`（`model`／`token_count`／`mcp`／`web`／`api`）、`deployment`（`local`／`cloud`）、`scheme`（`https` だけ）、`host`（小文字の ASCII のホスト名。国際化ドメイン名は `xn--` の形で登録する）、`port`（1〜65535、省略しない）、`allowed_methods`、`allowed_paths`（完全一致。末尾が `/*` の項目は前方一致）、`allowed_headers`（小文字の名前）、`allowed_labels`、`credential_header`（注入する名前。無くてもよい）、`allow_ambiguous_path`（既定は偽）、大きさの上限（リクエスト全体、ヘッダーの数、ヘッダーの 1 行、クエリ）、`data_policy`。
  - `allowed_labels` に `credential`・`unclassified` は入れられない。`credential_header` は `allowed_headers` に入れられない。
- `DestinationRegistry`：登録（同じ id は拒む）と取り出し（無い id は拒む）。

### 2.3 CanonicalRequest と組み立て（`request.py`）

- `CanonicalRequest`：`protocol`（`HTTP/1.1` だけ。HTTP/2 は正規化を確かめるまで使わない、C2 5.6）、`destination_id`、`scheme`、`host`、`port`、`method`、`path`、`query`（送る順の key と value の組）、`headers`（送る順の名前と値。名前は小文字）、`content_type`、`content_encoding`、`body`（バイト列）。
- 送信先によらない規則（型の作成で確かめる）：
  1. ヘッダーの名前は token の文字だけ。小文字にした名前の重複は拒む。
  2. ヘッダーの値：CR・LF・NUL・そのほかの制御文字（HTAB と DEL を含む）、ASCII の外の文字を拒む。前後の空白を拒む（古い形式の折り返しとあいまいさ）。
  3. 呼び出し側が渡してはいけない名前：`host`（Gateway が書く）、`content-length`・`transfer-encoding`（Gateway が計算する。chunked は使わない）、`content-type`・`content-encoding`（本文の項目から書く）、hop-by-hop（`connection`・`keep-alive`・`proxy-connection`・`te`・`trailer`・`upgrade`）、`proxy-authorization`・`proxy-authenticate`、`cookie`（Cookie は使わない）、`expect`。
  4. メソッド：大文字の token。`CONNECT`・`TRACE` は常に拒む（C1 9.2 の 6）。
  5. パス：`/` で始まる。表示できる ASCII だけ（空白・`?`・`#`・`\` を拒む）。`%` の後は大文字の 16 進 2 桁だけ（小文字の 16 進はあいまいなので拒む）。
- 送信先による規則（`canonicalize` と組み立てと EgressCheck の 3 か所で同じ関数で確かめる）：
  1. メソッドが `allowed_methods` にある。
  2. パスが `allowed_paths` にある。
  3. `allow_ambiguous_path` が偽なら、`.`・`..` の区切り、空の区切り（`//`）、`%2E`・`%2F`・`%5C`・`%25` と、予約されていない文字を `%` で書いたものを拒む。
  4. ヘッダーの名前が `allowed_headers` にある。`credential_header` と同じ名前が既にあれば拒む（C2 5.6）。
  5. ヘッダーの数、1 行の大きさ、クエリの長さ、組み立てたリクエスト全体の大きさ（認証情報を除く）の上限。
  6. 送信先の `destination_id`・`scheme`・`host`・`port` が登録と完全に一致する。
- `request_hash`：CanonicalRequest を決定的な JSON（本文は長さと SHA-256 だけ）にして、HMAC-SHA256（鍵は外から渡す。32 バイト以上。C2 6.2 の鍵は取り込みの時に結ぶ）。
- 封をしたリクエスト `SealedRequest`：`request`、`request_hash`、`labels`（送る内容のラベルの集合）、`action_hash`。変えられない形。Gateway は受け取った CanonicalRequest からハッシュを計算し直して比べる（C1 9.2 の 1）。
- 組み立て `build_http11(destination, request, credential)`：C2 5.6 のとおり、Gateway が CanonicalRequest から自分で組み立てる。
  - 1 行目 `METHOD SP path[?query] SP HTTP/1.1`、`host`（port が 443 でなければ `:port` を付ける）、注入する認証情報（ある場合、決めた名前で、`host` の次）、渡されたヘッダー（送る順のまま）、`content-type`・`content-encoding`、`content-length`（本文があるか、メソッドが `POST`・`PUT`・`PATCH` の時。値は本文のバイト数）、空行、本文。改行は CRLF。
  - クエリは UTF-8 にして、予約されていない文字（`A-Z a-z 0-9 - . _ ~`）のほかをすべて大文字の 16 進で `%` に変える。`key=value` を `&` でつなぐ。
  - 既定のヘッダー（User-Agent、Accept-Encoding など）は足さない。
  - 認証情報は、送信先に `credential_header` があり、リクエストの送信先が登録と完全に一致する時だけ注入する。値は前 2.3 の 2 の規則で確かめる。
- C1 9.5 は「Broker がバイト列を組み立て、Gateway がバイト列から CanonicalRequest を作り直す」とし、C2 5.6（後の版、C1-P05）は「Gateway が CanonicalRequest から自分で組み立てる」とする。この G は C2 5.6 に従う（バイト列は受け取らない）【確認：両方の文書を読んだ】。

### 2.4 EgressCheck（`check.py`、C2 5.2）

送ってよいのは次をすべて満たす時だけ。満たさなければ理由を付けて拒む（fail-closed）。順に：

1. 封の確かめ：ハッシュを計算し直して一致する（`HASH_MISMATCH`）。
2. 送信先が登録されている（`UNKNOWN_DESTINATION`）。リクエストの送信先が登録と一致する（`DESTINATION_MISMATCH`）。`verified` の `data_policy` は期限の中（`DATA_POLICY_EXPIRED`）。
3. ラベル：
   - ラベルが空なら拒む（`UNLABELLED`。ラベルの付いた項目だけで組み立てることの、この G での形）。
   - `credential` は拒む（`CREDENTIAL_CONTENT`。認証情報は注入の経路でだけ送る）。
   - `unclassified` は `confidential` として扱う。`cloud` の送信先には拒む（`UNCLASSIFIED_TO_CLOUD`。人間の確認が要る、C2 3.2）。
   - `unverified` の送信先には `public` だけ（`UNVERIFIED_DESTINATION`）。
   - すべてが `allowed_labels` にある（`LABEL_NOT_ALLOWED`）。
4. 削除の拒否リストに当たらない（`DELETED_CONTENT`）。`access_epoch` が今のもの（`STALE_ACCESS_EPOCH`）。
5. 承認がある場合、承認の `action_hash` と `request_hash` が封と一致する（`APPROVAL_MISMATCH`）。
6. 送信先による規則（2.3）をもう一度確かめる。
7. 時刻はタイムゾーン付き（`NAIVE_TIME`）。

### 2.5 Final Egress Inspector（`inspector.py`、C2 5.3）

- 対象：CanonicalRequest の URL（パスは `%` を戻した形も）、クエリの key と value、ヘッダーの値、本文（バイト列のまま、UTF-8 として読んだもの、`application/json` なら JSON の文字列を戻したもの）。注入する認証情報は対象にしない（CanonicalRequest に無い）。
- 見るもの：
  1. 登録した目印の値（canary。部分の一致）。
  2. 既知の機密の値の鍵付きのフィンガープリント（HMAC-SHA256。区切りの文字で分けた語ごとに照らす）。
  3. 認証情報の形（秘密鍵の見出し、AWS のキー、GitHub・Slack・Anthropic・OpenAI の token の形、JWT）。
  4. URL・クエリ・ヘッダーの値の中の、長くて乱雑な語（32 文字以上、1 文字あたり 4.0 bit 以上）。本文には当てない（正当な本文を誤って止めやすいので）【提案】。
- 見つけたら拒む。理由は `INSPECT:<種類>:<場所>`（場所は `url`・`query`・`header`・`body`）。**見つけた値そのものは理由にも例外の文にも入れない**（C2 14.2：検査のエラーメッセージに目印が現れない）。
- 構造（ラベルと送信先）が主な守りで、検査は補う（C2 5.3）。

## 3. 性質と試験

試験は `tests/unit/test_g05_egress_request.py`（182 件。parametrize を数えた数。関数は 52）。実装の前に書いて、走らせて失敗することを確かめた【確認：`red/red_uid1000.txt`・`red/red_uid0.txt`。両 UID とも rc=2、`ModuleNotFoundError: No module named 'agent_core_egress'`】。実装の前の試験の写しは `red/test_g05_before_impl.py`、この文書の写しは `red/G05_doc_before_impl.md`（2026-12-07T22:32:42Z）。

- 注意：これまでの G と同じく、失敗は集める段の失敗。規則ごとの効き目は 5 章の変異で確かめた。
- 実装の後に試験のファイルに加えた変更【確認：写しとの diff】：
  1. 乱数のヘッダーの試験の答えの出し方を直した。規則はヘッダーを 1 つずつ順に確かめるので、「前のヘッダーの値の空白」が「後のヘッダーの重複」より先に見つかる。試験は初め、重複を先に答えにしていた（試験の誤り。実装は 2.3 のとおり）。
  2. 変異 R24・R27 が効くように、2 つの試験を強めた：組み立ての決まった答えのヘッダーを名前の順でない並びにした（並べ替えると違うバイト列になる）。本文を含むハッシュの比べで、長さの同じ本文を使った（長さだけでは区別できない）。どちらも実装を見て弱めたものではなく、4 章の変異を止めるための強め。
  3. ruff の指摘：効いていない `noqa: DTZ001` を消し、`S311`・`S105` に理由つきの `noqa` を付けた。`ruff format` の折り返し。

| 性質 | 試験 |
|---|---|
| 確認済みの方針は owner・根拠・期限が要る。未確認は空。期限の中だけ有効（境はちょうど切れる）。タイムゾーンの無い時刻を拒む | `test_a_verified_policy_needs_the_owner_evidence_and_an_expiry`、`test_an_unverified_policy_carries_no_verification`、`test_a_verified_policy_is_valid_only_inside_its_period` |
| 送信先は正規の形で登録する（https、小文字の ASCII のホスト名、port、小文字のヘッダー名、`credential`・`unclassified` は許す区分に入れない、認証情報の名前は許すヘッダーに入れない）（15 例）。同じ id・無い id を拒む | `test_a_destination_is_registered_in_its_canonical_form`、`test_the_registry_refuses_duplicates_and_unknown_ids` |
| 組み立ては決まったバイト列（1 行目、`host:port`、認証情報は `host` の次、ヘッダーは渡した順、本文のヘッダー、`content-length` はバイト数、クエリは UTF-8 の `%` 符号化）。443 では port を書かない。本文の無い GET に長さを書かず、空の POST には 0 を書く。既定のヘッダーを足さない | `test_the_build_is_exactly_the_canonical_bytes`、`test_a_bodiless_get_on_port_443_has_no_length_and_no_port`、`test_an_empty_post_still_states_its_length`、`test_no_default_header_is_added` |
| 同じ CanonicalRequest（JSON に出して戻したものも）から同じバイト列とハッシュ（C2 14.1） | `test_the_same_canonical_request_builds_the_same_bytes`、`test_random_header_combinations`（30 例） |
| 認証情報はその送信先だけに、決めた名前で。値の CR・LF を拒む。値は表示しない | `test_the_credential_goes_only_to_its_registered_destination`、`test_the_credential_value_is_not_shown` |
| `request_hash` は鍵付きで、本文（長さが同じでも）を含む。正規の形は本文を長さと SHA-256 だけで持つ。短い鍵を拒む | `test_the_request_hash_is_keyed_and_covers_the_body`、`test_the_canonical_form_holds_the_body_only_as_length_and_hash` |
| 封を変えたリクエスト、別の鍵を拒む | `test_a_tampered_sealed_request_is_refused` |
| 拒否の表：大文字小文字の違う重複、CR・LF、制御文字（NUL・DEL・HTAB・ESC）、ASCII の外、前後の空白（10 例）、token でない名前（5 例）、Gateway の持つ名前（16 例）、認証情報の名前、許されていない名前、本文のヘッダーの値 | `test_duplicate_header_names_are_refused_whatever_their_case`、`test_unsafe_header_values_are_refused`、`test_header_names_are_tokens`、`test_headers_the_gateway_owns_are_refused`、`test_a_header_with_the_credential_name_is_refused`、`test_headers_outside_the_allow_list_are_refused`、`test_the_body_headers_are_checked_like_any_header` |
| メソッド：大文字の token、許すもの。`CONNECT`・`TRACE` は登録されていても拒む | `test_methods_are_upper_case_tokens_from_the_allow_list`、`test_connect_and_trace_are_refused_even_when_registered`（2 例） |
| パス：形、`%` の形、小文字の 16 進、`.`・`..`・`//`、あいまいな `%`、許すパスと `/*` の前方一致（23 例）。送信先が許せば、あいまいなパスを通す（小文字の 16 進は通さない）。ASCII の外の文字の `%` は通す | `test_the_path_refusals`、`test_ambiguous_paths_pass_only_where_the_destination_allows_them` |
| 大きさの上限（ヘッダーの数、1 行、クエリ、全体）。組み立ての時にも確かめる | `test_the_size_limits` |
| 直接作った CanonicalRequest も、組み立ての時に同じ規則で拒む | `test_a_directly_built_request_is_checked_again_at_build_time` |
| ヘッダーの組み合わせ（30 の種、各 40 件）：重複・空白は順に拒み、それ以外は名前を小文字にして順のまま送る | `test_random_header_combinations`（30 例） |
| EgressCheck：通る例、`unverified` は `public` だけ、期限切れ、許されないラベル・空のラベル、`credential`、`unclassified`（`confidential` 扱い、cloud には拒む）、削除、古い `access_epoch`、承認の一致（action と request の両方）、封と送信先、送信先の規則をもう一度 | `test_a_clean_request_passes_the_check` ほか 9 の試験（`test_an_unverified_destination_takes_only_public_content` から `test_the_check_applies_the_destination_rules_again` まで） |
| 検査：きれいな要求は通る。目印は URL・クエリ（key と value）・ヘッダー・本文のどこでも、`%` で書いたパス、JSON の `\u` で書いた本文でも見つける。既知の機密は鍵付きのフィンガープリントで。認証情報の形（7 例）。長い乱雑な語は URL・クエリ・ヘッダーだけ。理由に見つけた値を入れない。設定の確かめ | `test_a_clean_request_passes_the_inspector`、`test_canaries_are_found_in_every_part_of_the_request`、`test_a_percent_encoded_canary_in_the_path_is_found`、`test_a_json_escaped_canary_in_the_body_is_found`、`test_known_secrets_are_found_by_their_keyed_fingerprint`、`test_credential_shapes_are_found`、`test_long_random_tokens_are_found_in_url_query_and_headers_only`、`test_the_refusal_never_carries_what_it_found`、`test_inspector_configuration_is_checked` |
| 目印の検出 100%（30 の種、各 20 件：URL を一部 `%` で、クエリの key・value、ヘッダー、本文、JSON の `\u`） | `test_registered_canaries_are_always_found`（30 例） |
| package の分離：一時の設定の lint-imports で、`agent_core_egress` が `agent_core`・network・process・sqlite3・provider SDK を import しない。植えた import（`socket`、`agent_core.types`）で壊れる。ほかの package が `agent_core_egress` を import しない（AST） | `test_the_egress_package_imports_no_network_core_or_process_module`、`test_a_planted_import_breaks_the_egress_contract`（2 例）、`test_no_other_package_imports_the_egress_package` |

## 4. 変異の一覧（実装の前に決めたもの）

実装の前に、次の 36 の弱め方を決めた。名前と弱め方はここで固定する。実装の後に、各変異をコードの 1 か所に当てる pattern を `mut/muts_g05.py` に書く。

| 名 | 弱め方 |
|---|---|
| R01 | `unverified` の送信先に `internal` を送れる |
| R02 | 期限の切れた `verified` の方針を有効とする |
| R03 | `allowed_labels` に無いラベルを通す |
| R04 | `credential` のラベルを通す |
| R05 | `unclassified` を `cloud` に送れる |
| R06 | 削除の拒否リストを見ない |
| R07 | 古い `access_epoch` を通す |
| R08 | 承認の `request_hash` の不一致を通す |
| R09 | 封のハッシュを確かめ直さない |
| R10 | 大文字と小文字の違うヘッダーの重複を通す |
| R11 | ヘッダーの値の CR・LF を通す |
| R12 | ヘッダーの値の制御文字（NUL・DEL・HTAB）を通す |
| R13 | ヘッダーの値の前の空白（折り返し）を通す |
| R14 | 呼び出し側の `host` のヘッダーを通す |
| R15 | 呼び出し側の `content-length`・`transfer-encoding` を通す |
| R16 | 認証情報と同じ名前のヘッダーが既にあっても通す |
| R17 | `allowed_headers` に無いヘッダーを通す |
| R18 | 許されていない `.`・`..` の区切りを通す |
| R19 | 許されていない `%2E`・`%2F` を通す |
| R20 | 小文字の 16 進の `%` を通す |
| R21 | `/*` の前方一致が区切りを見ない（`/v1/*` が `/v10` に当たる） |
| R22 | `allowed_methods` に無いメソッドを通す |
| R23 | `content-length` を本文の文字の数で数える（バイト数でない） |
| R24 | 組み立てでヘッダーを並べ替える |
| R25 | クエリの符号化で `/` と空白をそのまま残す |
| R26 | 登録と一致しない送信先にも認証情報を注入する |
| R27 | `request_hash` が本文を含まない |
| R28 | `request_hash` が鍵を使わない（ただの SHA-256） |
| R29 | 検査がヘッダーの値を見ない |
| R30 | 検査がパスの `%` を戻さない |
| R31 | 検査が JSON の本文の文字列を戻さない |
| R32 | 検査の理由に見つけた値を入れる |
| R33 | リクエスト全体の大きさの上限を確かめない |
| R34 | `owner` でない人の確認で `verified` にできる |
| R35 | 登録されていても `CONNECT` を通す |
| R36 | 組み立てで既定のヘッダー（`user-agent`）を足す |

## 5. 変異の結果

- 方法はこれまでの G と同じ（証拠の `mut/mutate.py`、pattern は `mut/muts_g05.py`）。
- 結果【確認：`mut/mut_uid1000.txt`・`mut/mut_uid0.txt`】：

| UID | 変異の数（4 章） | KILLED | SURVIVED | NOT APPLIED |
|---|---|---|---|---|
| 1000 | 36 | 36 | 0 | 0 |
| 0 | 36 | 36 | 0 | 0 |

| 名 | 止めた試験（最初に失敗したもの） |
|---|---|
| R01 | `test_an_unverified_destination_takes_only_public_content` |
| R02 | `test_a_verified_policy_is_valid_only_inside_its_period` |
| R03 | `test_labels_must_be_allowed_by_the_destination` |
| R04 | `test_credential_content_is_never_sent` |
| R05 | `test_unclassified_content_counts_as_confidential_and_never_goes_to_the_cloud` |
| R06・R07 | `test_deleted_content_and_a_stale_access_epoch_are_refused` |
| R08 | `test_an_approval_must_match_the_action_and_the_request` |
| R09 | `test_a_tampered_sealed_request_is_refused` |
| R10 | `test_duplicate_header_names_are_refused_whatever_their_case` |
| R11〜R13 | `test_unsafe_header_values_are_refused`（CRLF・NUL・前の空白の例） |
| R14・R15 | `test_headers_the_gateway_owns_are_refused`（`host`・`content-length` の例） |
| R16 | `test_a_header_with_the_credential_name_is_refused` |
| R17 | `test_headers_outside_the_allow_list_are_refused` |
| R18〜R21 | `test_the_path_refusals`（`a/../b`・`a%2Fb`・`a%2fb`・`/v1/filesX/a` の例） |
| R22 | `test_methods_are_upper_case_tokens_from_the_allow_list` |
| R23〜R25・R36 | `test_the_build_is_exactly_the_canonical_bytes` |
| R26 | `test_the_credential_goes_only_to_its_registered_destination` |
| R27・R28 | `test_the_request_hash_is_keyed_and_covers_the_body` |
| R29・R32 | `test_canaries_are_found_in_every_part_of_the_request` |
| R30 | `test_a_percent_encoded_canary_in_the_path_is_found` |
| R31 | `test_a_json_escaped_canary_in_the_body_is_found` |
| R33 | `test_the_size_limits` |
| R34 | `test_a_verified_policy_needs_the_owner_evidence_and_an_expiry` |
| R35 | `test_connect_and_trace_are_refused_even_when_registered[CONNECT]` |

- 変異は commit の前の作業の木で走らせた。最後の変異の写し（UID 0、R36 を当てたもの）と commit `83d1162` の `src`・`tests` を比べ、当てた 1 行のほかは同じことを確かめた【確認：`logs/mut_tree_vs_commit.txt`】。`pyproject.toml` の契約の追加は変異の時にも作業の木にあった（試験の結果に関わらない）。

## 6. 回帰と静的な検査

対象は契約の commit `1d23ce8`（コードの commit `83d1162` を含む）を、作業の木とは別の detached の checkout に出したもの【確認：`reglogs/g05_head.txt`、未 commit の変更なし】。

| 検査 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（G01 と同じ 68 ファイル）＋ G02・G03・G04・G04b・G05 の試験 | 3000 passed、rc=0 | 3000 passed、rc=0 |

- 3000 = G04b の 2818 ＋ この G の 182【確認：足し算】。既定の集合の `tests/unit/test_import_contracts.py`（本物の設定で lint-imports を走らせる）も、足した契約のまま通った。
- 静的な検査（`static.sh`、基点 `adc61a2`）：ruff check 通過、ruff format 427 files already formatted、mypy 427 source files で問題なし、lint-imports 12 kept・0 broken（足した 1 つを含む）【確認：`logs/static_1d23ce8.txt`】。
- `/tmp` は回帰の前後とも `drwxrwxrwt`（root の基点は `/tmp/g05-root/<名>`）【確認】。

## 7. 守るもの

- 守るクラス：11 SAME（`static.sh`）【確認】。
- `tests/support/` と `tests/prototypes/c6_foundation/` の差分：この G（`adc61a2..1d23ce8`）でも、`dev/pre-3a` の全体（`d99edf8..1d23ce8`）でも無し【確認】。
- 既存の本番のファイル・`src/agent_core/` は変えていない。新しいファイルは `src/agent_core_egress/` の 6 つと試験の 1 つ【確認】。
- `pyproject.toml`：契約の節の末尾に 1 つの契約（11 行）を足しただけ。既存の行（`root_packages` を含む）は変えていない【確認：diff】。足した契約は本物の木で KEPT、植えた import（`agent_core.types.model` に `import agent_core_egress.request`）で BROKEN【確認：`logs/contract_plant_check.txt`】。`tests/unit/test_import_contracts.py`（本物の設定を 4 つの package の写しで走らせる）は 66 passed。

## 8. 未確認の項目

- プロバイダーが HTTP/2 を必須にしているか（C2 5.6。この G は HTTP/1.1 だけ）。
- プロバイダーが求めるヘッダー（名前・値）と、パスの形（`%` の使い方）。実の送信先は登録していないので、`allowed_headers`・`allowed_paths` の実の値は確かめていない。
- 国際化ドメイン名の変換（IDNA）は作っていない。登録は `xn--` の形を求めるだけ（変換の依存を足さないため）。
- 検査の限界【推測】：目印を base64 などで符号化したもの、2 つの項目に分けたもの、本文の UTF-16 は見つけない。フィンガープリントは区切りの文字で分けた語ごとなので、区切りの無い長い語の中に埋めた機密は見つけない。主な守りは構造（ラベルと送信先）で、検査は補うもの（C2 5.3）。
- 乱雑さの閾値（32 文字・4.0 bit）は仮の値。16 進の鍵（1 文字 4 bit が上限）は乱雑さでは見つけにくく、フィンガープリントと形で補う。
- C2 6.2 の `request_hash` の鍵と、フィンガープリントの鍵の置き場（取り込みの時に結ぶ）。
- C1 9.4（Phase 1〜2 はローカルの偽のサーバーだけを登録できる）の強制は作っていない（登録簿の置き場と一緒に、取り込みの時に決める）。

## 9. 判断を仰ぐ点

いずれも G06 を止めるものではないので、作業を続けた。

1. `agent_core_egress` を import-linter の `root_packages` に入れていない（入れると `tests/unit/test_import_contracts.py` の写しの試験が壊れ、既存の試験を変えることになるため）。自身の import の禁止は G05 の試験の中の一時の設定で守っている。取り込みの時に、`root_packages` に足して本物の契約に移すことでよいか。
2. C1 9.5（Broker がバイト列を組み立て、Gateway がバイト列から作り直す）と C2 5.6（Gateway が CanonicalRequest から自分で組み立てる）の食い違い。この G は後の版の C2 5.6 に従った。E の文書でどちらを正とするか、明記が要る。
3. 検査の乱雑さの検査を本文に当てない（正当な本文を誤って止めやすい）とした。本文にも当てるか。
4. `unclassified` を `confidential` として扱い、ローカルの送信先には（`confidential` を許すなら）送れるとした。ローカルにも人間の確認を要するか。

## 10. 取り込む時に要る変更

- `pyproject.toml`：`root_packages` に `agent_core_egress` を足し、G05 の試験の中の一時の契約（`agent_core`・network・process・sqlite3・provider SDK を import しない）を本物の契約に移す。そのとき `tests/unit/test_import_contracts.py` の `_copy_real_package` にも `agent_core_egress` を足す。
- `request_hash` の鍵と、検査のフィンガープリントの鍵を、C2 6.2 の鍵の管理から渡す（今は引数）。
- 送信先の登録簿の保存先（今は記憶の中）と、`data_policy` を owner だけが確認済みにする経路（今は `reviewer == "owner"` の値だけで、だれが書いたかは確かめていない）。
- `Credential` の値を Gateway の認証情報の保管庫から読む結線（今は引数）。
- `src/agent_core/types/model.py` の `request_hash`（鍵の無い SHA-256）を、この G の鍵付きの `request_hash` に置き換えるか、両方を持つかを決める（G01 の 0.2-3 の行）。
- ActionDescriptor の `destinations` と `request_hash` を、この CanonicalRequest から作る結線（C1 9.5）。
- 削除の拒否リストと `access_epoch` を、記憶の削除（C2 7 章）から渡す結線。
- 送信の関門（G06）で、`egress_check` と検査を通った後にだけ `build_http11` を呼ぶ順。
- `docs/STATUS.md` は ① のものなので変えていない。
