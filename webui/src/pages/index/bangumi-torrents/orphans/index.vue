<script lang="ts" setup>
import { ArrowUp, Download, Folder, FolderOpen } from '@lucide/vue';
import AbTorrentListPage from '@/components/ab-torrent-list-page.vue';
import AbField from '@/components/basic/ab-field.vue';
import AbInput from '@/components/basic/ab-input.vue';
import AbSelect from '@/components/basic/ab-select.vue';
import { apiBangumi } from '@/api/bangumi';
import type { OrphanDestination, Torrent } from '#/torrent';

definePage({ name: 'Orphan Torrents' });

const { t } = useI18n();
const store = useBangumiStore();
const loadFn = () => apiBangumi.getOrphanTorrents();
const deleteOne = (id: number) => apiBangumi.deleteOrphanTorrent(id);
const deleteAll = () => apiBangumi.deleteOrphanTorrents();

const rules = computed(() => [
  { value: 0, label: t('homepage.others.download_only') },
  ...store.bangumi
    .filter((rule) => !rule.deleted)
    .map((rule) => ({
      value: rule.id,
      label: [
        rule.official_title,
        `S${rule.season}`,
        rule.group_name,
        rule.dpi,
        `#${rule.id}`,
      ]
        .filter(Boolean)
        .join(' · '),
    })),
]);
const show = ref(false);
const target = ref<Torrent | null>(null);
const ruleId = ref(0);
const folder = ref('');
// null 表示表单，空字符串表示正在浏览下载器根目录。
const browsing = ref<string | null>(null);
const destination = ref<OrphanDestination>();
const loadFailed = ref(false);
const { execute, isLoading } = useApi(apiBangumi.downloadOrphanTorrent);

