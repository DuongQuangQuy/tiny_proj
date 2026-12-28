import { Interaction } from '@web/public/interaction';
import { registry } from '@web/core/registry';

export class PortalAttendance extends Interaction {
    // /my/attendance: lấy GPS rồi mới gửi form
    static selector = '.o_attendance_form';
    dynamicContent = {
        _root: { 't-on-submit.prevent': this.onSubmit },
        'button[type="submit"]': { 't-att-disabled': () => this.loading },
        '.o_geo_loading': { 't-att-class': () => ({ 'd-none': !this.loading }) },
        '[data-geo-error]': {
            't-att-class': (el) => ({ 'd-none': el.dataset.geoError !== this.error }),
        },
    };

    setup() {
        this.loading = false;
        this.error = '';
    }

    async onSubmit() {
        if (this.loading) {
            return;
        }
        // Trình duyệt chỉ cho đọc GPS trên https hoặc localhost
        if (!window.isSecureContext || !navigator.geolocation) {
            this.error = 'unsupported';
            return;
        }
        this.loading = true;
        this.error = '';
        this.updateContent();
        try {
            const { coords } = await this.waitFor(new Promise((resolve, reject) => {
                navigator.geolocation.getCurrentPosition(resolve, reject, {
                    enableHighAccuracy: true,
                    timeout: 20000,
                    maximumAge: 0,
                });
            }));
            this.el.elements.latitude.value = coords.latitude;
            this.el.elements.longitude.value = coords.longitude;
            this.el.elements.accuracy.value = coords.accuracy;
            this.el.submit();
        } catch (error) {
            this.loading = false;
            this.error = String(error.code || 2);
            this.updateContent();
        }
    }
}

registry.category('public.interactions').add('tiny_hr_attendance.portal_attendance', PortalAttendance);
