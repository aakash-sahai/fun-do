# M5.2 import
Validate: `python -m engine.question_bank_loader data/dare_qb/APPC_Sample_QB.zip`
Launch: `python app.py --dare-bank data/dare_qb/APPC_Sample_QB.zip`
Without the flag the demo bank is unchanged. Invalid imports terminate startup; no partial bank is installed.
Assets remain immutable bytes in memory, not extracted. Limits: 512 entries, 64 MiB expanded per archive, 16 MiB per entry, 5000 worksheet rows. Nested XLSX archive is checked too. Formula cells are rejected. Markdown supports simple relative inline image links; rendering and sanitization are deferred to M5.3. Image existence and extension are checked, not pixel decoding. Timer metadata is retained but not applied until M5.4.
The sample fixture is tracked under tests/fixtures because runtime data is ignored by Git. To retain authoring assets in Git, explicitly force-add the two supplied sample/template files if desired; never force-add student data.
