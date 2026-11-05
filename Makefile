.PHONY: help skills install install-copy auth verify desktop check-mcp check clean

help:
	@echo "make skills        regenerate skills/ from accounts.yml"
	@echo "make install       symlink skills into ~/.claude/skills, install gws-draft"
	@echo "make install-copy  same, but copy instead of symlink"
	@echo "make auth          authorise each account, one at a time"
	@echo "make verify        confirm each config dir holds the right mailbox"
	@echo "make desktop       register one MCP server per account with Claude Desktop"
	@echo "make check-mcp     drive each MCP server the way Claude Desktop will"
	@echo "make check         lint scripts and confirm skills/ is up to date"
	@echo "make clean         remove generated skills/"
	@echo ""
	@echo "First run:  cp accounts.example.yml accounts.yml && $$EDITOR accounts.yml"
	@echo "            make skills && make install && make auth && make verify"

skills:
	@python3 scripts/gen-skills.py

install: skills
	@bash scripts/install.sh

install-copy: skills
	@bash scripts/install.sh --copy

auth:
	@bash scripts/auth.sh

verify:
	@bash scripts/verify.sh

# Claude Desktop has no skills directory, so the accounts reach it as MCP
# servers instead: one process per account, each pinned to its own config dir.
# Merges into claude_desktop_config.json, backing it up first, and leaves any
# other server in that file alone.
desktop:
	@python3 scripts/gen-desktop.py

check-mcp:
	@python3 scripts/check-mcp.py

# Lints, confirms accounts.yml still renders, and guards against publishing
# anything account-specific. skills/ and accounts.yml are gitignored, so the
# old "diff skills/ and commit it" check no longer applies.
#
# Two different leaks, so two different checks. The git ls-files tests below
# catch the generated files being committed. check-leaks.py catches the one that
# actually happened: a real address written into a comment, a docstring or a
# README while explaining how the thing works, in a file nobody ever thought of
# as holding account data.
check:
	@for f in scripts/*.sh bin/gws-draft; do bash -n "$$f" || exit 1; done
	@echo "shell syntax ok"
	@for f in scripts/*.py bin/gmail-mcp bin/mailparts.py; do python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$$f" || exit 1; done
	@echo "python syntax ok"
	@python3 scripts/gen-skills.py > /dev/null && echo "accounts.yml renders ok"
	@python3 -c "import importlib.util as u,sys; s=u.spec_from_file_location('g','scripts/gen-skills.py'); m=u.module_from_spec(s); s.loader.exec_module(m); a=m.parse_manifest(open('accounts.example.yml').read()); assert not m.validate(a), m.validate(a); t=open('templates/skill.md.tmpl').read(); c=open('templates/calendar.md.tmpl').read(); r=[m.render(t,x,c) for x in a]; assert any('Calendar (read-only)' in x for x in r) and not all('Calendar (read-only)' in x for x in r)" \
		&& echo "accounts.example.yml renders ok, calendar on and off"
	@git ls-files --error-unmatch accounts.yml >/dev/null 2>&1 \
		&& { echo "FAIL: accounts.yml is tracked by git, it holds real addresses"; exit 1; } \
		|| true
	@test -z "$$(git ls-files skills/)" \
		|| { echo "FAIL: skills/ is tracked by git, it is generated from real addresses"; exit 1; }
	@python3 scripts/check-leaks.py
	@echo "no account data staged for publication"

clean:
	@rm -rf skills
	@echo "removed skills/, run 'make skills' to rebuild"
