<script setup lang="ts">
import { useI18n } from "../../i18n";
import { useOrdersStore } from "../../stores/orders";
import { useQuotationsStore } from "../../stores/quotations";
import { useSaleStore } from "../../stores/sale";
import EmptyState from "../common/EmptyState.vue";
import QuotationCard from "./QuotationCard.vue";

const quotations = useQuotationsStore();
const orders = useOrdersStore();
const sale = useSaleStore();
const { t } = useI18n();

function toggle(name: string) {
	if (sale.editing) return; // finish or discard the edit first
	sale.resetPayments();
	if (quotations.active?.name === name) {
		quotations.close();
		return;
	}
	orders.close();
	void quotations.open(name);
}
</script>

<template>
	<div class="orders-panel">
		<div v-if="quotations.cards === null && !quotations.failed" class="card-grid">
			<div v-for="n in 4" :key="n" class="skeleton skeleton--order" />
		</div>
		<EmptyState v-else-if="quotations.failed && !quotations.cards" icon="alert" :title="t('loadFailed')">
			<button type="button" class="button" @click="quotations.load()">{{ t("retry") }}</button>
		</EmptyState>
		<EmptyState v-else-if="quotations.cards && !quotations.cards.length" icon="invoice" :title="t('noQuotations')" />
		<div v-else-if="quotations.cards" class="card-grid">
			<QuotationCard
				v-for="quotation in quotations.cards"
				:key="quotation.name"
				:quotation="quotation"
				:active="quotations.active?.name === quotation.name"
				:loading="quotations.opening === quotation.name"
				@open="toggle(quotation.name)"
			/>
		</div>
	</div>
</template>
