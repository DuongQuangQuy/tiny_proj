# Tiny – Odoo 19 custom addons

Các module nằm trong `custom_addons/`. Hệ thống có 2 công ty: công ty thương mại (`res.company.is_service`)
bán cho khách, công ty sản xuất (`res.company.is_mrp`) sản xuất. Hai cờ này khai báo ở `tiny_contacts`.

## Chạy và test

Odoo source ở `D:\odoo19\odoo`, Python ở `D:\odoo19\odoo-env`, cấu hình ở `D:\odoo19\odoo.conf`
(PostgreSQL cổng 5433). `addons_path` trong `odoo.conf` đang trỏ dự án khác, nên phải truyền `--addons-path`.

Chạy test trên DB tạm, không dùng DB có sẵn. Từ `D:\odoo19` trong Git Bash:

```bash
export MSYS_NO_PATHCONV=1   # nếu thiếu, Git Bash biến tag /module thành đường dẫn Windows và 0 test chạy
ADDONS='D:\odoo19\odoo\odoo\addons,D:\odoo19\sun_proj\odoo-19.0+e.20260415\odoo\addons,D:\odoo19\tiny_proj\tiny_proj\custom_addons'
odoo-env/Scripts/python.exe odoo/odoo-bin -c odoo.conf --addons-path="$ADDONS" \
  -d tmp_tiny_test -i tiny_sale_mrp --without-demo=all --http-port=8199 --stop-after-init \
  --test-enable --test-tags=/tiny_sale_mrp --log-level=info --max-cron-threads=0
```

- `tiny_sale_mrp` phụ thuộc `mrp_workorder` (Enterprise), nên `--addons-path` trên dùng bộ Enterprise ở `sun_proj`.
- Kết quả nằm ở dòng log `odoo.tests.result` (mức info), nên đừng dùng `--log-level=warn`.
- `tiny_approvals_mrp` cần `approvals` (enterprise): thêm `D:\odoo19\dng_proj\ee_addons` vào `--addons-path`.
- Lệnh shell quá dài bị lỗi `ENAMETOOLONG` trên Windows, nên ghi file bằng Write thay vì heredoc dài.

## Luồng bán hàng liên công ty

```
SO (thương mại) -> PO (route MTO + Mua, tự xác nhận) -> SO (sản xuất) -> MO
```

- `tiny_sale_purchase`: `sale.order._action_confirm` xác nhận PO; `purchase.order._create_sale_company_mrp`
  tạo SO ở công ty sản xuất và chép số đo, ghi chú, mã vải, họa tiết từ dòng SO gốc.
  PO tạo tay ở công ty thương mại (không từ SO) cũng tạo SO sản xuất, nhưng chỉ khi nhà cung cấp là công ty sản xuất
  (`_is_purchase_from_mrp_company`). Khi đó dòng SO sản xuất lấy hình, mã họa tiết và hình họa tiết theo sản phẩm
  (`_vals_pattern_from_product`); migrate `19.0.0.2` điền cho các đơn đã tạo trước đó.
- `tiny_sale_purchase_stock`: dòng SO công ty sản xuất lấy route có `stock.route.is_mrp = True`.
- `tiny_sale_purchase_stock`: cờ `res.company.sync_delivery_receipt` trên công ty thương mại (mặc định tắt). Bật thì phiếu giao
  của SO công ty sản xuất xác nhận xong (`stock.picking._action_done`) sẽ tự xác nhận phiếu nhận của PO gốc đúng số lượng giao:
  tạo phiếu giao bù thì có phiếu nhận bù, đóng phần thiếu thì phiếu nhận cũng đóng. Ghép dòng theo
  `sale.order.line.purchase_line_multi_origin_id`, đơn cũ chưa có thì theo thứ tự dòng cùng sản phẩm. Không thấy phiếu nhận đang mở
  thì ghi chatter trên phiếu giao. Phiếu trả hàng và phiếu giao bù bị hủy riêng thì không đồng bộ. Không dùng module core
  `sale_purchase_stock_inter_company_rules` (dựa trên `client_order_ref`, tạo SO/PO theo cách khác), đừng cài song song.
