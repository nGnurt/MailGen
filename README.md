# MailGen

Sinh địa chỉ email ngẫu nhiên (tên tiếng Anh) trên **domain của bạn** để test phần mềm, rồi đọc thư,
mã OTP và link kích hoạt qua web, API hoặc CLI. App không tạo tài khoản Gmail hay tài khoản ở dịch vụ nào khác.

## Chạy trên máy (Python 3.10+, Docker)

    python -m venv .venv
    source .venv/bin/activate          # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    docker compose up -d               # Mailpit
    uvicorn --factory mailgen.api:create_app

Chế độ dev (tự tải lại trình duyệt khi sửa giao diện, tự khởi động lại server khi sửa `.py`): `python dev.py`.

Mở http://127.0.0.1:8000 (tài liệu API: /docs). Cấu hình ứng dụng cần test gửi SMTP tới `localhost:1025`.

Thử nhanh:

    python -m mailgen.cli new -n 3 -l signup-test
    python send_test_mail.py <địa-chỉ-vừa-tạo>
    python -m mailgen.cli otp <địa-chỉ-vừa-tạo>

## Cấu hình (biến môi trường)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| MAIL_DOMAIN | (trống) | domain riêng của địa chỉ sinh ra (một domain). Không đặt gì thì dùng domain thêm trên trang admin hoặc mail.tm |
| MAIL_DOMAINS | (trống) | nhiều domain, cách nhau bởi dấu phẩy; nếu đặt thì thay cho `MAIL_DOMAIN` |
| DOMAIN_CHECK_HOURS | 6 | chu kỳ kiểm tra MX của các domain; `0` = tắt kiểm tra định kỳ |
| ADDRESS_TTL_DAYS | 7 | số ngày một địa chỉ mới tồn tại trước khi tự xoá (7–10); người tạo có thể chọn khác trong khoảng này |
| DB_PATH | mailgen.db | file SQLite |
| DATABASE_URL | (trống) | Postgres/Supabase `postgresql://…`; khi có thì dùng thay cho `DB_PATH` |
| MAILPIT_URL | http://localhost:8025 | để trống nếu không dùng Mailpit |
| API_KEY | (trống) | nếu đặt, mọi `/api/*` cần header `X-API-Key` |
| INGEST_TOKEN | (trống) | bật `/ingest` cho Cloudflare; bắt buộc kèm API_KEY |

## Tài khoản và API key

- **Chế độ mở:** chưa đặt `API_KEY` và chưa có người dùng nào thì ai cũng dùng được. Tạo người dùng đầu tiên (trang `/admin`, tab *Users*) sẽ biến họ thành admin và khoá API sau key của họ; key chỉ hiện một lần.
- **`API_KEY` trong môi trường** luôn là khoá admin tối cao (dùng để khôi phục nếu mất key). Nó không có hồ sơ riêng.
- **Đăng nhập:** `/login` (tên đăng nhập + mật khẩu, hoặc dán API key), `/register` để tự đăng ký (luôn là user thường, chỉ mở khi đã có admin). Phiên đăng nhập hết hạn sau 7 ngày; sai mật khẩu 5 lần trong 5 phút sẽ bị chặn tạm.
- **Tạo/đặt lại mật khẩu từ dòng lệnh:** `MAILGEN_PASSWORD=... python -m mailgen.cli user <tên> --role admin` (bỏ biến thì sẽ hỏi mật khẩu).
- **Hai giao diện riêng theo vai trò:** người dùng thường vào `/` (địa chỉ, hộp thư, tài khoản/key của mình); admin vào `/admin` (quản lý người dùng & key, thống kê, dọn dẹp). Vào nhầm trang sẽ tự chuyển sang trang đúng; quyền thật vẫn do API kiểm tra.
- Admin tạo/sửa/khoá/xoá người dùng và cấp key cho họ. Người dùng thường tự sửa tên/email và tạo/thu hồi key của mình.
- Mỗi địa chỉ thuộc về người tạo; người dùng thường chỉ thấy địa chỉ của mình, admin thấy tất cả. Địa chỉ tạo trước khi có tài khoản chỉ admin thấy.
- Key lưu dạng băm SHA-256, gửi trong header `X-API-Key`. Endpoint: `/api/me`, `/api/users`, `/api/users/{id}/keys` (xem `/docs`).

