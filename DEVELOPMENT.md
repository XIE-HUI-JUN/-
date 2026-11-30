# 基金監測中心 v0.1

獨立實作，私人專案。首頁不是已上線服務。不要公開專案或資料，除非使用者明確同意。

本機預覽（在專案目錄）：
```
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python -m http.server 8000 --bind 127.0.0.1
```
瀏覽 http://127.0.0.1:8000/ 。

持股來源：funds.json 內只有一個待驗證的 MoneyDJ URL；其他基金尚待逐一確認。取得資料擷取授權並驗證表格格式後才設定 ENABLE_MONEYDJ=1 並執行 python refresh.py。預設不擷取 MoneyDJ。失敗保留原持股，不填入假資料。交易所 MIS 行情與上市櫃名稱對照尚待實際連線驗證；目前無行情備援。非交易日不沿用舊報價假裝今日行情。

貢獻度是已取得行情的前十大持股對基金的估計百分點貢獻，不是淨值報酬。覆蓋率分母是已揭露前十大持股合計權重。

待完成：核對完整基金清單及來源、持股解析實測、行情備援、排程部署、私有網站存取方式。GitHub Pages 私人 repo 不保證私人網站；不自動啟用 Pages。
