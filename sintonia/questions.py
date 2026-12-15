import re
import time


SENTENCE_END = re.compile(r'(?<=[.!?])\s+|\n+')
ANNOTATION = re.compile(r'\[[^\[\]\n]{1,60}\]|\((?:música|aplausos|risas|silencio|ruido)\)', re.IGNORECASE)
LEAD_IN = re.compile(
    r'^(?:(?:bueno|oye|oigan|a ver|una pregunta|tengo una duda|por cierto|también|tambien|entonces|ahora|pero)\s*[,;:…]?\s+)+',
    re.IGNORECASE,
)
INTERROGATIVE = re.compile(
    r'^(?:y\s+)?(?:(?:a|de|en|con|para|por|sobre)\s+)?'
    r'(?:qué|cuál(?:es)?|cuánt[oa]s?|cuándo|dónde|adónde|cómo|quién(?:es)?)\b'
    r'|^(?:y\s+)?(?:(?:en|a|de|para|por) que\s|qu[eé]\s+(?:cambia|afecta|pasa|efecto|impacto|falta|ocurre|hace)\b)'
    r'|^(?:y\s+)?(?:alguien\s+sabe|saben\s+si|podr[ií]as?\s+(?:decirme|explicar|confirmar)|'
    r'me\s+puedes?\s+(?:decir|explicar|confirmar)|quisiera\s+saber|quer[ií]a\s+preguntar)\b'
    # Pregunta indirecta: "quisiéramos saber a qué hora…", "es importante saber qué jobs…".
    r'|^(?:y\s+)?(?:quisi[eé]ra(?:mos)?|queremos|quiero|necesit(?:o|amos)|(?:me|nos)\s+gustar[ií]a|'
    r'(?:es|ser[ií]a)\s+(?:importante|bueno|clave|necesario)|falta|hay\s+que)\s+'
    r'(?:saber|entender|conocer|confirmar|validar|revisar)\s+'
    r'(?!que\s+(?:el|la|los|las|un|una|ya|no|se|esto|eso|hay|es)\b)(?:(?:a|en|de|por|con)\s+)?'
    r'(?:qu[eé]|cu[aá]l(?:es)?|c[oó]mo|cu[aá]ndo|d[oó]nde|qui[eé]n(?:es)?|cu[aá]nt[oa]s?|si)\b'
    # El interrogativo también puede llegar más adelante: "sería bueno saber la paginación, cuántos registros…".
    r'|^(?:y\s+)?(?:quisi[eé]ra(?:mos)?|queremos|quiero|necesit(?:o|amos)|(?:me|nos)\s+gustar[ií]a|'
    r'(?:es|ser[ií]a)\s+(?:importante|bueno|clave|necesario))\s+(?:saber|entender|conocer|confirmar)\b.*'
    r'\b(?:qué|cuál(?:es)?|cómo|cuándo|dónde|quién(?:es)?|cuánt[oa]s?)\b'
    r'|^(?:y\s+)?(?:como|cual(?:es)?|cuantos?|cuando|donde|quien(?:es)?)\s+'
    r'(?:se|es|son|fue|funciona|afecta|queda|cambia|podr[ií]a|puede|tiene|hay|est[aá](?:n)?)\b',
    re.IGNORECASE,
)
INCOMPLETE = re.compile(r'\b(?:cuando|si|que|porque|de|en|para|con|el|la|los|las|un|una|del|al)\s*[.?,…]*$', re.IGNORECASE)
GENERAL_OPENING = re.compile(r'^(?:y\s+)?qu[eé]\s+(?:pasa|ocurre|sucede)(?:\s+entonces)?\s*[.?,…]*$', re.IGNORECASE)
CONTINUATION = re.compile(r'^(?:cuando|si|al|con|en)\b(?!\s+(?:qu[eé]|cu[aá]l(?:es)?|qui[eé]n(?:es)?)\b)', re.IGNORECASE)
MIN_WORDS = 3
DECLARATIVE = re.compile(r'^(?:como|cuando|donde)\b[^,]+,\s+\S', re.IGNORECASE)


class QuestionFragments:
    """Reúne las partes de una pregunta que una pausa al hablar dejó separadas.

    Whisper escribe la pausa como dos frases ("¿En qué podría afectar? ¿La flag del backend?") o el
    micrófono la envía en dos fragmentos de audio ("¿Qué pasa cuando" y luego "se activa la flag").
    """

    WAIT = 8

    def __init__(self):
        self.pending = None

    def scan(self, text):
        now = time.monotonic()
        questions = []
        previous = None
        for position, (fragment, marked) in enumerate(fragments(text)):
            candidate = question_body(fragment, marked)
            tail = fragment.strip(' .,!?…')
            starts_question = INTERROGATIVE.match(tail) and not CONTINUATION.match(tail)
            if self.pending:
                opening, deadline = self.pending
                self.pending = None
                if now < deadline and not starts_question and (INCOMPLETE.search(opening) or CONTINUATION.match(tail)):
                    candidate = f'{opening} {lowercase_start(tail)}'
            elif candidate and not starts_question and previous == position - 1:
                candidate = f'{questions.pop()[1:-1]} {lowercase_start(candidate)}'
            if not candidate:
                continue
            if INCOMPLETE.search(candidate) or GENERAL_OPENING.match(candidate):
                self.pending = (candidate[:250], now + self.WAIT)
            else:
                questions.append(as_question(candidate))
                previous = position
        if self.pending and now >= self.pending[1]:
            self.pending = None
        return questions


def as_question(body):
    return f'¿{body[:1].upper()}{body[1:1498]}?'


def lowercase_start(text):
    first = text.split(' ', 1)[0]
    return text if first.isupper() and len(first) > 1 else text[:1].lower() + text[1:]


def extract_questions(text):
    for fragment, marked in fragments(text):
        question = question_body(fragment, marked)
        if question:
            yield as_question(question)


def fragments(text):
    cleaned = ANNOTATION.sub(' ', text).replace('\r', '\n')
    for segment in SENTENCE_END.split(cleaned):
        for index, fragment in enumerate(segment.split('¿')):
            fragment = ' '.join(fragment.split())
            if fragment and any(letter.isalpha() for letter in fragment):
                yield fragment, bool(index)


def question_body(fragment, marked):
    body = LEAD_IN.sub('', fragment.partition('?')[0]).strip(' .,!…')
    # Una o dos palabras ("¿Qué?", "¿Cómo así?") no dan para consultar el proyecto y suelen venir de ruido.
    if len(body.split()) < MIN_WORDS and not INCOMPLETE.search(body):
        return None
    if marked or '?' in fragment or (INTERROGATIVE.match(body) and not DECLARATIVE.match(body)):
        return body
    return None
