# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

import pytest

from indico.modules.events.abstracts.models.abstracts import Abstract, AbstractState
from indico.modules.events.abstracts.models.review_questions import AbstractReviewQuestion
from indico.modules.events.abstracts.models.reviews import AbstractAction
from indico.modules.events.contributions.models.fields import ContributionField, ContributionFieldVisibility
from indico.modules.events.contributions.models.types import ContributionType
from indico.modules.events.tracks.models.tracks import Track
from indico.util.date_time import now_utc

from indico_reviewassign.logic import (AssignmentError, assign, can_edit_review, exclude_review, is_conflicted,
                                       needs_replacement, on_revision, outstanding_assignments, plan_auto_assign,
                                       recommendation_questions, report_blind, request_update, review_status,
                                       rubric_questions, submit_review, visible_field_values, workload)
from indico_reviewassign.models.assignments import (AssignmentState, BlindLocation, ExcludedReview, Recommendation,
                                                    ReviewerPoolEntry)
from indico_reviewassign.plugin import ReviewAssignPlugin


pytestmark = pytest.mark.usefixtures('request_context')


@pytest.fixture
def track(db, dummy_event):
    track = Track(event=dummy_event, title='Pedagogy')
    db.session.add(track)
    db.session.flush()
    return track


@pytest.fixture
def make_abstract(db, dummy_event, dummy_user, track):
    counter = iter(range(1, 1000))

    def _make():
        n = next(counter)
        abstract = Abstract(event=dummy_event, title=f'Abstract {n}', friendly_id=n, submitter=dummy_user)
        abstract.submitted_for_tracks = abstract.reviewed_for_tracks = {track}
        db.session.add(abstract)
        db.session.flush()
        return abstract
    return _make


@pytest.fixture
def reviewers(db, create_user, dummy_event, track):
    users = [create_user(100 + i, first_name=f'Reviewer{i}', last_name='R', email=f'rev{i}@example.com')
             for i in range(3)]
    for user in users:
        db.session.add(ReviewerPoolEntry(event=dummy_event, track=track, user=user))
    db.session.flush()
    return users


@pytest.fixture
def question(db, dummy_event):
    q = AbstractReviewQuestion(event=dummy_event, field_type='rating', title='Topic', is_required=True)
    db.session.add(q)
    db.session.flush()
    return q


def _review(assignment, question, score, recommendation=Recommendation.accept, **kwargs):
    return submit_review(assignment, recommendation, '', {f'question_{question.id}': score}, **kwargs)


def test_unfinished_work_on_closed_abstracts_is_not_load(make_abstract, reviewers, track, dummy_user, question):
    open_one, withdrawn, done = make_abstract(), make_abstract(), make_abstract()
    assign(open_one, track, reviewers[0], dummy_user)
    assign(withdrawn, track, reviewers[0], dummy_user)
    _review(assign(done, track, reviewers[0], dummy_user), question, 3)
    withdrawn.state = AbstractState.withdrawn
    done.judge = dummy_user
    done.judgment_dt = now_utc()
    done.state = AbstractState.accepted
    # The withdrawn abstract's unwritten review is no work; the written one on
    # the accepted abstract was.
    assert workload(track.event, [reviewers[0]]) == {reviewers[0]: (2, 1)}
    # ...so auto-assign gives the next abstract to the reviewer with less real work.
    make_abstract()
    pairs, __ = plan_auto_assign(track, per_abstract=1)
    assert [u for __, u in pairs] == [reviewers[1]]


def test_submitted_review_is_locked_until_reopened(make_abstract, reviewers, track, dummy_user, question):
    assignment = assign(make_abstract(), track, reviewers[0], dummy_user)
    _review(assignment, question, 3)
    assert not can_edit_review(assignment)
    with pytest.raises(AssignmentError):
        _review(assignment, question, 1)
    request_update(assignment, dummy_user, 'Please say more about the method.')
    assert can_edit_review(assignment)
    assert outstanding_assignments(assignment.abstract) == [assignment]
    _review(assignment, question, 1)
    assert assignment.update_requested_dt is None
    assert assignment.review.score == 1
    assert not can_edit_review(assignment)


def test_lock_can_be_turned_off(make_abstract, reviewers, track, dummy_user, question):
    ReviewAssignPlugin.event_settings.set(track.event, 'lock_after_submit', False)
    assignment = assign(make_abstract(), track, reviewers[0], dummy_user)
    _review(assignment, question, 3)
    assert can_edit_review(assignment)


def test_revision_takes_old_reviews_out_of_the_score(make_abstract, reviewers, track, dummy_user, question):
    abstract = make_abstract()
    a0 = assign(abstract, track, reviewers[0], dummy_user)
    a1 = assign(abstract, track, reviewers[1], dummy_user)
    _review(a0, question, 2)
    _review(a1, question, 4)
    assert review_status(abstract) | {'counts_pre_revision': None} == {
        'score': 3, 'pre_revision': 0, 'counts_pre_revision': None, 'done': 2, 'target': 2, 'outstanding': 0,
        'ready': True}
    assert on_revision(abstract, dummy_user) == [a0, a1]
    assert a0.is_pre_revision and a1.is_pre_revision
    status = review_status(abstract)
    assert (status['score'], status['pre_revision'], status['done'], status['ready']) == (None, 2, 0, False)
    assert status['outstanding'] == 2
    # Re-reviewing makes that review count again -- and only that one.
    _review(a1, question, 5)
    status = review_status(abstract)
    assert (status['score'], status['pre_revision'], status['done'], status['ready']) == (5, 1, 1, False)
    # Core's own score still averages everything.
    assert abstract.score == pytest.approx(3.5)


