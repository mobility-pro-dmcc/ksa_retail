<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { catalogApi } from "../../api/endpoints";
import { createLatest, debounce } from "../../composables/latest";
import { useI18n } from "../../i18n";
import { useSaleStore } from "../../stores/sale";
import { useSessionStore } from "../../stores/session";
import { useUiStore } from "../../stores/ui";
import AppIcon from "../common/AppIcon.vue";
import ModalDialog from "./ModalDialog.vue";

const props = defineProps<{ deliver: boolean }>();
const emit = defineEmits<{ (event: "close"): void }>();
const sale = useSaleStore();
const session = useSessionStore();
const ui = useUiStore();
const { t } = useI18n();

const query = ref("");
const suppliers = ref<{ name: string; supplier_name: string }[] | null>(null);
const chosen = ref<string | null>(null);
const billNo = ref("");
const request = createLatest();
const rateRequest = createLatest();

/** one purchase rate per item (stock UOM), suggested by the server, editable */
const items = computed(() => {
	const seen = new Map<string, string>();
	for (const line of sale.lines) if (line.drop_ship && !seen.has(line.item_code)) seen.set(line.item_code, line.item_name);
	return [...seen].map(([code, name]) => ({ code, name }));
});
const rates = reactive<Record<string, number | null>>({});
const edited = new Set<string>();
const ratesReady = computed(() => items.value.every((item) => (rates[item.code] ?? 0) > 0));

async function loadRates() {
	try {
		const codes = items.value.map((item) => item.code);
		const outcome = await rateRequest.run((signal) => catalogApi.purchaseRates(codes, chosen.value, { signal }));
		if (outcome.superseded) return;
		for (const code of codes) if (!edited.has(code)) rates[code] = outcome.value[code] || null;
	} catch (error) {
		ui.reportError(error);
	}
}
watch(chosen, () => void loadRates());

function setRate(code: string, event: Event) {
	const value = (event.target as HTMLInputElement).value;
	edited.add(code);
	rates[code] = value === "" ? null : Math.max(0, Number(value));
}

async function load(text: string) {
	try {
		const outcome = await request.run((signal) => catalogApi.suppliers(text, { signal }));
		if (!outcome.superseded) suppliers.value = outcome.value;
	} catch (error) {
		ui.reportError(error);
	}
}
const loadSoon = debounce((text: string) => void load(text), 250);
onMounted(() => {
	void load("");
	void loadRates();
});

async function confirm() {
	if (!chosen.value) return;
	if (!ratesReady.value) {
		ui.notify(t("purchaseRateMissing"), "error");
		return;
	}
	const purchaseRates: Record<string, number> = {};
	for (const item of items.value) purchaseRates[item.code] = rates[item.code] ?? 0;
	const ok = await sale.createSale(props.deliver, { supplier: chosen.value, bill_no: billNo.value.trim() || null, rates: purchaseRates });
	if (ok) emit("close");
}
</script>

<template>
	<ModalDialog :title="t('supplierTitle')" :hint="t('supplierHint')" @close="emit('close')">
		<label class="search-field">
			<AppIcon name="search" />
			<span class="visually-hidden">{{ t("searchSuppliers") }}</span>
			<input
				v-model="query"
				type="search"
				autocomplete="off"
				data-autofocus
				:placeholder="t('searchSuppliers')"
				@input="loadSoon(query)"
			/>
		</label>
		<div class="supplier-list" role="radiogroup" :aria-label="t('searchSuppliers')">
			<div v-if="suppliers === null" class="skeleton skeleton--row" />
			<p v-else-if="!suppliers.length" class="notice">{{ t("noSuppliers") }}</p>
			<button
				v-for="supplier in suppliers ?? []"
				:key="supplier.name"
				type="button"
				role="radio"
				class="supplier-option"
				:aria-checked="chosen === supplier.name"
				@click="chosen = supplier.name"
			>
				<strong>{{ supplier.supplier_name }}</strong><bdi class="data">{{ supplier.name }}</bdi>
			</button>
		</div>
		<fieldset class="purchase-rates">
			<legend class="field__label">{{ t("purchaseRates") }}</legend>
			<label v-for="item in items" :key="item.code" class="purchase-rate">
				<span class="purchase-rate__item"><span>{{ item.name }}</span><bdi class="data">{{ item.code }}</bdi></span>
				<input
					class="input input--small data"
					:class="{ 'is-below': !(rates[item.code] ?? 0) }"
					type="number"
					min="0"
					step="0.01"
					:value="rates[item.code] ?? ''"
					:aria-label="`${t('purchaseRates')} ${item.name}`"
					@change="setRate(item.code, $event)"
				/>
			</label>
		</fieldset>
		<label class="field">
			<span class="field__label">{{ t("supplierInvoiceNo") }}</span>
			<input v-model="billNo" class="input" dir="ltr" />
			<span v-if="session.boot.bill_no_required" class="field__help">{{ t("supplierInvoiceLater") }}</span>
		</label>
		<template #actions>
			<button type="button" class="button button--primary" :class="{ 'is-busy': Boolean(sale.busy) }" :disabled="!chosen || !ratesReady || Boolean(sale.busy)" @click="confirm">
				<AppIcon name="truck" />{{ t("confirm") }}
			</button>
		</template>
	</ModalDialog>
</template>