CLI và server phải dùng cùng `DB_PATH` (hoặc cùng `DATABASE_URL`).

## Phân trang

Mọi API GET trả danh sách đều phân trang, **mặc định 5 mục mỗi lần gọi**. Gồm:
- `/api/addresses`, `/api/addresses/{a}/messages`;
- `/api/users`, `/api/users/{id}/keys`;
- `/api/domains`, `/api/history`.

Kết quả luôn có dạng:

    {"items": [...], "total": 23, "limit": 5, "offset": 0}

- `?offset=5` lấy trang kế tiếp. `?limit=` đổi số mục mỗi trang, từ 1 đến 100 (giao diện chỉ dùng 100 cho ô chọn domain).
- `/api/domains` của admin có thêm `usable` (số domain còn dùng được) và `mailtm`, tính trên **mọi** trang.
- Số liệu tổng cho trang Hệ thống lấy từ `GET /api/stats`, không cần tải cả danh sách.
- Danh sách và tổng số lấy trong một câu SQL, nên phân trang không tốn thêm lượt gọi database.

`POST` (tạo địa chỉ, kiểm tra domain…), `/latest` và các file CSV vẫn trả đầy đủ như trước.

## Nhiều domain và dự phòng khi domain hỏng

- Khai báo bằng `MAIL_DOMAINS=mail-a.com,mail-b.net`, hoặc admin thêm trên trang `/admin` → tab *Hệ thống* → *Domain nhận thư*. Domain trong biến môi trường chỉ được thêm vào lần đầu; sau đó admin tự bật, tắt hoặc gỡ trên giao diện.
- **Tự động chuyển sang domain dự phòng:** khi tạo địa chỉ ở chế độ *Tự động*, MailGen chọn ngẫu nhiên trong các domain **đang bật và không hỏng**. Domain hỏng tự bị loại; sửa xong thì lần kiểm tra sau nó tự được dùng lại.
- **Domain bị coi là hỏng** khi bản ghi DNS trả lời rõ ràng rằng: domain không tồn tại, không có MX (kể cả "null MX"), hoặc MX không trỏ về Cloudflare (khi dùng `INGEST_TOKEN`). Việc kiểm tra dùng DNS-over-HTTPS của Cloudflare, chạy khi khởi động, định kỳ, và khi admin bấm *Kiểm tra ngay*. Nếu chính việc tra DNS bị lỗi (mất mạng) thì trạng thái cũ được giữ nguyên, không loại nhầm domain.
- Domain nội bộ (`.local`, `.test`, `.localhost`…) dùng với Mailpit không được kiểm tra và luôn được coi là dùng được.
- **Giới hạn:** dự phòng chỉ áp dụng cho địa chỉ **tạo mới**. Địa chỉ đã tạo trên domain hỏng sẽ không nhận được thư cho đến khi domain được sửa, vì website bạn đang test đã ghi nhận đúng địa chỉ đó.
- Trang admin cảnh báo khi chỉ còn một domain dùng được, hoặc không còn domain nào.
- CLI: `python -m mailgen.cli domains --check` (xem tình trạng), `python -m mailgen.cli new -d mail-b.net` (chọn domain cụ thể), `--remove <domain>` (gỡ domain; địa chỉ và thư cũ được giữ, cấu hình không tự thêm lại).

## Domain miễn phí của mail.tm

Không cần mua domain: bấm **Dùng domain miễn phí của mail.tm** (trang `/admin` → *Hệ thống*) hoặc chạy `python -m mailgen.cli domains --mailtm`.

