Research Map v4 完全無料・ローカルAI版
=====================================

この版は OpenAI API を一切使用しません。
APIキー不要。外部AI API利用料金は0円です。

無料AI要約を使うには、PCにOllamaを入れてローカルモデルを1回ダウンロードします。
モデルのダウンロードにはインターネット通信と数GB程度の保存容量が必要ですが、API課金はありません。

【Windows / VS Code】
1. Ollamaを公式サイトからインストール
2. PowerShellで:
   ollama pull qwen3:4b
3. ResearchMapフォルダで:
   python -m pip install -r requirements.txt
   python app.py
4. ブラウザで http://127.0.0.1:5000
5. 「無料ローカルAI接続済み」と出れば準備完了

【できること】
・PDF取り込み
・英語原題を保持
・日本語タイトル追加
・日本語要約
・目的 / 方法 / 結果 / 結論 / 研究上の関係
・タグ
・DOI/URL取得
・関連線と自動配置

【料金について】
Research MapからOpenAI API等の有料AI APIを呼ぶコードは削除しています。
OllamaはあなたのPC上でモデルを実行します。
電気代・インターネット回線・PC等の通常コストを除き、AI API利用料は発生しません。

【注意】
qwen3:4bは無料で軽量ですが、クラウドの大型AIより要約精度が低い場合があります。
PC性能によって解析速度が変わります。
