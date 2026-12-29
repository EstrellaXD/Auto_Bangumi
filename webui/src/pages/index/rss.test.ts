import { flushPromises, mount } from '@vue/test-utils';
import { NDataTable } from 'naive-ui';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAxiosMock } from '@/test/mocks/axios';
import { mockApiSuccess } from '@/test/mocks/api';
import { axios } from '@/utils/axios';
import { useRSSStore } from '@/store/rss';
import AbList from '@/components/basic/ab-list.vue';
import { rssTemplate } from '#/rss';
import RssPage from './rss.vue';

const mobile = ref(false);
vi.mock('@/utils/axios', () => ({ axios: createAxiosMock() }));
vi.mock('@/hooks/useMyI18n', () => ({
  useMyI18n: () => ({ t: (key: string) => key, returnUserLangMsg: () => 'ok' }),
}));
vi.mock('@/hooks/useMessage', () => ({
  useMessage: () => ({ success: vi.fn(), error: vi.fn() }),
}));
vi.mock('@/hooks/useBreakpointQuery', () => ({
  useBreakpointQuery: () => ({ isMobile: mobile }),
}));
vi.mock('@/hooks/useDownloaderInstances', () => ({
  useDownloaderInstances: () => ({ multiple: ref(false) }),
}));
vi.mock('@/hooks/usePluginProviders', () => ({
  usePluginProviders: () => ref({ metadata_provider: [] }),
}));

const feed = {
  ...rssTemplate,
  id: 7,
  name: 'Demo',
  url: 'https://example.org/rss?token=keep%2Fthis',
  enabled: true,
};

async function page() {
  const wrapper = mount(
    {
      components: { RssPage },
      template: '<KeepAlive><RssPage /></KeepAlive>',
    },
    {
      global: {
        components: { AbList },
        stubs: {
          AbContainer: {
            template: '<div><slot name="title-right" /><slot /></div>',
          },
          AbModal: {
            template: '<section><slot /><slot name="footer" /></section>',
          },
          AbSwitch: true,
          AbSelect: true,
        },
      },
    }
  );
  await flushPromises();
  return wrapper;
}

describe('RSS management', () => {
  beforeEach(() => {
    mobile.value = false;
    vi.mocked(axios.get)
      .mockReset()
      .mockResolvedValue({ data: [{ ...feed }] });
    vi.mocked(axios.patch).mockReset();
    vi.mocked(axios.post)
      .mockReset()
      .mockResolvedValue({ data: mockApiSuccess });
  });

  it.each([false, true])(
    'edits only the changed fields, mobile=%s',
    async (isMobile) => {
      mobile.value = isMobile;
      const wrapper = await page();
      await wrapper.get('[aria-label="rss.edit"]').trigger('click');
      const name = wrapper.get('input[type="text"]');
      await name.setValue('New name');
      expect(useRSSStore().rss[0].name).toBe('Demo');
      vi.mocked(axios.patch).mockResolvedValueOnce({ data: mockApiSuccess });
      await wrapper.get('section .ab-btn--primary').trigger('click');
      await flushPromises();
      expect(axios.patch).toHaveBeenCalledExactlyOnceWith(
        'api/v1/rss/update/7',
        { name: 'New name' }
      );
      expect(axios.delete).not.toHaveBeenCalled();
      expect(wrapper.find('section').exists()).toBe(false);
      wrapper.unmount();
    }
  );

  it('blocks invalid URLs and keeps unsaved input on a rejected update', async () => {
    mobile.value = true;
    const wrapper = await page();
    await wrapper.get('[aria-label="rss.edit"]').trigger('click');
    const input = wrapper.get('input[type="url"]');
    await input.setValue('not-a-url');
    expect(
      wrapper.get('section .ab-btn--primary').attributes('disabled')
    ).toBeDefined();
    await input.setValue('https://example.org/other');
    vi.mocked(axios.patch).mockRejectedValueOnce({ status: 409 });
    await wrapper.get('section .ab-btn--primary').trigger('click');
    await flushPromises();
    expect(
      wrapper.get<HTMLInputElement>('input[type="url"]').element.value
    ).toBe('https://example.org/other');
    await wrapper.get('section .ab-btn--secondary').trigger('click');
    expect(useRSSStore().rss[0].url).toBe(feed.url);
    wrapper.unmount();
  });

  it('clears desktop table checkboxes after a batch action', async () => {
    const wrapper = await page();
    const table = wrapper.getComponent(NDataTable);
    table.vm.$emit('update:checked-row-keys', [7]);
    await nextTick();
    expect(table.props('checkedRowKeys')).toEqual([7]);
    await wrapper
      .get('.action-bar-buttons .ab-btn--secondary')
      .trigger('click');
    await flushPromises();
    expect(axios.post).toHaveBeenCalledWith('api/v1/rss/disable/many', [7]);
    expect(table.props('checkedRowKeys')).toEqual([]);
    expect(wrapper.find('.action-bar').exists()).toBe(false);
    wrapper.unmount();
  });
});
