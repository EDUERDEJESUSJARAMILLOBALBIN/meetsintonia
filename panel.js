const $ = (id) => document.getElementById(id);
const canvas = $('waveform');
const graph = canvas.getContext('2d');
const sessionList = $('session-list');
const workspace = $('workspace');
const session = $('session');
const agentOptions = Array.from(document.querySelectorAll('input[name="agent"]'));
let connected = false;
let microphoneReady = false;
let state = { state: 'idle', seconds: 0, context: null, message: '' };
let busy = false;
let micGeneration = null;
let revision = 0;
let lastForm = '';
let lastSessions = '';
let rowMode = null;
let lastDelete = -Infinity;

function write(id, value) {
  const element = $(id);
  if (element.textContent !== value) element.textContent = value;
}

let build = null;
async function api(path, body) {
  const options = { cache: 'no-store' };
  if (body !== undefined) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error('El panel local no reconoció la acción. Cierra Meet Sintonía y vuelve a abrirla para cargar la versión actual.');
  }
  if (!response.ok) throw new Error(result.error || 'El proceso local no está disponible.');
  return result;
}

function sessionRow({ id, name, questions, agent, folder, tokens }, listening) {
  const item = $('session-item').content.firstElementChild.cloneNode(true);
  const mode = rowMode?.id === id ? rowMode.mode : null;
  const row = item.querySelector('.session-row');
  item.dataset.id = id;
  row.setAttribute('aria-current', String(id === state.session));
  row.disabled = listening;
  item.querySelector('.session-name').textContent = name;
  item.querySelector('.session-count').textContent = String(questions);
  item.querySelector('.session-count').setAttribute('aria-label', `${questions} preguntas`);
  item.querySelector('.session-detail').textContent = folder ? `${agentNames[agent]} en ${folder}` : 'Sin carpeta de contexto';
  const total = tokenTotal(tokens);
  const spent = item.querySelector('.session-tokens');
  spent.hidden = !total;
  if (total) {
    spent.textContent = `${shortNumber.format(total)} tokens`;
    spent.title = `${wholeNumber.format(total)} tokens en esta sesión. ${tokenDetail(tokens)}`;
  }
  const summary = item.querySelector('.export');
  summary.href = `/api/export?session=${encodeURIComponent(id)}`;
  summary.hidden = !questions;
  item.querySelector('[data-tool="delete"]').disabled = listening;
  row.hidden = item.querySelector('.session-tools').hidden = Boolean(mode);
  for (const editor of item.querySelectorAll('.session-edit')) editor.hidden = editor.dataset.mode !== mode;
  item.querySelector('input').value = rowMode?.draft ?? name;
  item.querySelector('p').textContent = questions
    ? `¿Eliminar «${name}» y sus ${questions} preguntas?` : `¿Eliminar «${name}»?`;
  return item;
}

// Abre en una fila el editor de nombre ('rename') o la confirmación de borrado ('delete'); null los cierra.
function editRow(id, mode) {
  rowMode = mode ? { id, mode } : null;
  render();
  const item = sessionList.querySelector(`[data-id="${id}"]`);
  const target = item?.querySelector(mode === 'rename' ? 'input' : mode === 'delete' ? '[data-confirm]' : '.session-row');
  target?.focus();
  if (mode === 'rename') target?.select();
}

function micStatus(message) {
  $('speech').hidden = false;
  write('speech-status', message);
}

function selectedAgent() {
  return agentOptions.find((option) => option.checked)?.value || 'claude';
}

const questionHistory = new QuestionHistory({
  list: $('history-list'), template: $('question-card'), pager: $('pager'),
  onFollow: async (id) => {
    try {
      const { opened } = await api('/api/questions', { action: 'open', id });
      return `Se abrió ${opened} en Terminal con esta pregunta.`;
    } catch (error) {
      return error.message;
    }
  },
  onDelete: (id) => {
    // Al borrar, la tarjeta siguiente sube bajo el cursor: un doble clic no debe borrarla también.
    if (performance.now() - lastDelete < 500) return;
    lastDelete = performance.now();
    run(async () => {
      state = await api('/api/questions', { action: 'delete', id });
    }, (error) => {
      state.message = error.message;
    });
  }
});

