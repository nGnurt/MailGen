# Báo cáo kiểm tra thiết kế — MailGen (trước khi sửa)

| Mục | Giá trị |
|---|---|
| Đối tượng | Giao diện web MailGen: `/`, `/admin`, `/login`, `/register` |
| Loại đầu vào | Mã nguồn HTML/CSS/JS, có chạy thử trên Edge headless (desktop và 375px) |
| Công nghệ | HTML/CSS/JS thuần, không dùng framework |
| Độ tin cậy | Cao |
| Phạm vi | `mailgen/static/`: 10 file, khoảng 1.090 dòng |
| Ngày | 15/12/2026 |
| Thiết lập | Kiểm tra toàn diện · Giai đoạn bàn giao cho dev · WCAG AA |
| Mức dùng token | màu 91% (144 chỗ dùng biến / 14 chỗ hardcode `#fff`) · bo góc 71% · khoảng cách 0% |

## Điểm

| Thang | Điểm |
|---|---|
| Tổng thể | **0/100**: 100 − (4 × 12) − (2 × 8) − (8 × 4) − (4 × 1) |
| Khả năng tiếp cận (hạng mục 2, 6, 7, 15, 16) | **30/100**: có vi phạm chuẩn pháp lý (WCAG) |
| Đạo đức | **100/100** |
| Khả dụng (heuristic Nielsen) | **75/100** |

Điểm rớt xuống 0 chủ yếu vì 4 lỗi chặn (Blocker), trong đó 3 lỗi là do giá trị màu trong bảng tông màu `THEMES`.

Độ tương phản được tính bằng công thức WCAG cho 14 cặp màu chữ/nền × 10 chế độ (5 tông × sáng/tối).

## 🚫 Lỗi chặn: vi phạm WCAG AA, phải sửa trước khi phát hành

| # | Lỗi | Vị trí | Cách sửa | Căn cứ |
|---|---|---|---|---|
| B1 | Màu coral không đủ tương phản theo cả hai chiều. Chữ coral trên nền sáng chỉ đạt 2,82–4,24:1 ở 4 tông sáng. Chữ trắng trên nền coral chỉ đạt 2,55–4,24:1 ở 9/10 chế độ. | `.status`, `.danger`, `.badge.off`, tab/nút đang chọn ở trang admin | Tách thành token `--danger` (dùng cho chữ) và nền coral tối hơn (dùng làm nền cho chữ trắng) | WCAG 1.4.3 |
| B2 | Token `--blue` hỏng ở một số tông. Chữ link chỉ đạt 1,24:1 ở graphite tối và 3,36–4,18:1 ở 4 chế độ khác. Chữ trắng trên nền xanh chỉ đạt 3,09–4,18:1 ở lagoon và sunset. | `.link`, `.auth .alt a`, `.avatar`, `.code` | Thêm token `--link`, chỉnh lại giá trị `blue` | WCAG 1.4.3 |
| B3 | Viền ô nhập và nút so với nền thẻ chỉ đạt 1,85:1 ở soft tối và 2,56:1 ở graphite tối | token `--edge` | Làm sáng `edge` cho đạt ≥ 3:1 | WCAG 1.4.11 |
| B4 | Không dùng bàn phím để chọn được hàng địa chỉ và hàng người dùng: `<li onclick>` không có `tabindex`/`role` | `mail.js:30`, `admin.js:9` | Thêm `tabIndex=0`, `role="button"`, và xử lý phím Enter/Space | WCAG 2.1.1 |

## 🔴 Lỗi nghiêm trọng

| # | Lỗi | Vị trí | Cách sửa |
|---|---|---|---|
| C1 | Không có trạng thái "đang xử lý": nút gửi không bị khoá trong lúc chờ server (bấm "Tạo địa chỉ" hai lần sẽ tạo trùng địa chỉ), danh sách hiện khung trống trong lúc tải | `core.js` `run`, `mail.js`, `auth.js`, `account.js` | Khoá nút và đặt `aria-busy` trong lúc gửi, hiện "Đang tải…" khi tải danh sách |
| C2 | Nút Xoá từng địa chỉ xoá ngay, không hỏi lại | `mail.js:37` | Thêm hộp xác nhận có nêu tên địa chỉ |

## 🟡 Cảnh báo

- **W1** Lỗi từ server hiện nguyên văn tiếng Anh dù giao diện đang ở tiếng Việt, và chỉ hiện ở dòng trạng thái đầu trang, cách xa form.
- **W2** Có 10 cỡ chữ (11 → 22px), nhiều cặp chỉ lệch 0,5px. Badge dùng 11px, dưới mức tối thiểu 12px.
- **W3** Khoảng cách không theo lưới 4/8px (18, 22, 14, 10, 9, 5, 3px) và chưa có token khoảng cách.
- **W4** Vùng bấm nhỏ hơn 44px trên điện thoại: nút `.small` 32px, tab 38px, nút EN/VI 36px, checkbox 20px.
- **W5** Người dùng chỉ biết yêu cầu mật khẩu (tối thiểu 8 ký tự) sau khi bấm gửi và bị lỗi.
- **W6** 14 chỗ hardcode `#fff`, các nút trên header vẫn trắng chói ở chế độ tối.
- **W7** Tab thiếu `aria-controls`/`tabpanel` và không di chuyển được bằng phím mũi tên.
- **W8** Không có link "Bỏ qua tới nội dung chính" (skip link).

