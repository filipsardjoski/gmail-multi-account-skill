.PHONY: help skills install install-copy auth verify check clean

help:
	@echo "make skills        regenerate skills/ from accounts.yml"
	@echo "make install       symlink skills into ~/.claude/skills, install gws-draft"
	@echo "make install-copy  same, but copy instead of symlink"
	@echo "make auth          authorise each account, one at a time"
	@echo "make verify        confirm each config dir holds the right mailbox"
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

# Lints, confirms accounts.yml still renders, and guards against publishing
# anything account-specific. skills/ and accounts.yml are gitignored, so the
# old "diff skills/ and commit it" check no longer applies.
check:
	@for f in scripts/*.sh bin/gws-draft; do bash -n "$$f" || exit 1; done
	@echo "shell syntax ok"
	@python3 scripts/gen-skills.py > /dev/null && echo "accounts.yml renders ok"
	@git ls-files --error-unmatch accounts.yml >/dev/null 2>&1 \
		&& { echo "FAIL: accounts.yml is tracked by git, it holds real addresses"; exit 1; } \
		|| true
	@test -z "$$(git ls-files skills/)" \
		|| { echo "FAIL: skills/ is tracked by git, it is generated from real addresses"; exit 1; }
	@echo "no account data staged for publication"

clean:
	@rm -rf skills
	@echo "removed skills/, run 'make skills' to rebuild"
