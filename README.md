# Social Research Bots

Bộ bot Python thu thập bài viết công khai phục vụ nghiên cứu từ **Facebook**, **Threads**, **X (Twitter)**, **Reddit**, và **Tin tức/Blog (RSS & Google News)**, tự động lọc trùng lặp và xuất ra **CSV (UTF-8-SIG chuẩn Excel tiếng Việt)** + **JSON**.

## Kiến trúc nguồn dữ liệu (Hybrid — Ổn định, không vượt anti-bot)

| Bot | Nguồn Official API (khi có token) | Nguồn Search / Public (chạy ngay) |
| --- | --- | --- |
| `FacebookBot` | Meta Graph API (`/{page_id}/posts`) | Search API (`site:facebook.com`) |
| `ThreadsBot` | Meta Threads API (`/v1.0/keyword_search`) | Search API (`site:threads.net OR site:threads.com`) |
| `LinkedInBot` | LinkedIn REST API (`/rest/posts`) | Search API (`site:linkedin.com/posts OR site:linkedin.com/pulse`) |
| `XBot` | X API v2 (`/2/tweets/search/recent`) | Search API (`site:x.com OR site:twitter.com`) |
| `RedditBot` | — | Reddit Public JSON Search (miễn phí, không cần key) |
| `RssWebBot` | — | Google News RSS + Custom RSS/Atom feeds (miễn phí) |

## Cài đặt nhanh

Project chạy được ngay bằng **Python 3.9+ stdlib** (không bắt buộc cài thêm thư viện). Nên cài thêm `ddgs` nếu dùng DuckDuckGo không cần API key:

```bash
cd social-research-bots
cp .env.example .env
# (Tùy chọn) cài thêm ddgs để tìm DuckDuckGo ổn định hơn
pip3 install -r requirements.txt
```

## Cách chạy

### 1. Chạy nhanh qua CLI
```bash
python3 run.py -q "AI Agent" -p facebook,threads,x,reddit,rss --limit 15
```

### 2. Chạy nhiều từ khóa + lọc theo ngày
```bash
python3 run.py -q "Locket Gold" -q "ứng dụng ảnh" -p facebook,threads,reddit --since 2026-01-01 --format both
```

### 3. Chạy theo file chiến dịch nghiên cứu (`config.json`)
```bash
cp config.example.json my_campaign.json
python3 run.py --config my_campaign.json --out-dir output
```

## Cấu hình API Key (Khuyến nghị cho Facebook / Threads / X)

Mở file `.env` và điền 1 trong các key sau:
- **`SERPER_API_KEY`** *(khuyến nghị)*: Đăng ký miễn phí 2,500 lượt tìm tại [serper.dev](https://serper.dev) — lấy kết quả Google cho `site:facebook.com`, `site:threads.net`, `site:x.com` rất nhanh và chính xác.
- **`GOOGLE_CSE_API_KEY` + `GOOGLE_CSE_CX`**: Google Custom Search (100 lượt/ngày miễn phí).
- **`THREADS_ACCESS_TOKEN` / `META_ACCESS_TOKEN` / `X_BEARER_TOKEN`**: Khi có token từ Meta Developer / X Developer Portal, bot tự động gọi Official API trước để lấy đủ nội dung bài viết và tương tác (`likes`, `comments`, `shares`).

## Tích hợp Telegram Bot (Điều khiển trực tiếp & Theo dõi tự động)

### Bước 1: Tạo bot trên Telegram (1 phút)
1. Mở Telegram, tìm **@BotFather** → gửi `/newbot` → đặt tên & username cho bot → copy **Bot Token**.
2. Dán token vào file `.env`:
   ```env
   TELEGRAM_BOT_TOKEN=123456789:ABCdef...
   ```

### Bước 2: Chạy Telegram Bot tương tác
```bash
python3 telegram_bot.py --limit 10 --watch-interval 60
```
Sau đó mở chat với bot của bạn trên Telegram:
- Gửi `/id` để lấy **Chat ID** (nên dán vào `TELEGRAM_CHAT_ID` và `TELEGRAM_ALLOWED_CHAT_IDS` trong `.env` để khóa quyền chỉ riêng bạn dùng).
- Gửi `/search AI Agent` (hoặc `/fb`, `/threads`, `/x`, `/reddit`, `/rss`) → bot tự tìm và trả tóm tắt + file **CSV & JSON** trực tiếp trong chat.
- Gửi `/watch AI Agent` → bot lưu vào danh sách theo dõi, tự động quét mỗi 60 phút (hoặc gõ `/scan` để quét ngay) và **chỉ gửi bài viết mới chưa từng gửi**.

### Hoặc đẩy kết quả từ CLI lên Telegram
```bash
python3 run.py -q "AI Agent" -p facebook,threads,linkedin,reddit,rss --notify-telegram
```

## Chạy tự động 24/7 không cần mở máy

### Cách 1: GitHub Actions (Miễn phí — chạy định kỳ mỗi sáng gửi Telegram)
1. Push thư mục `social-research-bots` lên một repo GitHub riêng (để `.github/workflows/research-schedule.yml` nằm ở gốc repo).
2. Vào **Settings → Secrets and variables → Actions → New repository secret**, thêm:
   - `TELEGRAM_BOT_TOKEN` và `TELEGRAM_CHAT_ID` (bắt buộc)
   - `SERPER_API_KEY` (khuyến nghị cho Facebook/Threads/LinkedIn/X)
3. Tạo file `config.json` (copy từ `config.example.json`) với danh sách từ khóa nghiên cứu của bạn.
4. Bot tự chạy **08:00 sáng (VN)** hàng ngày, gửi kết quả + CSV/JSON về Telegram và lưu artifact 14 ngày. Bạn cũng có thể bấm **Actions → Scheduled Social Research Bot → Run workflow** để chạy ngay với từ khóa bất kỳ.

### Cách 2: Deploy Telegram Bot 24/7 lên Cloud (Railway / Render / VPS Docker)
- **Railway**: Kết nối repo GitHub → Railway tự nhận `Dockerfile` / `Procfile` → điền biến môi trường (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_CHAT_IDS`, `SERPER_API_KEY`) → chạy 24/7.
- **Render**: Chọn **New → Blueprint** và trỏ tới repo (tự đọc `render.yaml`) → điền env vars → deploy Background Worker.
- **VPS / Docker**:
  ```bash
  cp .env.example .env  # điền token & key
  docker compose up -d --build
  ```

## Chạy kiểm thử (Unit Tests)

```bash
python3 -m unittest discover -s tests -v
```