const mic = new LocalMicrophone(micStatus, (text) => {
  if (text !== undefined) write('speech-text', text);
  drawSignal();
}, async (audio, signal) => {
  const response = await fetch('/api/audio', {
    method: 'POST', signal,
    headers: { 'Content-Type': 'audio/wav', 'X-Sintonia-Generation': String(micGeneration) },
    body: audio
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'La transcripción local no respondió.');
  return result;
}, (message) => {
  micStatus(message);
  if (state.state !== 'idle') control('stop');
});

function renderSessions(locked, listening) {
  const sessions = state.sessions || [];
  const sessionsKey = JSON.stringify([sessions, state.session, rowMode?.id, rowMode?.mode, listening]);
  if (sessionsKey !== lastSessions) {
    const focused = sessionList.contains(document.activeElement);
    const editing = sessionList.querySelector('.session-edit[data-mode="rename"]:not([hidden]) input');
    if (rowMode && editing) rowMode.draft = editing.value;
    sessionList.replaceChildren(...sessions.map((item) => sessionRow(item, listening)));
    const editor = sessionList.querySelector('.session-edit:not([hidden])');
    const current = sessionList.querySelector('[aria-current="true"]');
    if (focused) (editor?.querySelector('input, [data-confirm]') || current)?.focus();
    else current?.scrollIntoView({ block: 'nearest' });
    lastSessions = sessionsKey;
  }
  const formKey = JSON.stringify([state.session, state.name, state.context]);
  if (formKey !== lastForm) {
    workspace.value = state.context?.workspace || '';
    session.value = state.context?.session || '';
    $('vocabulary').value = state.context?.vocabulary || '';
    const agent = state.context?.agent || 'claude';
    for (const option of agentOptions) option.checked = option.value === agent;
    lastForm = formKey;
  }
  for (const control of [workspace, session, $('vocabulary'), $('save-context'), $('new-session')]) control.disabled = locked;
  for (const option of agentOptions) option.disabled = locked || !(option.value in (state.agents || {}));
  $('choose-folder').disabled = connected && locked;
  session.placeholder = `Nombre o ID en ${agentNames[selectedAgent()]}`;
}

function render() {
  const running = state.state === 'running';
  const paused = state.state === 'paused';
  const active = running || paused || mic.active;
  const inMeeting = mic.active && mic.mode === 'meeting';
  const onMicrophone = mic.active && !inMeeting;
  const configured = connected && Boolean(state.context);
  const agentName = agentNames[state.context?.agent || selectedAgent()];
  const questions = state.questions || [];
  document.querySelector('.signal').dataset.state = mic.active || running ? 'running' : state.state;
  write('preview-label', inMeeting ? 'Escuchando la reunión' : onMicrophone ? 'Micrófono activo'
    : configured ? `${agentName} vinculado` : 'Sin carpeta de contexto');
  write('state', inMeeting ? 'Escuchando la reunión' : onMicrophone ? 'Escuchando micrófono' : paused ? 'En pausa'
    : running ? (state.lastText ? 'Pregunta detectada' : 'Esperando preguntas') : 'Escucha detenida');
  write('toggle-label', onMicrophone ? 'Detener micrófono' : !connected ? 'Abrir panel local' : configured ? 'Escuchar micrófono' : 'Probar micrófono');
  $('toggle').disabled = busy || (active && !onMicrophone);
  write('meeting-start', inMeeting ? 'Detener reunión' : 'Escuchar reunión');
  $('meeting-start').hidden = !connected;
  $('meeting-start').disabled = busy || (active && !inMeeting);
  $('stop').disabled = busy || !active;
  $('pause').hidden = !configured || state.input !== 'meeting' || !active || mic.active;
  $('pause').disabled = busy;
  write('pause', paused ? 'Reanudar análisis' : 'Pausar análisis');
  $('transcriber-start').hidden = !configured || !state.transcriber;
  $('transcriber-start').disabled = active || busy;
  const seconds = Math.floor(state.seconds);
  write('elapsed', `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`);

  renderSessions(!connected || active || busy, active);
  write('notice', !connected
    ? 'El selector de carpetas y el micrófono están en el panel local.'
    : 'Cada sesión guarda su carpeta, su agente y sus preguntas. La conversación vinculada es opcional.');

  const count = (wanted) => questions.filter(({ status }) => status === wanted).length;
  const work = [[count('processing'), 'consultando'], [count('queued'), 'en cola']]
    .filter(([total]) => total).map(([total, label]) => `${total} ${label}`).join(', ');
  write('history-status', work || (connected ? agentName : ''));
  questionHistory.render(questions);
  $('empty').hidden = questions.length > 0;
  write('empty', state.message || (configured
    ? 'Las preguntas aparecerán aquí, de la más reciente a la más antigua.'
    : `Elige una carpeta para consultar a ${agentName}. Puedes probar la detección mientras tanto.`));
  $('connection-message').hidden = !state.message || !questions.length;
  write('connection-message', state.message || '');
  if (!mic.active && state.input === 'meeting' && state.lastText) {
    micStatus('Última pregunta detectada en la reunión');
    write('speech-text', state.lastText);
  }
  drawSignal();
}

function drawSignal() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  const scale = Math.min(2, window.devicePixelRatio || 1);
  const pixelWidth = Math.round(width * scale);
  const pixelHeight = Math.round(height * scale);
  if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
    canvas.width = pixelWidth;
    canvas.height = pixelHeight;
  }
  graph.setTransform(scale, 0, 0, scale, 0, 0);
  graph.clearRect(0, 0, width, height);
  const activity = mic.active ? Math.min(1, mic.level * 8) : (state.state === 'running' && state.lastText ? .5 : 0);
  if (!width || !height) return;
  const palette = graph.createLinearGradient(0, 0, width, 0);
  palette.addColorStop(0, '#4381a7');
  palette.addColorStop(.5, '#7fe7d6');
  palette.addColorStop(1, '#526a9c');
  graph.fillStyle = palette;
  const bars = Math.floor((width - 36) / 5);
  for (let index = 0; index < bars; index++) {
    const position = index / bars;
    const envelope = Math.exp(-((position - .45) ** 2) / .034);
    const pattern = Math.abs(Math.sin(index * 1.27) * Math.cos(index * .55));
    const bar = 2 + height * envelope * pattern * .55 * activity;
    graph.fillRect(18 + index * 5, (height - bar) / 2, 2.5, bar);
  }
}

