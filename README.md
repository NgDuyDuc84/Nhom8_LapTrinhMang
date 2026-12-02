# NetGuard

Ứng dụng giám sát mạng LAN IPv4 trên Windows 10/11, có giao diện và chế độ dòng lệnh.

## Cài đặt và chạy

Cài Python 3.11 trở lên, sau đó mở PowerShell tại thư mục dự án.
Ứng dụng dùng API mạng có sẵn của Windows, **không cần cài Npcap**:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

`requirements.txt` là danh sách thư viện duy nhất, chia thành ba mục: chạy ứng dụng,
kiểm thử/kiểm tra mã và đóng gói EXE. Lệnh trên cài đầy đủ cả ba nhóm.

- Mở **Mo_NetGuard.cmd** và chọn **Yes** khi Windows hỏi quyền để bắt đầu giám sát.
- Mở **Mo_LichSu.cmd** để xem lịch sử, sao lưu và xuất báo cáo mà không bật dịch vụ giám sát.
- Đóng cửa sổ bằng **X** hoặc **Alt+F4** để thoát và dừng các dịch vụ.
- Nếu không mở được, xem `logs/startup.log`; lỗi khi chạy nằm ở `logs/netguard.log`.

Trong giao diện, bấm **Làm mới mạng** để quét/đo lại. Đánh dấu các thiết bị quen thuộc là **Tin cậy**, rồi chọn **Công cụ → Hoàn tất thiết lập / Bật cảnh báo**. Mở **Công cụ → Cài đặt** để chọn card, dải quét và ngưỡng đo; thay đổi cấu hình có hiệu lực sau khi mở lại.

Có thể chạy bằng dòng lệnh trong terminal có quyền thích hợp:

```powershell
.\.venv\Scripts\python.exe main.py --cli scan
.\.venv\Scripts\python.exe main.py --cli monitor
.\.venv\Scripts\python.exe main.py --cli baseline
.\.venv\Scripts\python.exe main.py --cli diagnose
.\.venv\Scripts\python.exe main.py --cli trace 1.1.1.1
```

## Xuất file EXE trên Windows

Có hai phiên bản để chọn:

| File | Cách sử dụng |
| --- | --- |
| `output/NetGuard.exe` | Chạy trực tiếp, không cần Npcap; giám sát IP/MAC định kỳ qua Windows. |
| `output/NetGuardSetup.exe` | Cài bản Full và tạo lối tắt. Nếu thiếu Npcap, tự tải từ trang chính thức và mở trình cài để người dùng xác nhận. |
| `output/NetGuardFull.exe` | Bản Full chạy trực tiếp trên máy đã có Npcap; khôi phục quét và nghe gói ARP thụ động. |

Hai bản dùng cùng giao diện, nhưng lưu dữ liệu cạnh EXE tương ứng. Chế độ
`--history` của cả hai bản không bật dịch vụ giám sát.

