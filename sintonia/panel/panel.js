const $ = (id) => document.getElementById(id);
const canvas = $('waveform');
const graph = canvas.getContext('2d');
const sessionList = $('session-list');
const workspace = $('workspace');
const session = $('session');
const agentOptions = Array.from(document.querySelectorAll('input[name="agent"]'));
const languageOptions = Array.from(document.querySelectorAll('input[name="language"]'));
const replyOptions = Array.from(document.querySelectorAll('input[name="reply"]'));
const sourceOptions = Array.from(document.querySelectorAll('input[name="sources"]'));
const selectedSources = () => sourceOptions.find((option) => option.checked)?.value || 'folder';
const sourceHints = {
  folder: 'El agente responde solo con los archivos de la carpeta. Nada se busca en internet.',
  both: 'Responde con la carpeta y busca en la web lo que ahí no esté. Las búsquedas salen a internet, sin contenido de tus archivos.',
  web: 'No usa ninguna carpeta: responde con búsquedas en la web y cita la página. La pregunta oída sale a internet.'
};
const allowOptions = Array.from(document.querySelectorAll('input[name="allow"]'));
const allowed = () => allowOptions.filter((option) => option.checked).map((option) => option.value);
const agentSetups = Array.from(document.querySelectorAll('.setup[data-agent]'));
let connected = false;
let microphoneReady = false;
let transcription = null;
let state = { state: 'idle', seconds: 0, context: null, message: '' };
let busy = false;
let micGeneration = null;
let revision = 0;
let lastForm = '';
// Lo que la persona eligió en el formulario, aunque el agente marcado no lo permita: al volver a uno que sí, reaparece.
let wantedSources = 'folder';
let formAgent = 'claude';
const linkedByAgent = {};
let engineNote = null;
let lastSessions = '';
let rowMode = null;
let lastDelete = -Infinity;

function write(id, value) {
  const element = $(id);
  if (element.textContent !== value) element.textContent = value;
}

// La clave de acceso se queda en este navegador. La primera vez llega a cambio del código de un solo uso que trae
// el enlace de arranque: la clave no viaja en el enlace, y un código inválido no reemplaza una clave que sirve.
let accessKey = '';
try {
  accessKey = localStorage.getItem('sintonia-key') || '';
} catch {
  // Sin almacenamiento, la clave dura lo que la pestaña.
}
async function enter() {
  const code = new URLSearchParams(location.hash.slice(1)).get('entrada');
  if (!code) return;
  history.replaceState(null, '', location.pathname);
  try {
    const response = await fetch('/api/enter', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code }) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    accessKey = result.key;
    try {
      localStorage.setItem('sintonia-key', accessKey);
    } catch {
      // Igual que arriba.
    }
  } catch (error) {
    if (!accessKey) spentLink = error.message || '';
  }
}
// Pegar el enlace en una pestaña que ya tiene el panel abierto solo cambia el ancla.
window.addEventListener('hashchange', () => enter().then(refresh));
let spentLink = '';
let needsKey = '';

let build = null;
async function api(path, body) {
  const options = { cache: 'no-store', headers: { 'X-Sintonia-Key': accessKey } };
  if (body !== undefined) {
    options.method = 'POST';
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error('El panel local no reconoció la acción. Cierra Meet Sintonía y vuelve a abrirla para cargar la versión actual.');
  }
  needsKey = response.status === 401 ? spentLink || result.error : '';
  if (response.ok) spentLink = '';
  if (!response.ok) throw new Error(result.error || 'El proceso local no está disponible.');
  return result;
}

