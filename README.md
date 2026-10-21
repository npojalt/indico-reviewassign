# Review Assignment plugin for Indico

Assign individual abstracts to individual reviewers, instead of making every
reviewer responsible for a whole track.

- **Assignment board, one per track.** Conveners and organisers keep a pool
  of reviewers for the track, each shown with how many abstracts they have
  been assigned and how many they have completed. Tick abstracts and assign
  them to one reviewer, or remove an assignment.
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
- **Reviewer queue.** Reviewers get an email listing what they were given,
  and a "My review queue" page showing only their own assignments. Once an
  abstract is decided or withdrawn, reviewing it closes: an unfinished
  assignment moves to "Closed before you reviewed".
- **Blind review.** Per event: double-blind (the default; reviewers see no
  author names, affiliations, emails or biographies), single-blind, or open.
  Authors never see reviewer names in any mode. Reviewers see the other
  reviews of an abstract, labelled Reviewer 1, 2, ..., only after
  submitting their own.
- **Rubric and recommendation.** The review page asks the event's review
  questions. When the feature is switched on in an event that has none yet,
  two questions are added: *Topic relevance & fit* and *Clarity & readiness*.
  Reviewers then recommend one of: Accept, Waitlist / Reserve, Request
  revisions or Reject.

## How it fits with Indico

- **Reviewers.** Reviewers in this plugin are *not* Indico track reviewers.
  They need no reviewing rights and never open Indico's abstract pages. That
  is what makes per-abstract assignment and double-blind review possible
  without changing Indico itself.
- **Reviews.** A submitted review is a normal Indico abstract review, so
  conveners and judges see it, and its scores, in Indico's judgment screens.
- **Recommendations.** Indico's review only knows accept and reject.
  *Waitlist* and *Request revisions* are stored there as "accept", with the
  real recommendation named at the top of the review comment and kept in
  full by the plugin.
- **Decisions.** Final decisions stay in Indico's own judgment step.

It works alone, and cooperates with the Abstract Outcomes and Abstract
Waiting List plugins when they are installed. They share information
through named signals (see `contract.py`), never by importing each other.

## Use

1. Install, enable `reviewassign` in `PLUGINS`, and run
   `indico db --plugin reviewassign upgrade`.
2. In a conference, switch on **Review assignment** under *Features*. It
   requires Call for Abstracts.
3. Set the blind mode and the defaults under *Workflows > Review assignment*.
4. Open the assignment board from the event's menu entry, add reviewers to
   each track's pool, and assign.

## Development

    pytest tests   # with INDICO_TEST_DATABASE_URI set

## Licence

MIT -- see `LICENSE`.