- `tiny_sale_purchase_stock`: `sale.order.origin_partner_id` ("Khách công ty thương mại") trên SO công ty sản xuất = khách của SO gốc
  (SO sản xuất -> PO -> SO gốc), compute lưu DB, PO tạo tay thì trống.
- `tiny_account_inter_company`: cờ `sync_intercompany_invoice` và `sync_intercompany_payment` trên công ty thương mại (mặc định tắt),
  áp dụng cho cả hai chiều. Bên nào xác nhận hóa đơn cho bên kia (`account.move._post`) thì hóa đơn đối ứng tự tạo và xác nhận,
  hai bên nối bằng `intercompany_move_id`, dòng gắn đúng dòng PO/SO. Thuế theo thuế suất của hóa đơn gốc, không theo PO/SO
  (`account.tax._get_intercompany_taxes`). Bên kia đã có hóa đơn cùng dòng đơn hàng, cùng số lượng thì dùng lại, không tạo thêm.
  Lệch tổng tiền thì hóa đơn đối ứng để nháp và ghi chatter. Thanh toán (`account.payment.action_post`) tạo thanh toán đối ứng
  (`intercompany_payment_id`) ở sổ `account.journal.intercompany_journal_id`, trống thì
  `res.company.intercompany_payment_journal_id` của công ty nhận, trống nữa thì sổ đầu tiên cùng loại; khớp hóa đơn bên này
  (wizard, nút Thêm) thì bên kia khớp theo (`_match_intercompany_payment`). Đưa về nháp/hủy chỉ ghi chatter bên kia, không tự hủy.
  Dữ liệu cũ: hóa đơn trước khi bật cờ chỉ được nối khi trùng dòng, số lượng, tổng tiền (`_link_existing_intercompany_invoice`);
  không có hóa đơn đối ứng hoặc bên kia đã trả rồi thì không tạo thanh toán đối ứng; đơn bên kia đã xuất hóa đơn dư thì để nháp.
  Dòng sao kê khớp thẳng vào hóa đơn và phần chênh lệch xóa sổ trên wizard không đồng bộ.
- Dòng SO dùng chung sản phẩm (khác vải, số đo) không được gộp: mỗi dòng SO thương mại = một dòng PO = một dòng SO sản xuất = một MO.
  `tiny_sale_purchase_stock` tách dòng PO theo `sale_line_id` (`_get_procurements_to_merge_groupby`, `_find_candidate`, chỉ công ty `is_service`);
  `tiny_sale_mrp` thêm `sale_line_id` vào `_make_mo_get_domain`. Tăng số lượng thì cộng vào đúng dòng PO nháp/MO của dòng đó.
- `tiny_sale_mrp`: `mrp.production.date_deadline` = `commitment_date` của SO công ty sản xuất (`_get_mrp_sale_order`),
  đổi ngày giao trên SO thì hạn chót lệnh đổi theo (trừ lệnh done/cancel). SO chưa có ngày giao thì tính như chuẩn.
- `tiny_sale_mrp`: `mrp.production.full_name` = số lệnh/số đơn thương mại + tên khách + (mã KH `res.partner.code`), hiện trên form, list,
  portal và phiếu in A5 (`_get_customer_name_parts`). Đổi/cấp mã KH sau khi đã có lệnh thì `res.partner.write` tính lại tên các lệnh.
- `tiny_sale_mrp_trial_delivery`: `_get_origin_sale_order` truy ngược từ MO về SO gốc.
- Portal chi tiết lệnh công việc (`tiny_sale_mrp/views/mrp_workorder_portal_template.xml`) hiện số đo, ghi chú, mã vải,
  họa tiết của dòng SO công ty sản xuất (`mrp.production._get_mrp_sale_line`).
