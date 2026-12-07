import { _t } from "@web/core/l10n/translation";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";
import { patch } from "@web/core/utils/patch";
import { renderToMarkup } from "@web/core/utils/render";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { Interaction } from "@web/public/interaction";
import { PortalHomeCounters } from "@portal/interactions/portal_home_counters";

// Odoo 19: portal dùng Interaction thay cho publicWidget, rpc thay cho jsonrpc (rpc_service đã bỏ)

patch(PortalHomeCounters.prototype, {
    getCountersAlwaysDisplayed() {
        return super.getCountersAlwaysDisplayed(...arguments).concat(["wallet_count"]);
    },
});

/**
 * Nút Nạp tiền / Rút tiền / Lịch sử trên từng thẻ ví ở /my/wallets.
 */
export class PortalWallet extends Interaction {
    static selector = ".o_wallet_operations";
    dynamicContent = {
        "#btnTopUpWallet": { "t-on-click": this.onClickTopUp },
        "#btnWithdrawWallet": { "t-on-click": this.onClickWithdraw },
        "#btnViewWalletTransactionHistory": { "t-on-click": this.onClickViewHistory },
    };

    setup() {
        this.walletId = parseInt(this.el.dataset.walletId);
        this.walletName = this.el.dataset.walletName;
    }

    onClickTopUp() {
        this.openWalletPaymentDialog({
            title: _t("Top Up Wallet: %s", this.walletName),
            precheckMethod: "check_before_top_up_wallet",
            walletOperation: "top-up",
        });
    }

    onClickWithdraw() {
        this.openWalletPaymentDialog({
            title: _t("Withdraw Wallet: %s", this.walletName),
            precheckMethod: "check_before_withdraw_wallet",
            walletOperation: "withdraw",
        });
    }

    onClickViewHistory() {
        window.location.href = `/my/wallets/transaction-history/${this.walletId}`;
    }

    openWalletPaymentDialog({ title, precheckMethod, walletOperation }) {
        this.services.dialog.add(ConfirmationDialog, {
            title,
            body: renderToMarkup("to_wallet.WalletPaymentDialog", {}),
            confirmLabel: _t("Confirm"),
            confirm: async () => {
                const amountEl = document.getElementById("paymentAmount");
                const amount = parseFloat(amountEl?.value);
                if (!amountEl || !amountEl.value) {
                    this.services.notification.add(_t("Please enter amount!"), {
                        title: _t("Warning"),
                        type: "warning",
                    });
                    return false; // Giữ hộp thoại mở để nhập lại
                }
                if (isNaN(amount) || amount <= 0) {
                    this.services.notification.add(_t("Amount must be positive!"), {
                        title: _t("Warning"),
                        type: "warning",
                    });
                    return false;
                }
                await this.waitFor(
                    this.services.orm.call("wallet", precheckMethod, [[this.walletId], amount], {
                        context: { portal_check_before_top_up_or_withdraw_wallet: true },
                    })
                );
                const url = await this.waitFor(
                    this.services.orm.call(
                        "payment.transaction",
                        "genarate_payment_link_top_up_or_withdraw_wallet",
                        [this.walletId, amount, walletOperation]
                    )
                );
                window.location.href = url;
            },
            cancel: () => {}, // Hiện nút Huỷ
        });
    }
}

/**
 * Nút "Thêm ví" ở /my/wallets.
 */
export class CreateWallet extends Interaction {
    static selector = ".o_create_wallet";
    dynamicContent = {
        "#btnCreateWallet": { "t-on-click": this.onClickCreateWallet },
    };

    async willStart() {
        this.dialogData = await rpc("/my/wallets/initialization-data");
    }

    onClickCreateWallet() {
        this.services.dialog.add(ConfirmationDialog, {
            title: _t("Add New Wallet"),
            body: renderToMarkup("to_wallet.CreateWalletDialogContent", {
                ...this.dialogData,
                csrf_token: odoo.csrf_token,
            }),
            confirmLabel: _t("Confirm"),
            confirm: async () => {
                const form = document.getElementById("createWalletForm");
                if (!form.reportValidity()) {
                    return false;
                }
                const formData = Object.fromEntries(new FormData(form).entries());
                const data = await this.waitFor(rpc("/my/wallets/create", formData));
                if (data.success) {
                    this.services.notification.add(_t("Create wallet successfully!"), { type: "info" });
                    window.location.reload();
                    return;
                }
                this.services.notification.add(data.error, { title: _t("Error"), type: "danger" });
            },
            cancel: () => {},
        });
    }
}

registry.category("public.interactions").add("to_wallet.portal_wallet", PortalWallet);
registry.category("public.interactions").add("to_wallet.create_wallet", CreateWallet);
