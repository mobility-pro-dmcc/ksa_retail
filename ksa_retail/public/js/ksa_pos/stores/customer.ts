/** The customer (or lead) being served and the search, which looks for one or the other. */
import { defineStore } from "pinia";
import { ref } from "vue";
import { customerApi, documentApi, filesApi, leadApi } from "../api/endpoints";
import { ApiError } from "../api/http";
import { createLatest, debounce } from "../composables/latest";
import { formatAmount } from "../domain/money";
import { messages } from "../i18n/messages";
import type { CustomerHit, CustomerSummary, DocumentHit, LeadSummary } from "../types";
import { useOrdersStore } from "./orders";
import { useQuotationsStore } from "./quotations";
import { useSaleStore } from "./sale";
import { useSessionStore } from "./session";
import { useUiStore } from "./ui";

const SEARCH_DELAY_MS = 220;
/** the server searches from this many characters (indexed lookups, see party_search.py) */
export const MIN_SEARCH_CHARS = 3;

export const useCustomerStore = defineStore("customer", () => {
	const query = ref("");
	/** what the search box looks for: customers or leads (never both in one list) */
	const mode = ref<"customer" | "lead" | "document">("customer");
	/** document search: orders, invoices, deliveries, quotations by number */
	const documentResults = ref<DocumentHit[] | null>(null);
	const results = ref<CustomerHit[] | null>(null);
	const leadResults = ref<LeadSummary[] | null>(null);
	/** a lead being served (quotations only); `selected` is then null */
	const lead = ref<LeadSummary | null>(null);
	const searching = ref(false);
	const selected = ref<CustomerSummary | null>(null);
	const applyingCredit = ref(false);
	const searchRequest = createLatest();
	const selectRequest = createLatest();

	async function search(text: string): Promise<void> {
		const length = text.trim().length;
		if (length > 0 && length < MIN_SEARCH_CHARS) {
			searchRequest.cancel();
			searching.value = false;
			if (mode.value === "lead") leadResults.value = [];
			else if (mode.value === "document") documentResults.value = [];
			else results.value = [];
			return;
		}
		searching.value = true;
		try {
			if (mode.value === "lead") {
				const outcome = await searchRequest.run((signal) => leadApi.search(text, { signal }));
				if (!outcome.superseded) leadResults.value = outcome.value;
				return;
			}
			if (mode.value === "document") {
				if (!text.trim()) {
					documentResults.value = [];
					return;
				}
				const outcome = await searchRequest.run((signal) => documentApi.search(text, { signal }));
				if (!outcome.superseded) documentResults.value = outcome.value;
				return;
			}
			const outcome = await searchRequest.run((signal) => customerApi.search(text, { signal }));
			if (!outcome.superseded) results.value = outcome.value;
		} catch (error) {
			useUiStore().reportError(error);
		} finally {
			searching.value = false;
		}
	}
	const searchSoon = debounce((text: string) => void search(text), SEARCH_DELAY_MS);

	function setQuery(text: string): void {
		query.value = text;
		searchSoon(text);
	}

	function setMode(next: "customer" | "lead" | "document"): void {
		if (mode.value === next) return;
		mode.value = next;
		results.value = null;
		leadResults.value = null;
		documentResults.value = null;
		void search(query.value);
	}

	/** `keepQuotation`: the open quotation stays (a lead's quotation, its lead just became this customer). */
	async function select(name: string, summary?: CustomerSummary, options: { keepQuotation?: boolean } = {}): Promise<void> {
		const orders = useOrdersStore();
		const quotations = useQuotationsStore();
		const sale = useSaleStore();
		results.value = null;
		leadResults.value = null;
		query.value = "";
		lead.value = null;
		if (sale.editing) sale.reset(); // an edit belongs to the previous customer's order
		else sale.leaveOrder(Boolean(options.keepQuotation));
		orders.reset();
		if (!options.keepQuotation) quotations.reset();
		else quotations.cards = null;
		try {
			if (summary) {
				selectRequest.cancel();
				selected.value = summary;
			} else {
				const outcome = await selectRequest.run((signal) => customerApi.get(name, { signal }));
				if (outcome.superseded) return;
				selected.value = outcome.value;
			}
			await orders.load();
			if (useUiStore().tab === "quotations") await quotations.load();
		} catch (error) {
			useUiStore().reportError(error);
		}
	}

	async function selectLead(name: string, summary?: LeadSummary): Promise<void> {
		const sale = useSaleStore();
		const ui = useUiStore();
		results.value = null;
		leadResults.value = null;
		query.value = "";
		if (sale.editing) sale.reset();
		else sale.leaveOrder();
		useOrdersStore().reset();
		useQuotationsStore().reset();
		selectRequest.cancel();
		selected.value = null;
		try {
			lead.value = summary ?? (await leadApi.get(name));
			if (ui.tab === "orders") ui.tab = "quotations";
			await useQuotationsStore().load();
		} catch (error) {
			useUiStore().reportError(error);
		}
	}

	async function registerLead(values: Record<string, string | number>): Promise<void> {
		const summary = await leadApi.register(values);
		await selectLead(summary.name, summary);
		useUiStore().notify(messages[useSessionStore().lang].leadCreated(summary.lead_name || summary.name));
	}

	/** A document from the search: its customer (or lead), then its order (or quotation). */
	async function selectDocument(hit: DocumentHit): Promise<void> {
		const ui = useUiStore();
		documentResults.value = null;
		if (hit.doctype === "Quotation") {
			ui.tab = "quotations"; // set first: selecting loads the list of the open tab
			if (hit.party_type === "Lead") await selectLead(hit.party);
			else await select(hit.party);
			await useQuotationsStore().open(hit.name);
			return;
		}
		if (hit.sales_order) ui.tab = "orders";
		await select(hit.party);
		if (hit.sales_order) {
			await useOrdersStore().open(hit.sales_order);
		} else {
			ui.notify(messages[useSessionStore().lang].documentWithoutOrder(hit.name), "error");
		}
	}

	/** No customer or lead: a new sale for the next customer. */
	function clear(): void {
		const sale = useSaleStore();
		selectRequest.cancel();
		selected.value = null;
		lead.value = null;
		results.value = null;
		leadResults.value = null;
		documentResults.value = null;
		query.value = "";
		sale.reset();
		useOrdersStore().reset();
		useQuotationsStore().reset();
	}

	async function refresh(): Promise<void> {
		if (!selected.value) return;
		const outcome = await selectRequest.run((signal) => customerApi.get(selected.value!.name, { signal }));
		if (!outcome.superseded) selected.value = outcome.value;
	}

	function setSummary(summary: CustomerSummary): void {
		if (!selected.value || selected.value.name === summary.name) selected.value = summary;
	}

	/** Creates the customer, then attaches the files to it (one upload each). A failed upload
	 * does not undo the customer: the message names the files to attach in ERPNext. */
	async function register(
		values: Record<string, string | number>,
		files: File[] = [],
		options: { keepQuotation?: boolean } = {},
	): Promise<void> {
		const text = messages[useSessionStore().lang];
		const ui = useUiStore();
		const summary = await customerApi.register(values);
		await select(summary.name, summary, options);
		const attached = await attachFiles(summary.name, files);
		ui.notify(text.customerCreated(summary.name), "success", attached ? [text.filesAttached(attached)] : []);
	}

	/** Attaches the files to the customer (one upload each); returns how many made it and
	 * reports the others (they can be attached in ERPNext). */
	async function attachFiles(customerName: string, files: File[]): Promise<number> {
		const failed: string[] = [];
		for (const file of files) {
			try {
				await filesApi.attach(file, "Customer", customerName);
			} catch (error) {
				const reason = error instanceof ApiError && error.message ? `: ${error.message}` : "";
				failed.push(`${file.name}${reason}`);
			}
		}
		if (failed.length) useUiStore().notify(messages[useSessionStore().lang].filesNotAttached, "error", failed);
		return files.length - failed.length;
	}

	async function applyCredit(): Promise<void> {
		if (!selected.value || applyingCredit.value) return;
		applyingCredit.value = true;
		try {
			const result = await customerApi.applyCredit(selected.value.name);
			selected.value = result.customer;
			const linked = result.links.reduce((total, link) => total + link.amount, 0);
			useUiStore().notify(messages[useSessionStore().lang].creditLinked(formatAmount(linked)));
			await useOrdersStore().refreshAfterChange();
		} catch (error) {
			useUiStore().reportError(error);
		} finally {
			applyingCredit.value = false;
		}
	}

	return {
		query,
		mode,
		results,
		leadResults,
		documentResults,
		lead,
		searching,
		selected,
		applyingCredit,
		setQuery,
		setMode,
		search,
		select,
		selectLead,
		selectDocument,
		clear,
		registerLead,
		refresh,
		setSummary,
		register,
		attachFiles,
		applyCredit,
	};
});
