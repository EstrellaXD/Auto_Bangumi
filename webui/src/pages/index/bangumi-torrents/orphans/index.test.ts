import { flushPromises, mount } from '@vue/test-utils';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAxiosMock } from '@/test/mocks/axios';
import { mockApiSuccess, mockBangumiRule } from '@/test/mocks/api';
import { axios } from '@/utils/axios';
import { useBangumiStore } from '@/store/bangumi';
import AbButton from '@/components/basic/ab-button.vue';
import AbTag from '@/components/basic/ab-tag.vue';
import Orphans from './index.vue';

vi.mock('@/utils/axios', () => ({ axios: createAxiosMock() }));
vi.mock('@/hooks/useDownloaderInstances', () => ({
  useDownloaderInstances: () => ({ multiple: ref(false) }),
}));
vi.mock('@/hooks/useMyI18n', () => ({
  useMyI18n: () => ({ returnUserLangMsg: () => 'ok' }),
}));
vi.mock('@/hooks/useMessage', () => ({
  useMessage: () => ({ success: vi.fn(), error: vi.fn() }),
}));
vi.stubGlobal('useI18n', () => ({ t: (key: string) => key }));

const torrent = { id: 7, name: 'Episode 1', downloaded: false, rss_id: 3 };
const endpoint = 'api/v1/bangumi/torrents/orphans/7/download';
const destination = {
  downloader_id: 'nas',
  path: '/downloads',
  can_browse: true,
  folders: null,
};

async function mountPage() {
  const store = useBangumiStore();
  store.hasLoaded = true;
  store.bangumi = [
    mockBangumiRule,
    { ...mockBangumiRule, id: 2, deleted: true },
  ];
  vi.mocked(axios.get)
    .mockResolvedValueOnce({ data: [torrent] })
    .mockResolvedValue({ data: destination });
  const page = mount(
    {
      components: { Orphans },
      template: '<KeepAlive><Orphans /></KeepAlive>',
    },
    {
      global: {
        components: { AbButton, AbTag },
        stubs: {
          AbIconButton: true,
          AbEmpty: true,
          AbModal: {
            props: ['show'],
            template:
              '<section v-if="show"><slot /><slot name="footer" /></section>',
          },
          AbSelect: {
            props: ['modelValue', 'options'],
            template: `<select @change="$emit('update:modelValue', Number($event.target.value))">
            <option v-for="option in options" :key="option.value" :value="option.value">{{ option.label }}</option>
          </select>`,
          },
        },
      },
    }
  );
  await flushPromises();
  await page.get('.torrent-item .ab-btn').trigger('click');
  await flushPromises();
  return page;
}

describe('Manual download of an unmatched torrent', () => {
  beforeEach(() => {
    vi.mocked(axios.get).mockReset();
    vi.mocked(axios.post).mockReset();
  });

  it('does not select the row or submit before confirmation', async () => {
    const page = await mountPage();
    expect(page.find('.torrent-item--selected').exists()).toBe(false);
    expect(page.get('section').text()).toContain(torrent.name);
    await page.get('section > .ab-btn--secondary').trigger('click');
    expect(page.find('section').exists()).toBe(false);
    expect(axios.post).not.toHaveBeenCalled();
  });

  it('submits once without a rule and marks the queued row after reload', async () => {
    const page = await mountPage();
    const pending = Promise.withResolvers<{ data: typeof mockApiSuccess }>();
    vi.mocked(axios.post).mockReturnValueOnce(pending.promise);
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: [{ ...torrent, downloaded: true }],
    });
    const submit = page.get('section .ab-btn--primary');
    await submit.trigger('click');
    expect(submit.attributes('disabled')).toBeDefined();
    await submit.trigger('click');
    expect(axios.post).toHaveBeenCalledExactlyOnceWith(endpoint, {
      bangumi_id: null,
      folder: 'Unmatched/7',
    });
    pending.resolve({ data: mockApiSuccess });
    await flushPromises();
    expect(page.text()).toContain('homepage.others.submitted');
    expect(page.find('.torrent-item .ab-btn').exists()).toBe(false);
  });

  it('keeps the chosen rule on failure and reloads after a successful retry', async () => {
    const page = await mountPage();
    expect(page.findAll('option')).toHaveLength(2);
    await page.get('select').setValue('1');
    await flushPromises();
    vi.mocked(axios.post)
      .mockRejectedValueOnce({ status: 502 })
      .mockResolvedValueOnce({ data: mockApiSuccess });
    vi.mocked(axios.get).mockResolvedValueOnce({ data: [] });
    await page.get('section .ab-btn--primary').trigger('click');
    await flushPromises();
    expect(page.get('section').text()).toContain('homepage.others.rule_hint');
    await page.get('section .ab-btn--primary').trigger('click');
    await flushPromises();
    expect(vi.mocked(axios.post).mock.calls).toEqual([
      [endpoint, { bangumi_id: 1 }],
      [endpoint, { bangumi_id: 1 }],
    ]);
    expect(page.find('.torrent-item').exists()).toBe(false);
  });

  it('browses the downloader without submitting until the folder is confirmed', async () => {
    const page = await mountPage();
    vi.mocked(axios.get)
      .mockResolvedValueOnce({ data: { ...destination, folders: ['Shows'] } })
      .mockResolvedValueOnce({
        data: { ...destination, path: '/downloads/Shows', folders: [] },
      });
    await page.get('.folder-field button.ab-btn').trigger('click');
    await flushPromises();
    expect(axios.get).toHaveBeenLastCalledWith(
      'api/v1/bangumi/torrents/orphans/7/destination',
      { params: { bangumi_id: null, folder: '' } }
    );
    await page.get('.folders button').trigger('click');
    await flushPromises();
    expect(page.text()).toContain('/downloads/Shows');
    await page.get('section .ab-btn--primary').trigger('click');
    await flushPromises();
    expect(axios.post).not.toHaveBeenCalled();
    expect(page.get('input').element.value).toBe('Shows');
    vi.mocked(axios.post).mockResolvedValueOnce({ data: mockApiSuccess });
    vi.mocked(axios.get).mockResolvedValueOnce({ data: [] });
    await page.get('section .ab-btn--primary').trigger('click');
    expect(axios.post).toHaveBeenCalledExactlyOnceWith(endpoint, {
      bangumi_id: null,
      folder: 'Shows',
    });
  });

  it('validates a typed subfolder and shows the resulting path', async () => {
    const page = await mountPage();
    await page.get('input').setValue('../other');
    expect(
      page.get('section .ab-btn--primary').attributes('disabled')
    ).toBeDefined();
    await page.get('input').setValue('动画/Season 1');
    expect(page.text()).toContain('/downloads/动画/Season 1');
    expect(
      page.get('section .ab-btn--primary').attributes('disabled')
    ).toBeUndefined();
  });
});