Chạy tại thư mục dự án sau khi đã tạo `.venv`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
```

Để tạo cả hai bản và bộ cài:

```powershell
powershell -ExecutionPolicy Bypass -File .\build_exe.ps1 -Edition All
```

`-Edition Full` chỉ build bản Full; `-Edition Setup` build lại bộ cài sau khi đã
có `output/NetGuardFull.exe`. Bộ cài xác minh SHA256 của chương trình được nhúng,
chép vào thư mục do người dùng chọn, giữ dữ liệu cũ và tạo lối tắt Desktop/Start Menu.

Npcap 1.90 được **tải trực tiếp từ npcap.com khi người dùng bấm Cài đặt**, không
được nhúng trong gói. Bộ cài kiểm tra SHA256 và chữ ký Authenticode của Nmap trước
khi mở wizard chính thức; không dùng `/S` hoặc tự chấp nhận giấy phép. Nếu máy đã
nạp được Npcap thì không tải/cài lại. Cần Internet khi phải tải Npcap. Nếu Windows
yêu cầu khởi động lại, ứng dụng chỉ nên mở sau khi khởi động lại.
Xem `output/HAI_PHIEN_BAN.txt` để sử dụng bản Full và bộ cài.

Kết quả là **`output/NetGuard.exe`**, bản giao diện Windows 64-bit một file,
không cần cài Python trên máy đích. Font PDF tiếng Việt và biểu tượng được nhúng
sẵn; lịch sử mạng và cấu hình cá nhân không được đóng gói.

Đặt EXE trong thư mục có quyền ghi. Nhấp đúp để giám sát và chấp nhận UAC.
Máy đích **không cần Python hay Npcap**. Quét ARP, danh sách card mạng và
kiểm tra gateway dùng API có sẵn của Windows. Quyền Administrator vẫn được
yêu cầu để các phép đo ICMP hoạt động.
`output/Mo_LichSu.cmd` mở chế độ chỉ xem lịch sử/báo cáo, không xin quyền
Administrator. Các lệnh CLI tiếp tục chạy từ mã nguồn như hướng dẫn trên.

`data/` và `logs/` được tạo cạnh EXE, giữ nguyên sau khi đóng ứng dụng.
Muốn mang lịch sử cũ theo, thoát ứng dụng rồi sao chép thêm `data/` vào cạnh EXE.
Xem `output/HUONG_DAN.txt` để sử dụng bản đóng gói.

## Các thư mục chính

- `core/`, `services/`, `db/`, `extras/`, `ui/`: mã nguồn ứng dụng.
- `assets/`: biểu tượng, font và giấy phép font; `data/`: dữ liệu nhận diện và lịch sử mạng.
- `tests/`: bộ kiểm thử; `.github/workflows/`: kiểm tra tự động.
- `installer/`, `packaging/`, các file `.spec`, `build_exe.ps1`: đóng gói và cài đặt.
- `output/`: EXE, hướng dẫn sử dụng và dữ liệu của bản đóng gói.
- `docs/bao-cao/`: các báo cáo DOCX và slide PPTX đã hoàn thành.
- `tmp/`, `screenshots/`, các thư mục cache: được tạo lại khi build hoặc chụp ảnh kiểm thử.

## Chức năng hiện có

### Mô phỏng và kiểm tra nhanh

- Thanh mô phỏng có hai ô **Nhóm → Kịch bản**: Trạng thái chuẩn, Thiết bị ra/vào mạng, Bất thường IP/MAC, Kết nối và đường truyền, DNS và truy cập Web. Đổi lựa chọn chưa chạy mô phỏng; bấm **Chạy** để áp dụng.
- Nhóm **Thiết bị ra/vào mạng** gồm **Thiết bị lạ truy cập mạng**, **Thiết bị rời mạng**, **Thiết bị kết nối lại**. Tab **Cảnh báo** lưu thông báo thiết bị lạ và từng lần chuyển Online/Offline đã xác nhận, có tên, IP, MAC và thời điểm. Sự kiện ra/vào mạng có mức **Thông tin**, không lặp lại khi trạng thái không đổi. Trong mô phỏng, chỉ cảnh báo thiết bị lạ bật popup Desktop (theo công tắc thông báo/âm báo trong Cài đặt), bỏ qua thời gian chờ khởi động 30 giây nhưng vẫn giới hạn 5 thông báo/phút. Rời mạng/kết nối lại chỉ hiện trong ứng dụng.
- Mở biểu tượng **Cài đặt → CHẾ ĐỘ MÔ PHỎNG…**. Thanh **Mô phỏng mạng** xuất hiện ngay dưới hàng tab và đi theo tab đang mở; bấm **Thoát mô phỏng** để trở lại dữ liệu trước đó.
- Mặc định **25 thiết bị**, gồm router; có thể chọn **10–300 thiết bị** rồi bấm **Tạo lại** để bắt đầu phiên mới. Thay số thiết bị rồi bấm **Chạy** cũng tạo lại phiên; lịch sử cũ của phiên mô phỏng sẽ bị xóa.
- Mô phỏng tự quét/đo mỗi giây; **Tạm dừng / Tiếp tục** điều khiển lấy mẫu tự động. Khi tạm dừng vẫn có thể chạy từng kịch bản bằng tay. Biểu đồ mô phỏng hiển thị 2 phút gần nhất; chế độ mạng thật vẫn hiển thị 30 phút.
- Chọn kịch bản rồi bấm **Chạy kịch bản**: mạng ổn, thiết bị lạ, router đổi MAC, mạng chậm, DNS chậm, DNS lỗi, Web/HTTPS lỗi, mất router, thiết bị rời mạng, thiết bị kết nối lại, mất gói từng đợt hoặc trùng IP. Mỗi lần chuyển kịch bản gỡ tác động của kịch bản trước nhưng **giữ thiết bị đã biết, lịch sử đo, cảnh báo và nhật ký trong cùng phiên**.
- **Khôi phục mạng** đưa đầu vào về mạng ổn và các thiết bị ban đầu trở lại Online; thiết bị phát sinh trong kịch bản vẫn có trong lịch sử và được đánh dấu Offline sau các lượt quét xác nhận. Có thể demo chuỗi ổn định → sự cố → phục hồi trên cùng biểu đồ. Chỉ **Tạo lại** hoặc **Thoát mô phỏng** mới bỏ dữ liệu phiên tạm.
- Thiết bị giả đi qua `ScanLoop`, đổi MAC đi qua `ArpAnomalyDetector`, mẫu ping đi qua `PingMonitor` và bộ chẩn đoán hiện có. Mô phỏng chỉ thay đầu vào đo, không dựng sẵn cảnh báo.
- Phiên demo dùng SQLite trong thư mục tạm riêng. Sửa tên, ghi chú, loại, tin cậy, baseline, cảnh báo và traceroute chỉ tác động kho tạm. Traceroute demo không gửi gói; Wi-Fi thật và khôi phục/chọn hồ sơ thật không chạy trong mô phỏng. **Thoát mô phỏng** bỏ kho tạm, trả lại hồ sơ và tiếp tục giám sát trước đó; chế độ xem lịch sử vẫn là chế độ xem lịch sử.
- Trong tab **Chẩn đoán**, **Kiểm tra nhanh** dùng được cả ở mạng thật và mô phỏng. Bốn bước Router → Internet → DNS → Web/HTTPS trả kết quả riêng, chạy nền và cập nhật dần. Ô thời hạn đặt số mili giây cho mỗi bước; mặc định 800 ms, toàn lượt tối đa 3.500 ms (cộng chi phí lập lịch giao diện).
- DNS truy vấn máy chủ IPv4 của card đang giám sát; HTTPS kiểm tra kết nối TCP, chứng chỉ TLS/tên máy chủ và phản hồi HTTP của `www.example.com`. Kết quả xanh khi tốt, đỏ khi lỗi/chậm, xám khi chưa đủ điều kiện. DNS từ 500 ms được báo chậm; DNS không phân giải được khiến bước HTTPS chưa thể kiểm tra, không kết luận nhầm Web lỗi.
- Các kết luận phân biệt mạng ổn, DNS chậm, DNS lỗi và không truy cập được Web. ICMP bị chặn vẫn có thể có HTTPS hoạt động; ứng dụng nêu rõ trường hợp này.
- Tab **Báo cáo** có tổng kết mô phỏng: sự kiện theo thời gian, kết quả quan sát, cảnh báo mới, số mẫu ping và số lần phục hồi. **Theo phiên mô phỏng** tự chọn từ đầu phiên tới hiện tại; bỏ chọn hoặc sửa thời gian để xem khoảng riêng. PDF gồm tổng kết và bằng chứng cảnh báo trong khoảng đã chọn. Hãy xuất PDF trước khi thoát mô phỏng nếu muốn giữ kết quả.

Kiểm tra tự động các tiêu chí này (không truy cập mạng ngoài):

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_network_checks.py tests/test_simulation_mode.py tests/test_simulation_ui.py -q
```

