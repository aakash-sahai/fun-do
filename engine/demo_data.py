from engine.randomizer import Question
STUDENTS = ('Alex','Jordan','Sam','Taylor','Morgan','Casey','Riley','Jamie')
TRUTH = tuple(Question(f'T{i+1:02}', 'Truth', p) for i,p in enumerate([
    'What skill would you like to learn before graduation?',
    'What college or career option would you like to explore?',
    'What school activity would you recommend to a new student?',
    'What study habit has helped you most?',
    'What makes a group project successful?']))
DARE = (Question('D01','Dare',r'Find the inverse of $f(x)=2x+3$.'),
        Question('D02','Dare',r'Find the zeros of $f(x)=x^2-9$.',('3 only','−3 only','−3 and 3','0')),
        Question('D03','Dare',r'Solve $\log_2(x)=5$.'),
        Question('D04','Dare',r'Find the horizontal asymptote of $f(x)=\frac{2x+1}{x-3}$.'),
        Question('D05','Dare',r'Find $g(f(2))$ if $f(x)=x+1$ and $g(x)=x^2$.'),
        Question('D06','Dare',r'Find the average rate of change of $f(x)=x^2$ from $x=1$ to $x=4$.'))
