Research Map v6 — PCでAI解析 + Renderでスマホ閲覧

【PC】
1. python app.py
2. PDFを入れてOllamaでAI解析
3. カード・色・線・10項目を必要に応じて編集
4. 「📦 スマホ閲覧用データを書き出す」
5. research_map_render_data.zip が保存される

【Render】
GitHubへこのフォルダを置き、RenderでWeb Serviceとしてデプロイ。
Build Command:
  pip install -r requirements.txt
Start Command:
  gunicorn app:app

RenderのURLをスマホで開く。
「Render側で読み込み」でPCから書き出した research_map_render_data.zip を選択し、
「📥 読み込む」を押す。

【重要】
・Render側ではPCのOllamaは使えません。AI解析はPCで行います。
・Renderの無料Web Serviceのローカル保存は永続ストレージとして保証されません。
  再デプロイ/再起動等で読み込んだDB/PDFが失われる可能性があります。
・その場合はPC版から書き出したZIPを再度読み込めば復元できます。
・公開URLを知る人が見られる構成です。機密性の高い未公開論文・社内資料は公開しないでください。
・PC版のresearch_map.dbとuploadsが原本です。
