import { registry } from "@web/core/registry";

// Giả lập GPS của trình duyệt, tọa độ trùng vị trí tạo trong test
function mockPosition(latitude, longitude) {
    navigator.geolocation.getCurrentPosition = (resolve) =>
        resolve({ coords: { latitude, longitude, accuracy: 10 } });
}

registry.category("web_tour.tours").add("tiny_portal_attendance", {
    url: "/my/attendance",
    steps: () => [
        {
            content: "Từ chối quyền vị trí",
            trigger: ".o_attendance_form .btn-success",
            run({ click }) {
                navigator.geolocation.getCurrentPosition = (resolve, reject) => reject({ code: 1 });
                return click();
            },
        },
        {
            content: "Báo lỗi quyền, bấm lại được",
            trigger: "[data-geo-error='1']:visible",
        },
        {
            trigger: ".o_attendance_form button:enabled",
            run({ click }) {
                mockPosition(10.7769, 106.7009);
                return click();
            },
            expectUnloadPage: true,
        },
        {
            content: "Đã vào ca, bấm ra ca",
            trigger: ".o_portal_my_attendance:has(.o_attendance_form .btn-danger) .alert-success",
        },
        {
            trigger: ".o_attendance_form .btn-danger",
            run({ click }) {
                mockPosition(10.7769, 106.7009);
                return click();
            },
            expectUnloadPage: true,
        },
        {
            trigger: ".o_portal_my_attendance:has(.o_attendance_form .btn-success) .alert-success",
        },
    ],
});

registry.category("web_tour.tours").add("tiny_attendance_location_form", {
    steps: () => [
        {
            trigger: ".o_field_widget[name=name] input",
            run: "edit Xưởng tour",
        },
        {
            trigger: ".o_widget_tiny_current_position button",
            run({ click }) {
                mockPosition(10.5, 106.25);
                return click();
            },
        },
        {
            trigger: ".o_notification:contains(10 m)",
        },
        {
            trigger: ".o_form_button_save",
            run: "click",
        },
        {
            trigger: ".o_form_saved",
        },
    ],
});
