<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { catalogApi } from "../../api/endpoints";
import { isInput, isShown } from "../../domain/forms";
import { useI18n } from "../../i18n";
import { useCatalogStore } from "../../stores/catalog";
import { useSessionStore } from "../../stores/session";
import { useUiStore } from "../../stores/ui";
import type { FormField } from "../../types";
import AppIcon from "../common/AppIcon.vue";
import ModalDialog from "./ModalDialog.vue";

/** The Item quick entry: code (naming series) and name (brand, size, ply, pattern) are automatic. */
const emit = defineEmits<{ (event: "close"): void }>();
const session = useSessionStore();
const catalog = useCatalogStore();
const ui = useUiStore();
const { t, m } = useI18n();

const fields = ref<FormField[] | null>(null);
const dialog = ref<InstanceType<typeof ModalDialog> | null>(null);
const values = reactive<Record<string, string | number>>({});
/** per field: "required", "unknown" (not one of the existing records) or "" */
const errors = reactive<Record<string, "" | "required" | "unknown">>({});
const saving = ref(false);
const NUMBER_TYPES = new Set(["Currency", "Float", "Int", "Percent"]);
const SUGGESTED_TYPES = new Set(["Link", "Autocomplete"]);

onMounted(async () => {
	try {
		fields.value = (await catalogApi.itemForm()).filter(isInput);
		for (const field of fields.value) {
			values[field.fieldname] = field.fieldtype === "Check" ? Number(field.default ?? 0) : field.default ?? "";
		}
		void dialog.value?.focusFirst();
	} catch (error) {
		ui.reportError(error);
		emit("close");
	}
});

const label = (field: FormField) => field.label[session.lang] || field.label.en;
const shown = (field: FormField) => isShown(field.depends_on, values);
const listId = (field: FormField) => `ksa-item-${field.fieldname}`;

async function save() {
	if (!fields.value || saving.value) return;
	let valid = true;
	const payload: Record<string, string | number> = {};
	for (const field of fields.value) {
		const visible = shown(field);
		const value = values[field.fieldname];
		const empty = !String(value ?? "").trim();
		// a Link must be one of the existing records (Autocomplete may take a new value)
		const unknown = field.fieldtype === "Link" && !empty && Boolean(field.choices?.length) && !field.choices?.includes(String(value));
		errors[field.fieldname] = !visible ? "" : Boolean(field.reqd) && field.fieldtype !== "Check" && empty ? "required" : unknown ? "unknown" : "";
		valid &&= !errors[field.fieldname];
		if (visible && !empty) payload[field.fieldname] = NUMBER_TYPES.has(field.fieldtype) ? Number(value) : value;
	}
	if (!valid) return;
	saving.value = true;
	try {
		const item = await catalogApi.createItem(payload);
		ui.notify(m.value.itemCreated(item.item_name), "success", [item.item_code]);
		ui.tab = "products";
		catalog.setQuery(item.item_name);
		emit("close");
	} catch (error) {
		ui.reportError(error);
	} finally {
		saving.value = false;
	}
}
</script>

<template>
	<ModalDialog ref="dialog" :title="t('newItem')" :hint="t('newItemHint')" wide @close="emit('close')">
		<div v-if="!fields" class="skeleton skeleton--form" />
		<form v-else class="form-grid" novalidate @submit.prevent="save">
			<template v-for="field in fields" :key="field.fieldname">
				<template v-if="shown(field)">
					<label v-if="field.fieldtype === 'Check'" class="checkbox-field">
						<input v-model="values[field.fieldname]" type="checkbox" :true-value="1" :false-value="0" />
						<span>{{ label(field) }}</span>
					</label>
					<label v-else class="field" :class="{ 'has-error': errors[field.fieldname] }">
						<span class="field__label">{{ label(field) }}<span v-if="field.reqd" class="field__required" aria-hidden="true">*</span></span>
						<select v-if="field.fieldtype === 'Select'" v-model="values[field.fieldname]" class="input" :required="Boolean(field.reqd)">
							<option v-if="!field.reqd" value="" />
							<option v-for="choice in field.choices ?? []" :key="choice" :value="choice">{{ choice }}</option>
						</select>
						<template v-else-if="SUGGESTED_TYPES.has(field.fieldtype)">
							<input
								v-model="values[field.fieldname]"
								class="input"
								autocomplete="off"
								:list="listId(field)"
								:required="Boolean(field.reqd)"
								:data-autofocus="field === fields[0] ? '' : undefined"
							/>
							<datalist :id="listId(field)">
								<option v-for="choice in field.choices ?? []" :key="choice" :value="choice" />
							</datalist>
						</template>
						<input
							v-else-if="NUMBER_TYPES.has(field.fieldtype)"
							v-model="values[field.fieldname]"
							class="input data"
							type="number"
							min="0"
							step="0.01"
							dir="ltr"
						/>
						<input v-else v-model="values[field.fieldname]" class="input" :required="Boolean(field.reqd)" />
						<span v-if="errors[field.fieldname]" class="field__error">{{ errors[field.fieldname] === "unknown" ? t("chooseFromList") : t("required") }}</span>
					</label>
				</template>
			</template>
			<button type="submit" hidden />
		</form>
		<template #actions>
			<button type="button" class="button button--primary" :class="{ 'is-busy': saving }" :disabled="!fields || saving" @click="save">
				<AppIcon name="boxPlus" />{{ t("saveItem") }}
			</button>
		</template>
	</ModalDialog>
</template>
