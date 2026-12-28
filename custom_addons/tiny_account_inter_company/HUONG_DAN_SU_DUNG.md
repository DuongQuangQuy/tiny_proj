# Hướng dẫn đồng bộ kho, hóa đơn và thanh toán giữa 2 công ty

Cập nhật: 24/12/2026

Một bên lập chứng từ, bên kia tự có chứng từ tương ứng. Kho, hóa đơn và thanh toán của công ty thương mại và công ty sản xuất
nhờ vậy khớp nhau mà không phải nhập hai lần.

| Việc bạn làm | Bên kia tự có |
| --- | --- |
| Sản xuất xác nhận phiếu giao | Thương mại: phiếu nhận được xác nhận đúng số lượng giao |
| Sản xuất xác nhận hóa đơn bán | Thương mại: hóa đơn mua |
| Thương mại xác nhận hóa đơn mua | Sản xuất: hóa đơn bán |
| Thương mại ghi phiếu chi | Sản xuất: phiếu thu |
| Sản xuất ghi phiếu thu | Thương mại: phiếu chi |

Kho chỉ chạy một chiều, từ sản xuất sang thương mại. Hóa đơn và thanh toán chạy cả hai chiều: bên nào làm trước cũng được,
nhưng **chỉ một bên làm**.

## 1. Cài đặt

Dành cho quản trị hệ thống:

1. Sao lưu cơ sở dữ liệu.
2. Nâng cấp module `tiny_sale_purchase_stock`.
3. Cài module `tiny_account_inter_company`.

Cả ba tính năng mặc định tắt. Cài xong mà chưa bật thì chứng từ vẫn chạy như cũ.

Không cài song song `sale_purchase_stock_inter_company_rules` và `account_inter_company_rules` của Odoo, vì hai module này
tạo chứng từ theo cách khác và sẽ gây trùng.

## 2. Bật tính năng

Vào **Cài đặt > Người dùng & Công ty > Công ty**, mở **công ty thương mại**. Các ô dưới đây chỉ hiện ở công ty thương mại
(riêng **Sổ ghi thanh toán đối ứng** có ở cả hai công ty, xem bên dưới).

| Ô | Tác dụng |
| --- | --- |
| Tự nhận hàng theo phiếu giao công ty sản xuất | Bật đồng bộ kho |
| Tự ra hóa đơn đối ứng giữa 2 công ty | Bật đồng bộ hóa đơn, cả hai chiều |
| Trạng thái hóa đơn đối ứng | **Nháp**: kế toán kiểm tra rồi tự xác nhận. **Đã xác nhận** (mặc định): xác nhận luôn |
| Tự ghi thanh toán đối ứng giữa 2 công ty | Bật đồng bộ thanh toán, cả hai chiều |

Nên chọn **Nháp** cho vài đơn đầu. Khi thấy số liệu hai bên khớp thì chuyển sang **Đã xác nhận**.

### Chọn sổ cho thanh toán

Nếu mỗi công ty chỉ có một sổ ngân hàng và một sổ tiền mặt thì bỏ qua bước này.

Nếu có nhiều sổ, mở từng công ty và chọn **Sổ ghi thanh toán đối ứng**: đây là sổ của **chính công ty đó**, dùng khi thanh toán
được tự tạo từ bên kia. Chọn ở cả hai công ty nếu cả hai bên đều có thể ghi thanh toán trước. Nếu không thấy sổ trong danh sách,
hãy bật công ty đó ở ô chọn công ty góc trên bên phải.

Hệ thống lấy sổ theo thứ tự:

1. **Sổ của công ty đối ứng** chọn trên sổ nhật ký của thanh toán gốc. Chỉ cần khi muốn mỗi sổ đi với một sổ riêng bên kia,
   ví dụ tiền mặt đi với tiền mặt.
2. **Sổ ghi thanh toán đối ứng** trên công ty nhận thanh toán tự tạo. Áp dụng cho cả thanh toán ngân hàng và tiền mặt.
3. Cả hai đều trống: sổ đầu tiên cùng loại, cùng tiền tệ.

## 3. Kho

Công ty sản xuất xác nhận phiếu giao như bình thường. Phiếu nhận của đơn mua bên thương mại tự xác nhận theo số lượng đó.