const invalidFolder = computed(
  () =>
    !ruleId.value &&
    !!folder.value &&
    folder.value
      .split(/[/\\]/)
      .some(
        (part) =>
          !part ||
          part.trim() !== part ||
          part.endsWith('.') ||
          /[<>:"|?*]/.test(part)
      )
);

const savePath = computed(() => {
  const path = destination.value?.path;
  if (!path || browsing.value !== null || ruleId.value || !folder.value)
    return path;
  const sep = path.includes('\\') ? '\\' : '/';
  return (
    path.replace(/[/\\]$/, '') + sep + folder.value.split(/[/\\]/).join(sep)
  );
});

watch(
  [show, target, ruleId, browsing],
  async ([visible, torrent, rule, dir], _, onCleanup) => {
    destination.value = undefined;
    loadFailed.value = false;
    if (!visible || !torrent) return;
    // 快速切换规则或目录时，旧请求的结果不能覆盖当前选择。
    let stale = false;
    onCleanup(() => {
      stale = true;
    });
    try {
      const result = await apiBangumi.orphanDestination(
        torrent.id,
        rule || null,
        dir ?? undefined
      );
      if (!stale) destination.value = result;
    } catch {
      if (!stale) loadFailed.value = true;
    }
  }
);

function openDownload(torrent: Torrent) {
  if (isLoading.value || torrent.downloaded) return;
  target.value = torrent;
  ruleId.value = 0;
  folder.value = `Unmatched/${torrent.id}`;
  browsing.value = null;
  show.value = true;
  if (!store.hasLoaded || store.loadFailed) store.getAll();
}

function closeOrBack() {
  if (browsing.value === null) show.value = false;
  else browsing.value = null;
}

async function submit(reload: () => Promise<void>) {
  if (!target.value || !destination.value || isLoading.value) return;
  if (browsing.value !== null) {
    if (!destination.value.folders) return;
    folder.value = browsing.value;
    browsing.value = null;
    return;
  }
  if (invalidFolder.value) return;
  const result = await execute(
    target.value.id,
    ruleId.value || null,
    ruleId.value ? undefined : folder.value
  );
  if (!result.ok) {
    // 网络或下载器异常时保留选择，方便重试。记录或规则已失效则重新获取。
    const status = (result.error as { status?: number })?.status;
    if (status !== 404 && status !== 409) return;
    store.getAll();
  }
  show.value = false;
  await reload();
}

onDeactivated(() => {
  show.value = false;
});
</script>

<template>
  <AbTorrentListPage
    :title="t('homepage.others.title')"
    :load-fn="loadFn"
    :delete-one="deleteOne"
    :delete-all="deleteAll"
    :downloaded-label="t('homepage.others.submitted')"
  >
    <template #action="{ torrent }">
      <ab-button
        v-if="!torrent.downloaded"
        size="sm"
        :aria-label="t('homepage.others.download_name', { name: torrent.name })"
        :disabled="isLoading"
        @click.stop="openDownload(torrent)"
      >
        <template #icon><Download :size="14" /></template>
        {{ t('homepage.others.download') }}
      </ab-button>
    </template>
    <template #dialog="{ reload }">
      <ab-modal
        v-model:show="show"
        :title="
          browsing === null
            ? t('homepage.others.add')
            : t('homepage.others.choose')
        "
        :closable="!isLoading"
      >
        <div class="download-form">
          <template v-if="browsing === null">
            <p class="torrent-name">{{ target?.name }}</p>
            <AbField :label="t('homepage.others.rule')">
              <AbSelect
                v-model="ruleId"
                :options="rules"
                filterable
                :disabled="isLoading || store.isLoading"
              />
            </AbField>
            <AbField
              v-if="!ruleId"
              :label="t('homepage.others.folder')"
              :error="invalidFolder ? t('homepage.others.path_error') : ''"
            >
              <div class="folder-field">
                <AbInput
                  v-model="folder"
                  :maxlength="1024"
                  :disabled="isLoading"
                  :placeholder="t('homepage.others.root')"
                  clearable
                />
                <ab-button
                  v-if="destination?.can_browse"
                  :disabled="isLoading"
                  @click="browsing = ''"
                >
                  <template #icon><FolderOpen :size="16" /></template>
                  {{ t('homepage.others.browse') }}
                </ab-button>
              </div>
            </AbField>
          </template>
          <div class="destination" aria-live="polite">
            <template v-if="destination">
              <strong>{{
                t('homepage.torrents.downloader_tag', {
                  id: destination.downloader_id,
                })
              }}</strong>
              <div v-if="!invalidFolder || browsing !== null" dir="auto">
                {{ savePath }}
              </div>
            </template>
            <template v-else>{{
              loadFailed
                ? t('homepage.others.destination_error')
                : t('homepage.others.loading')
            }}</template>
          </div>
          <p v-if="browsing === null" class="help">
            {{
              ruleId
                ? t('homepage.others.rule_hint')
                : t('homepage.others.download_only_hint')
            }}
          </p>
          <template v-else>
            <ab-button
              v-if="browsing"
              size="sm"
              @click="browsing = browsing.split('/').slice(0, -1).join('/')"
            >
              <template #icon><ArrowUp :size="14" /></template>
              {{ t('homepage.others.parent') }}
            </ab-button>
            <template v-if="destination">
              <p v-if="!destination.folders" class="help">
                {{ t('homepage.others.unavailable') }}
              </p>
              <p v-else-if="!destination.folders.length" class="help">
                {{ t('homepage.others.no_folders') }}
              </p>
              <div v-else class="folders">
                <ab-button
                  v-for="name in destination.folders"
                  :key="name"
                  variant="ghost"
                  block
                  @click="browsing = browsing ? browsing + '/' + name : name"
                >
                  <template #icon><Folder :size="16" /></template>
                  <span>{{ name }}</span>
                </ab-button>
              </div>
            </template>
          </template>
        </div>
        <template #footer>
          <ab-button :disabled="isLoading" @click="closeOrBack">{{
            t('common.cancel')
          }}</ab-button>
          <ab-button
            variant="primary"
            :loading="isLoading"
            :disabled="
              !destination ||
              (browsing !== null ? !destination.folders : invalidFolder)
            "
            @click="submit(reload)"
            >{{
              browsing === null
                ? t('homepage.others.add')
                : t('homepage.others.use_folder')
            }}</ab-button
          >
        </template>
      </ab-modal>
    </template>
  </AbTorrentListPage>
</template>

<style scoped lang="scss">
.download-form {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 12px;
  overflow-wrap: anywhere;

  p {
    margin: 0;
  }

  :deep(.ab-field-main) {
    flex-direction: column;
    align-items: stretch;
    gap: 6px;
  }

  :deep(.ab-field-control .ab-select),
  :deep(.ab-field-control .ab-input) {
    width: 100%;
    min-width: 0;
  }
}

.folder-field {
  display: flex;
  gap: 8px;
}

.destination {
  width: 100%;
  background: var(--color-surface-2);
  border-radius: var(--radius-sm);
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
}

.help {
  font-size: 13px;
  color: var(--color-text-secondary);
}

.folders {
  width: 100%;
  max-height: 35dvh;
  overflow-y: auto;
  :deep(.ab-btn) {
    justify-content: flex-start;
  }
  :deep(.ab-btn-label) {
    white-space: normal;
    text-align: left;
  }
}
</style>
