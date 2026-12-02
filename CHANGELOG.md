# Changelog

## 0.1.1 (2026-12-02)

- The "Review assignment" entry in event management now opens the plugin's
  settings page. It opened the reviewers' board instead, which left the
  settings unreachable from the menu.
- Organisers with only the abstracts management permission can now open
  the settings page. Before, the menu entry was shown to them but
  the page refused them.

## 0.1.0 (2026-12-01)

- First version. See README.md for what it does.
- Reviewers can report identifying information in a double-blind abstract,
  and step aside before reviewing. Conveners can exclude a submitted review
  from judging; the plugin keeps a full copy of it.
- Organisers choose, per custom field, whether reviewers see it (always,
  except in double-blind, or never).
- Submitted reviews are locked by default; conveners can ask for an update.
- A revision through Abstract Outcomes marks earlier reviews pre-revision and
  reopens them. Pre-revision scores are left out of the waiting list's score
  unless "Count pre-revision scores" is on.
- The recommendation is also stored in two yes/no Indico review questions,
  and reviewers may propose a contribution type.
- Reminder button per owed review on the assignment board.
- Fix: workload counted unwritten reviews on withdrawn or decided abstracts.
- Japanese translation. Emails are sent in each recipient's language.
- Release workflow: tagging `v<version>` publishes the wheel, with compiled
  translations, on the GitHub release.