Ví dụ đơn 10 cái, sản xuất mới giao 6 cái:

| Sản xuất chọn | Bên thương mại |
| --- | --- |
| Tạo đơn hàng tách kiện (giao bù sau) | Nhận 6, còn phiếu nhận bù 4. Khi giao bù xong thì phiếu nhận bù tự xác nhận |
| Không có đơn hàng tách kiện (đóng phần thiếu) | Nhận 6, đóng 4 cái còn lại |

Thương mại không cần xác nhận phiếu nhận bằng tay. Nếu đã lỡ nhận trước, phiếu giao bên sản xuất sẽ có ghi chú
không tìm thấy phiếu nhận đang mở; khi đó hãy kiểm tra lại số lượng.

**Không tự đồng bộ:** phiếu trả hàng, và phiếu giao bù bị hủy riêng sau đó. Hai trường hợp này phải xử lý tay ở bên thương mại.

## 4. Hóa đơn

1. Một trong hai bên tạo hóa đơn từ đơn hàng (SO của sản xuất hoặc PO của thương mại).
2. Kiểm tra số lượng, đơn giá, thuế, ngày hóa đơn.
3. Bấm **Xác nhận**.
4. Trên hóa đơn hiện **Số hóa đơn đối ứng**, gồm số hóa đơn và tên công ty bên kia.
5. Nếu đang để chế độ Nháp, kế toán bên kia mở hóa đơn nháp, kiểm tra rồi xác nhận.

Hóa đơn đối ứng lấy số lượng, đơn giá, ngày và **thuế suất theo hóa đơn gốc**, và được gắn đúng dòng đơn hàng.
Giấy báo có (hoàn tiền) cũng được đồng bộ.

Nếu bên kia đã có sẵn hóa đơn cho đúng các dòng và số lượng đó, hệ thống nối vào hóa đơn có sẵn, không tạo thêm.
Nếu hóa đơn có sẵn còn nháp, nội dung của nó được thay theo hóa đơn gốc.

Hóa đơn đối ứng bị giữ ở **Nháp**, kèm ghi chú ở cả hai bên, khi:

- Tổng tiền hai bên lệch nhau, thường do bên kia chưa có thuế cùng thuế suất.
- Đơn hàng bên kia đã được xuất hóa đơn nhiều hơn bên này, nên có thể bị trùng.

## 5. Thanh toán

1. Chắc chắn hóa đơn của **cả hai bên đều đã xác nhận**.
2. Mở hóa đơn ở một bên, bấm **Thanh toán**, chọn sổ, số tiền và ngày. Trả một phần cũng được.
3. Bên kia tự có phiếu thu hoặc phiếu chi cùng số tiền, cùng ngày, và đã khớp vào hóa đơn đối ứng.
4. Trên phiếu thanh toán hiện **Số thanh toán đối ứng**.

> **Không ghi tay thanh toán ở bên còn lại.** Nếu ghi ở cả hai bên, số tiền có thể bị tính hai lần.

Nếu tạo thẳng từ menu Phiếu thu hoặc Phiếu chi, bên kia cũng có thanh toán đối ứng ngay khi xác nhận. Khi bạn bấm **Thêm**
trên hóa đơn để khớp khoản đó, bên kia khớp theo.

Khi bấm Thanh toán từ hóa đơn, hệ thống **không** tạo thanh toán đối ứng mà chỉ ghi chú nếu bên kia chưa có hóa đơn
đã xác nhận, hoặc số còn nợ bên kia nhỏ hơn số tiền đang trả.

**Không tự đồng bộ:** dòng sao kê ngân hàng khớp thẳng vào hóa đơn, và phần chênh lệch xóa sổ khi thanh toán.

### Xem thanh toán trên đơn mua

Đơn mua của công ty thương mại gửi công ty sản xuất, sau khi xác nhận, có tab **Thanh toán giữa 2 công ty**: khoản đặt cọc
ghi trên đơn bán của công ty sản xuất, thanh toán đã khớp vào hóa đơn, và các số tổng: đặt cọc chưa cấn trừ, tổng hóa đơn,
đã trả trên hóa đơn, còn nợ trên hóa đơn.

