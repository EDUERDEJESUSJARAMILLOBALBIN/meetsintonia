const agentNames = { claude: 'Claude Code', codex: 'Codex', antigravity: 'Antigravity', copilot: 'Copilot', opencode: 'OpenCode' };
const questionStates = {
  detected: ['Detectada', 'Guarda una carpeta o elige «Solo web» para consultar a {agente}.'],
  held: ['Sin consultar', 'Parece una muletilla o le falta el tema, así que no se consultó a {agente}.'],
  queued: ['En cola', 'En cuanto termine una consulta, {agente} revisará esta pregunta.'],
  processing: ['Consultando a {agente}…', 'Buscando la respuesta en las fuentes de esta sesión.'],
  answered: ['Respondida', ''],
  no_answer: ['Sin evidencia', '{agente} no encontró evidencia suficiente para responder.'],
  timeout: ['Tiempo agotado', '{agente} tardó demasiado en esta consulta.'],
  error: ['Error de consulta', 'La consulta a {agente} falló.']
};
// Con las respuestas en inglés, el estado de cada tarjeta también: quien lee en inglés no debería tropezar con una
// frase en español en medio. El resto del panel sigue en español.
const questionStatesEn = {
  detected: ['Detected', 'Save a folder or choose «Solo web» to ask {agente}.'],
  held: ['Not asked', 'It sounds like a filler or has no subject, so {agente} was not asked.'],
  queued: ['Queued', '{agente} will review this question as soon as the current one finishes.'],
  processing: ['Asking {agente}…', "Looking for the answer in this session's sources."],
  answered: ['Answered', ''],
  no_answer: ['No evidence', '{agente} did not find enough evidence to answer.'],
  timeout: ['Timed out', '{agente} took too long on this question.'],
  error: ['Query error', 'The query to {agente} failed.']
};

const wholeNumber = new Intl.NumberFormat('es-CL');
const shortNumber = new Intl.NumberFormat('es', { notation: 'compact', maximumFractionDigits: 1 });
const tokenTotal = (tokens) => (tokens ? tokens.input + tokens.cached + tokens.output : 0);
const tokenDetail = (tokens) => `Entrada ${wholeNumber.format(tokens.input)} · Leídos de caché `
  + `${wholeNumber.format(tokens.cached)} · Salida ${wholeNumber.format(tokens.output)}`;

function appendInline(container, text) {
  for (const part of text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/)) {
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      const code = document.createElement('code');
      code.textContent = part.slice(1, -1);
      container.append(code);
    } else if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      const strong = document.createElement('strong');
      appendInline(strong, part.slice(2, -2));
      container.append(strong);
    } else {
      container.append(document.createTextNode(part));
    }
  }
}

function renderAnswer(container, text) {
  const content = document.createDocumentFragment();
  const lines = text.replace(/ +([*-]) (?=\*\*)/g, '\n$1 ').split('\n');
  let list = null;
  for (const line of lines) {
    if (!line.trim()) {
      list = null;
      continue;
    }
    const bullet = line.match(/^\s*[-*]\s+(.+)$/);
    if (bullet) {
      if (!list) {
        list = document.createElement('ul');
        content.append(list);
      }
      const item = document.createElement('li');
      appendInline(item, bullet[1]);
      list.append(item);
    } else {
      list = null;
      const paragraph = document.createElement('p');
      appendInline(paragraph, line);
      content.append(paragraph);
    }
  }
  container.replaceChildren(content);
}

class QuestionHistory {
  constructor({ list, template, pager, onDelete, onFollow, onAsk, pageSize = 5 }) {
    this.list = list;
    this.template = template;
    this.pager = pager;
    this.onDelete = onDelete;
    this.onFollow = onFollow;
    this.onAsk = onAsk;
    this.pageSize = pageSize;
    this.page = 0;
    this.questions = [];
    this.cards = new Map();
    this.collapsed = new Set();
    // Idioma de las respuestas de la sesión ('es' o 'en'): en él se escriben el estado y la nota de cada tarjeta.
    this.language = 'es';
    this.clock = new Intl.DateTimeFormat('es-CO', { hour: '2-digit', minute: '2-digit' });
    pager.addEventListener('click', (event) => {
      const step = Number(event.target.closest('button')?.dataset.step);
      if (!step) return;
      this.page += step;
      this.render(this.questions);
    });
  }

  // Cada sesión numera sus preguntas desde 1: al cambiar de sesión, una tarjeta guardada mostraría la de la anterior.
  reset() {
    this.page = 0;
    this.cards.clear();
    this.collapsed.clear();
  }

