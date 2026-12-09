<script setup lang="ts">
import { computed, ref } from "vue";
import { quotationApi } from "../../api/endpoints";
import { usePrinting } from "../../composables/printing";
import { isBelowMinimum } from "../../domain/checkout";
import { dimensionLabel } from "../../domain/dimensions";
import { formatQuantity } from "../../domain/money";
import { addDays } from "../../domain/quotations";
import { uid } from "../../domain/text";
import { useI18n } from "../../i18n";
import { useCustomerStore } from "../../stores/customer";
import { useOrdersStore } from "../../stores/orders";
import { useQuotationsStore } from "../../stores/quotations";
import { useSaleStore } from "../../stores/sale";
import { useSessionStore } from "../../stores/session";
import { useUiStore } from "../../stores/ui";
import AppIcon from "../common/AppIcon.vue";
import EmptyState from "../common/EmptyState.vue";
import MoneyAmount from "../common/MoneyAmount.vue";
import SegmentedControl from "../common/SegmentedControl.vue";
import QuotationStatus from "../orders/QuotationStatus.vue";
import CartLineRow from "./CartLineRow.vue";
import DiscountControl from "./DiscountControl.vue";
import LinkedDocuments from "./LinkedDocuments.vue";
import OperationBar from "./OperationBar.vue";
import OrderLineRow from "./OrderLineRow.vue";
import PaymentRows from "./PaymentRows.vue";
import SubmitButton from "./SubmitButton.vue";
import TotalsSummary from "./TotalsSummary.vue";

const sale = useSaleStore();
const orders = useOrdersStore();
const quotations = useQuotationsStore();
const customer = useCustomerStore();
const session = useSessionStore();
const ui = useUiStore();
const { t } = useI18n();
const printDocument = usePrinting();

const order = computed(() => orders.active);
const quotation = computed(() => (sale.viewingQuotation ? quotations.active : null));
const title = computed(() => {
	if (sale.editing) return t("editingOrder");
	if (order.value) return t("order");
	if (quotation.value) return t("quotation");
	return sale.quotingMode ? t("newQuotation") : t("newSale");
});
/** a customer's new cart: sale or quotation (a lead's cart is always a quotation) */
const showKind = computed(
	() => session.boot.pos_settings.quotations && Boolean(customer.selected) && !order.value && !quotation.value && !sale.editing && session.can("Quotation", "create"),
);
/** Automatic order flow: a new sale is delivered and invoiced by the main button */
const showOperations = computed(() => !sale.quotingMode && !quotation.value && (Boolean(order.value) || !session.boot.pos_settings.automatic));
const setKind = (value: string) => sale.setKind(value === "quotation" ? "quotation" : "sale");
/** the default validity is shown as a date the cashier can change */
const validTill = computed({
	get: () => sale.validTill || addDays(session.boot.today, session.boot.quotation_valid_days || 15),
	set: (value: string) => (sale.validTill = value),
});
const lineDims = (dims: Record<string, string | null | undefined>) => dimensionLabel(dims, session.dimensionFields);

// ------------------------------------------------------------------ mark lost
const losing = ref(false);
const lostReason = ref("");
const markingLost = ref(false);
/** Quotation Lost Reasons to choose from; a reason typed in that is not listed is added */
const lostReasons = ref<string[]>([]);

async function openLost() {
	losing.value = !losing.value;
	if (!losing.value) return;
	try {
		lostReasons.value = await quotationApi.lostReasons();
	} catch (error) {
		ui.reportError(error);
	}
}

async function markLost() {
	if (!quotation.value || markingLost.value || !lostReason.value.trim()) return;
	markingLost.value = true;
	try {
		const updated = await quotationApi.markLost({ client_ref: uid(), quotation: quotation.value.name, reason: lostReason.value.trim() || null });
		quotations.setActive(updated);
		void quotations.load();
		losing.value = false;
		lostReason.value = "";
		ui.notify(t("markedLost"));
	} catch (error) {
		ui.reportError(error);
	} finally {
		markingLost.value = false;
	}
}

function closeQuotation() {
	quotations.close();
	sale.resetPayments();
}
const quotedLine = (index: number) => sale.quote?.lines[index] ?? null;
const canReturn = computed(() => Boolean(order.value?.can_return) && session.can("Delivery Note", "submit"));

function closeOrder() {
	if (sale.editing) sale.reset();
	orders.close();
	sale.resetPayments();
}
</script>

