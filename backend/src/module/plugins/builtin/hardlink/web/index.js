// 设置页分区：把下载根目录下已有的文件补链到媒体库（调用本插件的 POST /backfill）。
// 无需构建：宿主在包裹元素的 Shadow DOM 中注入 --ab-* 主题变量，这里直接使用。
const TEXT = {
  'zh-CN': {
    title: '链接已有文件',
    hint: '选择作品或季度目录，只补链其中的正片和字幕。手动删除过的链接也会恢复。',
    all: '全部目录',
    selected: '仅补链所选目录',
    choose: '选择子目录…',
    up: '上一级',
    empty: '没有子目录',
    root: '下载根目录',
    loading: '正在读取目录…',
    unavailable: '无法读取目录，请检查路径或权限。',
    retry: '重新读取',
    button: '补链全部目录',
    running: '链接中…',
    done: '已链接 {linked} · 已存在 {exists} · 冲突 {conflict} · 失败 {failed}',
    failed: '补链失败，详见日志',
  },
  'en-US': {
    title: 'Link existing files',
    hint: 'Choose a series or season to link its videos and subtitles. This also restores links you deleted in that folder.',
    all: 'All folders',
    selected: 'Link selected folder',
    choose: 'Choose a subfolder…',
    up: 'Up one level',
    empty: 'No subfolders',
    root: 'Download root',
    loading: 'Loading folders…',
    unavailable: 'Cannot read this folder. Check the path and permissions.',
    retry: 'Reload',
    button: 'Link all folders',
    running: 'Linking…',
    done: 'linked {linked} · existing {exists} · conflict {conflict} · failed {failed}',
    failed: 'Backfill failed. See the log.',
  },
};

class HardlinkBackfill extends HTMLElement {
  connectedCallback() {
    const { api } = this.host;
    const text = TEXT[this.host.i18n.locale] ?? TEXT['en-US'];
    const root = this.shadowRoot ?? this.attachShadow({ mode: 'open' });
    root.innerHTML = `
      <style>
        :host { display: block; }
        section {
          display: flex; flex-direction: column; align-items: flex-start; gap: 8px;
          padding: 16px; background: var(--ab-color-surface);
          border: 1px solid var(--ab-color-border); border-radius: var(--ab-radius-md);
        }
        h3 { margin: 0; font-size: 14px; font-weight: 600; }
        p { margin: 0; font-size: 12px; color: var(--ab-color-text-secondary); }
        .row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; width: 100%; }
        .location { font-weight: 500; color: var(--ab-color-text); overflow-wrap: anywhere; }
        label { display: flex; gap: 6px; align-items: center; font-size: 13px; }
        [hidden] { display: none; }
        select { min-width: 0; flex: 1; max-width: 100%; }
        button, select {
          padding: 6px 12px; border: none; border-radius: var(--ab-radius-sm);
          background: var(--ab-color-surface-2); color: var(--ab-color-text);
          font: inherit; font-size: 13px; cursor: pointer;
        }
        button:hover { background: var(--ab-color-surface-hover); }
        button:focus-visible, select:focus-visible { outline: 2px solid var(--ab-color-primary); outline-offset: 2px; }
        :disabled { opacity: 0.5; cursor: default; }
        @media (pointer: coarse) { button, select { min-height: 44px; } }
        output { font-family: var(--ab-font-mono); font-size: 12px; font-variant-numeric: tabular-nums; }
      </style>
      <section>
        <h3></h3>
        <p></p>
        <label><input type="checkbox" /><span></span></label>
        <div class="row">
          <button class="up" type="button"></button>
          <select></select>
          <button class="retry" type="button" hidden></button>
        </div>
        <p class="location" aria-live="polite"></p>
        <button class="run" type="button" disabled></button>
        <output aria-live="polite"></output>
      </section>
    `;
    const [title, hint] = [root.querySelector('h3'), root.querySelector('p')];
    const all = root.querySelector('input');
    const row = root.querySelector('.row');
    const up = root.querySelector('.up');
    const retry = root.querySelector('.retry');
    const select = root.querySelector('select');
    const location = root.querySelector('.location');
    const button = root.querySelector('.run');
    const output = root.querySelector('output');
    title.textContent = text.title;
    hint.textContent = text.hint;
    root.querySelector('label span').textContent = text.all;
    up.textContent = text.up;
    retry.textContent = text.retry;
    select.setAttribute('aria-label', text.choose);
    const parts = [];
    let busy = false;
    let loaded = false;

    function render() {
      all.disabled = busy;
      row.hidden = all.checked;
      up.disabled = busy || !parts.length;
      select.disabled = busy || !loaded || select.options.length < 2;
      retry.hidden = loaded || busy;
      location.textContent = all.checked ? text.all : [text.root, ...parts].join(' / ');
      button.disabled = busy || (!all.checked && (!loaded || !parts.length));
      button.textContent = all.checked ? text.button : text.selected;
    }

    function option(label, value) {
      const item = document.createElement('option');
      item.value = value;
      item.textContent = label;
      return item;
    }

    async function browse() {
      busy = true;
      loaded = false;
      output.textContent = '';
      select.replaceChildren(option(text.loading, ''));
      render();
      try {
        const params = parts.length ? { folder: parts.join('/') } : {};
        const children = await api.get('backfill/folders', params);
        select.replaceChildren(option(children.length ? text.choose : text.empty, ''));
        for (const name of children) select.append(option(name, name));
        loaded = true;
      } catch {
        select.replaceChildren(option(text.unavailable, ''));
        output.textContent = text.unavailable;
      } finally {
        busy = false;
        render();
      }
    }

    all.addEventListener('change', () => {
      output.textContent = '';
      render();
    });
    select.addEventListener('change', () => {
      if (!select.value || busy) return;
      parts.push(select.value);
      browse();
    });
    up.addEventListener('click', () => {
      parts.pop();
      browse();
    });
    retry.addEventListener('click', browse);
    button.addEventListener('click', async () => {
      if (button.disabled) return;
      busy = true;
      render();
      button.textContent = text.running;
      output.textContent = '';
      try {
        const counts = all.checked
          ? await api.post('backfill')
          : await api.post('backfill/folder', { folder: parts.join('/') });
        output.textContent = text.done.replace(/\{(\w+)\}/g, (_, key) => counts[key] ?? 0);
      } catch {
        this.host.toast(text.failed, 'error');
      } finally {
        busy = false;
        render();
      }
    });
    browse();
  }
}

if (!customElements.get('ab-plugin-hardlink-backfill')) {
  customElements.define('ab-plugin-hardlink-backfill', HardlinkBackfill);
}
