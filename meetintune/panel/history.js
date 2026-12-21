const agentNames = { claude: 'Claude Code', codex: 'Codex', antigravity: 'Antigravity', copilot: 'Copilot', opencode: 'OpenCode' };
// Label and note of a question by status. A function, because the texts are translated once the catalog is loaded.
function questionState(status, agent) {
  return {
    detected: [t('Detected'), t('Save a folder or choose "Web only" to ask {agent}.', { agent })],
    held: [t('Not asked'), t('It sounds like a filler or lacks a topic, so {agent} was not asked.', { agent })],
    queued: [t('Queued'), t('{agent} will review this question as soon as the current one finishes.', { agent })],
    processing: [t('Asking {agent}…', { agent }), t('Looking for the answer in the sources of this session.')],
    answered: [t('Answered'), ''],
    no_answer: [t('No evidence'), t('{agent} did not find enough evidence to answer.', { agent })],
    timeout: [t('Timed out'), t('{agent} took too long on this question.', { agent })],
    error: [t('Query error'), t('The query to {agent} failed.', { agent })]
  }[status];
}

// The formatters are built on first use: the language is only known once the panel has started.
let formats = null;
// The browser's own region (12 or 24 hours) when it speaks the language of the panel.
function regional() {
  const browser = navigator.language || '';
  return browser.toLowerCase().startsWith(i18n.language) ? browser : i18n.language;
}
function format() {
  formats = formats || {
    whole: new Intl.NumberFormat(i18n.language, { useGrouping: 'always' }),
    short: new Intl.NumberFormat(i18n.language, { notation: 'compact', maximumFractionDigits: 1 }),
    clock: new Intl.DateTimeFormat(regional(), { hour: '2-digit', minute: '2-digit' }),
    list: new Intl.ListFormat(i18n.language, { type: 'conjunction' })
  };
  return formats;
}
const wholeNumber = (value) => format().whole.format(value);
const shortNumber = (value) => format().short.format(value);
const tokenTotal = (tokens) => (tokens ? tokens.input + tokens.cached + tokens.output : 0);
const tokenDetail = (tokens) => t('Input {input} · Read from cache {cached} · Output {output}',
  { input: wholeNumber(tokens.input), cached: wholeNumber(tokens.cached), output: wholeNumber(tokens.output) });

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
    pager.addEventListener('click', (event) => {
      const step = Number(event.target.closest('button')?.dataset.step);
      if (!step) return;
      this.page += step;
      this.render(this.questions);
    });
  }

  // Each session numbers its questions from 1: after switching sessions, a kept card would show the previous one's.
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
    const values = { page: this.page + 1, pages, count: questions.length };
    const label = questions.length === 1 ? t('Page {page} of {pages} · {count} question', values)
      : t('Page {page} of {pages} · {count} questions', values);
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
        await navigator.clipboard.writeText(`${answer}\n\n${t('Source: {source}', { source })}`);
        feedback.textContent = t('Answer copied.');
      } catch {
        feedback.textContent = t('Select and copy the answer text.');
      }
      feedback.hidden = false;
    });
    return card;
  }

  update(card, question) {
    if (card.question?.status === question.status) return;
    card.question = question;
    const element = card.element;
    const status = element.querySelector('.question-status');
    const note = element.querySelector('.question-note');
    const time = element.querySelector('time');
    const [label, message] = questionState(question.status, agentNames[question.agent] || t('the agent'));
    element.dataset.state = question.status;
    status.textContent = question.needsPermission ? t('Permission needed') : label;
    status.classList.toggle('processing', question.status === 'processing');
    // Only a failed query brings its own note; one answered later does not carry the earlier one.
    const detail = question.status === 'error' ? question.note : '';
    note.textContent = detail || message;
    note.hidden = !(detail || message);
    if (question.capturedAt) {
      const date = new Date(question.capturedAt * 1000);
      time.dateTime = date.toISOString();
      time.textContent = format().clock.format(date);
    }
    const spent = element.querySelector('.tokens');
    spent.hidden = !tokenTotal(question.tokens);
    if (!spent.hidden) {
      spent.textContent = t('{count} tokens', { count: wholeNumber(tokenTotal(question.tokens)) });
      spent.title = tokenDetail(question.tokens);
    }
    const suggestion = question.suggestion;
    const title = element.querySelector('h3');
    title.textContent = suggestion?.question || question.translation || question.text;
    // With a reply language other than the meeting language, the question reads translated and the one heard stays below.
    const original = element.querySelector('.question-original');
    const heard = suggestion?.original || (!suggestion && question.translation ? question.text : '');
    original.hidden = !heard;
    original.textContent = heard ? t('Original: {text}', { text: heard }) : '';
    for (const part of [title, element.querySelector('.answer-content')]) {
      if (suggestion?.lang) part.lang = suggestion.lang;
      else part.removeAttribute('lang');
    }
    // A finished question can be continued in the agent, answered or not; one not asked yet can be asked.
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
