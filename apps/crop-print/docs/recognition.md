# Crop Print · Quy trình nhận diện tài liệu

Để xem hợp đồng đầu vào, đầu ra và cách thử một mô hình ONNX độc lập, đọc [HxVision](hxvision.md).

[Quay lại hướng dẫn Crop Print](../README.md)

Khi mở ảnh, hãy xác định **muốn in vật nào**. Một tờ A4 có hai hình căn cước có thể cần in cả trang, hoặc cần tách thành hai ảnh thẻ. Khổ đã chọn giúp phần mềm quyết định nên giữ khung ngoài hay tìm vùng con. Luôn soát phần xem trước trước khi in.

## Chọn cách làm

| Ảnh đầu vào | Thao tác | Kết quả cần kiểm tra |
|---|---|---|
| Ảnh đã cắt đúng | Bật **Ảnh đã cắt sẵn** | Dùng toàn ảnh, bỏ qua dò khung. Khổ đích vẫn có thể làm thay đổi kích thước |
| Ảnh từng xuất trên cùng hồ sơ | Mở lại trong Cắt ảnh | Khi khớp lịch sử, ứng dụng có thể đưa ảnh sang Xếp phôi |
| Thẻ chụp trên bàn | Chọn **CCCD** | Bốn cạnh ngoài của thẻ |
| Hai thẻ trên cùng ảnh | Chọn **CCCD**, kiểm tra các khung đánh số | Tách từng tài liệu rồi duyệt từng dòng |
| Hai mặt thẻ trên màn hình điện thoại | Chọn **CCCD**, bỏ chọn ảnh đã cắt sẵn. Nếu còn thấy khung ngoài, bấm **Tìm sâu** | Hai vùng riêng. Kiểm tra lại cạnh mờ, thanh thông báo và phần bị che |
| Cần lấy cả trang có hình thẻ | Chọn A4 hoặc khổ trang tương ứng | Giữ trang làm mục tiêu. Nếu máy nhận nhiều vùng rời, kiểm tra lại khung ngoài bằng tay |
| Cần giữ tỷ lệ tự nhiên | Chọn **Original ratio** | Tìm mép trang khi giấy gần kín chiều ngang hoặc chiều dọc. Không ép khổ thẻ |
| Góc bo tròn, gấp hoặc rách nhẹ | Chọn khổ, kiểm tra điểm giao kéo dài của hai cạnh | Giữ kích thước hình học, phần nền ngoài góc bo có thể còn trong ảnh |
| Mất cả cạnh, trang cong, quá lóa hoặc tài liệu chồng lên nhau | Chỉnh tay hoặc chụp lại | Không dựa vào suy luận để phục dựng nội dung |

## Điều khiển và bảo vệ thao tác

- **Thiết lập nâng cao → Nhận diện → Tìm sâu** có ba lựa chọn. **Chỉ khi khung yếu** là mặc định. **Luôn kiểm tra** cho phép xét lại cả khung đơn có điểm cao. **Tắt · dùng kết quả gốc** giữ cách nhận diện trước khi bổ sung bước này. Lựa chọn được ghi nhớ.
- **Tìm sâu** chạy một lần trên ảnh hiện tại, kể cả khi chế độ tự tìm sâu đang tắt. Ở Original ratio, nút này kiểm tra mép trang. Khi có tỷ lệ mục tiêu, nút kiểm tra khung theo tỷ lệ đó. Khi đã có đề xuất mới, **Trở lại kết quả ban đầu** khôi phục danh sách và ghi chú cũ trước khi chỉnh hoặc tách.
- Khung vàng là khung đang chọn, khung phụ có nét đứt. Xem **Phân tích khung** để đọc cảnh báo và mức hỗ trợ từng cạnh. Các khung cùng mô tả một tờ là phương án thay thế. Nút **Tách N tài liệu để duyệt** xuất hiện khi có nhóm tự nhận diện hoặc nhiều khung vẽ riêng biệt.
- Bấm nút tách trước khi lưu nếu cần tất cả các mặt. Mỗi dòng có thể chỉnh, xoay, lưu bằng **F2** hoặc bỏ qua bằng **W**. F2 trên ảnh chưa tách chỉ lưu vùng đang chọn.
- Khung đã chỉnh tay, dòng đã tách, chế độ thủ công, chỉ thử IS-Net và chế độ lấy cả ảnh không tự chạy bước tìm sâu. Bước mới không tự lưu dù hạ ngưỡng điểm.