  render(questions) {
    this.questions = questions;
    const pages = Math.max(1, Math.ceil(questions.length / this.pageSize));
    this.page = Math.min(Math.max(this.page, 0), pages - 1);
    const visible = questions.slice(this.page * this.pageSize, (this.page + 1) * this.pageSize);
    const ids = new Set(visible.map(({ id }) => id));
    for (const id of this.cards.keys()) {
      if (!ids.has(id)) this.cards.delete(id);
    }
    const elements = visible.map((question) => {
      let card = this.cards.get(question.id);
      if (!card) {
        card = this.create(question.id);
        this.cards.set(question.id, card);
      }
      this.update(card, question);
      return card.element;
    });
    if (elements.length !== this.list.children.length || elements.some((element, index) => element !== this.list.children[index])) {
      this.list.replaceChildren(...elements);
    }
    this.pager.hidden = pages === 1;
    const [newer, older] = this.pager.querySelectorAll('button');
    newer.disabled = this.page === 0;
    older.disabled = this.page === pages - 1;
    const label = `Página ${this.page + 1} de ${pages} · ${questions.length} preguntas`;
    const status = this.pager.querySelector('.pager-label');
    if (status.textContent !== label) status.textContent = label;
  }

  create(id) {
    const element = this.template.content.firstElementChild.cloneNode(true);
    const card = { element, question: null };
    const details = element.querySelector('.card');
    const feedback = element.querySelector('.feedback');
    details.open = !this.collapsed.has(id);
    details.addEventListener('toggle', () => {
      if (details.open) this.collapsed.delete(id);
      else this.collapsed.add(id);
    });
    element.querySelector('.delete').addEventListener('click', () => this.onDelete(id));
    const ask = element.querySelector('.ask');
    ask.addEventListener('click', async () => {
      ask.disabled = true;
      const failure = await this.onAsk(id);
      feedback.textContent = failure || '';
      feedback.hidden = !failure;
      ask.disabled = false;
    });
    const follow = element.querySelector('.follow');
    follow.addEventListener('click', async () => {
      follow.disabled = true;
      feedback.textContent = await this.onFollow(id);
      feedback.hidden = false;
      follow.disabled = false;
    });
    element.querySelector('.copy').addEventListener('click', async () => {
      const { answer, source } = card.question.suggestion;
      try {
        await navigator.clipboard.writeText(`${answer}\n\nFuente: ${source}`);
        feedback.textContent = 'Respuesta copiada.';
      } catch {
        feedback.textContent = 'Selecciona y copia el texto de la respuesta.';
      }
      feedback.hidden = false;
    });
    return card;
  }

  update(card, question) {
    if (card.question?.status === question.status && card.language === this.language) return;
    card.question = question;
    card.language = this.language;
    const english = this.language === 'en';
    const element = card.element;
    const status = element.querySelector('.question-status');
    const note = element.querySelector('.question-note');
    const time = element.querySelector('time');
    const [label, message] = (english ? questionStatesEn : questionStates)[question.status]
      .map((text) => text.replace('{agente}', agentNames[question.agent] || (english ? 'the agent' : 'el agente')));
    element.dataset.state = question.status;
    status.textContent = (question.note || '').includes('Permisos de la sesión') ? (english ? 'Permission needed' : 'Falta un permiso') : label;
    status.classList.toggle('processing', question.status === 'processing');
    // Solo una consulta fallida trae nota propia; una respondida después no arrastra la anterior.
    const detail = question.status === 'error' ? question.note : '';
    note.textContent = detail || message;
    note.hidden = !(detail || message);
    if (question.capturedAt) {
      const date = new Date(question.capturedAt * 1000);
      time.dateTime = date.toISOString();
      time.textContent = this.clock.format(date);
    }
    const spent = element.querySelector('.tokens');
    spent.hidden = !tokenTotal(question.tokens);
    if (!spent.hidden) {
      spent.textContent = `${wholeNumber.format(tokenTotal(question.tokens))} tokens`;
      spent.title = tokenDetail(question.tokens);
    }
    const suggestion = question.suggestion;
    const title = element.querySelector('h3');
    title.textContent = suggestion?.question || question.translation || question.text;
    // Con un idioma de respuestas distinto al de la reunión, la pregunta se lee traducida y la que se oyó queda debajo.
    const original = element.querySelector('.question-original');
    const heard = suggestion?.original || (!suggestion && question.translation ? question.text : '');
    original.hidden = !heard;
    original.textContent = heard ? `Original: ${heard}` : '';
    for (const part of [title, element.querySelector('.answer-content')]) {
      if (suggestion?.lang) part.lang = suggestion.lang;
      else part.removeAttribute('lang');
    }
    // Una pregunta terminada se puede continuar en el agente, tenga respuesta o no; una sin consultar, consultarse.
    const waiting = ['held', 'detected'].includes(question.status);
    element.querySelector('.answer-tools').hidden = !waiting && !['answered', 'no_answer', 'timeout', 'error'].includes(question.status);
    element.querySelector('.ask').hidden = !waiting;
    element.querySelector('.follow').hidden = waiting;
    element.querySelector('.evidence').hidden = element.querySelector('.copy').hidden = !suggestion;
    element.querySelector('.answer-content').hidden = !suggestion;
    if (suggestion) {
      renderAnswer(element.querySelector('.answer-content'), suggestion.answer);
      element.querySelector('.source-title').textContent = suggestion.source;
      element.querySelector('.source-body').textContent = suggestion.excerpt;
    }
  }
}