- MailGen tạo hộp thư qua [API công khai của mail.tm](https://docs.mail.tm) và đọc thư/OTP qua API đó; thư hiện trong MailGen như các địa chỉ khác.
- Danh sách domain lấy trực tiếp từ mail.tm và được kiểm tra lại định kỳ. Domain mà mail.tm ngừng cung cấp sẽ bị đánh dấu *Hỏng*, và các domain còn lại tự gánh thay. Nếu mail.tm không phản hồi lúc tạo ở chế độ *Tự động*, MailGen chuyển sang domain khác.
- mail.tm bỏ dấu chấm trong tên hộp thư và từ chối một số tên; MailGen dùng đúng địa chỉ mail.tm trả về và tự bốc tên khác khi bị từ chối.
- **Điều khoản của mail.tm:** miễn phí, giới hạn 8 request/giây mỗi IP (MailGen tự giãn nhịp); không dùng cho việc phạm pháp, không bán lại, không dựng proxy cho API của họ; **phải có link ghi nguồn tới mail.tm**, giao diện tự hiện dòng này khi có domain mail.tm.
- Nhiều website chặn domain email tạm. Muốn ổn định lâu dài, hãy kết hợp với domain riêng qua Cloudflare.
- Mật khẩu ngẫu nhiên của từng hộp thư mail.tm được lưu trong SQLite (bảng `provider_accounts`) để đọc thư; hãy bảo vệ file DB.

## Dùng trong test tự động

    import httpx
    api = httpx.Client(base_url="http://127.0.0.1:8000/api", timeout=40)
    addr = api.post("/addresses", json={"count": 1}).json()[0]["address"]
    # ... cho ứng dụng đăng ký bằng addr ...
    code = api.get(f"/addresses/{addr}/latest", params={"wait": 30}).json()["codes"][0]

`latest` trả thư mới nhất đang có, nên mỗi lượt test hãy tạo địa chỉ mới.

## Nhận thư thật qua Cloudflare Email Routing

1. Domain dùng DNS của Cloudflare; bật Email Routing (nên dùng domain riêng cho test vì MX sẽ trỏ về Cloudflare).
2. Đưa app ra HTTPS (server hoặc Cloudflare Tunnel). Đặt `MAIL_DOMAIN`, `API_KEY`, `INGEST_TOKEN` (chuỗi ngẫu nhiên dài), `MAILPIT_URL=`.
3. Tạo Worker từ `cloudflare/worker.js`, đặt `INGEST_URL` và secret `INGEST_TOKEN`.
4. Trong Email Routing, đặt quy tắc **Catch-all** gửi tới Worker đó.
5. Muốn có domain dự phòng: lặp lại bước 1 và 4 cho từng domain, **dùng chung một Worker**, rồi thêm domain đó vào `MAIL_DOMAINS` hoặc trên trang admin.

Thư gửi tới địa chỉ chưa tạo trong app sẽ bị bỏ qua.

## Database: SQLite hoặc Supabase (Postgres)

Mặc định MailGen lưu vào file SQLite (`DB_PATH`). Đặt `DATABASE_URL` thì app dùng Postgres, ví dụ Supabase. Code và bảng giống hệt nhau; khi khởi động, app tự tạo bảng nếu chưa có.

1. Tạo project trên Supabase, rồi lấy connection string ở **Connect → Transaction pooler** (cổng `6543`):

       postgresql://postgres.<project-ref>:<mật-khẩu-db>@aws-0-<region>.pooler.supabase.com:6543/postgres

   Dùng pooler, không dùng "Direct connection" (`db.<ref>.supabase.co:5432`): địa chỉ đó chỉ có IPv6, và Vercel không kết nối được. Nếu mật khẩu có ký tự đặc biệt (`@ : / # ?`), hãy mã hoá URL cho nó.
2. Chép dữ liệu đang có (tài khoản, domain, địa chỉ, thư) từ SQLite lên:

       DATABASE_URL="postgresql://…" python -m mailgen.cli import-sqlite mailgen.db

   Chạy lại lần nữa cũng không sao: dòng đã có sẽ được bỏ qua.
3. Đặt `DATABASE_URL` cho server, ví dụ trong Environment Variables của Vercel.

Các bảng được bật **Row Level Security** và không có policy nào. Supabase công khai schema `public` qua REST API bằng "anon key"; RLS chặn API đó đọc mật khẩu băm, phiên đăng nhập và API key. MailGen kết nối bằng chủ sở hữu bảng nên không bị ảnh hưởng. Đừng tạo policy cho các bảng này.

Muốn chạy lại toàn bộ test trên Postgres:

    docker run -d --name mailgen-pg -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 postgres:17-alpine
    TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/postgres python -m pytest -q

## Deploy lên Vercel

Vercel tìm biến FastAPI `app` trong `app.py` ở thư mục gốc. File này chỉ gọi `create_app()`. Trên Vercel cần đặt:

- `DATABASE_URL`: Supabase (xem mục trên). Thiếu biến này thì app ghi vào `/tmp/mailgen.db`; thư mục này bị xoá mỗi khi Vercel thay instance, nên tài khoản và địa chỉ sẽ mất.
- `API_KEY`: một chuỗi bí mật dài. Nếu database trống mà không có `API_KEY`, app chạy ở chế độ mở: ai truy cập cũng là admin.

**Vùng chạy (region):** `vercel.json` đặt function ở `sin1` (Singapore), cùng vùng với Supabase `ap-southeast-1`. Mỗi câu SQL là một lượt đi về giữa function và database: nếu để function ở Mỹ (`iad1`, mặc định) thì mỗi lượt mất khoảng 0,2 giây và một API có thể tốn vài giây. Nếu project Supabase của bạn ở vùng khác, hãy đổi `regions` cho khớp (ví dụ `hnd1` Tokyo, `fra1` Frankfurt, `iad1` Mỹ).

`DOMAIN_CHECK_HOURS` mặc định là `0` trên Vercel, vì serverless không giữ tiến trình chạy nền. Muốn kiểm tra MX, bấm "Kiểm tra ngay" trên trang admin.

## Hết hạn địa chỉ và lịch sử

Mỗi địa chỉ có hạn dùng 7–10 ngày: mặc định `ADDRESS_TTL_DAYS`, hoặc chọn ở ô "Hết hạn sau" khi tạo,
hoặc gửi `ttl_days` trong `POST /api/addresses`.
- Hết hạn là địa chỉ ngừng hoạt động ngay: không còn trong danh sách, không xem được thư, thư mới tới bị bỏ.
- Sau đó địa chỉ bị xoá hẳn khỏi database cùng toàn bộ thư. Việc xoá chạy kèm các request API, tối đa
  5 phút một lần, vì Vercel không có tiến trình chạy nền. Muốn xoá ngay: `python -m mailgen.cli purge`.

Bảng `address_history` giữ lại một dòng cho mọi địa chỉ từng tạo, kể cả sau khi địa chỉ bị xoá. Dòng đó
ghi địa chỉ, domain, nhãn, người tạo, ngày tạo, hạn dùng, ngày xoá, lý do (`expired` / `deleted` / `cleanup`),
người xoá và số thư lúc xoá. Tên người tạo được lưu lại tại thời điểm tạo, nên vẫn còn sau khi tài khoản bị xoá.
- Admin xem ở tab **Lịch sử**: tìm theo địa chỉ, người tạo hoặc nhãn, lọc trạng thái, xuất CSV.
- Qua API: `GET /api/history?q=&status=all|active|deleted&limit=&offset=` và `GET /api/history.csv`.
- Qua CLI: `python -m mailgen.cli history -q ann --status deleted`.

Database đang có dữ liệu được nâng cấp tự động ở lần khởi động đầu: địa chỉ cũ nhận hạn = ngày tạo + 7 ngày
và được ghi vào lịch sử.

## Dọn dữ liệu

    python -m mailgen.cli cleanup --days 7

Lệnh này xoá trong database của app (lịch sử vẫn giữ, ghi lý do `cleanup`), không xoá thư gốc trong Mailpit.

## Test

    python -m pytest -q