<template>
	<aside class="checkout" :aria-label="title">
		<header class="checkout__head">
			<h2 class="checkout__title">{{ title }}</h2>
			<span v-if="order" class="order-pill">
				<bdi class="data">{{ order.name }}</bdi>
				<button type="button" :aria-label="t('closeOrder')" :title="t('closeOrder')" @click="closeOrder"><AppIcon name="close" :size="13" /></button>
			</span>
			<span v-else-if="quotation" class="order-pill">
				<bdi class="data">{{ quotation.name }}</bdi>
				<button type="button" :aria-label="t('closeQuotation')" :title="t('closeQuotation')" @click="closeQuotation"><AppIcon name="close" :size="13" /></button>
			</span>
		</header>
		<SegmentedControl
			v-if="showKind"
			class="checkout__kind"
			:model-value="sale.kind"
			:label="t('newSale')"
			:options="[
				{ value: 'sale', label: t('saleMode') },
				{ value: 'quotation', label: t('quotationMode') },
			]"
			@update:model-value="setKind"
		/>

		<div v-if="sale.editing" class="edit-banner">
			<AppIcon name="edit" />
			<button type="button" class="link-button" @click="sale.cancelEdit()">{{ t("discardChanges") }}</button>
		</div>
		<template v-else-if="showOperations">
			<OperationBar />
		</template>

		<div class="checkout__body">
			<section class="checkout-section" :aria-label="t('items')">
				<header class="section-label">
					<span>{{ t("items") }}</span>
					<span v-if="quotation" class="section-label__actions">
						<QuotationStatus :status="quotation.status" />
						<button type="button" class="link-button" @click="printDocument({ doctype: 'Quotation', name: quotation.name })">
							<AppIcon name="print" :size="15" />{{ t("print") }}
						</button>
						<button v-if="quotation.can_lose" type="button" class="link-button link-button--danger" @click="openLost">
							<AppIcon name="close" :size="15" />{{ t("markLost") }}
						</button>
					</span>
					<span v-else-if="order && !sale.editing" class="section-label__actions">
						<button v-if="canReturn" type="button" class="link-button link-button--danger" @click="ui.openDialog({ kind: 'return' })">
							<AppIcon name="undo" :size="15" />{{ t("returnItems") }}
						</button>
						<span v-if="order.edit_block" class="badge" :title="order.edit_block">{{ t("locked") }}</span>
						<button v-else type="button" class="link-button" @click="sale.startEdit(order)"><AppIcon name="edit" :size="15" />{{ t("edit") }}</button>
					</span>
					<span v-else class="count">{{ sale.lines.length }}</span>
				</header>
				<form v-if="quotation && losing" class="lost-form" @submit.prevent="markLost">
					<label class="field">
						<span class="field__label">{{ t("lostReason") }}</span>
						<input v-model="lostReason" class="input" list="ksa-lost-reasons" autocomplete="off" required data-autofocus />
						<datalist id="ksa-lost-reasons">
							<option v-for="reason in lostReasons" :key="reason" :value="reason" />
						</datalist>
					</label>
					<button type="submit" class="button button--danger" :class="{ 'is-busy': markingLost }" :disabled="markingLost || !lostReason.trim()">
						{{ t("confirmLost") }}
					</button>
				</form>
				<div v-if="quotation" class="cart-lines">
					<div v-for="(line, index) in quotation.lines" :key="index" class="cart-line">
						<div class="cart-line__info">
							<span class="cart-line__name">{{ line.item_name }}</span>
							<span class="cart-line__meta">
								<bdi class="data">{{ line.item_code }}</bdi>
								<bdi v-if="lineDims(line.dims)" class="tag data">{{ lineDims(line.dims) }}</bdi>
							</span>
						</div>
						<span class="cart-line__amount"><MoneyAmount :value="line.amount" :currency="false" /></span>
						<div class="cart-line__controls">
							<span class="data">{{ formatQuantity(line.qty) }} × <MoneyAmount :value="line.rate" :currency="false" /></span>
							<small v-if="quotation.valid_till" class="data">{{ t("validTill") }} {{ quotation.valid_till }}</small>
						</div>
					</div>
				</div>
				<div v-else-if="order && !sale.editing" class="cart-lines">
					<OrderLineRow v-for="line in order.lines" :key="line.so_detail" :line="line" />
				</div>
				<div v-else-if="sale.lines.length" class="cart-lines">
					<CartLineRow
						v-for="(line, index) in sale.lines"
						:key="line.key"
						:line="line"
						:amount="quotedLine(index)?.amount ?? null"
						:quoted-rate="quotedLine(index)?.rate ?? null"
						:min-rate="quotedLine(index)?.min_rate ?? null"
						:below="isBelowMinimum(quotedLine(index))"
					/>
				</div>
				<EmptyState v-else icon="box" :title="t('emptyCartTitle')">
					<button type="button" class="link-button" @click="ui.tab = 'products'">{{ t("browseProducts") }}<AppIcon name="chevron" :size="14" class="icon--forward" /></button>
				</EmptyState>
			</section>

			<label v-if="sale.quotingMode" class="field valid-till">
				<span class="field__label">{{ t("validTill") }}</span>
				<input v-model="validTill" class="input data" type="date" dir="ltr" :min="session.boot.today" />
			</label>
			<PaymentRows v-if="!sale.editing && !sale.quotingMode && (!quotation || quotation.can_order)" />
			<DiscountControl v-if="!order && !quotation" />
			<TotalsSummary />
			<LinkedDocuments v-if="order && !sale.editing" :order="order" />
		</div>

		<SubmitButton />
	</aside>
</template>
