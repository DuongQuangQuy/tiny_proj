import { _t } from "@web/core/l10n/translation";
import { rpc, RPCError } from "@web/core/network/rpc";
import { patch } from "@web/core/utils/patch";
import { PaymentForm } from "@payment/interactions/payment_form";

// Odoo 19: form thanh toán là Interaction (@payment/interactions/payment_form), mở rộng bằng patch thay cho include

patch(PaymentForm.prototype, {
    /**
     * Thêm `wallet_id` vào tham số tạo giao dịch khi đang nạp ví (form có data-wallet-id).
     *
     * @override
     */
    _prepareTransactionRouteParams() {
        const transactionRouteParams = super._prepareTransactionRouteParams(...arguments);
        const walletId = parseInt(this.paymentContext["walletId"]);
        if (walletId) {
            transactionRouteParams["wallet_id"] = walletId;
        }
        return transactionRouteParams;
    },

    /**
     * Cổng Ví điện tử dùng luồng thanh toán trực tiếp (direct).
     *
     * @override
     */
    async _prepareInlineForm(providerId, providerCode, paymentOptionId, paymentMethodCode, flow) {
        if (providerCode !== "wallet") {
            await super._prepareInlineForm(...arguments);
            return;
        }
        this._setPaymentFlow("direct");
    },

    /**
     * Trừ ví ở server rồi chuyển sang trang trạng thái thanh toán.
     *
     * @override
     */
    async _processDirectFlow(providerCode, paymentOptionId, paymentMethodCode, processingValues) {
        if (providerCode !== "wallet") {
            await super._processDirectFlow(...arguments);
            return;
        }
        const walletId = parseInt(this.el.querySelector("select#wallet")?.value);
        try {
            await this.waitFor(
                rpc("/my/wallets/payment/status", {
                    reference: processingValues.reference,
                    wallet_id: walletId,
                })
            );
            window.location = "/payment/status";
        } catch (error) {
            if (error instanceof RPCError) {
                this._displayErrorDialog(_t("Payment processing failed"), error.data.message);
                this._enableButton();
            } else {
                throw error;
            }
        }
    },
});
