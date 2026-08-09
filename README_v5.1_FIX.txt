v5.1 修正
PDFアップロード時の SQLite エラー
  sqlite3.OperationalError: 6 values for 2 columns
を修正しました。

原因:
paper_text は card_id と text の2列なのに、v5生成時の置換で VALUES の ? が6個になっていました。

正しいSQL:
INSERT OR REPLACE INTO paper_text(card_id,text) VALUES(?,?)

その他のv5方針は維持:
・英語原題、著者、発行年、日本語要約、タグ、研究目的、方法・条件、主な結果、結論、研究マップ上の関係
・ローカルAIによる整理
・関係線の自動生成
・あとから内容、タグ、色、図形、線、配置を編集
・付箋/図形追加
