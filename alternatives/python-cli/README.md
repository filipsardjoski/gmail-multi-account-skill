# Standalone Python CLI

A no-gws fallback. Same isolation model, one token file per account, but
implemented directly against `google-api-python-client` so it has no dependency
on a project that warns of breaking changes before v1.0.

Use this if a gws upgrade breaks the main path, or on a machine where installing
the gws binary is inconvenient.

```bash
mkdir -p ~/.gmail-skills/tokens
cp gmail.py requirements.txt ~/.gmail-skills/
cp <oauth-client>.json ~/.gmail-skills/credentials.json
chmod 600 ~/.gmail-skills/credentials.json

python3 -m venv ~/.gmail-skills/.venv
~/.gmail-skills/.venv/bin/pip install -r ~/.gmail-skills/requirements.txt

~/.gmail-skills/.venv/bin/python ~/.gmail-skills/gmail.py --account personal auth
```

Differences from the gws path:

- Defaults to `gmail.modify` only. Sending needs `--allow-send` at auth time and
  `--confirm` at call time.
- No delete of any kind. Archive and trash-via-label only.
- Bodies arrive decoded as plain text rather than needing a base64 pipeline.
- Gmail only. No Calendar, Drive, Sheets.

To use it, point the skills at this instead of gws by editing
`templates/skill.md.tmpl` and running `make skills`.
