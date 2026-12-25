"""Prepare a release: bump __version__ and write the release notes for System Managers.

Reads the pull requests merged into the current branch since the previous release tag. Any `feat` title makes a
minor release, anything else a patch release. The "Release notes" sections of their descriptions go into
`<app>/change_log/v<major>/v<major>_<minor>_<patch>.md`, which frappe shows System Managers after an update.

Usage: release_notes.py <app> <previous tag> <pull request body file>
Prints the new version. Needs `gh`, authenticated through GH_TOKEN.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

PR_MERGE_PATTERN = re.compile(r"^Merge pull request #(\d+) ")
SQUASH_PATTERN = re.compile(r" \(#(\d+)\)$")
TITLE_PATTERN = re.compile(r"^(\w+)(\([^)]*\))?!?:")
NOTES_HEADING_PATTERN = re.compile(r"^#{2,3}\s*release notes\s*$", re.IGNORECASE)
VERSION_PATTERN = re.compile(r'^__version__ = "(\d+)\.(\d+)\.(\d+)"$', re.MULTILINE)

SECTIONS = {
	"feat": "New",
	"fix": "Fixes",
}
OTHER_SECTION = "Improvements"
SECTION_ORDER = ["New", "Improvements", "Fixes"]


def main():
	app, previous_tag, pr_body_path = sys.argv[1:4]

	changes = get_changes(previous_tag)
	if not changes:
		sys.exit(f"No changes since {previous_tag}")

	version_file = Path(app, "__init__.py")
	version, bump = bump_version(version_file, changes)
	notes_file = write_notes(app, version, changes)

	Path(pr_body_path).write_text(get_pr_body(app, version, bump, changes, notes_file))
	print(version)


def get_changes(previous_tag):
	"""Pull requests (or direct commits) on the first-parent history since the previous tag, oldest first"""
	log = git("log", "--first-parent", "--reverse", "--format=%s", f"{previous_tag}..HEAD")

	changes = []
	for subject in log.splitlines():
		pr_number = get_pr_number(subject)
		if pr_number:
			pr = get_pr(pr_number)
			title, notes = pr["title"], get_release_notes(pr["body"] or "")
		else:
			title, notes = subject, None

		if is_release(title):
			continue

		changes.append({"number": pr_number, "title": title, "type": get_type(title), "notes": notes})

	return changes


def get_pr_number(subject):
	match = PR_MERGE_PATTERN.match(subject) or SQUASH_PATTERN.search(subject)
	return int(match[1]) if match else None


def get_pr(number):
	output = subprocess.check_output(["gh", "pr", "view", str(number), "--json", "title,body"], text=True)
	return json.loads(output)


def get_release_notes(body):
	"""Text under the "Release notes" heading, without HTML comments. None when empty or "None"."""
	body = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)

	lines = None
	for line in body.splitlines():
		if NOTES_HEADING_PATTERN.match(line.strip()):
			lines = []
		elif lines is not None:
			if line.startswith("#"):
				break
			lines.append(line)

	text = "\n".join(lines or []).strip()
	if not text or text.rstrip(".").lower() == "none":
		return None

	return text


def is_release(title):
	return title.startswith("chore(release):")


def get_type(title):
	match = TITLE_PATTERN.match(title)
	return match[1].lower() if match else None


def bump_version(version_file, changes):
	content = version_file.read_text()
	match = VERSION_PATTERN.search(content)
	if not match:
		sys.exit(f"No plain MAJOR.MINOR.PATCH __version__ in {version_file}")

	major, minor, patch = (int(part) for part in match.groups())
	if any(change["type"] == "feat" for change in changes):
		bump = "minor: includes a `feat` pull request"
		minor, patch = minor + 1, 0
	else:
		bump = "patch: no `feat` pull request"
		patch += 1

	version = f"{major}.{minor}.{patch}"
	version_file.write_text(VERSION_PATTERN.sub(f'__version__ = "{version}"', content, count=1))
	return version, bump


def write_notes(app, version, changes):
	"""Write the notes file frappe's change log dialog reads. None when no change has notes."""
	sections = {}
	for change in changes:
		if change["notes"]:
			section = SECTIONS.get(change["type"], OTHER_SECTION)
			sections.setdefault(section, []).extend(get_bullets(change["notes"]))

	if not sections:
		return None

	lines = [f"#### {version}"]
	for section in SECTION_ORDER:
		if section in sections:
			lines += ["", f"**{section}**", ""]
			lines += [f"- {bullet}" for bullet in sections[section]]

	major = version.split(".")[0]
	notes_file = Path(app, "change_log", f"v{major}", f"v{version.replace('.', '_')}.md")
	notes_file.parent.mkdir(parents=True, exist_ok=True)
	notes_file.write_text("\n".join(lines) + "\n")
	return notes_file


def get_bullets(notes):
	"""A list in the notes keeps its items; plain text becomes one item. Wrapped lines are joined, since GitHub
	shows every line break of a release's text."""
	bullets = []
	for line in notes.splitlines():
		line = line.strip()
		if not line:
			continue

		item = re.match(r"^[-*]\s+(.*)", line)
		if item or not bullets:
			bullets.append(item[1] if item else line)
		else:
			bullets[-1] += " " + line

	return bullets


def get_pr_body(app, version, bump, changes, notes_file):
	lines = [f"Bumps `{app}` to `{version}` ({bump}). Merging this pull request publishes the GitHub release."]

	if notes_file:
		lines += ["", f"System Managers see `{notes_file}` once their site is updated. Edit it here before merging."]
	else:
		lines += ["", "No pull request has release notes, so System Managers see nothing for this release."]

	with_notes = [change for change in changes if change["notes"]]
	without_notes = [change for change in changes if not change["notes"]]
	for heading, group in (("With release notes", with_notes), ("Without release notes", without_notes)):
		if group:
			lines += ["", f"### {heading}", ""]
			lines += [f"- {get_reference(change)}" for change in group]

	return "\n".join(lines) + "\n"


def get_reference(change):
	return f"#{change['number']} {change['title']}" if change["number"] else f"{change['title']} (direct commit)"


def git(*args):
	return subprocess.check_output(["git", *args], text=True)


if __name__ == "__main__":
	main()