## Từ toàn ảnh đến từng vùng

~~~mermaid
flowchart TD
    A[Ảnh và mục tiêu] --> B{Đã xác nhận dùng cả ảnh?}
    B -->|Có| C[Giữ toàn ảnh]
    B -->|Không| D[Nhận diện cơ bản]
    D --> E{Cần xét thêm?}
    E -->|Không| F[Giữ kết quả cơ bản]
    E -->|Có| N{Kiểm tra nền tìm được khung tốt hơn?}
    N -->|Có| I
    N -->|Không| T{Biết tỷ lệ mục tiêu?}
    T -->|Có| G[Đo các đường biên trên nhiều vùng]
    T -->|Không| P{Đủ bằng chứng về mép trang?}
    P -->|Có| I
    P -->|Không| F
    G --> H{Có khung phù hợp hơn?}
    H -->|Có| I[Đề xuất và giữ kết quả cũ]
    H -->|Không| J[Kiểm tra dấu hiệu ảnh đã cắt]
    J -->|Đủ bằng chứng| I
    J -->|Chưa đủ| F
    I --> K[Duyệt từng khung]
    F --> L{Đủ điều kiện lưu loạt?}
    L -->|Không| K
    L -->|Có| M[Nắn phối cảnh và xuất]
    K --> M
    C --> M
~~~

1. **Đầu vào.** Đọc ảnh, áp dụng hướng xoay, kiểm tra lịch sử và chỉ định lấy cả ảnh. Phân tích giữ nguyên tệp nguồn. Kích thước ép buộc xác định tỷ lệ cho bước kiểm tra bổ sung nếu đã nhập đủ hai chiều.
2. **Phát hiện vùng.** OpenCV đo nền, đường bao và đường thẳng. Ở chế độ Tự động hoặc Tài liệu, nếu đã bật mô hình tương ứng, YOLO11 tìm vùng, DocAligner ước lượng góc. Silueta hoặc U²-NetP có thể bổ sung mặt nạ từng vùng. Cài AI trong **Cài đặt → Quản lý mô hình**. Tìm sâu dùng OpenCV và không cần tải thêm mô hình.
3. **Điểm dừng.** Giữ nhóm đã tách được và khung có điểm cao đủ bằng chứng theo chế độ mặc định. Nếu chưa có tỷ lệ mục tiêu, dùng quy trình kiểm tra mép trang bên dưới. Nếu khung mới gần như trùng khung cũ thì giữ kết quả cũ.
4. **Cạnh và góc khi biết tỷ lệ.** Trên ảnh thu nhỏ có cạnh dài tối đa 1280 px, tìm cả đường bao ngoài lẫn đường bao bên trong. Khớp bốn đoạn thẳng chính, bỏ qua đoạn cong hoặc đường chéo ngắn. Giao điểm là góc hình học. Kiểm tra độ lồi, diện tích, tỷ lệ, méo và vị trí, sau đó tinh chỉnh trên ảnh tối đa 2200 px. Đo từng cạnh độc lập. Không tô lại góc, không tạo chữ, khuôn mặt hoặc QR.
5. **Vùng con.** Với CCCD, xét các tứ giác tách rời có kích thước tương đồng. Khi viền bị đứt trên màn hình dài, đối chiếu các đoạn ngang, cạnh bên, khoảng cách và độ thẳng hàng của hai thẻ. Có thể xét cả màn hình xoay ngang. Phần suy từ tỷ lệ phải được duyệt. Đây là một lượt bổ sung có giới hạn, chưa phân tích đệ quy hay xác minh nội dung thẻ.
6. **Ảnh cắt sẵn từ nguồn khác.** Nếu không có đường bao mục tiêu tốt hơn, kiểm tra độ lệch tỷ lệ tối đa 2,2%, phân bố chi tiết và dấu hiệu còn viền. Nền trống đúng tỷ lệ không đủ điều kiện. Chỉ đề xuất toàn ảnh để duyệt.
7. **Chấm điểm và lưu.** Khung AI tài liệu dùng 25% điểm vùng, 40% mức khớp các nguồn và 35% mức hỗ trợ của cạnh yếu nhất. Khung tìm sâu dùng điểm hình học riêng, tối đa 0,85. Điểm không phải xác suất. Cảnh báo chặn lưu tự động. Ảnh đã xác nhận được nắn, đổi kích thước và DPI theo yêu cầu, rồi lưu hoặc đưa sang Xếp phôi.

