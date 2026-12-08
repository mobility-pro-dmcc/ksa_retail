/** The quotations of the selected customer or lead, and the quotation open in the checkout. */
import { defineStore } from "pinia";
import { ref } from "vue";
import { quotationApi } from "../api/endpoints";
import { createLatest } from "../composables/latest";
import type { PartyType, QuotationCard, QuotationDetail } from "../types";
import { useCustomerStore } from "./customer";
import { useUiStore } from "./ui";

export const useQuotationsStore = defineStore("quotations", () => {
	/** null until the list arrives */
	const cards = ref<QuotationCard[] | null>(null);
	const loading = ref(false);
	const failed = ref(false);
	const active = ref<QuotationDetail | null>(null);
	const opening = ref<string | null>(null);
	const listRequest = createLatest();
	const detailRequest = createLatest();

	/** whom the quotations are for: the selected lead, else the selected customer */
	function party(): { type: PartyType; name: string } | null {
		const customer = useCustomerStore();
		if (customer.lead) return { type: "Lead", name: customer.lead.name };
		if (customer.selected) return { type: "Customer", name: customer.selected.name };
		return null;
	}

	async function load(): Promise<void> {
		const current = party();
		if (!current) return;
		loading.value = true;
		failed.value = false;
		try {
			const outcome = await listRequest.run((signal) => quotationApi.list(current.type, current.name, { signal }));
			if (!outcome.superseded) cards.value = outcome.value;
		} catch (error) {
			failed.value = true;
			useUiStore().reportError(error);
		} finally {
			loading.value = false;
		}
	}

	async function open(name: string): Promise<void> {
		opening.value = name;
		try {
			const outcome = await detailRequest.run((signal) => quotationApi.get(name, { signal }));
			if (!outcome.superseded) active.value = outcome.value;
		} catch (error) {
			useUiStore().reportError(error);
		} finally {
			if (opening.value === name) opening.value = null;
		}
	}

	function setActive(quotation: QuotationDetail | null): void {
		detailRequest.cancel();
		active.value = quotation;
	}

	function close(): void {
		setActive(null);
	}

	function reset(): void {
		listRequest.cancel();
		detailRequest.cancel();
		cards.value = null;
		active.value = null;
		failed.value = false;
	}

	return { cards, loading, failed, active, opening, party, load, open, setActive, close, reset };
});