- `tiny_mrp`: portal lệnh công việc gửi ảnh sang công đoạn khác cùng lệnh sản xuất (`mrp.workorder.image`,
  `workorder_id` gửi → `target_workorder_id` nhận). Ảnh chỉ xem qua route `/my/workorders/<id>/images/<img>`
  của công đoạn gửi hoặc nhận; chỉ người gửi xoá được. Backend: tab "Ảnh công đoạn" trên form công đoạn.
  Khối ảnh là template dùng chung `tiny_mrp.portal_workorder_images_card`, gửi được cả khi công đoạn đã hoàn thành
  (chỉ chặn khi công đoạn/lệnh huỷ). `tiny_approvals_mrp` gắn khối này vào trang Lịch sử công đoạn
  (`/my/workorder-history/<id>`): form gửi kèm `image_return=history` để quay về trang lịch sử, và người đã bấm giờ
  (dù không còn được giao) cũng gửi/xem ảnh được (`_get_portal_workorder` mở rộng theo `_history_domain`).

- `tiny_mrp`: phiếu xuất bù NVL (`mrp.material.supplement` + `.line`) ghi NVL xuất thêm do sai sót sau khi kho đã xác nhận,
  để đối chiếu/phạt. Không tạo stock move, chỉ lưu chứng từ. Nút "Tạo phiếu xuất bù NVL" trên portal công đoạn chỉ hiện khi
  `state_stock = confirmed` và lệnh/công đoạn chưa huỷ (`_can_create_supplement`). Form điền sẵn NVL của lệnh có số lượng khác 0
  (`_get_supplement_moves`), số lượng để trống; dòng không nhập số lượng bị bỏ qua. Ô tìm NVL (gõ không dấu) giống form yêu cầu
  phê duyệt, tìm trong mọi sản phẩm hàng hoá (`_get_supplement_products` ở controller); mỗi dòng có nút xoá.
  Nhân viên mặc định là người tạo phiếu và không sửa được.
  Trạng thái Nháp/Xác nhận; chỉ user `is_mrp_stock` xác nhận được. Portal `/my/material-supplements`: kho thấy mọi phiếu,
  người khác chỉ thấy phiếu mình tạo (`_supplement_domain`). Backend: Sản xuất > Vận hành > Phiếu xuất bù NVL, nút thống kê trên MO.
  Trạng thái Nháp/Xác nhận/Đã hủy: chỉ hủy được phiếu Nháp, do người tạo hoặc NV kho (`_user_can_cancel`); phiếu đã xác nhận không hủy.
- `tiny_mrp`: `mrp.production.priority_id` ("Mức ưu tiên", cùng master `mrp.workorder.priority` với công đoạn, đặt dưới tiêu đề
  form cạnh ô sao `priority` chuẩn). Portal `/my/productions` có cột Mức ưu tiên và xếp lệnh theo thứ tự master (chưa gán
  xếp cuối), cùng mức thì Đang thực hiện, Đã xác nhận, Nháp, rồi lệnh mới trước; trang chi tiết lệnh có badge. Mức đầu master là badge đỏ có sao (`_is_top_priority`).
- `tiny_mrp`: `mrp.production.last_done_workorder_name` = tên công đoạn xong sau cùng theo thứ tự công đoạn
  (xong rập, cắt, may thì là "May"), compute lưu DB. Hiện trên list lệnh sản xuất, portal (bảng `/my/productions`
  và trang chi tiết lệnh) dạng "Đã xong May". Trên portal, xong công đoạn rập (`is_pattern`) thì badge màu vàng
  (`_get_last_done_badge_class`) để kho thấy lệnh cần xuất kho, công đoạn khác màu xanh.
- `tiny_mrp` portal `/my/workorders` (`_sort_portal_workorders`): công đoạn làm được ngay (Đang thực hiện, hoặc Sẵn sàng và không có
  `_get_flow_block_reason`) lên trước, sau đó mới theo mức ưu tiên, ngày bắt đầu lệnh. `tiny_approvals_mrp` sắp lại sau khi thêm công đoạn chỉnh lại.
