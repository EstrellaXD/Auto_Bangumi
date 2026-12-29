import { mount } from '@vue/test-utils';
import { ref } from 'vue';
import { describe, expect, it, vi } from 'vitest';
import AbEditRule from '../ab-edit-rule.vue';
import AbButton from '../basic/ab-button.vue';
import AbInput from '../basic/ab-input.vue';
import { mockBangumiRule } from '@/test/mocks/api';

vi.mock('@/utils/axios', () => ({ axios: {} }));
vi.mock('@/components/plugin-slot.vue', () => ({
  default: { template: '<span/>' },
}));
vi.mock('@/hooks/useMyI18n', () => ({
  useMyI18n: () => ({ t: (key: string) => key, lang: ref('zh-CN') }),
}));
vi.mock('@/hooks/useDownloaderInstances', () => ({
  useDownloaderInstances: () => ({ multiple: ref(false) }),
}));
vi.mock('@/hooks/usePluginUi', () => ({ useUiSlots: () => ref([]) }));
vi.mock('@/hooks/useBangumiRuleForm', () => ({
  useBangumiRuleForm: () => ({
    posterSrc: ref(''),
    infoTags: ref([]),
    showAdvanced: ref(true),
    copied: ref(false),
    copyRssLink: vi.fn(),
  }),
}));
vi.mock('naive-ui', async () => ({
  ...(await vi.importActual<object>('naive-ui')),
  useMessage: () => ({}),
}));
vi.stubGlobal('useRouter', () => ({ push: vi.fn() }));

describe('Rule download folder', () => {
  it.each(['Series/Season 4', ''])(
    'submits %j without changing the stored rule before success',
    async (path) => {
      const rule = {
        ...mockBangumiRule,
        save_path: '/shows/Original/Season 1',
      };
      const editor = mount(AbEditRule, {
        props: { show: true, rule },
        global: {
          components: { AbButton, AbInput },
          stubs: {
            AbModal: {
              props: ['show'],
              template:
                '<section v-if="show"><slot/><slot name="footer"/></section>',
            },
            AdvancedSection: { template: '<div><slot /></div>' },
            AbSelect: true,
            AbAlert: true,
            BangumiPreview: true,
            BangumiInfoTags: true,
            BangumiRssLinkRow: true,
            BangumiFilterField: true,
            BangumiOffsetField: true,
          },
        },
      });
      const field = editor.get<HTMLInputElement>('.download-folder input');
      expect(field.element.value).toBe(rule.save_path);
      await field.setValue(path);
      await editor.get('.ab-btn--primary').trigger('click');
      expect(editor.emitted('apply')?.[0][0]).toMatchObject({
        id: rule.id,
        save_path: path,
      });
      expect(rule.save_path).toBe('/shows/Original/Season 1');
      editor.unmount();
    }
  );
});
