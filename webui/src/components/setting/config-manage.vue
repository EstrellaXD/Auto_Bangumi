<script lang="ts" setup>
import type {
  BangumiManage,
  PluginSlots,
  RenameMethod,
  RevisionConflictPolicy,
} from '#/config';
import type { SelectItem, SettingItem } from '#/components';
import { usePluginProviders } from '@/hooks/usePluginProviders';

const { t } = useMyI18n();
const { getSettingGroup } = useConfigStore();

const manage = getSettingGroup('bangumi_manage');
// 重命名方式与版本冲突策略是 Provider 选择，存放在 plugins.slots
const plugins = getSettingGroup('plugins');
const builtinMethods: RenameMethod = ['pn', 'advance', 'none'];
const pluginProviders = usePluginProviders();
// pn / advance 也由内置插件 rename 提供；插件新增的方式（如 template）追加在后
const renameMethod = computed(() => [
  ...builtinMethods,
  ...pluginProviders.value.rename_strategy.filter(
    (id) => !(builtinMethods as readonly string[]).includes(id)
  ),
]);
const revisionConflictPolicies: RevisionConflictPolicy = ['hold', 'replace'];

const revisionConflictOptions = computed<SelectItem[]>(() => [
  {
    id: 1,
    label: t('config.manage_set.revision_conflict_hold'),
    value: revisionConflictPolicies[0],
  },
  {
    id: 2,
    label: t('config.manage_set.revision_conflict_replace'),
    value: revisionConflictPolicies[1],
  },
]);

const enableItem = computed<SettingItem<BangumiManage>>(() => ({
  configKey: 'enable',
  label: () => t('config.manage_set.enable'),
  type: 'switch',
}));

const slotItems = computed<SettingItem<PluginSlots>[]>(() => [
  {
    configKey: 'rename_strategy',
    label: () => t('config.manage_set.method'),
    type: 'select',
    prop: {
      items: renameMethod.value,
    },
  },
  {
    configKey: 'conflict_policy',
    label: () => t('config.manage_set.revision_conflict_policy'),
    description: t('config.manage_set.revision_conflict_hint'),
    type: 'select',
    prop: {
      items: revisionConflictOptions.value,
    },
    bottomLine: true,
  },
]);

const items = computed<SettingItem<BangumiManage>[]>(() => [
  {
    configKey: 'eps_complete',
    label: () => t('config.manage_set.eps'),
    type: 'switch',
  },
  {
    configKey: 'group_tag',
    label: () => t('config.manage_set.group_tag'),
    type: 'switch',
  },
  {
    configKey: 'max_rename_attempts',
    label: () => t('config.manage_set.max_rename_attempts'),
    description: t('config.manage_set.rename_attempts_hint'),
    type: 'input',
    css: 'w-72',
    prop: { type: 'number', min: 0, placeholder: '0' },
  },
  {
    configKey: 'remove_bad_torrent',
    label: () => t('config.manage_set.delete_bad_torrent'),
    type: 'switch',
  },
  {
    configKey: 'track_orphans',
    label: () => t('config.manage_set.track_orphans'),
    type: 'switch',
  },
]);
</script>

<template>
  <ab-fold-panel :title="$t('config.manage_set.title')">
    <div class="space-y-8">
      <ab-setting v-bind="enableItem" v-model:data="manage.enable" />
      <ab-setting
        v-for="i in slotItems"
        :key="i.configKey"
        v-bind="i"
        v-model:data="plugins.slots[i.configKey]"
      />
      <ab-setting
        v-for="i in items"
        :key="i.configKey"
        v-bind="i"
        v-model:data="manage[i.configKey]"
      />
    </div>
  </ab-fold-panel>
</template>