- `tiny_mrp` portal lệnh sản xuất: cột "Còn khả dụng" và trang chi tiết dòng NVL dùng `stock.move._get_portal_stock_qty()`
  (tồn thực tế, khả dụng = tồn thực tế - đã giữ hàng, theo kho của lệnh). Kho thêm/sửa chi tiết (move line) mà phần tăng thêm
  vượt khả dụng thì `_check_portal_free_qty` báo lỗi, yêu cầu tạo yêu cầu phê duyệt. Chọn theo lô có sẵn đã tự giới hạn theo tồn lô.

- `tiny_account_inter_company`: PO công ty thương mại mua của công ty sản xuất có tab "Thanh toán giữa 2 công ty"
  (`purchase.order.intercompany_payment_ids`, compute từ `invoice_ids.reconciled_payment_ids` và thanh toán đối ứng của
  các khoản cọc `account_payment_ids` trên SO sản xuất). Danh sách chỉ hiện với nhóm kế toán,
  nhân viên mua hàng thấy các số tổng. Thanh toán chưa có bút toán vẫn tính là đã trả (`_get_intercompany_pending_amount`).

## Phê duyệt mua hàng / bổ sung hàng

- `tiny_approvals_mrp`: hai loại `approval.category.approval_type` (`MRP_APPROVAL_TYPES`): `mrp_stock` = phê duyệt mua hàng
  (nút trên lệnh sản xuất), `mrp_replenishment` = phê duyệt bổ sung hàng (trang `/my/approvals`). Nút chỉ chọn sẵn loại, user đổi lại được ở ô Danh mục (`approval_type` trong form). Mỗi loại cần một danh mục
  ở công ty sản xuất; migration 19.0.0.4 tự tạo danh mục bổ sung hàng từ danh mục mua hàng.
  Ô Ghi chú trên form portal lưu vào `reason` của phiếu. Nút "Đưa về nháp" trên backend (`action_mrp_draft`) dùng cho phiếu chờ duyệt / bị từ chối;
  phiếu đã duyệt phải rút duyệt trước.
- `tiny_approvals_mrp_purchase`: khi phiếu đủ người duyệt, mua hàng tạo PO nháp riêng cho từng nhà cung cấp (không gộp PO có sẵn),
  thiếu nhà cung cấp thì chặn duyệt; bổ sung hàng cộng tồn kho bằng stock move điều chỉnh (`approval.product.line._add_stock`),
  không tạo PO để khỏi cộng tồn hai lần. Hàng theo lô chỉ cộng vào lô khi đang có đúng một lô, còn lại cộng vào dòng không lô.
  Phiếu đã cộng tồn thì không rút duyệt/hủy được. Phiếu mua hàng rút duyệt thì xóa PO nháp, PO đã xử lý thì chặn.

## tiny_stock_portal: nhận hàng / xuất kho trên portal

- Nhân viên kho (`res.users.is_mrp_stock`, tài khoản portal cũng được) nhập số lượng và xác nhận `stock.picking` của các công ty
  trong `company_ids`. Hai trang riêng theo `picking_type_id.code`: `/my/stock/receipts` (incoming), `/my/stock/deliveries` (outgoing);
  mở phiếu sai đường dẫn thì 404. Phiếu nội bộ và phiếu nháp không hiện.
- Menu website "Nhận hàng", "Xuất kho" (`views/menus.xml`) chỉ hiện với nhân viên kho, lọc theo url trong `website.menu._compute_visible`.
  "Xuất kho" đang tạm ẩn qua `_HIDDEN_MENU_URLS`.
- `_portal_set_quantities` ghi số lượng (hàng theo lô/serial nhập từng lô), `_portal_validate` gọi `button_validate` của core. Thiếu hàng
  thì hỏi tạo phiếu cho phần còn lại hay đóng luôn. Xuất kho: phần tăng thêm không được vượt tồn chưa giữ; nhận hàng được nhập nhiều hơn yêu cầu.
- Module khác chặn xác nhận bằng wizard (chất lượng, hạn dùng, SMS) thì portal báo lỗi, phải xác nhận trên backend.

## tiny_hr_attendance: điểm danh trên portal

