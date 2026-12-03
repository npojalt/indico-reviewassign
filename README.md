# Review Assignment plugin for Indico

Assign individual abstracts to individual reviewers, instead of making every
reviewer responsible for a whole track.

- **Assignment board, one per track.** Conveners and organisers keep a pool
  of reviewers for the track, each shown with how many abstracts they have
  been assigned and how many they have completed. The counts cover every
  review written, plus the reviews still owed on abstracts that are still
  open: an unwritten review of a withdrawn or decided abstract is no work.
  Tick abstracts and assign them to one reviewer, or remove an assignment.
  Each review still owed has a reminder button, which shows when its reviewer
  was last emailed.
- **Auto-assign.** Set how many reviews each abstract needs and, optionally,
  a maximum per reviewer. Auto-assign goes through the abstracts in number
  order and always picks the eligible reviewer with the lowest workload.
  Ties go to the fewest assignments in the track, then the lowest user id.
  You see the plan before anything is assigned. Abstracts that can't be
  filled are reported, never forced, and running it again only fills gaps.
- **Conflicts of interest.**
  - Nobody can be assigned an abstract they submitted or appear on as an
    author, co-author or speaker. That includes people added by email only,
    matched against all of a user's addresses.
  - Reviewers can decline an assignment with "Declare conflict of interest",
    giving a reason (same institution, recent collaborator, personal
    relationship, other). The conveners are emailed that a replacement is
    needed. The reason appears only on the assignment board, never in an
    email, to authors or to other reviewers.
- **Identifying information.** In double-blind, a reviewer can report that
  an abstract gives its authors away: where (title, content, attachment, a
  custom field) and what. Before reviewing, they can also step aside, and the
  conveners are asked for a replacement. They can't be given that abstract
  again. The conveners are emailed, and the board shows the report and tags
  the abstract *Blind compromised*. From there a convener can **exclude a
  review from judging**. Indico has no way to set a review aside, so this
  deletes Indico's copy of it. The plugin keeps the full review, the reason,
  and who excluded it.
- **Reviewer queue.** Reviewers get an email listing what they were given,
  and a "My review queue" page showing only their own assignments. Once an
  abstract is decided or withdrawn, reviewing it closes: an unfinished
  assignment moves to "Closed before you reviewed". Reviews reopened for an
  update appear first, under "Please look again".
- **Blind review.** Per event: double-blind (the default; reviewers see no
  author names, affiliations, emails or biographies), single-blind, or open.
  Authors never see reviewer names in any mode. Reviewers see the other
  reviews of an abstract, labelled Reviewer 1, 2, ..., only after
  submitting their own.
- **Custom fields, field by field.** Organisers choose, for each of the
  abstract's custom fields, whether reviewers see it: always, except in
  double-blind (the default), or never. So a field such as "Institution"
  stays hidden in double-blind unless someone decides otherwise.
- **Editable reviewer emails.** On the settings page, organisers can rewrite
  the email sent when abstracts are assigned and the reminder of an
  outstanding review -- to add a deadline, notes on the rating scales or
  anything else. Each starts from the built-in text and lists its
  placeholders, such as `{first_name}`, `{abstract_list}` or `{review_url}`,
  which are filled in per reviewer; the link placeholder is required. Left
  as it is, the built-in text goes to each reviewer in their own language;
  once changed, everyone gets the event's text. Emptying the body restores
  the built-in one.
- **Locked reviews.** Once submitted, a review is locked (a setting, on by
  default). A convener can **ask for an update**, with a note, which reopens
  it and emails the reviewer.
- **Revisions make reviews stale.** When the authors revise an abstract
  (through Abstract Outcomes), every review written before is marked
  *pre-revision*, reopened, and its reviewer asked to look again. Until they
  save it, it doesn't count as completed and is left out of the score the
  waiting list ranks by, unless "Count pre-revision scores" is on.
- **Rubric and recommendation.** The review page asks the event's review
  questions. When the feature is switched on in an event that has none yet,
  two questions are added: *Topic relevance & fit* and *Clarity & readiness*.
  Reviewers then recommend one of: Accept, Waitlist / Reserve, Request
  revisions or Reject, and may propose a contribution type (e.g. Poster).

## How it fits with Indico

- **Reviewers.** Reviewers in this plugin are *not* Indico track reviewers.
  They need no reviewing rights and never open Indico's abstract pages. That
  is what makes per-abstract assignment and double-blind review possible
  without changing Indico itself.
- **Reviews.** A submitted review is a normal Indico abstract review, so
  conveners and judges see it, and its scores, in Indico's judgment screens.
- **Recommendations.** Indico's review only knows accept and reject.
  *Waitlist* and *Request revisions* are stored there as "accept". The real
  recommendation is kept in Indico twice: in two yes/no review questions the
  plugin adds and fills in ("Reviewer recommends: waitlist / reserve" and
  "... revisions before acceptance"; not scored), and at the top of the
  review comment. (Abstract Outcomes leaves that line out when it quotes a
  comment to the authors.) So it survives in Indico without the plugin. The proposed
  contribution type is Indico's own review field.
- **Decisions.** Final decisions stay in Indico's own judgment step.

It works alone, and cooperates with the Abstract Outcomes and Abstract
Waiting List plugins when they are installed. They share information
through named signals (see `contract.py`), never by importing each other.

## Use

1. Install the wheel from the latest
   [release](../../releases) into the site's virtualenv (the release notes
   give the exact command), enable `reviewassign` in `PLUGINS`, run
   `indico db --plugin reviewassign upgrade`, and restart Indico.
2. In a conference, switch on **Review assignment** under *Features*. It
   requires Call for Abstracts.
3. Set the blind mode and the defaults under *Workflows > Review assignment*.
   Event managers and anyone with the abstracts management permission can
   edit them, including the two reviewer emails; the page links to each
   track's board.
4. Open the assignment board from the event's menu entry, add reviewers to
   each track's pool, and assign.

## Languages

English and Japanese. Each email goes out in its recipient's language (their
Indico setting, else the server default), not the language of whoever
triggered it.

## Development

    pytest tests   # with INDICO_TEST_DATABASE_URI set

After changing user-facing strings, from an Indico checkout:

    indico i18n extract plugin --python <repo>
    indico i18n update plugin --python <repo>

then translate the new entries in
`indico_reviewassign/translations/ja_JP/LC_MESSAGES/messages.po`. Releases compile
the catalogues into the wheel (`.github/workflows/release.yml`); tag
`v<version>` to publish one.

## Licence

MIT -- see `LICENSE`.
