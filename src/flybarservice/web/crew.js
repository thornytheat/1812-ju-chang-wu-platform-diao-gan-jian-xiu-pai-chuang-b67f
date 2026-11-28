const $ = id => document.getElementById(id);
const statusLabels = {scheduled:'已排入',manual:'待复核',waiting:'等待空档',monitor:'持续观测',held:'分区暂停'};
const resolutionLabels = {WINDOW_RESERVED:'已占用空档',NO_FIT_WINDOW:'无整块可用空档',OVERTIME_CAP_REACHED:'超时上限拦截',
  BELOW_ACTION_THRESHOLD:'低于处置阈值',AREA_UNAVAILABLE:'分区暂停',NOLOAD_CONFIRMED_MISSING:'空载未确认',
  REHEARSAL_OVERLAP:'排练重叠',SUPERVISOR_LOCKOUT:'主管锁定',OUTSIDE_READING_ENVELOPE:'读数超出适用范围',
  AREA_WITHOUT_HISTORY:'分区缺少历史',OUTSIDE_TRAINING_SUPPORT:'超出训练支持',CALIBRATION_REVIEW:'校准样本不足'};
const numbers = new Intl.NumberFormat('zh-CN',{maximumFractionDigits:2});
let active = null, revision = 0, operatorKey = '', ready = false;

const node = (tag, content, type) => {
  const out = document.createElement(tag);
  if (content !== undefined) out.textContent = content;
  if (type) out.className = type;
  return out;
};
const say = (message, error = false) => {
  $('crew-feedback').textContent = message;
  $('crew-feedback').toggleAttribute('data-error', error);
};
async function request(path, options) {
  const response = await fetch(path, options);
  let value;
  try { value = await response.json(); } catch { throw new Error(`服务响应异常（${response.status}）`); }
  if (!response.ok) throw new Error(typeof value.detail === 'string' ? value.detail : `服务拒绝请求（${response.status}）`);
  return value;
}
const post = (path, value) => request(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
const clock = iso => new Date(iso).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false,timeZone:'Asia/Shanghai'});
const inputs = () => ({overtime_cap:Number($('overtime-cap').value),
  unavailable:$('crew-unavailable').value ? [$('crew-unavailable').value] : []});

function renderMetrics() {
  const {summary, error_profile, invariants} = active;
  const pct = Math.min(100, Math.round(summary.expected_overrun / Math.max(0.0001, summary.overtime_cap) * 100));
  const box = $('crew-metrics');
  box.replaceChildren();
  const cards = [
    ['排入 / 待复核', `${summary.states.scheduled || 0} / ${summary.states.manual || 0}`],
    ['预计超时 / 上限', `${numbers.format(summary.expected_overrun)} / ${numbers.format(summary.overtime_cap)} 分钟`],
    ['排入试算分钟', numbers.format(summary.scheduled_minutes)],
    ['不变量校验', invariants.healthy ? '通过' : invariants.violations.join('、')],
  ];
  const grid = node('div', undefined, 'metric-row');
  cards.forEach(([label, value]) => {
    const item = node('article', undefined, 'metric');
    item.append(node('small', label), node('strong', String(value)));
    grid.append(item);
  });
  box.append(grid);
  const bar = node('div', undefined, 'overrun-bar');
  bar.append(Object.assign(node('i'), {style:`width:${pct}%`}));
  box.append(node('p', `超时上限占用 ${pct}% · 误差样本 ${error_profile.samples} 笔（80% 残差分位 ${numbers.format(error_profile.quantile80_residual)} 分钟）`, 'minute-line'), bar);
}

function renderGaps() {
  const wrap = $('gap-columns');
  wrap.replaceChildren();
  const placementsByWindow = {};
  for (const item of active.queue.filter(row => row.state === 'scheduled')) {
    const p = item.placement;
    (placementsByWindow[p.window_id] ||= []).push(p);
  }
  for (const crew of active.board.crews) {
    const card = node('div', undefined, 'gap-card');
    card.append(node('h3', `${crew.crew} · ${crew.areas.join('、')}`));
    for (const gap of crew.gaps) {
      card.append(node('p', `${gap.window_id} ${clock(gap.start)}–${clock(gap.end)}（${gap.minutes} 分钟）`, 'gap-meta'));
      const track = node('div', undefined, 'gap-track');
      const spanMs = new Date(gap.end) - new Date(gap.start);
      const blocks = (placementsByWindow[gap.window_id] || []).slice().sort((a, b) => new Date(a.start) - new Date(b.start));
      for (const p of blocks) {
        const left = (new Date(p.start) - new Date(gap.start)) / spanMs * 100;
        const width = (new Date(p.end) - new Date(p.start)) / spanMs * 100;
        const block = node('div', p.reference.slice(-5), 'gap-block');
        block.style.left = `${left}%`;
        block.style.width = `${width}%`;
        block.title = `${p.reference} · ${p.minutes} 分钟` + (p.expected_overrun ? ` · 预计挤占 ${numbers.format(p.expected_overrun)}` : '');
        track.append(block);
      }
      const used = blocks.reduce((sum, p) => sum + p.minutes, 0);
      if (gap.minutes - used > 0) {
        const free = node('div', `空闲 ${gap.minutes - used} 分钟`, 'gap-free');
        free.style.left = '0'; free.style.width = '100%'; free.style.zIndex = '-1';
        track.append(free);
      }
      card.append(track);
    }
    wrap.append(card);
  }
  $('board-stamp').textContent = `排练表 v${active.board.board_revision} · ${new Date(active.board.board_issued).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}`;
}