- Dựa trên `hr.attendance` của core. Trang `/my/attendance` (menu "Điểm danh") có nút Vào ca/Ra ca, chỉ dùng được khi tài khoản đã gắn
  nhân viên (`hr.employee.user_id`). Tìm nhân viên bằng `res.users._get_portal_attendance_employee`, không dùng `employee_id`
  vì trường đó theo công ty của website.
- Vị trí cấu hình ở Chấm công > Cấu hình > Vị trí điểm danh (`tiny.attendance.location`): tọa độ, bán kính, sai số GPS tối đa, công ty
  (trống = dùng chung). Kiểm tra ở server cả lúc vào và ra (`hr.employee._check_attendance_position`), chưa có vị trí nào thì chặn.
- Form gửi kèm hành động đang hiện trên nút (`check_in`/`check_out`), khác trạng thái thật thì báo lỗi thay vì tự đảo.
- Route `/hr_attendance/systray_check_in_out` của core chạy sudo, không kiểm tra GPS, nên bị chặn với tài khoản portal (`controller/systray.py`).
- Trình duyệt chỉ cho đọc GPS trên https hoặc localhost.

## tiny_hr_holidays: xin nghỉ phép trên portal

- Dựa trên `hr.leave` của core, không có model mới. Trang `/my/time-off` (menu "Nghỉ phép"): số phép còn lại, danh sách đơn, xin nghỉ, hủy đơn.
  Chỉ dùng được khi tài khoản đã gắn nhân viên (`res.users._get_portal_time_off_employee`). Duyệt trên backend, app Nghỉ phép.
- Chạy bằng sudo nên phải tự lọc: đơn theo nhân viên đang đăng nhập, loại nghỉ theo công ty/quốc gia và phép đã cấp
  (`hr.employee._get_portal_leave_types`). Đủ phép, trùng ngày, ngày bắt buộc đi làm do `hr.leave` kiểm tra khi tạo.
- Không dùng `can_cancel` của core trên portal vì với sudo luôn đúng, dùng `_can_portal_cancel` (chờ duyệt/đã duyệt, chưa qua ngày bắt đầu).
- Form đổi ô theo `request_unit` của loại nghỉ; nghỉ theo giờ chỉ trong một ngày. Giấy tờ (ảnh, PDF) chỉ hiện khi loại nghỉ bật `support_document`.

## tiny_sale_mrp: phiếu dự toán

Dành cho sản phẩm làm theo yêu cầu khách, chưa tồn tại lúc báo giá.

- Model: `sale.estimate` > `sale.estimate.line` (một sản phẩm yêu cầu) >
  `sale.estimate.bom.line` (NVL) và `sale.estimate.operation` (hoạt động).
- Chi phí hoạt động = phút/60 × (chi phí giờ + chi phí nhân công × `employee_ratio`), khớp `mrp_workorder`.
  `sale.estimate.instruction` (tab Hướng dẫn) thành `quality.point` trên hoạt động của BOM khi tạo đơn.
- Giá vốn đơn vị `cost_unit` = NVL + hoạt động + chi phí khác (cột AG sheet `bespoke` file báo giá). Sau đó tính đúng như Excel:
  studio = AG × `studio_rate`, LN = (AG + studio) × `profit_rate_lv1/2`, `total_cost_lv1/2` = AG + studio + LN,
  6 giá `price_lv{1,2}_{1,2,3}` = total cost × `markup_lv*`. `price_level` (mặc định lv2) + `price_option` chọn `suggested_price`;
  `price_unit` (giá chốt, lên SO và `list_price`) = `suggested_price` làm tròn `price_rounding`, sửa tay được (`price_manual`).
  Bao bì chỉ hiển thị, không cộng vào giá. Kênh showroom/sỉ/ecom tính từ `price_unit` và `rrp_showroom` (mặc định = Mark up 2 (LV2) `showroom_markup_3` làm tròn).
  Mọi giá quy đổi USD (`*_usd`, `amount_total_usd`) làm tròn đến hàng đơn vị (`_round_usd`).
  Đã bỏ `markup_factor` và `estimate_markup_factor`.
