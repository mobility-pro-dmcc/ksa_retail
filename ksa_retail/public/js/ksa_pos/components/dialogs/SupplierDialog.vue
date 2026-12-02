<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from "vue";
import { catalogApi } from "../../api/endpoints";
import { createLatest, debounce } from "../../composables/latest";
import { collectValues, initialValues } from "../../domain/forms";
import { useI18n } from "../../i18n";
import { useSaleStore } from "../../stores/sale";
import { useSessionStore } from "../../stores/session";
import { useUiStore } from "../../stores/ui";
import AppIcon from "../common/AppIcon.vue";
import QuickEntryFields from "../common/QuickEntryFields.vue";
import SegmentedControl from "../common/SegmentedControl.vue";
import type { FormField } from "../../types";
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
/** "receipt": the supplier delivers (Purchase Receipt + invoice without stock) */
const mode = ref<"invoice" | "receipt">("invoice");
const setMode = (value: string) => (mode.value = value === "receipt" ? "receipt" : "invoice");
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

// ------------------------------------------------------------------ new supplier (quick entry)
const creating = ref(false);
const supplierFields = ref<FormField[] | null>(null);
const supplierValues = reactive<Record<string, string | number>>({});
const supplierErrors = reactive<Record<string, boolean>>({});
const savingSupplier = ref(false);

async function startCreate() {
	creating.value = true;
	if (supplierFields.value) return;
	try {
		supplierFields.value = await catalogApi.supplierForm();
		Object.assign(supplierValues, initialValues(supplierFields.value), query.value.trim() ? { supplier_name: query.value.trim() } : {});
	} catch (error) {
		ui.reportError(error);
		creating.value = false;
	}
}

async function saveSupplier() {
	if (!supplierFields.value || savingSupplier.value) return;
	const result = collectValues(supplierFields.value, supplierValues);
	Object.assign(supplierErrors, result.errors);
	if (!result.valid) return;
	savingSupplier.value = true;
	try {
		const created = await catalogApi.registerSupplier(result.payload);
		suppliers.value = [created, ...(suppliers.value ?? []).filter((s) => s.name !== created.name)];
		chosen.value = created.name;
		query.value = "";
		creating.value = false;
		supplierFields.value = null;
		ui.notify(t("supplierCreated"), "success", [created.supplier_name]);
	} catch (error) {
		ui.reportError(error);
	} finally {
		savingSupplier.value = false;
	}
}

async function confirm() {
	if (!chosen.value) return;
	if (!ratesReady.value) {
		ui.notify(t("purchaseRateMissing"), "error");
		return;
	}
	const purchaseRates: Record<string, number> = {};
	for (const item of items.value) purchaseRates[item.code] = rates[item.code] ?? 0;
	const ok = await sale.createSale(props.deliver, {
		supplier: chosen.value,
		bill_no: billNo.value.trim() || null,
		rates: purchaseRates,
		supplier_delivers: mode.value === "receipt",
	});
	if (ok) emit("close");
}
</script>

<template>
	<ModalDialog :title="creating ? t('newSupplier') : t('supplierTitle')" :hint="creating ? t('newSupplierHint') : t('supplierHint')" :wide="creating" @close="emit('close')">
		<template v-if="creating">
			<div v-if="!supplierFields" class="skeleton skeleton--form" />
			<form v-else novalidate @submit.prevent="saveSupplier">
				<QuickEntryFields :fields="supplierFields" :values="supplierValues" :errors="supplierErrors" autofocus="supplier_name" />
				<button type="submit" hidden />
			</form>
		</template>
		<template v-else>
		<div class="supplier-search">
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
		<button v-if="session.can('Supplier', 'create')" type="button" class="button button--quiet" @click="startCreate">
			<AppIcon name="plus" /><span>{{ t("newSupplier") }}</span>
		</button>
		</div>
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
		<div class="field">
			<span class="field__label">{{ t("supplierHow") }}</span>
			<SegmentedControl
				:model-value="mode"
				:label="t('supplierHow')"
				:options="[
					{ value: 'invoice', label: t('supplierModeInvoice') },
					{ value: 'receipt', label: t('supplierModeReceipt') },
				]"
				@update:model-value="setMode"
			/>
			<span class="field__help">{{ mode === "receipt" ? t("supplierModeReceiptHint") : t("supplierModeInvoiceHint") }}</span>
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
			<span v-if="session.boot.bill_no_required" class="field__help">{{
				mode === "receipt" ? t("supplierReceiptInvoiceLater") : t("supplierInvoiceLater")
			}}</span>
		</label>
		</template>
		<template #actions>
			<template v-if="creating">
				<button type="button" class="button" @click="creating = false">{{ t("backToSuppliers") }}</button>
				<button type="button" class="button button--primary" :class="{ 'is-busy': savingSupplier }" :disabled="!supplierFields || savingSupplier" @click="saveSupplier">
					<AppIcon name="plus" />{{ t("saveAndSelect") }}
				</button>
			</template>
			<button v-else type="button" class="button button--primary" :class="{ 'is-busy': Boolean(sale.busy) }" :disabled="!chosen || !ratesReady || Boolean(sale.busy)" @click="confirm">
				<AppIcon name="truck" />{{ t("confirm") }}
			</button>
		</template>
	</ModalDialog>
</template>
