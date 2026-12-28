import { Component, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/** Nút điền tọa độ của thiết bị đang dùng vào form vị trí điểm danh. */
export class CurrentPosition extends Component {
    static template = "tiny_hr_attendance.CurrentPosition";
    static props = { ...standardWidgetProps };

    setup() {
        this.notification = useService("notification");
        this.state = useState({ loading: false });
    }

    async onClick() {
        if (!window.isSecureContext || !navigator.geolocation) {
            this.notification.add(_t("The browser cannot read the GPS position. Please use an https address."), {
                type: "danger",
            });
            return;
        }
        this.state.loading = true;
        try {
            const { coords } = await new Promise((resolve, reject) => {
                navigator.geolocation.getCurrentPosition(resolve, reject, {
                    enableHighAccuracy: true,
                    timeout: 20000,
                    maximumAge: 0,
                });
            });
            await this.props.record.update({ latitude: coords.latitude, longitude: coords.longitude });
            this.notification.add(_t("Position filled in, GPS error of %s m.", Math.round(coords.accuracy)), {
                type: coords.accuracy > 50 ? "warning" : "success",
            });
        } catch {
            this.notification.add(_t("Your position could not be read. Please allow location access and try again."), {
                type: "danger",
            });
        } finally {
            this.state.loading = false;
        }
    }
}

registry.category("view_widgets").add("tiny_current_position", { component: CurrentPosition });
