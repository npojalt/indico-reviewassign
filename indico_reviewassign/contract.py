# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

"""The signals the three abstract-review plugins use to cooperate.

Review Assignment, Abstract Outcomes and Abstract Waiting List each work on
their own. When more than one is active in an event they share a little
information, and they do it through these named signals in blinker's global
namespace rather than by importing each other: a plugin that is not
installed simply has no receivers, and every lookup falls back to its
default. Each plugin carries an identical copy of this module, and a test in
each repo pins the names, because a rename in one copy would fail silently.
"""

from blinker import signal


#: sender: abstract -- returns the set of users with an active or completed
#: assignment to review it (Review Assignment).
ASSIGNED_REVIEWERS = 'abstractreview.assigned-reviewers'
#: sender: abstract, user=... -- returns the user's stable "Reviewer n" number on it (Review Assignment).
REVIEWER_NUMBER = 'abstractreview.reviewer-number'
#: sender: event -- returns 'none', 'single' or 'double' (Review Assignment).
BLIND_MODE = 'abstractreview.blind-mode'
#: sender: abstract -- returns {recommendation title: count} (Review Assignment).
RECOMMENDATIONS = 'abstractreview.recommendations'
#: sender: abstract -- returns the URL of its discussion page (Abstract Outcomes).
DISCUSSION_URL = 'abstractreview.discussion-url'
#: sender: abstract -- returns the label of its current outcome status (Abstract Outcomes).
OUTCOME_LABEL = 'abstractreview.outcome-label'
#: sender: abstract -- returns (track title, rank) if it is waitlisted (Abstract Waiting List).
WAITLIST_RANK = 'abstractreview.waitlist-rank'
#: sender: abstract, user=... -- the authors submitted a revision; reviews written before it go stale
#: (sent by Abstract Outcomes, received by Review Assignment, which returns how many reviewers it asked to
#: look again).
REVISION_SUBMITTED = 'abstractreview.revision-submitted'
#: sender: abstract -- returns a dict about its reviews: ``score`` (mean of the reviews that count, or None),
#: ``pre_revision`` (submitted reviews not counted because they predate a revision), ``done`` and ``target``
#: (current reviews in, and wanted), ``outstanding`` (reviewers still to review), and ``ready`` (every wanted
#: review is in and current) (Review Assignment).
REVIEW_STATUS = 'abstractreview.review-status'
#: sender: abstract, user=... -- email every reviewer who still owes a review on it; returns how many
#: (Review Assignment).
REMIND_REVIEWERS = 'abstractreview.remind-reviewers'

assigned_reviewers = signal(ASSIGNED_REVIEWERS)
reviewer_number = signal(REVIEWER_NUMBER)
blind_mode = signal(BLIND_MODE)
recommendations = signal(RECOMMENDATIONS)
discussion_url = signal(DISCUSSION_URL)
outcome_label = signal(OUTCOME_LABEL)
waitlist_rank = signal(WAITLIST_RANK)
revision_submitted = signal(REVISION_SUBMITTED)
review_status = signal(REVIEW_STATUS)
remind_reviewers = signal(REMIND_REVIEWERS)


def first_value(sig, sender, default=None, **kwargs):
    """Return the first non-None answer any receiver gives, else `default`."""
    for _receiver, value in sig.send(sender, **kwargs):
        if value is not None:
            return value
    return default