async function refresh() {
  const snapshotRevision = revision;
  if (busy) return;
  try {
    const next = await api('/api/status');
    if (busy || snapshotRevision !== revision) return;
    connected = true;
    // El proceso local se reinició o el panel cambió: recarga para no seguir con el código anterior.
    if (build && next.build && next.build !== build && !mic.active) return location.reload();
    build = build || next.build;
    microphoneReady = next.microphoneReady;
    state = next;
    if (mic.active && micGeneration !== null && (state.state !== 'running' || state.generation !== micGeneration)) {
      micGeneration = null;
      mic.stop();
      micStatus(state.message || 'La escucha terminó.');
    }
    render();
  } catch {
    if (connected && snapshotRevision === revision) {
      connected = false;
      if (micGeneration !== null) {
        micGeneration = null;
        mic.stop();
        micStatus('Se perdió la conexión con el proceso local. La escucha se detuvo.');
      }
      state = { state: 'idle', seconds: 0, context: null, message: 'Se perdió la conexión con el proceso local.' };
      render();
    }
  }
}

async function run(action, report = (error) => write('context-message', error.message)) {
  if (busy) return;
  busy = true;
  revision++;
  render();
  try {
    await action();
  } catch (error) {
    report(error);
  } finally {
    busy = false;
    render();
  }
}

function control(action) {
  return run(async () => {
    const next = await api('/api/listen', { action });
    if (action === 'stop') {
      micGeneration = null;
      if (mic.active) {
        mic.stop();
        micStatus('Escucha detenida.');
      }
    }
    if (action === 'start') {
      $('speech').hidden = true;
      write('speech-text', '');
    }
    state = next;
  }, (error) => {
    state.message = error.message;
  });
}

