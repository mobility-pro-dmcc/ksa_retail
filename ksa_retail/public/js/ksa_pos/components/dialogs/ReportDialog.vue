<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { reportsApi } from "../../api/endpoints";
import { createLatest } from "../../composables/latest";
import { useI18n } from "../../i18n";
import { useSessionStore } from "../../stores/session";
import { useUiStore } from "../../stores/ui";
import type { SalesReport } from "../../types";
import AppIcon from "../common/AppIcon.vue";
import MoneyAmount from "../common/MoneyAmount.vue";
import SegmentedControl from "../common/SegmentedControl.vue";
import ModalDialog from "./ModalDialog.vue";

/** Sales and payments of a period; opens on today. */
const emit = defineEmits<{ (event: "close"): void }>();
const session = useSessionStore();
const ui = useUiStore();
const { t, m } = useI18n();

const fromDate = ref(session.boot.today);
const toDate = ref(session.boot.today);
const mine = ref(false);
const report = ref<SalesReport | null>(null);
const loading = ref(false);
const list = ref<"invoices" | "orders" | "payments">("invoices");
const request = createLatest();

const validPeriod = computed(() => Boolean(fromDate.value && toDate.value) && fromDate.value <= toDate.value);
const args = computed(() => ({ from_date: fromDate.value, to_date: toDate.value, mine: (mine.value ? 1 : 0) as 0 | 1 }));
const exportUrl = computed(() => reportsApi.exportUrl(args.value));
const setList = (value: string) => (list.value = value === "orders" ? "orders" : value === "payments" ? "payments" : "invoices");

async function load() {
	if (!validPeriod.value) return;
	loading.value = true;
	try {
		const outcome = await request.run((signal) => reportsApi.salesAndPayments(args.value, { signal }));
		if (!outcome.superseded) report.value = outcome.value;
	} catch (error) {
		ui.reportError(error);
	} finally {
		loading.value = false;
	}
}

watch(args, () => void load());
onMounted(() => void load());
</script>

