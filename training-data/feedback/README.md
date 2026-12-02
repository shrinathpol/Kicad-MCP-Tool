# Verified training feedback

The trainer automatically reads Markdown, text, JSON, and KiCad report files
from this directory. Add one concise record for each confirmed mistake so
future runs can learn the failure, its cause, and the verified correction.

Use this structure:

```text
Design/task:
Incorrect result or observed failure:
Root cause:
Corrected rule or design:
Evidence (datasheet, KiCad rule, or standard edition/clause):
Regression check and result:
```

Only add reviewed, reproducible corrections. A raw incorrect answer without its
root cause and validated fix can teach the wrong behavior. Redact credentials,
private project data, and copyrighted standards text. Feedback affects future
training runs; it does not change an adapter that has already been trained.