### Giám sát mạng

- **Quét LAN bằng ARP Windows:** chủ động phân giải lại IP/MAC, theo dõi Online/Offline và quét subnet lớn theo từng phần 32 host có tiến độ. Chu kỳ mặc định 10 giây; xen kẽ kiểm tra thiết bị đã biết mỗi 10 giây tính từ đầu lượt (tối đa 32 IP/lượt, luân phiên nếu nhiều hơn), gồm cả thiết bị Offline để phát hiện kết nối lại. Ba lần kiểm tra không có phản hồi, cách nhau ít nhất 10 giây, mới chuyển Offline (khoảng 30 giây); có phản hồi thì chuyển Online và tự cập nhật giao diện. Thời gian thực tế còn phụ thuộc thời hạn ARP của Windows và lượt quét đang chạy. Không dùng cache ARP cũ để xác nhận Online.
- **Nhận diện thiết bị:** tra hãng ngoại tuyến, gợi ý tên/loại từ thông tin LAN; cho sửa tên, ghi chú và loại thiết bị.
- **Danh sách thiết bị:** hiển thị tối đa 6 thiết bị mỗi trang, có số trang và nút **Trang trước / Trang sau**. Tìm kiếm và lọc trên toàn bộ danh sách, thống kê vẫn tính toàn bộ mạng.
- **Thiết bị tin cậy:** lưu danh sách đã xác nhận và cảnh báo thiết bị chưa tin cậy sau khi hoàn tất thiết lập.
- **Giám sát IP/MAC định kỳ:** chủ động kiểm tra MAC gateway và đọc thay đổi bảng ARP Windows; hỗ trợ cảnh báo thay đổi MAC router và xác nhận mốc MAC. Không bắt gói ARP thụ động; có thể bỏ sót thay đổi giữa các lần kiểm tra. Cache ARP chỉ dùng để quan sát IP/MAC, không xác nhận thiết bị đang Online.
- **Đo và chẩn đoán kết nối:** RTT, mất gói, biểu đồ và nhận định suy giảm tại router, hop sau gateway hoặc đích ngoài. Lỗi đo/thiếu dữ liệu được phân biệt với mất gói.
- **Traceroute:** xem các hop trên đường đi và lưu kết quả để tra cứu.
- **Cảnh báo trong ứng dụng:** tìm kiếm, phân trang, đánh dấu đã xử lý; mặc định chỉ hiển thị hồ sơ của mạng đang kết nối.
- **Thông báo Desktop:** gom thiết bị lạ cùng lượt quét thành một thông báo, giữ đầy đủ từng bản ghi trong lịch sử. Thông báo thường chờ hết 30 giây đầu và giới hạn 5 thông báo/phút; các lượt chưa phát được hẹn lại. Cảnh báo nghiêm trọng hiện ngay và đứng riêng. Tối đa 3 popup cùng lúc, bố trí theo vùng màn hình đang dùng. Đổi hồ sơ/mất mạng/vào mô phỏng sẽ dọn popup và lượt hẹn cũ; xử lý cảnh báo sẽ đóng popup tương ứng. Có công tắc thông báo, âm báo và nút thử trong Cài đặt.
- **Lịch sử và hồ sơ mạng:** lưu SQLite riêng theo mạng, xem hồ sơ cũ, sao lưu/khôi phục và cấu hình thời gian giữ dữ liệu. Dữ liệu nằm trong `data/`; dùng Công cụ để mở lịch sử mạng khác.
- **Quét Wi-Fi:** xem AP, băng tần, kênh, tín hiệu và gợi ý kênh 2.4 GHz theo các AP quan sát được.
- **Xuất báo cáo:** PDF tiếng Việt theo khoảng thời gian tối đa 31 ngày và CSV danh sách thiết bị. Font PDF và giấy phép được kèm trong `assets/fonts/`.

ARP chỉ quan sát được IPv4 trong cùng miền broadcast. MAC/tên thiết bị không xác thực danh tính; chẩn đoán ICMP và gợi ý kênh Wi-Fi là các nhận định từ dữ liệu đo, không chứng minh toàn bộ Internet hay chất lượng phổ vô tuyến.
