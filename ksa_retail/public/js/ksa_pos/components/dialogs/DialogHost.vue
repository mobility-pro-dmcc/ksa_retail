<script setup lang="ts">
import { useUiStore } from "../../stores/ui";
import BillSupplierDialog from "./BillSupplierDialog.vue";
import BrandDialog from "./BrandDialog.vue";
import ItemDialog from "./ItemDialog.vue";
import LeadDialog from "./LeadDialog.vue";
import QuantityDialog from "./QuantityDialog.vue";
import RegisterCustomerDialog from "./RegisterCustomerDialog.vue";
import ReportDialog from "./ReportDialog.vue";
import ReturnDialog from "./ReturnDialog.vue";
import SupplierDialog from "./SupplierDialog.vue";

const ui = useUiStore();
</script>

<template>
	<template v-if="ui.dialog">
		<RegisterCustomerDialog
			v-if="ui.dialog.kind === 'register'"
			:lead="ui.dialog.lead"
			:order-quotation="ui.dialog.orderQuotation"
			@close="ui.closeDialog()"
		/>
		<LeadDialog v-else-if="ui.dialog.kind === 'lead'" @close="ui.closeDialog()" />
		<QuantityDialog v-else-if="ui.dialog.kind === 'deliver'" mode="deliver" :supplier="ui.dialog.supplier" @close="ui.closeDialog()" />
		<QuantityDialog v-else-if="ui.dialog.kind === 'invoice'" mode="invoice" :supplier="false" @close="ui.closeDialog()" />
		<ReturnDialog v-else-if="ui.dialog.kind === 'return'" @close="ui.closeDialog()" />
		<SupplierDialog v-else-if="ui.dialog.kind === 'supplier'" :deliver="ui.dialog.deliver" @close="ui.closeDialog()" />
		<BillSupplierDialog v-else-if="ui.dialog.kind === 'billSupplier'" @close="ui.closeDialog()" />
		<ItemDialog v-else-if="ui.dialog.kind === 'item'" @close="ui.closeDialog()" />
		<BrandDialog v-else-if="ui.dialog.kind === 'brand'" @close="ui.closeDialog()" />
		<ReportDialog v-else-if="ui.dialog.kind === 'report'" @close="ui.closeDialog()" />
	</template>
</template>
