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

assigned_reviewers = signal(ASSIGNED_REVIEWERS)
reviewer_number = signal(REVIEWER_NUMBER)
blind_mode = signal(BLIND_MODE)
recommendations = signal(RECOMMENDATIONS)
discussion_url = signal(DISCUSSION_URL)
outcome_label = signal(OUTCOME_LABEL)
waitlist_rank = signal(WAITLIST_RANK)


def first_value(sig, sender, default=None, **kwargs):
    """Return the first non-None answer any receiver gives, else `default`."""
    for _receiver, value in sig.send(sender, **kwargs):
        if value is not None:
            return value
    return default
