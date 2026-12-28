import { Interaction } from '@web/public/interaction';
import { registry } from '@web/core/registry';

export class PortalTimeOffForm extends Interaction {
    // /my/time-off/new: chỉ hiện các ô ứng với loại nghỉ (theo ngày, nửa ngày, giờ)
    static selector = '.o_time_off_form';
    dynamicContent = {
        _root: { 't-on-submit': () => (this.submitting = true) },
        // Bấm Back của trình duyệt: trang lấy lại từ bộ nhớ, phải mở lại nút gửi
        _window: { 't-on-pageshow': () => (this.submitting = false) },
        'select[name="holiday_status_id"]': { 't-on-change': () => {} },
        'input[name="request_date_from"]': { 't-on-change': this.onDateFromChange },
        '[data-units]': {
            't-att-class': (el) => ({ 'd-none': !el.dataset.units.split(' ').includes(this.unit) }),
        },
        '[data-units] input, [data-units] select': {
            't-att-disabled': (el) => !el.closest('[data-units]').dataset.units.split(' ').includes(this.unit),
        },
        '.o_time_off_attachments': { 't-att-class': () => ({ 'd-none': !this.typeData.supportDocument }) },
        '.o_time_off_attachments input': { 't-att-disabled': () => !this.typeData.supportDocument },
        'button[type="submit"]': { 't-att-disabled': () => this.submitting },
    };

    setup() {
        this.submitting = false;
    }

    get typeData() {
        return this.el.elements.holiday_status_id.selectedOptions[0]?.dataset || {};
    }

    get unit() {
        return this.typeData.unit || 'day';
    }

    onDateFromChange() {
        const { request_date_from: dateFrom, request_date_to: dateTo } = this.el.elements;
        if (!dateTo.value || dateTo.value < dateFrom.value) {
            dateTo.value = dateFrom.value;
        }
    }
}

registry.category('public.interactions').add('tiny_hr_holidays.portal_time_off_form', PortalTimeOffForm);
