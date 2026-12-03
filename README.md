# KOC Campaign & Engagement Tracker (TikTok • Facebook • Instagram)

Web App quản lý chiến dịch KOC đa nền tảng, hỗ trợ:
- Quản lý nhiều **Dự án (Campaigns)** độc lập.
- Dán link bài đăng hoặc kênh **TikTok, Facebook, Instagram** (có thể nhập kèm chi phí booking).
- **Main Dashboard** hiển thị chỉ số tổng (**Total Views, Total Engagement, Avg ER%, Tổng chi phí, Blended CPM**) + biểu đồ so sánh **D+3 vs D+7**.
- Tự động chốt số liệu mốc **D+3 (+72h)** và **D+7 (+168h)**, tính % tăng trưởng và xuất báo cáo **Excel (.xlsx)**.

## Cách chạy Web App
1. Mở file `.env` và dán `APIFY_TOKEN=` (lấy miễn phí $5/tháng tại https://console.apify.com/settings/integrations).
2. Chạy server:
   ```powershell
   cd D:\koc-tracker
   .\.venv\Scripts\python.exe app.py
   ```
3. Mở trình duyệt vào: **http://127.0.0.1:8000**
   *(Bạn có thể bấm nút **"Tạo dự án mẫu (Demo)"** ngay trên giao diện để xem thử Dashboard đầy đủ trước khi dán token).*
