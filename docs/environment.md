# 環境変数一覧

Render の Environment に設定する。**値はこのリポジトリに書かない。**
SID・トークン類はログイン等価なので、チャットや issue にも貼らない。

## 必須（未設定だと起動時に停止する）

| 名前 | 用途 |
|---|---|
| `DISCORD_TOKEN` | Discord Bot トークン |
| `CHANNEL_ID` | 監視対象チャンネルID |
| `SCRAPBOX_PROJECT` | Karure 保存先プロジェクト名 |
| `SCRAPBOX_SID` | Karure プロジェクト用 `connect.sid` |

## 日記（3つ揃って初めて有効）

| 名前 | 用途 |
|---|---|
| `DIARY_SCRAPBOX_PROJECT` | 日記プロジェクト名（sabiasagibrain） |
| `DIARY_SCRAPBOX_SID` | 日記プロジェクト用 `connect.sid`（Karure用とは別物） |
| `DIARY_OWNER_USER_ID` | 本人の Discord ユーザーID。DM追記の本人判定に必須 |
| `DIARY_WEBHOOK_TOKEN` | iOSショートカット用 Webhook の認証トークン |
| `DIARY_AUTOLINK` | `0` で日記本文の自動リンクを無効化（既定は有効） |
| `DIARY_REMINDER_HOUR` | 書き忘れ催促DMの時刻（JST、既定22時） |
| `DIARY_RECALL_HOUR` | 朝の振り返りDMの時刻（JST、既定8時） |

日記の自動作成は毎日0:05 JSTのみ。毎時キャッチアップは2026-12-18に
無効化済みで、再有効化しない（取得失敗を「ページ無し」と誤判定して
雛形で上書きする事故が起きたため）。

## 任意機能

| 名前 | 用途 |
|---|---|
| `GUILD_ID` | スラッシュコマンド即時反映用サーバーID |
| `CREDIT_MAPPING_PAGE` | クレジット抽出の対応表ページ名 |
| `YOUTUBE_API_KEY` | YouTube Data API キー |
| `OPENROUTER_API_KEY` | クレジット抽出・RAG質問用 |
| `GYAZO_ACCESS_TOKEN` | 画像の Gyazo アップロード用 |
| `RSS_NOTIFICATION_FEEDS` | RSS/Atom 通知フィード設定 |
| `EAGLE_BRIDGE_TOKEN` | Eagle ブリッジ認証トークン |

## ローカル側（Eagle ブリッジ、Render には不要）

`EAGLE_BOT_URL` / `EAGLE_BRIDGE_TOKEN` / `EAGLE_DOWNLOAD_DIR` / `EAGLE_MANIFEST`

## 自動設定（手で設定しない）

`PORT` / `RENDER_GIT_COMMIT` は Render が設定する。

## SID が切れたとき

症状: 保存・日記作成が失敗し、日次ヘルスチェック（毎朝8時）が警告を出す。
対処: ブラウザで Scrapbox にログインし直し、開発者ツールの
Application → Cookies → `connect.sid` の値を、Render の該当 env
（Karure用は `SCRAPBOX_SID`、日記用は `DIARY_SCRAPBOX_SID`）に貼り替えて
再デプロイする。scrapo（ミラー同期）の `SCRAPBOX_COOKIE` secret とは
別管理なので、そちらも必要なら個別に更新する。
