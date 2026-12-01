# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

from indico_reviewassign import contract


def test_signal_names_are_the_shared_ones():
    # Every abstract-review plugin carries a copy of `contract.py`. These
    # names are what makes the copies talk to each other.
    assert contract.ASSIGNED_REVIEWERS == 'abstractreview.assigned-reviewers'
    assert contract.REVIEWER_NUMBER == 'abstractreview.reviewer-number'
    assert contract.BLIND_MODE == 'abstractreview.blind-mode'
    assert contract.RECOMMENDATIONS == 'abstractreview.recommendations'
    assert contract.DISCUSSION_URL == 'abstractreview.discussion-url'
    assert contract.OUTCOME_LABEL == 'abstractreview.outcome-label'
    assert contract.WAITLIST_RANK == 'abstractreview.waitlist-rank'
    assert contract.REVISION_SUBMITTED == 'abstractreview.revision-submitted'
    assert contract.REVIEW_STATUS == 'abstractreview.review-status'
    assert contract.REMIND_REVIEWERS == 'abstractreview.remind-reviewers'


def test_first_value_skips_none_and_defaults():
    sig = contract.signal('abstractreview.test-only')

    def _none(sender, **kwargs):
        return None

    def _answer(sender, **kwargs):
        return 42

    assert contract.first_value(sig, 'x', default='d') == 'd'
    sig.connect(_none)
    sig.connect(_answer)
    try:
        assert contract.first_value(sig, 'x') == 42
    finally:
        sig.disconnect(_none)
        sig.disconnect(_answer)