## Kiểm tra tỷ lệ nền trong khung

Bước này chạy trong **Tìm sâu** khi khung đầu có cảnh báo hoặc dưới 0,80 điểm. Áp dụng cho cả Original ratio và khổ đã chọn. Giữ nguyên nhóm nhiều tài liệu và các trường hợp bỏ qua Tìm sâu ở trên. Chế độ **Tự động** không cần chuyển sang **Tổng hợp · bỏ phiếu** để dùng bước này.

1. Lấy mẫu lưới 24 × 24 trong tứ giác. Lấy thêm một lưới ở vùng giữa rộng 78% mỗi chiều để chọn tối đa ba nhóm màu phổ biến trong không gian Lab, hạn chế ảnh hưởng của viền ngoài. Nếu dưới 48% số mẫu hợp lệ thuộc các nhóm đó, chuyển sang quy trình cũ. Đây là ước lượng diện tích theo màu, có thể gồm cả vùng in.
2. So sánh các dải trong và ngoài tại 48 vị trí dọc mỗi cạnh, tránh hai đầu bo hoặc gấp. Đo cả độ khác màu và tỷ lệ điểm giống nền giấy. Không tính vùng nằm ngoài ảnh là nền. Khi thiếu dữ liệu ngoài, chỉ dùng dải trong để nghi ngờ lấy dư, rồi kiểm chứng ở vị trí mới.
3. Nếu có sẵn bốn góc DocAligner, thử lại chúng trước. Với một hoặc hai cạnh yếu, dò song song theo cả hai hướng, giữ các đường còn lại rồi lấy giao điểm. Nếu nền giấy tiếp diễn qua ít nhất ba cạnh hoặc thấy nền lạ sát biên ảnh dài, thử tìm mép trang bằng OpenCV. Bước này dùng lại dữ liệu có sẵn, không gọi thêm mô hình.
4. Đo lại tỷ lệ nền theo cùng bảng màu. So sánh chuyển màu ở cạnh mới, kiểm tra cạnh mạnh, độ chồng lấp và tỷ lệ khổ nếu có. Tỷ lệ nền có thể giảm khi mở rộng từ một ô bảng trống ra cả trang có chữ. Màu tương đồng riêng lẻ chưa đủ để đổi khung.
5. Khi có đề xuất, **Phân tích khung** hiển thị tỷ lệ nền trước và sau. Hai số này không phải độ chính xác. Kiểm tra các dòng sát mép, chọn **Trở lại kết quả ban đầu** nếu cần. Khung mới luôn cần duyệt. Khi chưa đủ bằng chứng, tiếp tục quy trình theo khổ hoặc mép trang.

Các ngưỡng trên là giá trị thực nghiệm. Giấy cùng màu với bàn, ánh sáng loang, nhiều tờ chồng nhau hoặc nền in phức tạp có thể gây nhầm lẫn. Không thể khôi phục phần đã nằm ngoài ảnh.

## Khi bảng bên trong hoặc túi đựng che lẫn mép trang

Ở **Original ratio**, nếu khung chỉ ôm bảng kẻ hoặc lấy dư phần túi phía trên, bấm **Tìm sâu**. Kiểm tra đầu trang, dòng cuối và hai bên ở ảnh xem trước. Nhấn **F1** để xem phím tắt. Danh sách ảnh đánh dấu **cần duyệt** khi khung đầu có cảnh báo.

