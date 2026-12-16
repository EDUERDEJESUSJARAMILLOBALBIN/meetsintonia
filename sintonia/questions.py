import re
import time
import unicodedata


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


# Las mismas reglas para inglés. Whisper casi siempre cierra una pregunta con "?", así que estas
# expresiones cubren sobre todo la pregunta que llega sin signo o partida por una pausa.
LEAD_IN_EN = re.compile(
    r"^(?:(?:so|well|okay|ok|hey|also|and|but|now|right|actually|by the way|quick question|one question|"
    r"i have a question|just)\s*[,;:…]?\s+)+",
    re.IGNORECASE,
)
ASKS_EN = r'(?:what|which|how|when|where|who|why|if|whether)'
INTERROGATIVE_EN = re.compile(
    r"^(?:(?:in|on|at|for|with|about|to|from|by)\s+)?(?:what|which|when|where|why|who|whom|whose|how)\b"
    r"|^(?:does|did|is|are|was|were|can|could|will|would|should|has|had|may|might)(?:n't)?\s+"
    r"(?:we|you|it|they|this|that|these|those|there|the|a|an|our|your|my|i|he|she|"
    r"any(?:one|body)?|some(?:one|body)?|every(?:one|body)?)\b"
    # "Do the migration first" y "Have a nice day" son órdenes: sin "?", do y have piden un sujeto.
    r"|^(?:do|have)(?:n't)?\s+(?:we|you|it|they|these|those|there|i|any(?:one|body)?|some(?:one|body)?|every(?:one|body)?)\b"
    r"|^(?:does\s+)?any(?:one|body)\s+knows?\b"
    # Pregunta indirecta: "we'd like to know what time…", "it's important to know which jobs…".
    r"|^(?:i|we)(?:'d|\s+would)?\s+(?:like|want|need|wanted|needed)\s+to\s+"
    r"(?:know|understand|confirm|check|validate)\s+(?:(?:in|on|at|for|with|about|to)\s+)?" + ASKS_EN + r"\b"
    r"|^(?:it(?:'s|\s+is|\s+would\s+be|'d\s+be))\s+(?:important|good|useful|key|helpful|great|nice)\s+to\s+"
    r"(?:know|understand|confirm)\b.*\b" + ASKS_EN + r"\b"
    r"|^(?:i'm|we're|i\s+am|we\s+are|i\s+was|we\s+were)\s+wondering\b|^(?:i|we)\s+wonder\b"
    r"|^(?:tell|explain\s+to)\s+(?:me|us)\s+" + ASKS_EN + r"\b",
    re.IGNORECASE,
)
# En inglés una pregunta completa puede terminar en preposición ("What is this flag for?"): no cuentan como corte.
INCOMPLETE_EN = re.compile(r'\b(?:when|if|because|the|a|an|and|or|but)\s*[.?,…]*$', re.IGNORECASE)
GENERAL_OPENING_EN = re.compile(r'^what\s+happens(?:\s+then)?\s*[.?,…]*$', re.IGNORECASE)
CONTINUATION_EN = re.compile(r'^(?:when|if|once|after|with|in)\b(?!\s+(?:what|which|who)\b)', re.IGNORECASE)
# "When we deploy, the job runs." y "What we need is…" afirman: no son preguntas.
DECLARATIVE_EN = re.compile(r'^(?:when|where|while|how|what|why|who)\b[^,]+,\s+\S'
                            r'|^(?:what|how|where|when|why)\s+(?:we|i|you|they|it|he|she|this|that)\b', re.IGNORECASE)


class Rules:
    """Reglas de un idioma para reconocer una pregunta y escribirla."""

    def __init__(self, lead_in, interrogative, incomplete, general_opening, continuation, declarative, write):
        self.lead_in, self.interrogative, self.incomplete = lead_in, interrogative, incomplete
        self.general_opening, self.continuation, self.declarative, self.write = general_opening, continuation, declarative, write

    def body(self, fragment, marked):
        body = self.lead_in.sub('', fragment.partition('?')[0]).strip(' .,!…')
        # Una o dos palabras ("¿Qué?", "¿Cómo así?") no dan para consultar el proyecto y suelen venir de ruido.
        if len(body.split()) < MIN_WORDS and not self.incomplete.search(body) and not self.general_opening.match(body):
            return None
        if marked or '?' in fragment or (self.interrogative.match(body) and not self.declarative.match(body)):
            return body
        return None


def capital(body):
    return f'{body[:1].upper()}{body[1:1498]}'


RULES = {
    'es': Rules(LEAD_IN, INTERROGATIVE, INCOMPLETE, GENERAL_OPENING, CONTINUATION, DECLARATIVE,
                lambda body: f'¿{capital(body)}?'),
    'en': Rules(LEAD_IN_EN, INTERROGATIVE_EN, INCOMPLETE_EN, GENERAL_OPENING_EN, CONTINUATION_EN, DECLARATIVE_EN,
                lambda body: f'{capital(body)}?'),
}
LANGUAGES = (*RULES, 'auto')
SPANISH = frozenset('el la los las un una de del que qué en es y por para con se no lo como cómo cuál cuándo dónde '
                    'quién esto eso hay al su más pero si'.split())
