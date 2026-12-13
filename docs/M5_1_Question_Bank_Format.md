# Dare question bank format 1.0

ZIP root: QuestionBank.xlsx; optional images/ and exemplars/ directories.
Metadata sheet: Field, Value columns; Bank ID, Bank Name, Subject, Description,
Format Version (text 1.0), Default Time (minutes). Description and default optional.
Questions sheet: use exact headers in the supplied template. IDs unique within bank.
MCQ requires four distinct nonblank options and correct_answer A–D; FRQ requires
no options and a nonblank expected answer. Optional text fields may be blank.
Use literal LaTeX with $...$ or $$...$$. External Markdown exemplar takes
precedence over inline worked_solution. Markdown image links are relative to the
Markdown file; workbook asset paths are relative to ZIP root. Images must be PNG,
JPEG or WebP; exemplar files must be .md. Durations must be positive numeric
minutes representing whole seconds (e.g. 1.5 = 90 seconds).

M5.1 validates domain objects and lexical asset references only. M5.2 must validate
archive entries, resolved asset existence, traversal, symlinks, size limits and
workbook contents before loading. M5.3 must sanitize Markdown and restrict image
resolution to the bank root; never send private answer content to the game client.
M5.4 implements timer precedence. Current gameplay and demo timing are unchanged.

Template: data/dare_qb/QuestionBank_Template.xlsx. Copy and rename to
QuestionBank.xlsx before packaging. Sample: data/dare_qb/APPC_Sample_QB.zip.
