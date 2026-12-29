<script lang="ts" setup>
import type { RSS, RSSUpdate } from '#/rss';
import AbButton from './basic/ab-button.vue';
import AbField from './basic/ab-field.vue';
import AbInput from './basic/ab-input.vue';
import AbSelect from './basic/ab-select.vue';
import AbSwitch from './basic/ab-switch.vue';
import { useDownloaderInstances } from '@/hooks/useDownloaderInstances';
import { usePluginProviders } from '@/hooks/usePluginProviders';

const { feed } = defineProps<{ feed: RSS }>();
const emit = defineEmits<{ close: [] }>();
const { updateRSS } = useRSSStore();
const { t } = useMyI18n();
const providers = usePluginProviders();
const downloaders = useDownloaderInstances();
const parsers = computed(() =>
  Array.from(
    new Set([
      'mikan',
      'tmdb',
      'parser',
      ...providers.value.metadata_provider,
      feed.parser,
    ])
  )
);
const draft = reactive({ ...feed, name: feed.name ?? '' });
const saving = ref(false);
const validURL = computed(() => {
  try {
    return ['http:', 'https:'].includes(new URL(draft.url.trim()).protocol);
  } catch {
    return false;
  }
});

const changes = computed<RSSUpdate>(() => {
  const patch: RSSUpdate = {};
  if (draft.name.trim() !== (feed.name ?? '')) patch.name = draft.name.trim();
  if (draft.url.trim() !== feed.url) patch.url = draft.url.trim();
  if (draft.parser !== feed.parser) patch.parser = draft.parser;
  if (draft.aggregate !== feed.aggregate) patch.aggregate = draft.aggregate;
  if (draft.enabled !== feed.enabled) patch.enabled = draft.enabled;
  if (draft.downloader_id !== feed.downloader_id)
    patch.downloader_id = draft.downloader_id;
  return patch;
});
const canSave = computed(
  () => validURL.value && Object.keys(changes.value).length > 0
);

async function save() {
  if (saving.value || !canSave.value) return;
  saving.value = true;
  try {
    const result = await updateRSS(feed.id, changes.value);
    if (result.ok) emit('close');
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <ab-modal
    :show="true"
    :title="t('rss.edit')"
    :closable="!saving"
    @close="emit('close')"
  >
    <form class="rss-editor" @submit.prevent="save">
      <AbField :label="t('rss.name')"
        ><AbInput v-model="draft.name" :disabled="saving"
      /></AbField>
      <AbField
        :label="t('rss.url')"
        :error="validURL ? '' : t('rss.invalid_url')"
        required
      >
        <AbInput
          v-model="draft.url"
          type="url"
          autocomplete="off"
          :disabled="saving"
        />
      </AbField>
      <AbField :label="t('topbar.add.parser')">
        <AbSelect v-model="draft.parser" :items="parsers" :disabled="saving" />
      </AbField>
      <AbField
        v-if="downloaders.multiple.value || feed.downloader_id"
        :label="t('topbar.add.downloader')"
      >
        <AbSelect
          v-model="draft.downloader_id"
          :options="downloaders.options.value"
          clearable
          :placeholder="
            t('homepage.rule.downloader_default', {
              id: downloaders.data.value.default,
            })
          "
          :disabled="saving"
        />
      </AbField>
      <AbField :label="t('topbar.add.aggregate')"
        ><AbSwitch v-model="draft.aggregate" :disabled="saving"
      /></AbField>
      <AbField :label="t('rss.enable')"
        ><AbSwitch v-model="draft.enabled" :disabled="saving"
      /></AbField>
    </form>
    <template #footer>
      <AbButton :disabled="saving" @click="emit('close')">{{
        t('common.cancel')
      }}</AbButton>
      <AbButton
        variant="primary"
        :loading="saving"
        :disabled="!canSave"
        @click="save"
        >{{ t('rss.save') }}</AbButton
      >
    </template>
  </ab-modal>
</template>

<style scoped lang="scss">
.rss-editor {
  display: grid;
  gap: 12px;

  :deep(.ab-field-control:has(.ab-input)) {
    flex: 1;
    min-width: 0;
    max-width: 100%;

    .ab-input {
      width: 100%;
    }
  }
}
</style>