// mode: 'microphone' escucha solo tu voz; 'meeting' suma el audio compartido de la llamada.
function listen(mode) {
  if (mic.active) {
    control('stop');
    return;
  }
  if (!connected) {
    openLocalPanel();
    return;
  }
  return run(async () => {
    write('speech-text', '');
    if (!microphoneReady) throw new Error('Whisper local todavía no está disponible. Revisa la instalación del modelo.');
    state = await api('/api/listen', { action: 'start', source: 'microphone' });
    micGeneration = state.generation;
    try {
      await mic.start(mode);
    } catch (error) {
      micGeneration = null;
      state = await api('/api/listen', { action: 'stop' });
      throw error;
    }
  }, (error) => micStatus(error.message));
}

function openLocalPanel() {
  location.assign('http://127.0.0.1:8767/');
}

function changeSession(body, message) {
  rowMode = null;
  return run(async () => {
    state = await api('/api/sessions', body);
    write('context-message', message);
  });
}

$('choose-folder').addEventListener('click', () => {
  if (!connected) {
    openLocalPanel();
    return;
  }
  run(async () => {
    const selected = await api('/api/folder', {});
    if (selected.workspace) {
      if (workspace.value !== selected.workspace) session.value = '';
      workspace.value = selected.workspace;
      write('context-message', 'Guarda la sesión para usar esta carpeta.');
    }
  });
});
$('context-form').addEventListener('submit', (event) => {
  event.preventDefault();
  changeSession({
    action: 'context', workspace: workspace.value.trim(), agent: selectedAgent(), session: session.value.trim(),
    vocabulary: $('vocabulary').value.trim()
  }, 'Contexto guardado.');
});
sessionList.addEventListener('click', (event) => {
  const id = event.target.closest('.session-item')?.dataset.id;
  const tool = event.target.closest('[data-tool]')?.dataset.tool;
  if (!id) return;
  if (tool) editRow(id, tool);
  else if (event.target.closest('[data-cancel]')) editRow(id, null);
  else if (event.target.closest('[data-confirm]')) changeSession({ action: 'delete', id }, 'Sesión eliminada.');
  else if (event.target.closest('.session-row') && id !== state.session) changeSession({ action: 'select', id }, '');
});
sessionList.addEventListener('submit', (event) => {
  event.preventDefault();
  const id = event.target.closest('.session-item').dataset.id;
  changeSession({ action: 'rename', id, name: event.target.querySelector('input').value }, 'Nombre guardado.');
});
sessionList.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && rowMode) editRow(rowMode.id, null);
});
sessionList.addEventListener('focusout', (event) => {
  const editor = event.target.closest('.session-edit');
  if (editor && rowMode && !busy && !editor.contains(event.relatedTarget)) {
    rowMode = null;
    render();
  }
});
$('new-session').addEventListener('click', async () => {
  await changeSession({ action: 'create' }, 'Ponle un nombre y elige su carpeta de contexto.');
  if (state.session) editRow(state.session, 'rename');
});
for (const option of agentOptions) {
  option.addEventListener('change', () => {
    session.value = '';
    render();
  });
}
$('toggle').addEventListener('click', () => listen('microphone'));
$('meeting-start').addEventListener('click', () => listen('meeting'));
$('transcriber-start').addEventListener('click', () => control('start'));
$('pause').addEventListener('click', () => control(state.state === 'paused' ? 'resume' : 'pause'));
$('stop').addEventListener('click', () => state.state !== 'idle' ? control('stop') : mic.stop());
window.addEventListener('pagehide', () => {
  if (mic.active) {
    const shouldStop = micGeneration !== null;
    micGeneration = null;
    mic.stop();
    if (shouldStop) navigator.sendBeacon('/api/listen', new Blob(['{"action":"stop"}'], { type: 'application/json' }));
  }
});

render();
new ResizeObserver(drawSignal).observe(canvas.parentElement);
if (location.protocol === 'http:' || location.protocol === 'https:') {
  refresh();
  setInterval(refresh, 1200);
}
