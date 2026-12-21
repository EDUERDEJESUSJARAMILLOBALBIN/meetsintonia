"""Summary of a session in Markdown: its questions and answers, from the first to the last."""
import re
import time
import unicodedata

from .i18n import N_, t


AGENTS = {'claude': 'Claude Code', 'codex': 'Codex', 'antigravity': 'Antigravity', 'copilot': 'Copilot',
          'opencode': 'OpenCode'}
UNANSWERED = {
    'detected': N_('Not asked: the session had no agent or folder.'),
    'held': N_('Not asked: it looks like a filler or it lacks a subject.'),
    'no_answer': N_('{agent} did not find enough evidence to answer.'),
    'timeout': N_('{agent} took too long on this query.'),
    'error': N_('The query to {agent} failed.'),
}
IN_PROGRESS = N_('The query to {agent} was still running when the summary was downloaded.')
# How each language writes a date and groups thousands.
MOMENT = N_('%Y-%m-%d %H:%M')
THOUSANDS = N_(',')


def filename(session, now=None):
    name = unicodedata.normalize('NFKD', session.name).encode('ascii', 'ignore').decode().lower()
    slug = re.sub(r'[^a-z0-9]+', '-', name).strip('-') or t('session')
    return f'meetintune-{slug}-{time.strftime("%Y-%m-%d", time.localtime(now))}.md'


def markdown(session, now=None):
    questions = sorted(session.questions.values(), key=lambda question: question.id)
    answered = sum(question.status == 'answered' for question in questions)
    count = len(questions)
    facts = [t('Downloaded on {moment}', moment=moment(now or time.time())),
             t('{count} question', count=count) if count == 1 else t('{count} questions', count=count)]
    if questions:
        facts.append(t('{count} answered', count=answered))
    if session.context:
        facts.insert(1, t('{agent} in {folder}', agent=AGENTS.get(session.context.agent, session.context.agent),
                          folder=code(session.context.workspace.name)))
    total = sum(session.tokens.values())
    if total:
        facts.append(t('{total} tokens', total=f'{total:,}'.replace(',', t(THOUSANDS))))
    parts = [f'# {one_line(session.name)}', ' · '.join(facts)]
    if not questions:
        parts.append(t('This session has no questions yet.'))
    for number, question in enumerate(questions, 1):
        parts.extend(entry(number, question))
    return '\n\n'.join(parts) + '\n'


def entry(number, question):
    agent = AGENTS.get(question.agent, question.agent)
    asked = moment(question.captured_at) if question.captured_at else t('No time recorded')
    parts = [f'## {number}. {one_line(question.text)}', f'{asked} · {agent}']
    answer = question.suggestion if question.status == 'answered' else None
    if not answer:
        if question.translation:
            parts.append(t('Translated question: {question}', question=one_line(question.translation)))
        parts.append(t(UNANSWERED.get(question.status, IN_PROGRESS), agent=agent))
        return parts
    if answer.get('original'):
        # The answer was asked for in another language: the heading is the question heard and the translated one goes here.
        parts.append(t('Translated question: {question}', question=one_line(answer['question'])))
    parts.append(without_images(answer['answer'].strip()))
    if answer.get('source'):
        parts.append(t('Source: {source}', source=code(answer['source'])))
    excerpt = (answer.get('excerpt') or '').strip('\n')
    if excerpt.strip():
        # The fence is longer than any run of backticks in the excerpt, so the excerpt does not cut it.
        fence = '`' * max(3, 1 + max(map(len, re.findall(r'`+', excerpt)), default=0))
        parts.append(f'{fence}\n{excerpt}\n{fence}')
    return parts


def moment(seconds):
    return time.strftime(t(MOMENT), time.localtime(seconds))


def without_images(text):
    """Leaves `![…](…)` as text: a viewer would fetch the image, and tell its address, when the summary is opened."""
    return text.replace('![', '!\\[')


def one_line(text):
    return ' '.join(str(text).split())


def code(text):
    text = one_line(text)
    return f'`` {text} ``' if '`' in text else f'`{text}`'