function sessionRow({ id, name, questions, agent, folder, sources, tokens }, listening) {
  const item = $('session-item').content.firstElementChild.cloneNode(true);
  const mode = rowMode?.id === id ? rowMode.mode : null;
  const row = item.querySelector('.session-row');
  item.dataset.id = id;
  row.setAttribute('aria-current', String(id === state.session));
  row.disabled = listening;
  item.querySelector('.session-name').textContent = name;
  item.querySelector('.session-count').textContent = String(questions);
  item.querySelector('.session-count').setAttribute('aria-label', `${questions} preguntas`);
  item.querySelector('.session-detail').textContent = sources === 'web' ? `${agentNames[agent]} en la web`
    : folder ? `${agentNames[agent]} en ${folder}${sources === 'both' ? ' y la web' : ''}` : 'Sin carpeta de contexto';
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
  onAsk: async (id) => {
    try {
      state = await api('/api/questions', { action: 'ask', id });
      render();
      return '';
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
    headers: { 'Content-Type': 'audio/wav', 'X-Sintonia-Generation': String(micGeneration), 'X-Sintonia-Key': accessKey },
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
  // El nombre no es parte del formulario: renombrar la sesión no descarta lo que se está escribiendo.
  const formKey = JSON.stringify([state.session, state.context]);
  if (formKey !== lastForm) {
    workspace.value = state.context?.workspace || '';
    session.value = state.context?.session || '';
    $('vocabulary').value = state.context?.vocabulary || '';
    // Sin contexto guardado, el primer agente instalado: uno que falta no se podría guardar.
    const agent = state.context?.agent || agentOptions.find((option) => option.value in (state.agents || {}))?.value || 'claude';
    formAgent = agent;
    wantedSources = state.context?.sources || 'folder';
    for (const key of Object.keys(linkedByAgent)) delete linkedByAgent[key];
    for (const option of agentOptions) option.checked = option.value === agent;
    for (const option of languageOptions) option.checked = option.value === (state.context?.language || 'es');
    for (const option of replyOptions) option.checked = option.value === (state.context?.reply || 'same');
    for (const option of sourceOptions) option.checked = option.value === (state.context?.sources || 'folder');
    for (const option of allowOptions) option.checked = (state.context?.allow || []).includes(option.value);
    lastForm = formKey;
  }
  for (const control of [workspace, session, $('vocabulary'), $('save-context'), $('new-session')]) control.disabled = locked;
  for (const option of agentOptions) option.disabled = locked || !(option.value in (state.agents || {}));
  for (const option of languageOptions) option.disabled = locked;
  for (const option of replyOptions) option.disabled = locked;
  for (const option of allowOptions) option.disabled = locked;
  // Un agente que falta muestra cómo instalarlo; al detectarlo, la guía desaparece y su opción se activa.
  for (const setup of agentSetups) setup.hidden = !connected || setup.dataset.agent in (state.agents || {});
  // La web solo se ofrece con un agente que pueda buscar sin abrir el resto de sus permisos.
  const searches = (state.web || []).includes(selectedAgent());
  const shown = connected && !searches ? 'folder' : wantedSources;
  for (const option of sourceOptions) option.checked = option.value === shown;
  for (const option of sourceOptions) option.disabled = locked || (option.value !== 'folder' && !searches);
  const onlyWeb = selectedSources() === 'web';
  write('sources-hint', searches || !connected ? sourceHints[selectedSources()]
    : `${sourceHints.folder} ${agentNames[selectedAgent()]} todavía no puede buscar en la web desde el panel.`);
  if (onlyWeb) workspace.disabled = true;
  workspace.placeholder = onlyWeb ? 'No se usa con «Solo web»' : 'Ruta de la carpeta';
  $('choose-folder').disabled = (connected && locked) || onlyWeb;
  const unlinked = (state.unlinked || []).includes(selectedAgent());
  if (unlinked || onlyWeb) session.disabled = true;
  session.placeholder = onlyWeb ? 'Necesita una carpeta de contexto'
    : unlinked ? `No disponible en ${agentNames[selectedAgent()]}` : `Nombre o ID en ${agentNames[selectedAgent()]}`;
}

// Una opción por motor de transcripción. El que falta queda apagado y su guía de descarga aparece debajo.
function renderEngineChoice(engines, active) {
  const options = $('engine-options');
  $('engine-choice').hidden = engines.length < 2;
  const key = JSON.stringify(engines.map((engine) => engine.key));
  if (options.dataset.key !== key) {
    options.replaceChildren(...engines.map((engine) => {
      const label = document.createElement('label');
      const input = Object.assign(document.createElement('input'), { type: 'radio', name: 'engine', value: engine.key });
      const text = Object.assign(document.createElement('span'), { textContent: engine.name });
      label.append(input, text);
      return label;
    }));
    options.dataset.key = key;
  }
  const locked = busy || mic.active || state.state !== 'idle';
  for (const input of options.querySelectorAll('input')) {
    const engine = engines.find((item) => item.key === input.value);
    input.checked = input.value === active;
    input.disabled = locked || !engine.ready;
  }
  for (const setup of document.querySelectorAll('.setup[data-engine]')) {
    const engine = engines.find((item) => item.key === setup.dataset.engine);
    setup.hidden = !engine || engine.ready;
    // Solo se muestran los pasos que faltan: quien ya tiene el programa solo descarga el modelo.
    for (const step of setup.querySelectorAll('[data-needs]')) step.hidden = Boolean(engine?.[step.dataset.needs]);
  }
}
$('engine-options').addEventListener('change', (event) => {
  run(async () => {
    transcription = await api('/api/transcription', { engine: event.target.value });
    microphoneReady = transcription.ready;
  }, (error) => micStatus(error.message));
});

// Dice con qué se transcribe y si está listo, para que una escucha que no arranca tenga explicación a la vista.
function renderEngine() {
  const engine = $('engine');
  engine.hidden = !connected || !transcription;
  if (engine.hidden) return;
  const { ready, program, modelFile, model, vad } = transcription;
  renderEngineChoice(transcription.engines || [], transcription.active);
  engine.dataset.ready = String(ready);
  write('engine-state', ready
    ? [`Transcribe ${transcription.name || transcription.engine}, en este equipo`, `modelo ${model}`,
      vad === null ? '' : vad ? 'detector de voz activo' : 'sin detector de voz',
      transcription.vocabulary === false ? 'no usa el vocabulario' : ''].filter(Boolean).join(' · ')
    : !program ? 'Transcripción no disponible: falta instalar Whisper.'
      : !modelFile ? `Transcripción no disponible: falta el modelo ${model} de Whisper.` : 'Transcripción no disponible.');
}

function render() {
  renderEngine();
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
  write('notice', needsKey || (!connected
    ? 'El selector de carpetas y el micrófono están en el panel local.'
    : 'Cada sesión guarda su carpeta, su agente y sus preguntas. La conversación vinculada es opcional.'));

  const count = (wanted) => questions.filter(({ status }) => status === wanted).length;
  const work = [[count('processing'), 'consultando'], [count('queued'), 'en cola']]
    .filter(([total]) => total).map(([total, label]) => `${total} ${label}`).join(', ');
  write('history-status', work || (connected ? agentName : ''));
  // Otra sesión empieza por sus preguntas más recientes, no por la página que se veía en la anterior.
  if (questionHistory.session !== state.session) questionHistory.reset();
  questionHistory.session = state.session;
  if (state.system) Object.assign(document.documentElement.dataset, { os: state.system, arch: state.arch });
  const replies = state.context?.reply && state.context.reply !== 'same' ? state.context.reply : state.context?.language;
  questionHistory.language = replies === 'en' ? 'en' : 'es';
  questionHistory.render(questions);
  $('empty').hidden = questions.length > 0;
  write('empty', state.message || (configured
    ? 'Aquí aparecen las preguntas que queden abiertas en la llamada, con su respuesta sugerida. La más reciente va primero.'
    : `Elige una carpeta o «Solo web» para que ${agentName} responda. Mientras tanto puedes probar la detección.`));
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
    transcription = next.transcription || null;
    state = next;
    // El aviso de «Comprobar de nuevo» se borra cuando deja de ser cierto.
    if (engineNote && Boolean((transcription?.engines || []).find((item) => item.key === engineNote.key)?.ready) !== engineNote.ready) {
      engineNote = null;
      write('engine-message', '');
    }
    if (mic.active && micGeneration !== null && (state.state !== 'running' || state.generation !== micGeneration)) {
      micGeneration = null;
      mic.stop();
      micStatus(state.message || 'La escucha terminó.');
    }
    render();
  } catch {
    if (needsKey) write('notice', needsKey);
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
  // Mientras dura la acción los controles se apagan y el navegador les quita el foco: al terminar vuelve a su sitio.
  const focused = document.activeElement;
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
    if (focused && focused !== document.body && document.activeElement === document.body
      && focused.isConnected && !focused.disabled) focused.focus();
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
    await saveFormIfChanged();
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

// La descarga va con la clave en una cabecera, como el resto: en la dirección quedaría en el historial de descargas.
async function downloadSummary(link) {
  try {
    const response = await fetch(link.href, { cache: 'no-store', headers: { 'X-Sintonia-Key': accessKey } });
    if (!response.ok) throw new Error();
    const file = document.createElement('a');
    file.href = URL.createObjectURL(await response.blob());
    file.download = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '')?.[1] || 'sesion.md';
    file.click();
    setTimeout(() => URL.revokeObjectURL(file.href), 1000);
  } catch {
    write('notice', 'No se pudo descargar el resumen. Vuelve a intentarlo.');
  }
}

function openLocalPanel() {
  // Servido por el panel, es su propia dirección (el puerto puede ser otro); abierto como archivo, la de por defecto.
  location.assign(location.protocol === 'file:' ? 'http://127.0.0.1:8767/' : '/');
}

function formContext() {
  const web = selectedSources() === 'web';
  return {
    action: 'context', sources: selectedSources(), agent: selectedAgent(),
    workspace: web ? '' : workspace.value.trim(), session: web ? '' : session.value.trim(),
    vocabulary: $('vocabulary').value.trim(),
    language: languageOptions.find((option) => option.checked)?.value || 'es',
    reply: replyOptions.find((option) => option.checked)?.value || 'same',
    allow: allowed()
  };
}

// Quien elige el contexto y pulsa Escuchar sin guardar espera respuestas: el formulario se guarda solo.
async function saveFormIfChanged() {
  const form = formContext();
  if (!(form.workspace || form.sources === 'web') || !(form.agent in (state.agents || {}))) return;
  const saved = state.context;
  const same = saved && ['sources', 'agent', 'workspace', 'session', 'vocabulary', 'language', 'reply']
    .every((key) => (saved[key] || '') === form[key]) && (saved.allow || []).join() === form.allow.join();
  if (same) return;
  state = await api('/api/sessions', form);
  write('context-message', 'Contexto guardado.');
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
  changeSession(formContext(), 'Contexto guardado.');
});
sessionList.addEventListener('click', (event) => {
  const id = event.target.closest('.session-item')?.dataset.id;
  const tool = event.target.closest('[data-tool]')?.dataset.tool;
  if (!id) return;
  const summary = event.target.closest('.export');
  if (summary) {
    event.preventDefault();
    downloadSummary(summary);
  } else if (tool) editRow(id, tool);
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
async function checkEngine(key) {
  await refresh();
  const engine = (transcription?.engines || []).find((item) => item.key === key);
  write('engine-message', engine?.ready ? `${engine.name} ya se puede elegir.`
    : 'Todavía no aparece. Termina la descarga en Terminal y comprueba de nuevo.');
  engineNote = { key, ready: Boolean(engine?.ready) };
}
function detectAgents(announce) {
  const missing = agentSetups.filter((setup) => !setup.hidden).map((setup) => setup.dataset.agent);
  if (!missing.length || busy) return;
  if (!announce) {
    // Comprobación en segundo plano al volver a la ventana: no bloquea el formulario ni los botones.
    const at = revision;
    api('/api/agents', { action: 'detect' }).then((next) => {
      if (busy || at !== revision) return;
      const found = missing.filter((agent) => agent in next.agents).map((agent) => agentNames[agent]);
      if (!found.length) return;
      state = next;
      write('context-message', `${found.join(' y ')} ya se puede elegir.`);
      render();
    }).catch(() => {});
    return;
  }
  run(async () => {
    state = await api('/api/agents', { action: 'detect' });
    const found = missing.filter((agent) => agent in state.agents).map((agent) => agentNames[agent]);
    if (found.length) write('context-message', `${found.join(' y ')} ya se puede elegir.`);
    else if (announce) write('context-message', 'Todavía no aparece. Termina la instalación en Terminal y comprueba de nuevo.');
  });
}
for (const setup of document.querySelectorAll('.setup')) {
  setup.addEventListener('click', async (event) => {
    const copy = event.target.closest('[data-copy]');
    if (event.target.closest('[data-detect]')) detectAgents(true);
    if (event.target.closest('[data-check]')) checkEngine(setup.dataset.engine);
    if (!copy) return;
    try {
      await navigator.clipboard.writeText(copy.previousElementSibling.textContent);
      copy.textContent = 'Copiado';
    } catch {
      copy.textContent = 'Selecciona el texto';
    }
    setTimeout(() => { copy.textContent = 'Copiar'; }, 1800);
  });
}
// Al volver de Terminal el panel comprueba solo si el agente ya quedó instalado.
window.addEventListener('focus', () => detectAgents(false));
for (const option of agentOptions) {
  option.addEventListener('change', () => {
    // Cada agente tiene sus propias conversaciones: la escrita se guarda por si se vuelve a ese agente.
    linkedByAgent[formAgent] = session.value;
    formAgent = option.value;
    session.value = linkedByAgent[formAgent] ?? (state.context?.agent === formAgent ? state.context.session || '' : '');
    render();
  });
}
for (const option of sourceOptions) {
  option.addEventListener('change', () => {
    wantedSources = option.value;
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
    // `keepalive` deja terminar la llamada aunque la página se cierre; un `sendBeacon` no puede llevar la clave.
    if (shouldStop) {
      fetch('/api/listen', { method: 'POST', keepalive: true, body: '{"action":"stop"}',
        headers: { 'Content-Type': 'application/json', 'X-Sintonia-Key': accessKey } });
    }
  }
});

render();
new ResizeObserver(drawSignal).observe(canvas.parentElement);
if (location.protocol === 'http:' || location.protocol === 'https:') {
  enter().then(() => {
    refresh();
    setInterval(refresh, 1200);
  });
}