function renderQueue() {
  const stateFilter = $('crew-state').value;
  const subset = active.queue.filter(item => !stateFilter || item.state === stateFilter);
  $('crew-row-count').textContent = `${subset.length} / ${active.queue.length}`;
  $('crew-rows').replaceChildren(...subset.map(item => {
    const button = node('button', undefined, 'row');
    button.type = 'button';
    const key = node('span', item.reference);
    key.append(node('small', active.minutes[item.reference].area));
    const minuteCell = node('span', String(active.minutes[item.reference].plan_minutes), 'number');
    const crewCell = node('span', undefined, 'crew-cell');
    if (item.placement) {
      crewCell.append(document.createTextNode(`${item.placement.crew} · ${item.placement.window_id}`));
      crewCell.append(node('small', `${clock(item.placement.start)}–${clock(item.placement.end)}`));
    } else {
      crewCell.append(node('small', item.resolution.map(code => resolutionLabels[code] || code).join(' · ')));
    }
    button.append(key, minuteCell, crewCell, node('span', statusLabels[item.state], 'state ' + item.state));
    return button;
  }));
  if (!subset.length) $('crew-rows').append(node('p', '当前筛选下没有单据。'));
}

function renderErrorProfile() {
  const p = active.error_profile;
  const rows = [
    ['误差样本（当班可见成熟完工记录）', p.samples],
    ['残差中位数 / 偏差修正', numbers.format(p.median_residual)],
    ['80% 残差分位（安全缓冲）', numbers.format(p.quantile80_residual)],
    ['校准半径（80% 位次）', numbers.format(p.radius)],
  ];
  $('error-contents').replaceChildren(...rows.map(([k, v]) => node('p', `${k}：${v}`, 'minute-line')));
  $('crew-data-stamp').textContent =
    `排练表 v${active.board.board_revision} · 单据 ${active.summary.total} · 已签发 v${revision}`;
}

function render(report) {
  active = report; ready = true; operatorKey = '';
  $('crew-issue').disabled = false;
  $('overtime-cap').value = report.scenario.overtime_cap;
  $('crew-unavailable').value = report.scenario.unavailable[0] || '';
  renderMetrics(); renderGaps(); renderQueue(); renderErrorProfile();
}
const dirty = () => { ready = false; $('crew-issue').disabled = true; say('超时上限或分区已变更，请重算排窗。'); };
$('overtime-cap').addEventListener('input', dirty);
$('crew-unavailable').addEventListener('change', dirty);
$('crew-state').addEventListener('change', renderQueue);

$('crew-controls').addEventListener('submit', async event => {
  event.preventDefault();
  const button = $('crew-preview');
  button.disabled = true;
  try {
    const {report} = await post('/api/crew/preview', inputs());
    render(report);
    say(`已重算 · 排入 ${report.summary.states.scheduled || 0} 单 · 预计超时 ${numbers.format(report.summary.expected_overrun)} 分钟`);
  } catch (error) { say(error.message, true); } finally { button.disabled = false; }
});

$('crew-issue').addEventListener('click', () => {
  if (!ready) return;
  $('crew-sign-summary').textContent =
    `共 ${active.summary.total} 单，排入 ${active.summary.states.scheduled || 0} 单，预计超时 ${numbers.format(active.summary.expected_overrun)} / ${numbers.format(active.scenario.overtime_cap)} 分钟。预计下一版 v${revision + 1}。`;
  $('crew-sign-error').textContent = '';
  $('crew-sign-dialog').showModal();
});
$('crew-cancel').addEventListener('click', () => $('crew-sign-dialog').close());
$('crew-sign-form').addEventListener('submit', async event => {
  event.preventDefault();
  const operator = $('crew-operator').value.trim();
  if (!operator) { $('crew-sign-error').textContent = '请输入签发人。'; return; }
  if (!operatorKey) operatorKey = crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${crypto.getRandomValues(new Uint32Array(2)).join('-')}`;
  $('crew-confirm').disabled = true;
  try {
    const receipt = await post('/api/crew/issue', {...active.scenario, fingerprint:active.fingerprint,
      operator, key:operatorKey, expected_revision:revision});
    revision = receipt.revision;
    renderErrorProfile();
    $('crew-sign-dialog').close();
    say(`已签发 v${revision} · ${receipt.fingerprint.slice(0, 10)}`);
    $('crew-issue').disabled = true;
  } catch (error) {
    $('crew-sign-error').textContent = error.message;
    try { revision = (await request('/api/issued')).history[0]?.revision || 0; renderErrorProfile(); } catch {}
  } finally { $('crew-confirm').disabled = false; }
});

try {
  const [boardResponse, planResponse] = await Promise.all([request('/api/crew/board'), request('/api/issued')]);
  revision = planResponse.history.length ? planResponse.history[0].revision : 0;
  for (const area of boardResponse.board.crews.flatMap(crew => crew.areas)) {
    const option = node('option', area); option.value = area; $('crew-unavailable').append(option);
  }
  const {report} = await post('/api/crew/preview', {});
  $('overtime-cap').value = boardResponse.overtime_cap_default;
  render(report);
  say(`已载入排练表 v${report.board.board_revision} · ${report.summary.total} 单待排`);
} catch (error) { say(error.message, true); $('crew-preview').disabled = true; }
