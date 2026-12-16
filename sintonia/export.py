"""Resumen de una sesión en Markdown: sus preguntas y respuestas, de la primera a la última."""
import re
import time
import unicodedata


AGENTS = {'claude': 'Claude Code', 'codex': 'Codex', 'antigravity': 'Antigravity', 'copilot': 'Copilot',
          'opencode': 'OpenCode'}
UNANSWERED = {
    'detected': 'No se consultó: la sesión no tenía agente o carpeta.',
    'held': 'No se consultó: parece una muletilla o le falta el tema.',
    'no_answer': '{agent} no encontró evidencia suficiente para responder.',
    'timeout': '{agent} tardó demasiado en esta consulta.',
    'error': 'La consulta a {agent} falló.',
}
IN_PROGRESS = 'La consulta a {agent} seguía en curso al descargar el resumen.'


def filename(session, now=None):
    name = unicodedata.normalize('NFKD', session.name).encode('ascii', 'ignore').decode().lower()
    slug = re.sub(r'[^a-z0-9]+', '-', name).strip('-') or 'sesion'
    return f'sintonia-{slug}-{time.strftime("%Y-%m-%d", time.localtime(now))}.md'


def markdown(session, now=None):
    questions = sorted(session.questions.values(), key=lambda question: question.id)
    answered = sum(question.status == 'answered' for question in questions)
    facts = [f'Descargado el {moment(now or time.time())}', plural(len(questions), 'pregunta')]
    if questions:
        facts.append(f'{answered} con respuesta')
    if session.context:
        facts.insert(1, f'{AGENTS.get(session.context.agent, session.context.agent)} en {code(session.context.workspace.name)}')
    total = sum(session.tokens.values())
    if total:
        facts.append(f'{total:,} tokens'.replace(',', '.'))
    parts = [f'# {one_line(session.name)}', ' · '.join(facts)]
    if not questions:
        parts.append('Esta sesión todavía no tiene preguntas.')
    for number, question in enumerate(questions, 1):
        parts.extend(entry(number, question))
    return '\n\n'.join(parts) + '\n'


def entry(number, question):
    agent = AGENTS.get(question.agent, question.agent)
    asked = moment(question.captured_at) if question.captured_at else 'Sin hora registrada'
    parts = [f'## {number}. {one_line(question.text)}', f'{asked} · {agent}']
    answer = question.suggestion if question.status == 'answered' else None
    if not answer:
        if question.translation:
            parts.append(f'Pregunta traducida: {one_line(question.translation)}')
        parts.append(UNANSWERED.get(question.status, IN_PROGRESS).format(agent=agent))
        return parts
    if answer.get('original'):
        # La respuesta se pidió en otro idioma: el título es la pregunta oída y aquí va la traducida.
        parts.append(f'Pregunta traducida: {one_line(answer["question"])}')
    parts.append(answer['answer'].strip())
    if answer.get('source'):
        parts.append(f'Fuente: {code(answer["source"])}')
    excerpt = (answer.get('excerpt') or '').strip('\n')
    if excerpt.strip():
        # La cerca es más larga que cualquier serie de acentos graves del fragmento, para que no lo corte.
        fence = '`' * max(3, 1 + max(map(len, re.findall(r'`+', excerpt)), default=0))
        parts.append(f'{fence}\n{excerpt}\n{fence}')
    return parts


def moment(seconds):
    return time.strftime('%d/%m/%Y %H:%M', time.localtime(seconds))


def plural(count, noun):
    return f'{count} {noun}' if count == 1 else f'{count} {noun}s'


def one_line(text):
    return ' '.join(str(text).split())


def code(text):
    text = one_line(text)
    return f'`` {text} ``' if '`' in text else f'`{text}`'