1. Mặc định chỉ kiểm tra ảnh có cạnh dài ít nhất 1,5 lần cạnh ngắn và khung đầu dưới 0,80 điểm hoặc chưa có khung. Lệnh tìm sâu một lần cho phép bỏ qua hai giới hạn này. Nhóm tài liệu vẫn được giữ nguyên.
2. Xoay bản phân tích theo chiều dài và thu nhỏ về tối đa 800 px. Trong chế độ Tự động hoặc Tài liệu, nếu có DocAligner, thử đệm hai bên để ước lượng vị trí góc rồi trừ phần đệm. OpenCV có thể làm việc độc lập.
3. Đo chuyển màu ở hai khoảng cách dọc theo 64 vị trí trên mỗi đường thử. Đường kẻ mảnh thường có màu giấy giống nhau ở hai phía. Kiểm tra độ đồng đều của tám dải trong trang, bề rộng giấy và tín hiệu ở cả mép trên lẫn mép dưới.
4. Giữ kết quả cũ nếu thiếu bằng chứng hoặc khung gần trùng. Đề xuất **Mép trang** luôn cần duyệt, kể cả khi có AI. Chỉ lấy điểm ảnh trong tệp gốc. Nếu mép giấy đã lọt khỏi ảnh, chụp lại có khoảng trống quanh bốn cạnh để lấy đủ trang.

## Duyệt, loại và vẽ khung

- Bấm vào ảnh để dùng phím tắt. Tab chuyển tiếp, Shift+Tab đi lùi, R chọn cả ảnh. Khi ảnh đã được cắt, dùng R cho riêng ảnh hiện tại. Tùy chọn **Ảnh đã cắt sẵn** áp dụng cho danh sách.
- **Xóa** hoặc Delete loại một lựa chọn trên ảnh hiện tại. Khung toàn ảnh luôn có sẵn. Z hoặc Ctrl+Z hoàn tác trước khi chuyển ảnh. Đổi chế độ nhận diện hoặc xoay ảnh có thể tạo lại các lựa chọn. Ảnh gốc và các tệp đã lưu không thay đổi.
- **Vẽ** hoặc V, sau đó kéo từ một góc tới góc đối diện. Có thể chỉnh lại bốn góc và cạnh. Với một khung vẽ, F2 lưu khung đang chọn. Bấm **Tìm** để tìm thêm khung trong hình chữ nhật bao quanh vùng đã chọn, tối thiểu 64 px mỗi chiều. Chế độ thủ công dùng OpenCV cho thao tác này. Kết quả được đưa về tọa độ ảnh gốc. Tab để xem từng khung. Esc hủy, khung trước vẫn còn.
- **Hai mặt trong cùng ảnh**. Nếu đường viền ngoài chưa cho đủ vùng, OpenCV tìm thêm hai vùng hình thẻ bên trong, đối chiếu tỷ lệ, độ thẳng hàng, khoảng cách và chi tiết bên trong. Đây là gợi ý hình học, không xác thực hai mặt thuộc cùng một thẻ. Cả hai vùng cần duyệt. Bấm **Tách 2 tài liệu để duyệt** rồi F2 từng dòng, hoặc R để lấy toàn ảnh. PDF ở chế độ Tự động cũng kiểm tra cặp vùng trên từng trang.
- **Vẽ hai khung để xuất hai ảnh**. Nhấn V, kéo khung đầu, nhấn V lần nữa và kéo khung sau. Khi đang chọn một trong các khung vẽ, nút chuyển thành **Lưu 2 ảnh**. F2 lưu lần lượt theo thứ tự vẽ với hậu tố `_doc01`, `_doc02`. Có thể bấm Tách trước để chỉnh từng ảnh. Nếu lưu lỗi, kiểm tra dòng còn lại trước khi thử tiếp. Muốn bỏ một khung, chọn bằng Tab rồi Delete trước khi lưu.
- Các khung phải lồi, tách biệt và không chồng quá 10% diện tích khung nhỏ hơn. Khi điều kiện chưa đạt, F2 chỉ lưu khung đang chọn. Khung tự vẽ không được tính thành phiếu AI. Việc chỉnh cạnh của khung gợi ý, chọn toàn ảnh hay tìm trong vùng không tự tạo thêm tệp.

## Học từ khung đã lưu

Chọn **Nhận diện → Bỏ phiếu · học khi lưu**. Đây là chế độ tùy chọn, áp dụng chung cho danh sách. Ảnh đã tính sẵn giữ kết quả cũ cho tới lần nhận diện lại. Để ngừng học, chọn **Tổng hợp · bỏ phiếu** hoặc **Tự động**.

