# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

import pytest
from flask import session
from werkzeug.exceptions import Forbidden, NotFound

from indico.modules.events.abstracts.models.abstracts import Abstract
from indico.modules.events.tracks.models.tracks import Track

from indico_reviewassign.access import board_tracks, can_manage_track, has_assignments
from indico_reviewassign.controllers import RHConflict, RHReview
from indico_reviewassign.logic import assign, declare_conflict
from indico_reviewassign.models.assignments import COIReason, ReviewerPoolEntry


@pytest.fixture
def setup(db, dummy_event, dummy_user, create_user):
    track = Track(event=dummy_event, title='Assessment')
    abstract = Abstract(event=dummy_event, title='On rubrics', friendly_id=1, submitter=dummy_user)
    abstract.submitted_for_tracks = abstract.reviewed_for_tracks = {track}
    reviewer = create_user(301, email='r1@example.com')
    other = create_user(302, email='r2@example.com')
    db.session.add_all([track, abstract])
    db.session.add(ReviewerPoolEntry(event=dummy_event, track=track, user=reviewer))
    db.session.flush()
    assignment = assign(abstract, track, reviewer, dummy_user)
    return track, abstract, reviewer, other, assignment


def _check(rh_cls, event, assignment, user):
    session.set_session_user(user)
    rh = rh_cls()
    rh.event = event
    rh.assignment = assignment
    rh._check_access()


@pytest.mark.usefixtures('request_context')
def test_only_the_assigned_reviewer_gets_the_review_page(dummy_event, setup):
    __, __, reviewer, other, assignment = setup
    _check(RHReview, dummy_event, assignment, reviewer)
    with pytest.raises(Forbidden):
        _check(RHReview, dummy_event, assignment, other)


@pytest.mark.usefixtures('request_context')
def test_declined_assignment_cannot_be_declined_again(dummy_event, setup):
    __, __, reviewer, __, assignment = setup
    declare_conflict(assignment, COIReason.personal_relationship)
    # The review page still opens -- it says the review was declined -- but
    # the conflict form does not.
    _check(RHReview, dummy_event, assignment, reviewer)
    with pytest.raises(NotFound):
        _check(RHConflict, dummy_event, assignment, reviewer)


def test_reviewers_cannot_run_the_board(dummy_event, setup):
    track, __, reviewer, __, __ = setup
    assert not can_manage_track(track, reviewer)
    assert board_tracks(dummy_event, reviewer) == []
    assert has_assignments(dummy_event, reviewer)


def test_conveners_run_only_their_own_track(db, dummy_event, setup, create_user):
    track, __, __, __, __ = setup
    other_track = Track(event=dummy_event, title='Materials')
    db.session.add(other_track)
    convener = create_user(303, email='c@example.com')
    dummy_event.update_principal(convener, add_permissions={'track_convener'})
    track.update_principal(convener, add_permissions={'convene'})
    db.session.flush()
    assert board_tracks(dummy_event, convener) == [track]
