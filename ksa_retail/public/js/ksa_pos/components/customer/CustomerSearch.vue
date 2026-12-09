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

/** one list for the chosen mode: customers or leads, never mixed */
const results = computed(() =>
	customer.mode === "lead"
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
const placeholder = computed(() => (customer.mode === "lead" ? t("searchLeads") : t("searchCustomers")));

function setMode(value: string) {
	customer.setMode(value === "lead" ? "lead" : "customer");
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
	if ((customer.mode === "lead" ? customer.leadResults : customer.results) === null) void customer.search(customer.query);
}

function choose(name: string) {
	open.value = false;
	input.value?.blur();
	if (customer.mode === "lead") void customer.selectLead(name);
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
			v-if="session.boot.pos_settings.quotations"
			class="customer-search__mode"
			:model-value="customer.mode"
			:label="t('searchCustomers')"
			:options="[
				{ value: 'customer', label: t('customersMode') },
				{ value: 'lead', label: t('leadsMode') },
			]"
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
			<p v-else-if="!results.length" class="customer-search__status">{{ customer.mode === "lead" ? t("noLeadMatches") : t("noCustomerMatches") }}</p>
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
