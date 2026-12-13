"""Immutable, UI-independent Dare question bank domain model."""
from dataclasses import dataclass
from pathlib import PurePosixPath
from decimal import Decimal, InvalidOperation
from fractions import Fraction


def required(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{name} must be nonempty text')


def asset_path(value, folder, extensions):
    if value is None:
        return
    required(value, 'asset path')
    p = PurePosixPath(value)
    if (len(p.parts) < 2 or p.parts[0] != folder or p.as_posix() != value
            or any(part in ('.', '..') for part in p.parts)
            or any(c in value for c in '\\:%?#\x00')
            or p.suffix.lower() not in extensions):
        raise ValueError(f'Invalid {folder} asset path: {value}')


def duration_seconds(value):
    if value is None:
        return None
    if isinstance(value, Fraction):
        seconds=value*60
        if seconds<=0 or seconds.denominator!=1:
            raise ValueError('Duration must be positive whole seconds')
        return seconds.numerator
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError('Duration must be numeric minutes')
    try:
        seconds = Decimal(str(value)) * 60
        if not seconds.is_finite() or seconds <= 0 or seconds != seconds.to_integral_value():
            raise ValueError('Duration must be positive whole seconds')
        return int(seconds)
    except InvalidOperation as exc:
        raise ValueError('Invalid duration') from exc


def minutes_from_seconds(seconds):
    """Retain exact seconds even for nonterminating decimal minutes."""
    if seconds is None:
        return None
    value=Decimal(seconds)/60
    try:
        if duration_seconds(value)==seconds:
            return value
    except ValueError:
        pass
    return Fraction(seconds,60)


@dataclass(frozen=True)
class Question:
    code: str
    mode: str
    prompt: str
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class DareQuestion(Question):
    question_type: str = 'FRQ'
    topic: str = ''
    correct_answer: str = ''
    worked_solution: str = ''
    prompt_image: str | None = None
    solution_image: str | None = None
    exemplar_file: str | None = None
    time_minutes: float | None = None

    def __post_init__(self):
        for name in ('code', 'prompt', 'correct_answer'):
            required(getattr(self, name), name)
        if self.mode != 'Dare' or self.question_type not in ('MCQ', 'FRQ'):
            raise ValueError('Expected Dare MCQ or FRQ')
        if not isinstance(self.options, tuple):
            raise ValueError('Options must be an immutable tuple')
        if self.question_type == 'MCQ':
            if len(self.options) != 4 or self.correct_answer not in ('A','B','C','D'):
                raise ValueError('MCQ requires four options and answer A–D')
            for option in self.options:
                required(option, 'option')
            if len({o.strip() for o in self.options}) != 4:
                raise ValueError('MCQ options must be distinct')
        elif self.options:
            raise ValueError('FRQ cannot have options')
        for name in ('topic', 'worked_solution'):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f'{name} must be text')
        for value in (self.prompt_image, self.solution_image):
            asset_path(value, 'images', {'.png', '.jpg', '.jpeg', '.webp'})
        asset_path(self.exemplar_file, 'exemplars', {'.md'})
        duration_seconds(self.time_minutes)

    @property
    def question_id(self):
        return self.code

    @property
    def exemplar_source(self):
        return self.exemplar_file or self.worked_solution or None


@dataclass(frozen=True)
class QuestionBank:
    bank_id: str
    bank_name: str
    subject: str
    questions: tuple[DareQuestion, ...]
    description: str = ''
    format_version: str = '1.0'
    default_time_minutes: float | None = None

    def __post_init__(self):
        for name in ('bank_id', 'bank_name', 'subject'):
            required(getattr(self, name), name)
        if self.format_version != '1.0' or not isinstance(self.description, str):
            raise ValueError('Invalid bank metadata')
        if not isinstance(self.questions, tuple) or not self.questions or not all(isinstance(q, DareQuestion) for q in self.questions):
            raise ValueError('Bank requires a nonempty tuple of Dare questions')
        if len({q.code for q in self.questions}) != len(self.questions):
            raise ValueError('Duplicate question ID')
        duration_seconds(self.default_time_minutes)

@dataclass(frozen=True)
class TruthQuestion(Question):
    topic: str = ''
    prompt_image: str | None = None

    def __post_init__(self):
        required(self.code,'code')
        required(self.prompt,'prompt')
        if self.mode!='Truth' or self.options or not isinstance(self.topic,str):
            raise ValueError('Expected verbal Truth question')
        asset_path(self.prompt_image,'images',{'.png','.jpg','.jpeg','.webp'})

@dataclass(frozen=True)
class TruthBank:
    bank_id: str
    bank_name: str
    questions: tuple[TruthQuestion,...]
    description: str = ''
    format_version: str = '1.0'
    subject: str = 'School life'
    default_time_minutes: None = None

    def __post_init__(self):
        for name in ('bank_id','bank_name','subject'):
            required(getattr(self,name),name)
        if self.format_version!='1.0' or not isinstance(self.description,str) or self.default_time_minutes is not None:
            raise ValueError('Invalid Truth bank metadata')
        if not isinstance(self.questions,tuple) or not self.questions or not all(isinstance(q,TruthQuestion) for q in self.questions):
            raise ValueError('Expected nonempty Truth questions')
        if len({q.code for q in self.questions})!=len(self.questions):
            raise ValueError('Duplicate question ID')