- Ứng dụng giữ tạm đề xuất có điểm gốc cao nhất của từng nguồn trước khi gộp khung, lọc trùng và kiểm tra nền. Nếu bật DocAligner, ứng dụng thử nó trên toàn ảnh. Khi không đủ góc, YOLO11 có thể chỉ vùng để thử lại nếu chỉ có một tài liệu. Hộp YOLO không được tính thành một phiếu góc riêng. Nguồn không cho khung sẽ không được cập nhật điểm.
- Bạn có thể bấm phím số chọn phương án, kéo góc hoặc giữ nguyên rồi bấm **Cắt & lưu**. Chỉ lần lưu riêng thành công đầu tiên của dòng đó mới được tính. Phần lề in không tham gia đánh giá. Bỏ qua, lưu lỗi, lấy cả ảnh, nhóm nhiều tài liệu, các dòng đã tách và lưu loạt đều không dùng để học. Mở lại cùng tệp thành dòng mới có thể tạo lượt học mới.
- Điểm mỗi nguồn gồm 50% độ chồng lấp IoU, 25% độ khớp bốn góc và 25% độ khớp trung điểm cạnh theo hướng vuông góc. Sai lệch được chuẩn hóa theo cạnh ngắn của khung cuối. Mỗi nguồn có một điểm chung cho khổ đang chọn. Original ratio dùng chung một nhóm.
- Trong 20 lượt đầu lấy trung bình, từ lượt 21 mỗi mẫu mới đóng góp 5%. Từ lượt 3, hệ số nhân của nguồn bắt đầu thay đổi, giới hạn 0,4–1,7 lần. Các khung chênh tối đa 0,08 điểm và có IoU với khung dẫn đầu từ 0,76 có thể đổi thứ tự theo độ tin cậy của các nguồn khớp sát. Tất cả vẫn cần duyệt.
- Trên Windows, tệp **%APPDATA%/SlotGrid/crop_votes.sqlite3** chỉ lưu tên khổ, tên nguồn, điểm trung bình và số lượt. Không cần bật **Ghi dữ liệu huấn luyện**. Tùy chọn riêng đó lưu cả ảnh thu nhỏ và tọa độ. Dùng **Tinh chỉnh nâng cao → Đặt lại trọng số đã học** để xóa thống kê của tất cả khổ.
- Bộ thử gồm 12 ảnh mô phỏng để học và 8 ảnh hai lớp viền khác để kiểm tra riêng trọng số. Một ảnh được cải thiện, bảy ảnh giữ nguyên. IoU trung bình tăng từ 86,18% lên 86,53%. Trên bốn ảnh thực tế, phần cải thiện đến từ DocAligner và việc thêm nguồn, kết quả trước và sau khi học giống nhau. Mẫu nhỏ nên chưa thể suy rộng.

## Kiểm thử và giới hạn

Trong bản mã nguồn, chạy từ apps/crop-print sau khi cài requirements-dev.txt.

~~~text
python -m pytest -q tests/test_refinement.py tests/test_documents.py tests/test_document_ai.py
python -m tools.benchmark --model opencv --output opencv.json
python -m tools.benchmark --model document --output document.json
~~~

Để đo chế độ Tài liệu, bật cả YOLO11 và DocAligner. Kiểm tra số vùng thiếu, thừa, độ giao nhau, sai số góc và số lần tự lưu sai. So sánh chế độ mặc định với Tắt trên cùng ảnh. Thử thêm nhiều kích thước, nền phức tạp, thẻ chồng nhau, góc mất và màn hình khác nhau. Không đưa ảnh giấy tờ thật hay nhãn chứa thông tin cá nhân lên GitHub.

Mã điều phối nằm ở studio/detect/pipeline.py, kiểm tra bổ sung ở studio/detect/refinement.py, giao diện ở studio/ui/crop_tab.py. Bộ mẫu nhân tạo không đại diện cho mọi ảnh thực tế. Các hướng phát triển còn lại gồm xác định chiều đọc tự động, nắn trang cong, phân biệt mặt trước và mặt sau theo nội dung, hiệu chỉnh điểm trên ảnh thực tế và huấn luyện mô hình riêng. Hiện người dùng vẫn phải kiểm tra hướng và thứ tự hai mặt.

## Dữ liệu phục vụ huấn luyện

Xem [bộ 31 cảnh mô phỏng có nhãn, dùng độc lập với ảnh gốc, và số liệu đối chiếu](../research/card-pairs/README.md). Dữ liệu này dùng nghiên cứu. Ứng dụng không tự gửi ảnh hoặc nhật ký học lên GitHub.
