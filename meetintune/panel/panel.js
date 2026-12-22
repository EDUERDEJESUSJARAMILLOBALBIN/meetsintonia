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
// A function, because the texts are translated once the catalog is loaded.
const sourceHint = (sources) => ({
  folder: t('The agent answers only with the files in the folder. Nothing is searched on the internet.'),
  both: t('It answers with the folder and searches the web for what is not there. Searches go out to the internet, without content from your files.'),
  web: t('It uses no folder: it answers with web searches and cites the page. The question it heard goes out to the internet.')
})[sources];
const questionCount = (count) => (count === 1 ? t('{count} question', { count }) : t('{count} questions', { count }));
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
// What the person chose in the form, even if the selected agent does not allow it: back on one that does, it reappears.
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

// The access key stays in this browser. The first time it comes in exchange for the single-use code in the start
// link: the key does not travel in the link, and an invalid code does not replace a key that works.
let accessKey = '';
try {
  accessKey = localStorage.getItem('meetintune-key') || '';
} catch {
  // Without storage, the key lasts as long as the tab.
}
async function enter() {
  const code = new URLSearchParams(location.hash.slice(1)).get('entry');
  if (!code) return;
  history.replaceState(null, '', location.pathname);
  try {
    const response = await fetch('/api/enter', { method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-MeetInTune-Language': i18n.language }, body: JSON.stringify({ code }) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error);
    accessKey = result.key;
    try {
      localStorage.setItem('meetintune-key', accessKey);
    } catch {
      // Same as above.
    }
  } catch (error) {
    if (!accessKey) spentLink = error.message || '';
  }
}
// Pasting the link in a tab that already has the panel open only changes the anchor.
window.addEventListener('hashchange', () => started.then(enter).then(refresh));
let spentLink = '';
let needsKey = '';

let build = null;
async function api(path, body) {
  const options = { cache: 'no-store', headers: { 'X-MeetInTune-Key': accessKey, 'X-MeetInTune-Language': i18n.language } };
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
    throw new Error(t('The local panel did not recognize the action. Close Meet in Tune and open it again to load the current version.'));
  }
  needsKey = response.status === 401 ? spentLink || result.error : '';
  if (response.ok) spentLink = '';
  if (!response.ok) throw new Error(result.error || t('The local process is not available.'));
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
  item.querySelector('.session-count').setAttribute('aria-label', questionCount(questions));
  const place = { agent: agentNames[agent], folder };
  item.querySelector('.session-detail').textContent = sources === 'web' ? t('{agent} on the web', place)
    : !folder ? t('No context folder')
      : sources === 'both' ? t('{agent} in {folder} and the web', place) : t('{agent} in {folder}', place);
  const total = tokenTotal(tokens);
  const spent = item.querySelector('.session-tokens');
  spent.hidden = !total;
  if (total) {
    spent.textContent = t('{count} tokens', { count: shortNumber(total) });
    spent.title = `${t('{count} tokens in this session.', { count: wholeNumber(total) })} ${tokenDetail(tokens)}`;
  }
  const summary = item.querySelector('.export');
  summary.href = `/api/export?session=${encodeURIComponent(id)}`;
  summary.hidden = !questions;
  item.querySelector('[data-tool="delete"]').disabled = listening;
  row.hidden = item.querySelector('.session-tools').hidden = Boolean(mode);
  for (const editor of item.querySelectorAll('.session-edit')) editor.hidden = editor.dataset.mode !== mode;
  item.querySelector('input').value = rowMode?.draft ?? name;
  item.querySelector('p').textContent = !questions ? t('Delete "{name}"?', { name })
    : questions === 1 ? t('Delete "{name}" and its question?', { name })
      : t('Delete "{name}" and its {count} questions?', { name, count: questions });
  return item;
}

// Opens in a row the name editor ('rename') or the delete confirmation ('delete'); null closes them.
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
      return t('{agent} opened in Terminal with this question.', { agent: opened });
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
    // After a delete, the next card moves up under the pointer: a double click must not delete it too.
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
    headers: { 'Content-Type': 'audio/wav', 'X-MeetInTune-Generation': String(micGeneration), 'X-MeetInTune-Key': accessKey,
      'X-MeetInTune-Language': i18n.language },
    body: audio
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || t('Local transcription did not respond.'));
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
  // The name is not part of the form: renaming the session does not discard what is being typed.
  const formKey = JSON.stringify([state.session, state.context]);
  if (formKey !== lastForm) {
    workspace.value = state.context?.workspace || '';
    session.value = state.context?.session || '';
    $('vocabulary').value = state.context?.vocabulary || '';
    // Without a saved context, the first installed agent: a missing one could not be saved.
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
  // A missing agent shows how to install it; once detected, the guide goes away and its option turns on.
  for (const setup of agentSetups) setup.hidden = !connected || setup.dataset.agent in (state.agents || {});
  // The web is only offered with an agent that can search without opening the rest of its permissions.
  const searches = (state.web || []).includes(selectedAgent());
  const shown = connected && !searches ? 'folder' : wantedSources;
  for (const option of sourceOptions) option.checked = option.value === shown;
  for (const option of sourceOptions) option.disabled = locked || (option.value !== 'folder' && !searches);
  const onlyWeb = selectedSources() === 'web';
  write('sources-hint', searches || !connected ? sourceHint(selectedSources())
    : `${sourceHint('folder')} ${t('{agent} cannot search the web from the panel yet.', { agent: agentNames[selectedAgent()] })}`);
  if (onlyWeb) workspace.disabled = true;
  workspace.placeholder = onlyWeb ? t('Not used with "Web only"') : t('Folder path');
  $('choose-folder').disabled = (connected && locked) || onlyWeb;
  const unlinked = (state.unlinked || []).includes(selectedAgent());
  if (unlinked || onlyWeb) session.disabled = true;
  session.placeholder = onlyWeb ? t('Needs a context folder')
    : unlinked ? t('Not available in {agent}', { agent: agentNames[selectedAgent()] })
      : t('Name or ID in {agent}', { agent: agentNames[selectedAgent()] });
}

