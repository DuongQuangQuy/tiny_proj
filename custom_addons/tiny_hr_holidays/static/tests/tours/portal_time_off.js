import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("tiny_portal_time_off", {
    url: "/my/time-off",
    steps: () => [
        { trigger: "a[href='/my/time-off/new']", run: "click", expectUnloadPage: true },
        {
            content: "Loại theo giờ: ẩn đến ngày, hiện giờ",
            trigger: "select[name=holiday_status_id]",
            run: "selectByLabel Tour giờ",
        },
        { trigger: "input[name=request_hour_from]:visible:enabled" },
        { trigger: "form:not(:has(input[name=request_date_to]:visible))" },
        {
            content: "Loại nửa ngày: hiện buổi, ẩn giờ, hiện giấy tờ",
            trigger: "select[name=holiday_status_id]",
            run: "selectByLabel Tour nửa ngày",
        },
        { trigger: "form:not(:has(input[name=request_hour_from]:visible))" },
        { trigger: "input[name=attachments]:visible:enabled" },
        {
            content: "Đến ngày tự điền theo từ ngày",
            trigger: "input[name=request_date_from]",
            run({ anchor }) {
                anchor.value = nextMonday();
                anchor.dispatchEvent(new Event("change", { bubbles: true }));
                if (anchor.form.elements.request_date_to.value !== anchor.value) {
                    throw new Error("Đến ngày chưa điền theo từ ngày");
                }
            },
        },
        { trigger: "select[name=request_date_to_period]:visible", run: "select am" },
        { trigger: "textarea[name=name]", run: "edit Việc nhà" },
        { trigger: ".o_time_off_form button[type=submit]", run: "click", expectUnloadPage: true },
        { trigger: ".o_portal_time_off_detail:has(.alert-success):has(.text-bg-warning)" },
        { trigger: "dd:contains(0.5)" },
        { trigger: ".o_portal_time_off_detail summary", run: "click" },
        { trigger: "textarea[name=reason]", run: "edit Đổi kế hoạch" },
        { trigger: ".o_time_off_cancel_form button", run: "click", expectUnloadPage: true },
        { trigger: ".o_portal_time_off_detail:has(.alert-success):has(.text-bg-secondary)" },
    ],
});

function nextMonday() {
    const date = new Date();
    date.setDate(date.getDate() + 7 + ((8 - date.getDay()) % 7));
    return luxon.DateTime.fromJSDate(date).toISODate();
}
