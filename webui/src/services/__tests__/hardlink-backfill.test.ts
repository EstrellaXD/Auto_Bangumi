import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushPromises } from '@vue/test-utils';
import '../../../../backend/src/module/plugins/builtin/hardlink/web/index.js';

const mount = async () => {
  const api = {
    get: vi
      .fn()
      .mockResolvedValueOnce(['Anime', 'Other'])
      .mockResolvedValueOnce(['Season 1'])
      .mockResolvedValue([]),
    post: vi
      .fn()
      .mockResolvedValue({ linked: 1, exists: 2, conflict: 0, failed: 0 }),
  };
  const element = Object.assign(
    document.createElement('ab-plugin-hardlink-backfill'),
    {
      host: { i18n: { locale: 'zh-CN' }, api, toast: vi.fn() },
    }
  );
  document.body.append(element);
  await flushPromises();
  const root = element.shadowRoot!;
  const select = root.querySelector('select')!;
  const choose = async (name: string) => {
    select.value = name;
    select.dispatchEvent(new Event('change'));
    await flushPromises();
  };
  return {
    api,
    root,
    choose,
    run: root.querySelector<HTMLButtonElement>('.run')!,
  };
};

afterEach(() => document.body.replaceChildren());

describe('Hardlink backfill scope', () => {
  it('submits only the chosen folder and supports going back up', async () => {
    const { api, root, choose, run } = await mount();
    expect(run.disabled).toBe(true);
    await choose('Anime');
    await choose('Season 1');
    expect(api.get).toHaveBeenLastCalledWith('backfill/folders', {
      folder: 'Anime/Season 1',
    });
    expect(api.post).not.toHaveBeenCalled();
    run.click();
    run.click();
    await flushPromises();
    expect(api.post).toHaveBeenCalledExactlyOnceWith('backfill/folder', {
      folder: 'Anime/Season 1',
    });
    expect(root.querySelector('output')?.textContent).toContain('已链接 1');
    root.querySelector<HTMLButtonElement>('.up')!.click();
    await flushPromises();
    expect(api.get).toHaveBeenLastCalledWith('backfill/folders', {
      folder: 'Anime',
    });
  });

  it('only posts the original full backfill after opting in', async () => {
    const { api, root, run } = await mount();
    root.querySelector('input')!.click();
    run.click();
    await flushPromises();
    expect(api.post).toHaveBeenCalledExactlyOnceWith('backfill');
  });

  it('never widens the scope when the folder is unavailable', async () => {
    const { api, choose, run } = await mount();
    api.get.mockReset().mockRejectedValueOnce(new Error('unavailable'));
    await choose('Other');
    expect(api.get).toHaveBeenCalledWith('backfill/folders', {
      folder: 'Other',
    });
    expect(run.disabled).toBe(true);
    run.click();
    expect(api.post).not.toHaveBeenCalled();
  });
});
