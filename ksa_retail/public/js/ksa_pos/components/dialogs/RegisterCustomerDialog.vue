<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { customerApi, leadApi } from "../../api/endpoints";
import { collectValues, initialValues } from "../../domain/forms";
import { useI18n } from "../../i18n";
import { useCustomerStore } from "../../stores/customer";
import { useSaleStore } from "../../stores/sale";
import { useSessionStore } from "../../stores/session";
import { useUiStore } from "../../stores/ui";
import type { FormField } from "../../types";
import AppIcon from "../common/AppIcon.vue";
import QuickEntryFields from "../common/QuickEntryFields.vue";
import ModalDialog from "./ModalDialog.vue";

/** The Customer quick entry of ERPNext, rebuilt for the POS: same fields, order and sections. */
/** `lead`: the customer comes from this lead (its details start the form); `orderQuotation`:
 * then the open quotation becomes a Sales Order for it. */
const props = defineProps<{ lead?: string; orderQuotation?: boolean }>();
const emit = defineEmits<{ (event: "close"): void }>();
const session = useSessionStore();
const customer = useCustomerStore();
const ui = useUiStore();
const { t } = useI18n();

const fields = ref<FormField[] | null>(null);
const dialog = ref<InstanceType<typeof ModalDialog> | null>(null);
const values = reactive<Record<string, string | number>>({});
const errors = reactive<Record<string, boolean>>({});
const saving = ref(false);
/** files attached to the customer once it is saved */
const files = ref<File[]>([]);
const fileInput = ref<HTMLInputElement | null>(null);

function addFiles(event: Event) {
	const input = event.target as HTMLInputElement;
	const known = new Set(files.value.map((f) => `${f.name}:${f.size}`));
	files.value = [...files.value, ...Array.from(input.files ?? []).filter((f) => !known.has(`${f.name}:${f.size}`))];
	input.value = "";
}

function removeFile(index: number) {
	files.value = files.value.filter((_file, i) => i !== index);
}

function fileSize(bytes: number): string {
	return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;
}
const fullFormUrl = computed(() => `${session.boot.desk_url.replace(/\/$/, "")}/customer/new`);

onMounted(async () => {
	try {
		fields.value = await customerApi.registrationForm();
		Object.assign(values, initialValues(fields.value));
		if (props.lead) Object.assign(values, await leadApi.customerValues(props.lead));
		void dialog.value?.focusFirst();
	} catch (error) {
		ui.reportError(error);
		emit("close");
	}
});

async function save() {
	if (!fields.value || saving.value) return;
	const result = collectValues(fields.value, values);
	Object.assign(errors, result.errors);
	if (!result.valid) return;
	saving.value = true;
	try {
		if (props.orderQuotation) {
			// the customer and the Sales Order are created together: an error saves neither,
			// and the form stays open to correct it
			if (await useSaleStore().orderFromQuotation(result.payload)) {
				const created = customer.selected?.name;
				if (created && files.value.length) await customer.attachFiles(created, files.value);
				emit("close");
			}
			return;
		}
		const payload = props.lead ? { ...result.payload, lead_name: props.lead } : result.payload;
		await customer.register(payload, files.value);
		emit("close");
	} catch (error) {
		ui.reportError(error);
	} finally {
		saving.value = false;
	}
}
</script>

<template>
	<ModalDialog ref="dialog" :title="t('registerTitle')" wide @close="emit('close')">
		<div v-if="!fields" class="skeleton skeleton--form" />
		<form v-else novalidate @submit.prevent="save">
			<QuickEntryFields :fields="fields" :values="values" :errors="errors" autofocus="customer_name" />
			<fieldset class="quick-entry__section attachments">
				<legend class="quick-entry__title">{{ t("attachments") }}</legend>
				<ul v-if="files.length" class="attachments__list">
					<li v-for="(file, index) in files" :key="`${file.name}:${file.size}`" class="attachments__file">
						<AppIcon name="link" :size="15" />
						<span class="attachments__name">{{ file.name }}</span>
						<small class="data">{{ fileSize(file.size) }}</small>
						<button type="button" class="icon-button icon-button--danger" :aria-label="`${t('remove')} ${file.name}`" @click="removeFile(index)">
							<AppIcon name="trash" :size="15" />
						</button>
					</li>
				</ul>
				<input ref="fileInput" type="file" multiple hidden @change="addFiles" />
				<button type="button" class="button button--quiet" @click="fileInput?.click()">
					<AppIcon name="plus" />{{ files.length ? t("attachMore") : t("attachFiles") }}
				</button>
			</fieldset>
			<button type="submit" hidden />
		</form>
		<template #actions>
			<a class="link-button quick-entry__full" :href="fullFormUrl" target="_blank" rel="noopener"><AppIcon name="desk" :size="15" />{{ t("editFullForm") }}</a>
			<button type="button" class="button button--primary" :class="{ 'is-busy': saving }" :disabled="!fields || saving" @click="save">
				<AppIcon name="userPlus" />{{ t("saveAndSelect") }}
			</button>
		</template>
	</ModalDialog>
</template>
