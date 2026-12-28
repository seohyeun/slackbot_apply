// Claude 아티팩트가 page.html에 주는 기능 가운데 이 화면이 쓰는 것만 흉내 낸다.
const calcs = {}, drawings = {}, listeners = [];
let params = {industry: '', job: '', skill: '', by: 'job', day: '', list: ''};

window.dash = {
  colors: ['#257de0'],
  params: () => params,
  setParams: (changes) => { params = {...params, ...changes}; dash.redraw(); },
  setLink: (name) => history.replaceState(null, '', '#' + name),
  calc: (id, spec) => { calcs[id] = spec; },
  data: (id) => ({status: 'ok', data: SAMPLE[id] ?? calcs[id].fn(...calcs[id].inputs.map((name) => dash.data(name).data))}),
  draw: (name, fn) => { drawings[name] = fn; },
  onData: (fn) => { listeners.push(fn); fn(); },
  redraw: () => {
    listeners.forEach((fn) => fn());
    for (const [name, fn] of Object.entries(drawings)) document.querySelectorAll(`[data-draw="${name}"]`).forEach(fn);
  },
};

const style = document.createElement('style');
style.textContent = `
:root { --color-fg: #191919; --color-fg-muted: #666; --color-panel: #fff; --color-border-line: #ddd; --color-bad: #c33;
  --cds-chart-muted: #c4c4c4; --cds-font-size-caption: 12.5px; --cds-font-size-body: 14px; --cds-font-size-title: 24px;
  --cds-font-weight-medium: 600; --cds-gap-sm: 8px; --cds-gap-md: 12px; --cds-pad-md: 12px; --cds-pad-lg: 16px;
  --cds-radius: 10px; --font-anthropic-sans: system-ui, sans-serif; }
body { background: #f9f9f9; margin: 16px; }
.preview-note { font: 12.5px system-ui, sans-serif; color: #666; margin-bottom: 8px; }`;
document.head.append(style);
