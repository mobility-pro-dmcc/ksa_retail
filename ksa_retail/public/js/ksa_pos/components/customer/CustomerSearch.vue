<script setup lang="ts">
import { computed, ref } from "vue";
import { useDismiss } from "../../composables/dismiss";
import { initials } from "../../domain/text";
import { useI18n } from "../../i18n";
import { MIN_SEARCH_CHARS, useCustomerStore } from "../../stores/customer";
import { useSessionStore } from "../../stores/session";
import AppIcon from "../common/AppIcon.vue";
import SegmentedControl from "../common/SegmentedControl.vue";

const customer = useCustomerStore();
const session = useSessionStore();
const { t, m } = useI18n();
const root = ref<HTMLElement | null>(null);
const input = ref<HTMLInputElement | null>(null);
const open = ref(false);
const highlighted = ref(0);
useDismiss(root, () => open.value, () => (open.value = false));

const DOC_LABEL = {
	"Sales Order": "docSalesOrder",
	"Sales Invoice": "docSalesInvoice",
	"Delivery Note": "docDeliveryNote",
	Quotation: "docQuotation",
} as const;

/** one list for the chosen mode: customers, leads or documents, never mixed */
const results = computed(() =>
	customer.mode === "document"
		? (customer.documentResults ?? []).map((hit) => ({
				name: `${hit.doctype}:${hit.name}`,
				title: hit.name,
				code: t(DOC_LABEL[hit.doctype]) + (hit.is_return ? ` · ${t("returnTag")}` : ""),
				mobile: hit.party_name || hit.party,
				area: hit.date,
			}))
		: customer.mode === "lead"
		? (customer.leadResults ?? []).map((hit) => ({
				name: hit.name,
				title: hit.lead_name || hit.company_name || hit.name,
				code: hit.company_name && hit.lead_name ? hit.company_name : null,
				mobile: hit.mobile_no,
				area: hit.territory,
			}))
		: (customer.results ?? []).map((hit) => ({
				name: hit.name,
				title: hit.customer_name,
				code: hit.name !== hit.customer_name ? hit.name : null,
				mobile: hit.mobile_no,
				area: hit.territory,
			})),
);
const tooShort = computed(() => {
	const length = customer.query.trim().length;
	return length > 0 && length < MIN_SEARCH_CHARS;
});
const placeholder = computed(() =>
	customer.mode === "lead" ? t("searchLeads") : customer.mode === "document" ? t("searchDocuments") : t("searchCustomers"),
);
const modes = computed(() => [
	{ value: "customer", label: t("customersMode") },
	...(session.boot.pos_settings.quotations ? [{ value: "lead", label: t("leadsMode") }] : []),
	{ value: "document", label: t("documentsMode") },
]);
const emptyText = computed(() =>
	customer.mode === "lead" ? t("noLeadMatches") : customer.mode === "document" ? t("noDocumentMatches") : t("noCustomerMatches"),
);

function setMode(value: string) {
	customer.setMode(value === "lead" || value === "document" ? value : "customer");
	open.value = true;
	highlighted.value = 0;
	input.value?.focus();
}

function onInput(event: Event) {
	open.value = true;
	highlighted.value = 0;
	customer.setQuery((event.target as HTMLInputElement).value);
}

function onFocus() {
	open.value = true;
	const current =
		customer.mode === "lead" ? customer.leadResults : customer.mode === "document" ? customer.documentResults : customer.results;
	if (current === null) void customer.search(customer.query);
}

function choose(name: string) {
	open.value = false;
	input.value?.blur();
	if (customer.mode === "document") {
		const hit = customer.documentResults?.find((row) => `${row.doctype}:${row.name}` === name);
		if (hit) void customer.selectDocument(hit);
	} else if (customer.mode === "lead") void customer.selectLead(name);
	else void customer.select(name);
}

function onKeydown(event: KeyboardEvent) {
	if (!open.value || !results.value.length) return;
	if (event.key === "ArrowDown" || event.key === "ArrowUp") {
		event.preventDefault();
		const step = event.key === "ArrowDown" ? 1 : -1;
		highlighted.value = (highlighted.value + step + results.value.length) % results.value.length;
	} else if (event.key === "Enter") {
		event.preventDefault();
		choose(results.value[highlighted.value].name);
	}
}

defineExpose({ focus: () => input.value?.focus() });
</script>

<template>
	<div ref="root" class="customer-search">
		<SegmentedControl
			class="customer-search__mode"
			:model-value="customer.mode"
			:label="t('searchCustomers')"
			:options="modes"
			@update:model-value="setMode"
		/>
		<label class="search-field search-field--command">
			<AppIcon name="search" />
			<span class="visually-hidden">{{ placeholder }}</span>
			<input
				ref="input"
				type="search"
				autocomplete="off"
				role="combobox"
				aria-autocomplete="list"
				aria-controls="customer-results"
				:aria-expanded="open"
				:placeholder="placeholder"
				:value="customer.query"
				@input="onInput"
				@focus="onFocus"
				@keydown="onKeydown"
			/>
			<kbd class="search-field__key" aria-hidden="true">/</kbd>
		</label>
		<div v-if="open" id="customer-results" class="popover customer-search__results" role="listbox">
			<p v-if="tooShort" class="customer-search__status">{{ m.typeMore(MIN_SEARCH_CHARS) }}</p>
			<p v-else-if="customer.searching && !results.length" class="customer-search__status">{{ t("searching") }}</p>
			<p v-else-if="!results.length" class="customer-search__status">{{ emptyText }}</p>
			<button
				v-for="(hit, index) in results"
				:key="hit.name"
				type="button"
				role="option"
				class="customer-hit"
				:aria-selected="index === highlighted"
				@pointerenter="highlighted = index"
				@click="choose(hit.name)"
			>
				<span class="monogram">{{ initials(hit.title) }}</span>
				<span class="customer-hit__main">
					<strong>{{ hit.title }}</strong>
					<span class="customer-hit__meta"><bdi v-if="hit.code" class="code">{{ hit.code }}</bdi><bdi v-if="hit.mobile" class="data">{{ hit.mobile }}</bdi></span>
				</span>
				<span class="customer-hit__area">{{ hit.area }}</span>
			</button>
		</div>
	</div>
</template>