- Tham số tính giá cấu hình trên công ty (`estimate_*`, trang "Tính giá dự toán"), chép sang từng dòng qua `default=` và sửa được.
  USD quy đổi theo tỷ giá Odoo (`sale.estimate._convert_to_usd`), USD chưa bật hoặc chưa có tỷ giá thì trả 0.
- `estimate_type`: `order` (dự toán đơn hàng, bắt buộc khách) / `price` (phiếu tính giá, menu Bán hàng > Tính giá, không tạo SO,
  trạng thái `done` = đã chốt giá, `action_convert_to_order` chép sang phiếu `order` mới). Bảng tính giá là list chỉ đọc
  của `sale.estimate.line`, bấm dòng gọi `action_open_estimate` (thuộc tính `action`/`type` trên `<list>`).
- `action_create_sale_order` tạo sản phẩm dùng chung (`company_id = False`), nhà cung cấp là công ty sản xuất,
  BOM của công ty sản xuất và SO nháp. Sau đó luồng liên công ty giữ nguyên: MO tự tìm thấy BOM vì sản phẩm chỉ có một BOM.
- Đưa phiếu về nháp rồi tạo đơn lại sẽ dùng lại sản phẩm, lưu trữ BOM cũ và tạo BOM mới.
- Dòng chưa có sản phẩm thì `_find_existing_product` tìm sản phẩm dùng chung cùng tên trước khi tạo mới (nhiều bản cùng tên thì báo lỗi).
  Sản phẩm đã có giữ nguyên đơn vị; BOM và dòng SO lấy đơn vị của sản phẩm. Sản phẩm có nhiều biến thể thì
  `_sync_product_variant` chọn biến thể có giá trị thuộc tính trùng `product_size` (biến thể đang gắn bị lưu trữ thì lấy biến thể đầu).
  BOM gắn với template nên dùng cho mọi biến thể; `quality.point` áp cho mọi biến thể.
- Nút "Xoá sản phẩm trùng" (`action_merge_duplicate_products`, quản trị bán hàng, cũng có trong Hành động của danh sách) dọn bản
  thừa do nút Tạo BOM cũ tạo: dòng có sản phẩm trùng tên với sản phẩm có trước (id nhỏ hơn) thì phiếu, bảng giá chuyển sang
  sản phẩm cũ, xoá BOM bản trùng, tạo lại BOM, rồi xoá bản trùng (còn chứng từ thì lưu trữ).
- Cấu hình bắt buộc trên công ty thương mại: `estimate_route_ids`.
- `product.pricelist.pricelist_type` (wholesale/global/local). `action_done` (Chốt giá phiếu tính giá) tạo/cập nhật sản phẩm
  (`_create_or_update_product`, chưa có BOM) rồi `_push_pricelist_price` ghi giá cố định (`applied_on='1_product'`):
  `price_unit` -> bảng giá Local, `rrp_intl` -> Global. Quy đổi sang tiền tệ bảng giá; USD làm tròn đơn vị, VND làm tròn nghìn.
  Chốt giá cũng tạo BOM công ty sản xuất (`_create_mrp_boms`) cho dòng có NVL, dòng chưa có NVL bỏ qua và ghi chatter.
  Phiếu đã chốt dùng nút "Tạo BOM công ty SX" (`action_create_mrp_bom`). `_create_bom` lưu trữ mọi BOM cũ của sản phẩm
  ở công ty sản xuất, nên sản phẩm luôn chỉ có một BOM đang dùng.
  Thiếu bảng giá/tỷ giá thì bỏ qua và ghi chatter. `action_convert_to_order` chép `product_id` sang phiếu mới.

## tiny_product: in tem item

