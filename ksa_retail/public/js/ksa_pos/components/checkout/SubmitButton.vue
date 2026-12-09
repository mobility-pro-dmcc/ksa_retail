<script setup lang="ts">
import { computed } from "vue";
import { formatAmount } from "../../domain/money";
import { useI18n } from "../../i18n";
import { useCustomerStore } from "../../stores/customer";
import { useSaleStore } from "../../stores/sale";
import { useSessionStore } from "../../stores/session";
import AppIcon from "../common/AppIcon.vue";

const sale = useSaleStore();
const customer = useCustomerStore();
const session = useSessionStore();
const { t, m } = useI18n();

const automatic = computed(() => session.boot.pos_settings.automatic);
const copy = computed(() => {
	switch (sale.intent) {
		case "items":
			return { label: automatic.value ? t("submitAutoItems") : t("submitItems") };
		case "both":
			return { label: automatic.value ? t("submitAutoBoth") : t("submitBoth") };
		case "pay":
			return { label: t("submitPay") };
		case "save":
			return { label: t("submitSave") };
		case "quote":
			return { label: t("submitQuote") };
		case "from_quote":
			return { label: automatic.value ? (sale.paidNow > 0 ? t("submitAutoBoth") : t("submitAutoItems")) : sale.paidNow > 0 ? t("submitFromQuoteBoth") : t("submitFromQuote") };
		default:
			return { label: t("submitNone") };
	}
});
const creating = computed(() => ["items", "both", "save", "quote", "from_quote"].includes(sale.intent));
/** why the items cannot be submitted yet (the server enforces the same rules) */
const blocker = computed(() => {
	if (!creating.value) return null;
	if (sale.belowMinimum.length) return m.value.belowMinimumNotice(sale.belowMinimum.join(", "));
	if (sale.cashShort > 0) return m.value.cashOnlyShort(formatAmount(sale.cashShort));
	return null;
});
const disabled = computed(
	() =>
		sale.intent === "none" ||
		!(customer.selected || customer.lead) ||
		Boolean(sale.busy) ||
		Boolean(blocker.value) ||
		(sale.intent === "save" && !sale.lines.length),
);
</script>

<template>
	<div class="submit-bar">
		<p v-if="blocker" class="submit-bar__notice" role="status"><AppIcon name="info" :size="15" />{{ blocker }}</p>
		<button type="button" class="submit-button" :class="{ 'is-busy': sale.busy === 'submit' }" :disabled="disabled" @click="sale.submit()">
			<AppIcon v-if="sale.intent !== 'none'" name="done" :size="20" />
			<span class="submit-button__label">{{ copy.label }}</span>
		</button>
	</div>
</template>
