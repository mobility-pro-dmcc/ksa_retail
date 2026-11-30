<script setup lang="ts">
import { computed } from "vue";
import { formatAmount } from "../../domain/money";
import { useI18n } from "../../i18n";
import { useCustomerStore } from "../../stores/customer";
import { useSaleStore } from "../../stores/sale";
import AppIcon from "../common/AppIcon.vue";

const sale = useSaleStore();
const customer = useCustomerStore();
const { t, m } = useI18n();

const copy = computed(() => {
	switch (sale.intent) {
		case "items":
			return { label: t("submitItems"), hint: t("submitItemsHint") };
		case "both":
			return { label: t("submitBoth"), hint: t("submitBothHint") };
		case "pay":
			return { label: t("submitPay"), hint: sale.viewingOrder ? t("submitPayOrderHint") : t("submitPayAdvanceHint") };
		case "save":
			return { label: t("submitSave"), hint: t("submitSaveHint") };
		default:
			return { label: t("submitNone"), hint: "" };
	}
});
const creating = computed(() => sale.intent === "items" || sale.intent === "both" || sale.intent === "save");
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
		!customer.selected ||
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
			<small v-if="copy.hint" class="submit-button__hint">{{ copy.hint }}</small>
		</button>
	</div>
</template>