ENGLISH = frozenset('the a an of to in is are and for with it that this what which how when where who why does do '
                    'did can will would should we you they there if on has have had could was were been not any anyone '
                    'anybody someone somebody our your my i he she be at from by about'.split())


def rules_for(language, text=''):
    """Reglas del idioma de la sesión; en automático, las del idioma que más se parece al texto."""
    if language in RULES:
        return RULES[language]
    if '¿' in text or '¡' in text:
        return RULES['es']
    words = re.findall(r"[a-záéíóúüñ']+", text.lower())
    spanish = sum(word in SPANISH for word in words) + sum(any(letter in 'áéíóúñ' for letter in word) for word in words)
    return RULES['en'] if sum(word in ENGLISH for word in words) > spanish else RULES['es']


class QuestionFragments:
    """Reúne las partes de una pregunta que una pausa al hablar dejó separadas.

    Whisper escribe la pausa como dos frases ("¿En qué podría afectar? ¿La flag del backend?") o el
    micrófono la envía en dos fragmentos de audio ("¿Qué pasa cuando" y luego "se activa la flag").
    """

    WAIT = 8

    def __init__(self):
        self.pending = None

    def scan(self, text, language='es'):
        now = time.monotonic()
        rules = rules_for(language, f'{self.pending[0] if self.pending else ""} {text}')
        questions = []
        previous = None
        for position, (fragment, marked) in enumerate(fragments(text)):
            candidate = rules.body(fragment, marked)
            tail = fragment.strip(' .,!?…')
            starts_question = rules.interrogative.match(tail) and not rules.continuation.match(tail)
            if self.pending:
                opening, deadline = self.pending
                self.pending = None
                if now < deadline and not starts_question and (rules.incomplete.search(opening) or rules.continuation.match(tail)):
                    candidate = f'{opening} {lowercase_start(tail)}'
            elif candidate and not starts_question and previous == position - 1:
                candidate = f'{questions.pop()} {lowercase_start(candidate)}'
            if not candidate:
                continue
            if rules.incomplete.search(candidate) or rules.general_opening.match(candidate):
                self.pending = (candidate[:250], now + self.WAIT)
            else:
                questions.append(candidate)
                previous = position
        if self.pending and now >= self.pending[1]:
            self.pending = None
        return [rules.write(question) for question in questions]


def lowercase_start(text):
    first = text.split(' ', 1)[0]
    # Una sigla ("API") y el pronombre inglés "I" conservan la mayúscula.
    keep = (first.isupper() and len(first) > 1) or first == 'I' or first.startswith("I'")
    return text if keep else text[:1].lower() + text[1:]


def extract_questions(text, language='es'):
    rules = rules_for(language, text)
    for fragment, marked in fragments(text):
        question = rules.body(fragment, marked)
        if question:
            yield rules.write(question)


def fragments(text):
    cleaned = ANNOTATION.sub(' ', text).replace('\r', '\n')
    for segment in SENTENCE_END.split(cleaned):
        for index, fragment in enumerate(segment.split('¿')):
            fragment = ' '.join(fragment.split())
            if fragment and any(letter.isalpha() for letter in fragment):
                yield fragment, bool(index)


# Palabras que no nombran nada que un agente pueda buscar: interrogativos, artículos, pronombres, demostrativos,
# verbos comodín y coletillas, en español y en inglés. Una pregunta hecha solo con ellas («¿No es cierto?»,
# «¿Para qué se está usando?», «Does that make sense?») es una muletilla o le falta el tema.
EMPTY_WORDS = frozenset("""
que cual cuales quien quienes como cuando donde cuanto cuanta cuantos cuantas por para porque
el la los las lo un una unos unas este esta esto estos estas ese esa eso esos esas aquel aquello aqui ahi alli asi
se me te nos le les ello ellos ella ellas yo tu usted ustedes nosotros mi su sus
de del al a en con sin sobre y o pero si no ya mas muy tambien entonces pues bueno
es son era fue ser sera seria esta estan estaba estar estamos hay habia haber ha han he va van voy vamos iba ir
hace hacen hacer hacemos haciendo hizo pasa pasan paso pasar pasando puede pueden podria podemos poder
tiene tienen tener tenemos sirve sirven funciona funcionan usa usan usando usar usamos dice dicen decir
quiere quieren significa debe deben toca queda
cosa cosas tema algo nada todo tipo parte forma manera caso alguna alguno alguien pregunta preguntas duda dudas
cierto verdad claro acuerdo vale ok okay bien entiende entienden explico escuchan escucha oyen oye seguro serio parece
what which who whom whose how when where why is are was were be been being am do does did done doing
have has had it this that these those there here they them he she we you i me us my your our their
the an of to in on for with at by from and or but so then not yes just also too very really
can could would should will shall may might must go going goes gonna get gets got make makes
use uses used using work works happen happens happened happening mean means
thing things stuff something anything everything one ones way kind sort about like any question questions
right sure clear sense hear listening isn t s
""".split())


def lacks_a_subject(question):
    """Indica si la pregunta no nombra nada que buscar: consultarla gastaría una consulta sin respuesta posible."""
    letters = unicodedata.normalize('NFD', question.casefold())
    words = re.sub(r'[^a-z0-9]+', ' ', ''.join(letter for letter in letters if not unicodedata.combining(letter))).split()
    return all(word in EMPTY_WORDS for word in words)