// One option per transcription engine. A missing one stays off and its download guide appears below.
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
    // Only the missing steps are shown: whoever already has the program only downloads the model.
    for (const step of setup.querySelectorAll('[data-needs]')) step.hidden = Boolean(engine?.[step.dataset.needs]);
  }
}
$('engine-options').addEventListener('change', (event) => {
  run(async () => {
    transcription = await api('/api/transcription', { engine: event.target.value });
    microphoneReady = transcription.ready;
  }, (error) => micStatus(error.message));
});

// Says what transcribes and whether it is ready, so listening that does not start has a visible explanation.
function renderEngine() {
  const engine = $('engine');
  engine.hidden = !connected || !transcription;
  if (engine.hidden) return;
  const { ready, program, modelFile, model, vad } = transcription;
  renderEngineChoice(transcription.engines || [], transcription.active);
  engine.dataset.ready = String(ready);
  write('engine-state', ready
    ? [t('Transcribing with {engine}, on this computer', { engine: transcription.name || transcription.engine }),
      t('model {model}', { model }),
      vad === null ? '' : vad ? t('voice detector on') : t('no voice detector'),
      transcription.vocabulary === false ? t('does not use the vocabulary') : ''].filter(Boolean).join(' · ')
    : !program ? t('Transcription unavailable: Whisper is not installed.')
      : !modelFile ? t('Transcription unavailable: the Whisper {model} model is missing.', { model })
        : t('Transcription unavailable.'));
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
  write('preview-label', inMeeting ? t('Listening to the meeting') : onMicrophone ? t('Microphone on')
    : needsKey ? t('No access key') : configured ? t('{agent} linked', { agent: agentName }) : t('No context folder'));
  write('state', inMeeting ? t('Listening to the meeting') : onMicrophone ? t('Listening to the microphone')
    : paused ? t('Paused')
      : running ? (state.lastText ? t('Question detected') : t('Waiting for questions')) : t('Listening stopped'));
  // Without the key this browser cannot use the panel: reloading it, which is what that button does, changes nothing.
  write('toggle-label', onMicrophone ? t('Stop microphone') : needsKey ? t('Access key needed') : !connected ? t('Open local panel')
    : configured ? t('Listen to microphone') : t('Test microphone'));
  $('toggle').disabled = busy || (active && !onMicrophone) || Boolean(needsKey && !onMicrophone);
  write('meeting-start', inMeeting ? t('Stop meeting') : t('Listen to meeting'));
  $('meeting-start').hidden = !connected;
  $('meeting-start').disabled = busy || (active && !inMeeting);
  meetingInput.disabled = busy || mic.active;
  for (const option of meetingSources) option.disabled = busy || mic.active;
  $('stop').disabled = busy || !active;
  $('pause').hidden = !configured || state.input !== 'meeting' || !active || mic.active;
  $('pause').disabled = busy;
  write('pause', paused ? t('Resume analysis') : t('Pause analysis'));
  $('transcriber-start').hidden = !configured || !state.transcriber;
  $('transcriber-start').disabled = active || busy;
  const seconds = Math.floor(state.seconds);
  write('elapsed', `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`);

  renderSessions(!connected || active || busy, active);
  write('notice', needsKey || (!connected
    ? t('The folder picker and the microphone are in the local panel.')
    : t('Each session keeps its own folder, agent and questions. The linked conversation is optional.')));

  const count = (wanted) => questions.filter(({ status }) => status === wanted).length;
  const work = [count('processing') && t('{count} in progress', { count: count('processing') }),
    count('queued') && t('{count} queued', { count: count('queued') })].filter(Boolean).join(', ');
  write('history-status', work || (connected ? agentName : ''));
  // Another session starts at its newest questions, not at the page shown for the previous one.
  if (questionHistory.session !== state.session) questionHistory.reset();
  questionHistory.session = state.session;
  if (state.system) Object.assign(document.documentElement.dataset, { os: state.system, arch: state.arch });
  questionHistory.render(questions);
  $('empty').hidden = questions.length > 0;
  write('empty', needsKey || state.message || (configured
    ? t('Questions left open in the call appear here, each with a suggested answer. The newest comes first.')
    : t('Choose a folder or "Web only" so {agent} can answer. Meanwhile you can test the detection.', { agent: agentName })));
  $('connection-message').hidden = !state.message || !questions.length;
  write('connection-message', state.message || '');
  if (!mic.active && state.input === 'meeting' && state.lastText) {
    micStatus(t('Last question detected in the meeting'));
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
    // The local process restarted or the panel changed: reload so the old code does not keep running.
    if (build && next.build && next.build !== build && !mic.active) return location.reload();
    build = build || next.build;
    microphoneReady = next.microphoneReady;
    transcription = next.transcription || null;
    state = next;
    // The "Check again" note is cleared once it is no longer true.
    if (engineNote && Boolean((transcription?.engines || []).find((item) => item.key === engineNote.key)?.ready) !== engineNote.ready) {
      engineNote = null;
      write('engine-message', '');
    }
    if (mic.active && micGeneration !== null && (state.state !== 'running' || state.generation !== micGeneration)) {
      micGeneration = null;
      mic.stop();
      micStatus(state.message || t('Listening ended.'));
    }
    render();
  } catch {
    if (needsKey) render();
    if (connected && snapshotRevision === revision) {
      connected = false;
      if (micGeneration !== null) {
        micGeneration = null;
        mic.stop();
        micStatus(t('The connection to the local process was lost. Listening stopped.'));
      }
      state = { state: 'idle', seconds: 0, context: null, message: t('The connection to the local process was lost.') };
      render();
    }
  }
}