Nút "In item" trên form và header list `product.product` (`action_open_item_label`) mở wizard `tiny.product.item.label`:
chọn bảng giá, mỗi sản phẩm một dòng kèm số tem. Report `tiny_product.report_product_item_label` in giấy nhiệt cuộn 2 hàng:
tem 35x22mm, khe giữa 2mm, mỗi trang PDF là một hàng 72x22mm (`_get_label_rows` chia cặp). Khi in người dùng tự chỉnh
máy in 97% (vùng in thật 70mm). Đã thử khổ 70mm, zoom, lùi lề trong code nhưng in càng lệch nên bỏ, giữ bố cục này. Tem in mã sản phẩm, thuộc tính
biến thể ("Size 12"), mã vạch Code128 (barcode, không có thì mã sản phẩm), giá theo bảng giá ("975 USD", số chẵn bỏ thập phân).
Cột "Số tem/hàng" (`labels_per_row`, mặc định 2) trên từng dòng: 1 = mỗi tem một trang, phóng to phủ cả 72x22mm
(`report_product_item_label_cell_full`); 2 = ghép cặp các tem liên tiếp như cũ. Trộn được trong một lần in.
Font Barlow Semi Condensed (`static/fonts`, OFL) nhúng thẳng vào report bằng data URI nên wkhtmltopdf không cần tải qua mạng.
Khối nội dung phải thấp hơn khổ trang (21mm/22mm), nếu không wkhtmltopdf dư một trang trắng cuối.

## tiny_product: tự sinh barcode

`product.product.create` tự điền `barcode` khi trống (cả biến thể và sản phẩm do phiếu dự toán tạo; context
`skip_auto_barcode=True` để tắt). `_generate_unique_barcodes` sinh 8 số: 7 số ngẫu nhiên (số đầu khác 0) + số kiểm tra EAN-8,
bỏ số trùng barcode sản phẩm (kể cả lưu trữ) hoặc đóng gói (`product.uom`) rồi sinh lại. Hành động "Sinh barcode"
(`action_generate_barcode`, trên list/form `product.product` và `product.template`, nhóm quản lý sản phẩm) điền cho sản phẩm
cũ chưa có barcode, sản phẩm đã có giữ nguyên.
Hành động "Đổi barcode sang 8 số" (`action_shorten_barcode`) thay mã toàn số dài hơn 8 số (mã 13 số sinh trước đây,
in tràn tem) và mã trống bằng mã 8 số mới; mã có chữ hoặc đã ngắn giữ nguyên.

## tiny_contacts: mã khách hàng

Mã KH dạng `X-YY-NNNN` (chữ cái - năm tạo - số thứ tự). Chữ cái: KH Việt Nam hoặc chưa chọn quốc gia lấy chữ đầu
của từ cuối trong tên, KH nước ngoài (`country_id.code != 'VN'`) lấy chữ đầu của từ đầu tiên, sinh khi tạo KH loại `customer` hoặc bấm
chuyển thành khách hàng. Phần số chạy liên tục qua các năm (mã cũ import từ hệ thống trước, VD `H-18-0008`).
Sequence `res.partner.code` dùng date range theo năm, nên trước khi lấy số `_sync_partner_sequence_with_codes` đẩy bộ đếm
lên số lớn nhất đang có + 1 (tìm bằng SQL, kể cả KH lưu trữ). Bộ đếm đã lớn hơn thì giữ nguyên.

## tiny_hr_overtime: phiếu tăng ca

Nhân viên tự đăng ký tăng ca trên portal (`/my/overtime`), quản lý duyệt ở backend (Chấm công > Tăng ca).
Giờ tăng ca tính lương = `hours_approved` trên phiếu (`tiny.overtime.request`), không tách từ giờ chấm công,
nên hồ sơ nhân viên nên để trống Overtime Ruleset để Odoo không tự sinh OT.

- Trạng thái: Nháp > Chờ duyệt > Đã duyệt > Đã chốt lương (`done`, khoá phiếu, chỉ quản trị chấm công chốt/bỏ chốt);
  Bị từ chối (wizard nhập lý do) / Đã hủy. Phiếu từ portal gửi duyệt luôn, nhân viên chỉ hủy được khi còn Chờ duyệt.
- Người duyệt mặc định `employee.attendance_manager_id`. Duyệt/từ chối: người duyệt của phiếu hoặc nhóm
  "Officer: Manage all attendances" (`can_approve`). Duyệt thì `hours_approved` = giờ đăng ký nếu chưa nhập.