## 🟢 Gợi ý

- Các ký tự `↻ ＋ ▾` bị trình đọc màn hình đọc thành tiếng.
- Tab đang mở không lưu trên URL, tải lại trang là quay về tab mặc định.
- Ô username trên điện thoại tự viết hoa chữ đầu (thiếu `autocapitalize="none"`).
- Style nút "danger" bị khai báo lặp ở hai chỗ.

## ✅ Điểm làm tốt

- Hệ token màu bài bản: đổi tông màu hay sang chế độ tối chỉ là thay giá trị biến.
- Mỗi form có đúng một nút chính. Trang admin có ngôn ngữ thị giác riêng, không nhầm với trang user.
- Mọi ô nhập đều có label hiển thị, có đủ `autocomplete` và `type` đúng.
- Hiệu ứng 150ms ease-out, tôn trọng thiết lập giảm chuyển động. Ở 375px không có cuộn ngang.

---
*Design Auditor Skill v1.2.13 · Mã nguồn + chạy thử trên trình duyệt · Độ tin cậy cao*

---

# Kết quả sau khi sửa (cùng ngày)

| | Trước | Sau |
|---|---|---|
| Tổng thể | 0/100 | **98/100**: 100 − (2 × 1). Chỉ còn 2 gợi ý nhỏ |
| Khả năng tiếp cận | 30/100 | **98/100** |
| Đạo đức | 100/100 | 100/100 |
| Khả dụng | 75/100 | **100/100** |

**Cách kiểm chứng:**
- Đo lại tương phản: 180/180 cặp màu (18 cặp × 10 chế độ) đều đạt WCAG AA.
- Chạy thử E2E trên Edge headless qua CDP, dùng bản sao database. Thao tác bằng bàn phím thật, có bắt hộp thoại xác nhận.
- 24/24 test pytest qua.

Lưu ý: lần kiểm tra lại này chỉ xác minh những mục đã sửa, cộng với một lượt soát ảnh chụp. Đây không phải một lần audit đầy đủ lại từ đầu.

| # | Đã sửa | Cách kiểm chứng |
|---|---|---|
| B1 | Thêm token `--danger` (dùng cho chữ) và làm trầm `--coral` (dùng làm nền cho chữ trắng) ở cả 10 chế độ | Thấp nhất 4,61:1 |
| B2 | Thêm token `--link`; làm trầm `--blue` ở lagoon và sunset; graphite tối dùng màu vàng làm link | Thấp nhất 4,61 (chữ trắng trên xanh) / 4,63 (link) |
| B3 | Làm sáng `--edge` ở soft tối và graphite tối | Thấp nhất 3,11:1 |
| B4 | Hàng địa chỉ và hàng người dùng: `tabIndex=0`, `role=button`, xử lý Enter/Space, `aria-current` | Enter mở hộp thư; Space chọn người dùng |
| C1 | `submitForm`/`busyClick` khoá nút trong lúc gửi, đặt `aria-busy`, hiện "Đang tải…" | Bấm "Tạo" 3 lần chỉ tạo 1 địa chỉ |
| C2 | Hỏi xác nhận trước khi xoá một địa chỉ, có nêu tên | Bấm Huỷ thì không mất gì |
| W1 | Dịch lỗi từ server và lỗi kiểm tra dữ liệu sang EN/VI, hiện ngay trong form | "Mật khẩu hiện tại không đúng." hiện ngay dưới form |
| W2 | 5 cỡ chữ dạng token (`--fs-1..5`), badge 12px | Không còn giá trị px lẻ cho cỡ chữ |
| W3 | Token khoảng cách theo lưới 4px (`--sp-*`) | 116 chỗ dùng token, 60 giá trị lẻ được làm tròn |
| W4 | Nút và checkbox ≥ 44px trên điện thoại | Ở 375px không còn nút nào dưới 44px |
| W5 | Gợi ý "Tối thiểu 8 ký tự" (có `aria-describedby`) | Hiện ngay từ đầu, trước khi bấm gửi |
| W6 | Thay toàn bộ `#fff` bằng token `--on-accent` / `--control-*` | Còn 0 chỗ hardcode |
| W7 | Tab có `aria-controls`, `tabpanel`, roving tabindex, phím ← → Home End | Phím mũi tên chuyển tab, focus chạy đúng |
| W8 | Thêm skip link | Tab đầu tiên vào skip link, Enter đưa tới `#main` |
| T1–T4 | Ký tự trang trí do CSS vẽ (ẩn với trình đọc màn hình); tab lưu trên URL (`#account`); username tắt tự viết hoa; gộp style `.danger` | Tải lại trang vẫn giữ tab |
| Thêm | Nút "Làm mới" trên thanh Hộp thư có chữ navy trên nền tối, gần như vô hình ở chế độ tối. Bản audit trước **bỏ sót** lỗi này | Đã sửa bằng token `--control-*` |

**Còn lại (gợi ý nhỏ):**
- Lỗi mới hiện ở cấp form (live region), chưa gắn vào từng ô nhập.
- Hàng `<li role="button">` mất ngữ nghĩa danh sách với trình đọc màn hình.