async function run(action, report = (error) => write('context-message', error.message)) {
  if (busy) return;
  // During the action the controls are disabled and the browser takes focus away from them: afterwards it goes back.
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
        micStatus(t('Listening stopped.'));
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

// mode: 'microphone' listens only to your voice; 'meeting' adds the shared audio of the call.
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
    if (!microphoneReady) throw new Error(t('Local Whisper is not available yet. Check the model installation.'));
    await saveFormIfChanged();
    state = await api('/api/listen', { action: 'start', source: 'microphone' });
    micGeneration = state.generation;
    try {
      mic.meetingInput = chosenInput();
      await mic.start(mode);
    } catch (error) {
      micGeneration = null;
      state = await api('/api/listen', { action: 'stop' });
      throw error;
    }
  }, (error) => micStatus(error.message));
}

// The download carries the key in a header, like everything else: in the address it would stay in the download history.
async function downloadSummary(link) {
  try {
    const response = await fetch(link.href, { cache: 'no-store',
      headers: { 'X-MeetInTune-Key': accessKey, 'X-MeetInTune-Language': i18n.language } });
    if (!response.ok) throw new Error();
    const file = document.createElement('a');
    file.href = URL.createObjectURL(await response.blob());
    file.download = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '')?.[1] || 'session.md';
    file.click();
    setTimeout(() => URL.revokeObjectURL(file.href), 1000);
  } catch {
    write('notice', t('The summary could not be downloaded. Try again.'));
  }
}