- Danh sách chỉ hiện với người có quyền kế toán. Nhân viên mua hàng chỉ thấy các số tổng.
- Đặt cọc chỉ hiện khi bên thương mại đã có thanh toán đối ứng. Khoản trả trước tạo thẳng từ menu Phiếu thu, Phiếu chi
  (không qua đơn bán) chỉ hiện sau khi được khớp vào hóa đơn.
- Hóa đơn gộp nhiều đơn mua thì các số trên hóa đơn tính trên cả hóa đơn đó.

### Hóa đơn hiện "Đang thanh toán" và số còn nợ chưa giảm

Sổ đó chưa có **Tài khoản chưa thanh toán** trên phương thức thanh toán, nên thanh toán chưa sinh bút toán. Số còn nợ chỉ giảm
sau khi đối soát sao kê. Nếu muốn giảm ngay, kế toán khai báo tài khoản này trong sổ nhật ký; thay đổi chỉ áp dụng cho
thanh toán tạo sau đó.

## 6. Sửa hoặc hủy chứng từ

Đưa về nháp hoặc hủy ở một bên **không** tự sửa bên kia. Hệ thống chỉ ghi chú để bên kia biết.

**Sửa hóa đơn:**

1. Đặt hóa đơn ở cả hai bên về nháp.
2. Sửa hóa đơn gốc.
3. Xác nhận hóa đơn gốc. Hóa đơn bên kia được cập nhật theo.

Không sửa trên hóa đơn đối ứng còn nháp, vì nội dung sẽ bị thay khi hóa đơn gốc được xác nhận lại.

**Sửa thanh toán:** làm tương tự, rồi kiểm tra hóa đơn hai bên đã khớp lại với thanh toán chưa.

**Hủy:** hủy chứng từ ở từng bên.

## 7. Dữ liệu cũ

Chứng từ có trước khi bật tính năng được giữ nguyên. Hệ thống không tự tạo bù hóa đơn hay thanh toán cho các đơn cũ.

| Tình huống | Hệ thống làm gì |
| --- | --- |
| Hai bên đã có hóa đơn trùng dòng, số lượng và tổng tiền | Nối hai hóa đơn khi bạn bấm Thanh toán, rồi đồng bộ thanh toán |
| Chỉ một bên có hóa đơn | Chỉ ghi chú, không tạo thanh toán bên kia. Cần lập hóa đơn còn thiếu bằng tay |
| Bên kia đã ghi nhận thanh toán đủ | Chỉ ghi chú, không ghi trùng |

Nếu hóa đơn cũ ở một bên còn nháp, xác nhận nó sau khi bật thì bên kia sẽ có hóa đơn như bình thường.

## 8. Xử lý tình huống thường gặp

Ghi chú của hệ thống nằm ở phần trao đổi của chứng từ.

| Gặp | Cách xử lý |
| --- | --- |
| Xác nhận hóa đơn mà bên kia không có | Kiểm tra đã bật ô ở công ty thương mại, và khách hàng hoặc nhà cung cấp trên hóa đơn đúng là công ty kia |
| Ghi chú "lệch tổng tiền" | So thuế hai hóa đơn. Tạo thuế còn thiếu ở bên kia, sửa hóa đơn nháp rồi xác nhận |
| Ghi chú "đơn hàng bên đó đã có hóa đơn khác" | Nếu trùng thì hủy hóa đơn nháp. Nếu không trùng thì xác nhận |
| Ghi chú "Không tìm thấy sổ phù hợp" | Chọn **Sổ ghi thanh toán đối ứng** trên công ty bị thiếu, rồi tạo tay thanh toán còn thiếu |
| Ghi chú "Không tạo thanh toán đối ứng" | Kiểm tra hóa đơn bên kia đã xác nhận chưa, đã được trả chưa |
| Ghi chú "Không tìm thấy phiếu nhận đang mở" | Kiểm tra phiếu nhận của đơn mua đã được nhận tay hoặc đã hủy chưa |
| Lỗi "Expected singleton" khi chọn nhiều hóa đơn để xác nhận | Xác nhận từng hóa đơn. Lỗi này thuộc module `sale_advance_payment`, có từ trước |

Khi phải tạo tay thanh toán còn thiếu, hãy tạm tắt ô **Tự ghi thanh toán đối ứng giữa 2 công ty**, tạo xong thì bật lại.
Nếu không, hệ thống có thể sinh thêm một thanh toán ở bên đã có.