- `ot_category`: Theo yêu cầu xưởng / Bù tiến độ, chỉ để phân loại báo cáo, không ảnh hưởng tỷ lệ.
- `tiny.overtime.type` (mã `code`, `rate` %, `day_type`): phiếu tự chọn loại theo ngày (`_get_day_type`: ngày nghỉ chung
  của công ty trong `resource.calendar.leaves` là ngày lễ, ngày lịch làm việc không làm là ngày nghỉ hằng tuần).
  `rate` chép sang phiếu khi tạo/đổi loại, sửa danh mục về sau không đổi phiếu cũ.
- Giờ nhập theo múi giờ nhân viên; giờ kết thúc nhỏ hơn giờ bắt đầu là qua đêm (`_get_local_period`). Không trùng giờ với
  phiếu chưa hủy/từ chối. Trần giờ ngày/tháng và hạn đăng ký trễ trên portal cấu hình ở Cài đặt Chấm công (`res.company.overtime_*`).
- Tính lương về sau gọi `tiny.overtime.request._get_overtime_summary(date_from, date_to)`: giờ và giờ quy đổi theo nhân viên, mã loại.

## Lưu ý khi sửa code

- Dữ liệu của công ty sản xuất phải đọc bằng `sudo().with_company(...)`. `standard_price` phụ thuộc công ty
  nên đơn giá NVL dự toán lấy theo công ty sản xuất. Nếu giá đó bằng 0 thì lấy giá vốn công ty trên phiếu, rồi đến công ty hiện tại.
- Khu vực sản xuất của 2 công ty nối với nhau bằng `mrp.workcenter.code`, duy nhất trong từng công ty. Phiếu dự toán chọn
  khu vực công ty thương mại; chi phí theo giờ và BOM dùng khu vực cùng mã ở công ty sản xuất (`_get_mrp_workcenter`).
- Nhân viên bán hàng không có quyền `mrp.workcenter`. Ô chọn khu vực đi qua `mrp.workcenter.web_name_search` với context
  `sale_estimate_workcenter`, chỉ trả về id và tên.
- `code_fabric` và `note` khai báo riêng trên cả `product.template` và `product.product`, nên phải ghi cả hai nơi.
  `code_fabric` là Many2one `product.product` (danh mục có `is_main_fabric`). Biến thể mới lấy theo template; đổi trên template
  chỉ cập nhật biến thể đang trống hoặc trùng mã cũ (`ProductTemplate.write`). Chữ cũ trước khi chuyển nằm ở cột `code_fabric_text_bak`.
- Dòng SO: `image_128` (theo `product_id`), `product_pattern_image` (theo `product_pattern_id`), `code_fabric` là compute lưu DB
  (`tiny_sale`), không dùng onchange. App điện thoại mở dòng bằng kanban/form không có các ô này, Odoo bỏ giá trị onchange
  của ô không có trong view. Code truyền sẵn giá trị khi tạo thì giữ nguyên giá trị đó.
- Tạo bản ghi có lịch làm việc cho công ty khác (như `mrp.workcenter`) phải dùng `with_company`, nếu không sẽ lỗi lệch công ty.
- Xác nhận SO ở công ty thương mại cần quyền Mua hàng, vì `tiny_sale_purchase` xác nhận PO bằng quyền người dùng hiện tại.

## Quy ước

- Chữ gốc trong code Python (tên trường, help, nhãn selection, `_description`, `_()`) viết bằng **tiếng Anh**, bản tiếng Việt
  để trong `i18n/vi_VN.po`. Odoo luôn ghi đè bản `en_US` của tên trường bằng chữ gốc mỗi khi nạp module, nên chữ gốc tiếng
  Việt sẽ không dịch được sang tiếng Anh. Chữ trong view XML/QWeb có thể để tiếng Việt và dịch bằng `en_US.po`.
- Sửa nhãn thì cập nhật cả `en_US.po` và `vi_VN.po`. Comment trong code viết tiếng Việt.
- Commit theo dạng `[IMP] tên_module`.
- Module mới có `author` "Tiny", `website` https://tiny.com.vn/, `version` `19.0.0.1`, `license` LGPL-3.