function openLocalPanel() {
  // Served by the panel, it is its own address (the port may differ); opened as a file, the default one.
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

// Whoever picks the context and presses Listen without saving expects answers: the form saves itself.
async function saveFormIfChanged() {
  const form = formContext();
  if (!(form.workspace || form.sources === 'web') || !(form.agent in (state.agents || {}))) return;
  const saved = state.context;
  const same = saved && ['sources', 'agent', 'workspace', 'session', 'vocabulary', 'language', 'reply']
    .every((key) => (saved[key] || '') === form[key]) && (saved.allow || []).join() === form.allow.join();
  if (same) return;
  state = await api('/api/sessions', form);
  write('context-message', t('Context saved.'));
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
      write('context-message', t('Save the session to use this folder.'));
    }
  });
});
$('context-form').addEventListener('submit', (event) => {
  event.preventDefault();
  changeSession(formContext(), t('Context saved.'));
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
  else if (event.target.closest('[data-confirm]')) changeSession({ action: 'delete', id }, t('Session deleted.'));
  else if (event.target.closest('.session-row') && id !== state.session) changeSession({ action: 'select', id }, '');
});
sessionList.addEventListener('submit', (event) => {
  event.preventDefault();
  const id = event.target.closest('.session-item').dataset.id;
  changeSession({ action: 'rename', id, name: event.target.querySelector('input').value }, t('Name saved.'));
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
  await changeSession({ action: 'create' }, t('Give it a name and choose its context folder.'));
  if (state.session) editRow(state.session, 'rename');
});
async function checkEngine(key) {
  await refresh();
  const engine = (transcription?.engines || []).find((item) => item.key === key);
  write('engine-message', engine?.ready ? t('{name} can now be selected.', { name: engine.name })
    : t('It is not there yet. Finish the download in Terminal and check again.'));
  engineNote = { key, ready: Boolean(engine?.ready) };
}
function detectAgents(announce) {
  const missing = agentSetups.filter((setup) => !setup.hidden).map((setup) => setup.dataset.agent);
  if (!missing.length || busy) return;
  if (!announce) {
    // Background check when coming back to the window: it does not block the form or the buttons.
    const at = revision;
    api('/api/agents', { action: 'detect' }).then((next) => {
      if (busy || at !== revision) return;
      const found = missing.filter((agent) => agent in next.agents).map((agent) => agentNames[agent]);
      if (!found.length) return;
      state = next;
      write('context-message', t('{name} can now be selected.', { name: format().list.format(found) }));
      render();
    }).catch(() => {});
    return;
  }
  run(async () => {
    state = await api('/api/agents', { action: 'detect' });
    const found = missing.filter((agent) => agent in state.agents).map((agent) => agentNames[agent]);
    if (found.length) write('context-message', t('{name} can now be selected.', { name: format().list.format(found) }));
    else if (announce) write('context-message', t('It is not there yet. Finish the installation in Terminal and check again.'));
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
      copy.textContent = t('Copied');
    } catch {
      copy.textContent = t('Select the text');
    }
    setTimeout(() => { copy.textContent = t('Copy'); }, 1800);
  });
}
// Back from Terminal, the panel checks on its own whether the agent is now installed.
window.addEventListener('focus', () => detectAgents(false));
for (const option of agentOptions) {
  option.addEventListener('change', () => {
    // Each agent has its own conversations: the one typed is kept in case that agent is selected again.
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
$('panel-language').addEventListener('change', (event) => {
  i18n.change(event.target.value);
  // Without storage the choice cannot be kept: the selector goes back to the language in use.
  event.target.value = i18n.language;
});
// Where the meeting audio comes from: shared from a browser tab (Chromium browsers only), or read from an audio device
// of this computer that carries the call, which works in any browser and also hears Zoom or Teams on the desktop.
const meetingInput = $('meeting-input');
const meetingSources = document.querySelectorAll('input[name="meeting-source"]');
const ASK_INPUTS = 'ask';
const INPUT_KEY = 'meetintune-meeting-input';
// Names of the virtual devices of each system: they go first, and one is chosen if nothing was chosen before.
const VIRTUAL = /blackhole|vb-audio|cable output|monitor of|loopback|soundflower|virtual/i;

function savedInput() {
  try {
    return localStorage.getItem(INPUT_KEY) || '';
  } catch {
    return '';
  }
}

function saveInput(value) {
  try {
    localStorage.setItem(INPUT_KEY, value);
  } catch {
    // Without storage the choice lasts until the page is reloaded.
  }
}

function fromDevice() {
  return document.querySelector('input[name="meeting-source"]:checked')?.value === 'device';
}

// The input that Listen to meeting reads, or '' to share a tab.
function chosenInput() {
  return fromDevice() && meetingInput.value !== ASK_INPUTS ? meetingInput.value : '';
}

// The names of the inputs appear once the browser allows the microphone; before that, one option asks for it.
async function listInputs(ask = false) {
  const media = navigator.mediaDevices;
  if (!media?.enumerateDevices) return renderMeetingInput();
  if (ask) {
    try {
      (await media.getUserMedia({ audio: true })).getTracks().forEach((track) => track.stop());
    } catch {
      // Without the permission the list stays as it was, and the option keeps asking.
    }
  }
  const inputs = (await media.enumerateDevices().catch(() => []))
    // "default" and "communications" are aliases of another input on the list.
    .filter((device) => device.kind === 'audioinput' && device.deviceId && !['default', 'communications'].includes(device.deviceId))
    .sort((a, b) => Number(VIRTUAL.test(b.label)) - Number(VIRTUAL.test(a.label)));
  const named = inputs.some((device) => device.label);
  const saved = savedInput();
  const options = [];
  if (named) {
    for (const device of inputs) options.push(new Option(device.label || t('Unnamed input'), device.deviceId));
  } else {
    if (saved) options.push(new Option(t('The input chosen before'), saved));
    options.push(new Option(t('Show the audio inputs of this computer…'), ASK_INPUTS));
  }
  meetingInput.replaceChildren(...options);
  const virtual = inputs.find((device) => VIRTUAL.test(device.label));
  meetingInput.value = options.some((option) => option.value === saved) ? saved
    : virtual ? virtual.deviceId : options[0]?.value ?? '';
  if (fromDevice()) saveInput(chosenInput());
  renderMeetingInput();
}

function renderMeetingInput() {
  const device = fromDevice();
  const chosen = Boolean(chosenInput());
  const warning = !device && !sharesTabAudio();
  meetingInput.hidden = !device;
  $('meeting-input-setup').hidden = !device && !warning;
  $('meeting-input-hint').toggleAttribute('data-warning', warning);
  write('meeting-input-hint', device
    ? chosen ? t('Listen to meeting reads this device and your microphone.')
      : t('Choose the device that carries the call. Your microphone is added on its own.')
    : warning ? t('This browser does not share the audio of a tab. Choose Audio device, or use Chrome, Edge or another Chromium-based browser.')
      : t('Listen to meeting asks which tab to share: choose the one with the call and turn on the option to also share its audio.'));
}

for (const option of meetingSources) {
  option.addEventListener('change', () => {
    if (!fromDevice()) saveInput('');
    // Asking for the microphone here shows the names of the devices, so the right one can be recognized.
    else if (meetingInput.value === ASK_INPUTS || !meetingInput.options.length) listInputs(true);
    else saveInput(chosenInput());
    renderMeetingInput();
  });
}

meetingInput.addEventListener('change', () => {
  if (meetingInput.value === ASK_INPUTS) {
    listInputs(true);
    return;
  }
  saveInput(meetingInput.value);
  renderMeetingInput();
});

if (savedInput()) document.querySelector('input[name="meeting-source"][value="device"]').checked = true;

navigator.mediaDevices?.addEventListener?.('devicechange', () => listInputs());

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
    // `keepalive` lets the call finish even if the page closes; a `sendBeacon` cannot carry the key.
    if (shouldStop) {
      fetch('/api/listen', { method: 'POST', keepalive: true, body: '{"action":"stop"}',
        headers: { 'Content-Type': 'application/json', 'X-MeetInTune-Key': accessKey, 'X-MeetInTune-Language': i18n.language } });
    }
  }
});

// Nothing is drawn before the translations are loaded: every text on screen goes through them.
const started = i18n.start().then(() => {
  $('panel-language').value = i18n.language;
  render();
  listInputs();
  new ResizeObserver(drawSignal).observe(canvas.parentElement);
});
if (location.protocol === 'http:' || location.protocol === 'https:') {
  started.then(enter).then(() => {
    refresh();
    setInterval(refresh, 1200);
  });
}