<template>
	<ModalDialog :title="t('salesReport')" :hint="t('salesReportHint')" wide @close="emit('close')">
		<div class="report-filters">
			<label class="field">
				<span class="field__label">{{ t("fromDate") }}</span>
				<input v-model="fromDate" class="input data" type="date" dir="ltr" data-autofocus :max="toDate || undefined" />
			</label>
			<label class="field">
				<span class="field__label">{{ t("toDate") }}</span>
				<input v-model="toDate" class="input data" type="date" dir="ltr" :min="fromDate || undefined" />
			</label>
			<label class="checkbox-field">
				<input v-model="mine" type="checkbox" />
				<span>{{ t("onlyMine") }}</span>
			</label>
		</div>
		<p v-if="!validPeriod" class="field__error">{{ t("periodInvalid") }}</p>

		<div v-if="!report" class="skeleton skeleton--form" />
		<div v-else class="report" :class="{ 'is-refreshing': loading }">
			<div class="report-cards">
				<section class="report-card">
					<h3>{{ t("salesOrders") }}</h3>
					<strong><MoneyAmount :value="report.orders.grand_total" /></strong>
					<small>{{ m.documentsCount(report.orders.count) }}</small>
				</section>
				<section class="report-card">
					<h3>{{ t("salesInvoices") }}</h3>
					<strong><MoneyAmount :value="report.invoices.grand_total" /></strong>
					<small>{{ m.documentsCount(report.invoices.count) }}</small>
					<dl>
						<div><dt>{{ t("beforeVat") }}</dt><dd><MoneyAmount :value="report.invoices.net_total" :currency="false" /></dd></div>
						<div><dt>{{ t("vat") }}</dt><dd><MoneyAmount :value="report.invoices.taxes" :currency="false" /></dd></div>
						<div><dt>{{ t("outstanding") }}</dt><dd><MoneyAmount :value="report.invoices.outstanding" :currency="false" /></dd></div>
					</dl>
				</section>
				<section class="report-card">
					<h3>{{ t("returns") }}</h3>
					<strong><MoneyAmount :value="report.returns.grand_total" /></strong>
					<small>{{ m.documentsCount(report.returns.count) }}</small>
					<dl>
						<div><dt>{{ t("netSales") }}</dt><dd><MoneyAmount :value="report.net_sales" :currency="false" /></dd></div>
					</dl>
				</section>
				<section class="report-card report-card--accent">
					<h3>{{ t("payments") }}</h3>
					<strong><MoneyAmount :value="report.payments.net" /></strong>
					<dl>
						<div><dt>{{ t("received") }}</dt><dd><MoneyAmount :value="report.payments.received" :currency="false" /></dd></div>
						<div><dt>{{ t("refunded") }}</dt><dd><MoneyAmount :value="report.payments.refunded" :currency="false" /></dd></div>
					</dl>
				</section>
			</div>

			<div class="report-table-wrap">
				<table class="report-table">
					<thead>
						<tr><th>{{ t("paymentMethod") }}</th><th>{{ t("received") }}</th><th>{{ t("refunded") }}</th><th>{{ t("net") }}</th></tr>
					</thead>
					<tbody>
						<tr v-if="!report.payments.by_mode.length"><td colspan="4">{{ t("noPayments") }}</td></tr>
						<tr v-for="row in report.payments.by_mode" :key="row.mode_of_payment">
							<td>{{ row.mode_of_payment }}</td>
							<td><MoneyAmount :value="row.received" :currency="false" /></td>
							<td><MoneyAmount :value="row.refunded" :currency="false" /></td>
							<td><MoneyAmount :value="row.net" :currency="false" /></td>
						</tr>
					</tbody>
				</table>
			</div>

			<SegmentedControl
				:model-value="list"
				:label="t('salesReport')"
				:options="[
					{ value: 'invoices', label: `${t('salesInvoices')} (${report.rows.invoices.length})` },
					{ value: 'orders', label: `${t('salesOrders')} (${report.rows.orders.length})` },
					{ value: 'payments', label: `${t('payments')} (${report.rows.payments.length})` },
				]"
				@update:model-value="setList"
			/>
			<div class="report-table-wrap report-table-wrap--rows">
				<table class="report-table">
					<tbody v-if="list === 'invoices'">
						<tr v-for="row in report.rows.invoices" :key="row.name" :class="{ 'is-return': row.is_return }">
							<td><bdi class="data">{{ row.name }}</bdi></td>
							<td class="data">{{ row.date }}</td>
							<td>{{ row.customer_name }}</td>
							<td><MoneyAmount :value="row.grand_total" :currency="false" /></td>
						</tr>
					</tbody>
					<tbody v-else-if="list === 'orders'">
						<tr v-for="row in report.rows.orders" :key="row.name">
							<td><bdi class="data">{{ row.name }}</bdi></td>
							<td class="data">{{ row.date }}</td>
							<td>{{ row.customer_name }}</td>
							<td><MoneyAmount :value="row.grand_total" :currency="false" /></td>
						</tr>
					</tbody>
					<tbody v-else>
						<tr v-for="row in report.rows.payments" :key="row.name" :class="{ 'is-return': row.amount < 0 }">
							<td><bdi class="data">{{ row.name }}</bdi></td>
							<td class="data">{{ row.date }}</td>
							<td>{{ row.customer_name }} · {{ row.mode_of_payment }}</td>
							<td><MoneyAmount :value="row.amount" :currency="false" /></td>
						</tr>
					</tbody>
				</table>
			</div>
			<p v-if="report.truncated" class="notice">{{ t("reportTruncated") }}</p>
		</div>

		<template #actions>
			<a class="button button--primary" :class="{ 'is-disabled': !validPeriod }" :href="validPeriod ? exportUrl : undefined" download>
				<AppIcon name="download" />{{ t("exportExcel") }}
			</a>
		</template>
	</ModalDialog>
</template>