def test_pre_revision_scores_can_be_counted(make_abstract, reviewers, track, dummy_user, question):
    ReviewAssignPlugin.event_settings.set(track.event, 'count_pre_revision_scores', True)
    abstract = make_abstract()
    _review(assign(abstract, track, reviewers[0], dummy_user), question, 2)
    on_revision(abstract, dummy_user)
    assert review_status(abstract)['score'] == 2


def test_a_convener_request_does_not_make_a_stale_review_current(make_abstract, reviewers, track, dummy_user,
                                                                  question):
    abstract = make_abstract()
    a0 = assign(abstract, track, reviewers[0], dummy_user)
    _review(a0, question, 2)
    on_revision(abstract, dummy_user)
    request_update(a0, dummy_user, 'Also check the title.')
    assert a0.is_pre_revision


def test_recommendation_is_recorded_in_core_questions(make_abstract, reviewers, track, dummy_user, question):
    event = track.event
    for recommendation, expected in ((Recommendation.waitlist, (True, False)),
                                     (Recommendation.request_revisions, (False, True)),
                                     (Recommendation.reject, (False, False))):
        assignment = assign(make_abstract(), track, reviewers[0], dummy_user)
        review = _review(assignment, question, 3, recommendation)
        questions = recommendation_questions(event)
        assert [q.field_type for q, __ in questions] == ['bool', 'bool']
        values = {r.question: r.value for r in review.ratings}
        assert tuple(values[q] for q, __ in questions) == expected
    assert rubric_questions(event) == [question]
    # Yes/no questions carry no score.
    assert review.score == 3


def test_deleted_recommendation_question_is_not_recreated(make_abstract, reviewers, track, dummy_user, question):
    recommendation_questions(track.event, create=True)[0][0].is_deleted = True
    _review(assign(make_abstract(), track, reviewers[0], dummy_user), question, 3)
    assert len(recommendation_questions(track.event)) == 1


def test_proposed_contribution_type_only_with_accept(db, make_abstract, reviewers, track, dummy_user, question):
    poster = ContributionType(event=track.event, name='Poster')
    db.session.add(poster)
    db.session.flush()
    accepted = _review(assign(make_abstract(), track, reviewers[0], dummy_user), question, 3,
                       Recommendation.waitlist, contrib_type=poster)
    rejected = _review(assign(make_abstract(), track, reviewers[0], dummy_user), question, 1,
                       Recommendation.reject, contrib_type=poster)
    assert accepted.proposed_action == AbstractAction.accept
    assert accepted.proposed_contribution_type == poster
    assert rejected.proposed_contribution_type is None


def test_custom_fields_hidden_in_double_blind_unless_allowed(db, make_abstract, track):
    event = track.event
    fields = {}
    for name in ('Institution', 'Keywords', 'Notes'):
        fields[name] = ContributionField(event=event, title=name, field_type='text', is_active=True,
                                         visibility=ContributionFieldVisibility.public)
        db.session.add(fields[name])
    db.session.flush()
    abstract = make_abstract()
    for field in fields.values():
        abstract.set_custom_field(field.id, f'{field.title} value')
    db.session.flush()
    ReviewAssignPlugin.event_settings.set(event, 'field_visibility', {str(fields['Keywords'].id): 'always',
                                                                       str(fields['Notes'].id): 'never'})

    def titles(mode):
        return sorted(fv.contribution_field.title for fv in visible_field_values(abstract, mode))

    assert titles('double') == ['Keywords']
    assert titles('single') == ['Institution', 'Keywords']


def test_stepping_aside_asks_for_a_replacement(make_abstract, reviewers, track, dummy_user):
    abstract = make_abstract()
    a0 = assign(abstract, track, reviewers[0], dummy_user)
    assign(abstract, track, reviewers[1], dummy_user)
    report = report_blind(a0, BlindLocation.content, 'Names their own university.', step_aside=True)
    assert a0.state == AssignmentState.stepped_aside
    assert report.where == BlindLocation.content.title
    assert needs_replacement(track, per_abstract=2) == [a0]
    # They know who wrote it now, so they may not be given it again.
    assert is_conflicted(abstract, reviewers[0])
    with pytest.raises(AssignmentError):
        assign(abstract, track, reviewers[0], dummy_user)


def test_only_an_unreviewed_assignment_can_step_aside(make_abstract, reviewers, track, dummy_user, question):
    a0 = assign(make_abstract(), track, reviewers[0], dummy_user)
    _review(a0, question, 3)
    with pytest.raises(AssignmentError):
        report_blind(a0, BlindLocation.title, 'Their project name.', step_aside=True)
    report_blind(a0, BlindLocation.title, 'Their project name.')
    assert a0.state == AssignmentState.completed


def test_excluding_a_review_takes_it_out_of_core_and_keeps_a_copy(make_abstract, reviewers, track, dummy_user,
                                                                  question):
    abstract = make_abstract()
    a0 = assign(abstract, track, reviewers[0], dummy_user)
    a1 = assign(abstract, track, reviewers[1], dummy_user)
    _review(a0, question, 1, Recommendation.reject)
    _review(a1, question, 5)
    exclude_review(a0, dummy_user, 'Written knowing who the authors are.')
    assert a0.state == AssignmentState.excluded
    assert a0.review is None
    assert [r.user for r in abstract.reviews] == [reviewers[1]]
    assert abstract.score == 5
    copy = ExcludedReview.query.filter_by(assignment=a0).one()
    assert (copy.recommendation, copy.score, copy.reason) == (Recommendation.reject, 1,
                                                              'Written knowing who the authors are.')
    assert copy.ratings == [['Topic', '1']]
    assert needs_replacement(track, per_abstract=2) == [a0]
    with pytest.raises(AssignmentError):
        exclude_review(a1 if a1.review is None else a0, dummy_user)
