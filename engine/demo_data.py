from engine.question_bank import Question, DareQuestion, QuestionBank
STUDENTS = ('Alex','Jordan','Sam','Taylor','Morgan','Casey','Riley','Jamie')
TRUTH = tuple(Question(f'T{i+1:02}', 'Truth', p) for i,p in enumerate([
    'What skill would you like to learn before graduation?',
    'What college or career option would you like to explore?',
    'What school activity would you recommend to a new student?',
    'What study habit has helped you most?',
    'What makes a group project successful?']))
DARE = (
    DareQuestion('D01','Dare',r'Find the inverse of $f(x)=2x+3$.', correct_answer=r'$f^{-1}(x)=(x-3)/2$', worked_solution=r'Swap $x$ and $y$: $x=2y+3$. Solve for $y$.'),
    DareQuestion('D02','Dare',r'Find the zeros of $f(x)=x^2-9$.',('3 only','−3 only','−3 and 3','0'), question_type='MCQ', correct_answer='C', worked_solution=r'$(x-3)(x+3)=0$.'),
    DareQuestion('D03','Dare',r'Solve $\log_2(x)=5$.', correct_answer='32', worked_solution=r'$x=2^5=32$.'),
    DareQuestion('D04','Dare',r'Find the horizontal asymptote of $f(x)=\frac{2x+1}{x-3}$.', correct_answer='$y=2$', worked_solution='Equal degrees: divide leading coefficients.'),
    DareQuestion('D05','Dare',r'Find $g(f(2))$ if $f(x)=x+1$ and $g(x)=x^2$.', correct_answer='9', worked_solution=r'$f(2)=3$, so $g(3)=9$.'),
    DareQuestion('D06','Dare',r'Find the average rate of change of $f(x)=x^2$ from $x=1$ to $x=4$.', correct_answer='5', worked_solution=r'$(16-1)/(4-1)=5$.'))
DEMO_DARE_BANK = QuestionBank('DEMO','Demo Dare Bank','AP Precalculus',DARE)
