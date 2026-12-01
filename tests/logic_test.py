# This file is part of the Review Assignment plugin for Indico.
# Copyright (C) 2026 Adam Jenkins
#
# The Review Assignment plugin is free software; you can redistribute
# it and/or modify it under the terms of the MIT License;
# see the LICENSE file for more details.

import pytest

from indico.modules.events.abstracts.models.abstracts import Abstract, AbstractState
from indico.modules.events.abstracts.models.persons import AbstractPersonLink
from indico.modules.events.abstracts.models.review_questions import AbstractReviewQuestion
from indico.modules.events.abstracts.models.reviews import AbstractAction
from indico.modules.events.contributions.models.persons import AuthorType
from indico.modules.events.models.persons import EventPerson
from indico.modules.events.tracks.models.tracks import Track

from indico_reviewassign.logic import (AssignmentError, apply_plan, assign, declare_conflict, is_conflicted,
                                       needs_replacement, plan_auto_assign, recommendation_counts, reviewer_load,
                                       reviewer_numbers, submit_review, workload)
from indico_reviewassign.models.assignments import AssignmentState, COIReason, Recommendation, ReviewerPoolEntry


@pytest.fixture
def track(db, dummy_event):
    track = Track(event=dummy_event, title='Pedagogy')
    db.session.add(track)
    db.session.flush()
    return track


@pytest.fixture
def make_abstract(db, dummy_event, dummy_user, track):
    counter = iter(range(1, 1000))

    def _make(submitter=None, persons=()):
        n = next(counter)
        abstract = Abstract(event=dummy_event, title=f'Abstract {n}', friendly_id=n,
                            submitter=submitter or dummy_user)
        abstract.submitted_for_tracks = {track}
        abstract.reviewed_for_tracks = {track}
        for first, last, email, user in persons:
            person = EventPerson(event=dummy_event, first_name=first, last_name=last, email=email, user=user)
            abstract.person_links.append(AbstractPersonLink(person=person, author_type=AuthorType.primary,
                                                            is_speaker=True))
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


def test_submitter_is_conflicted(make_abstract, dummy_user):
    assert is_conflicted(make_abstract(), dummy_user)


def test_person_with_account_is_conflicted(make_abstract, reviewers):
    abstract = make_abstract(persons=[('A', 'B', 'other@example.com', reviewers[0])])
    assert is_conflicted(abstract, reviewers[0])
    assert not is_conflicted(abstract, reviewers[1])


def test_person_matched_only_by_email_is_conflicted(make_abstract, reviewers):
    # A co-author entered by email alone, with no link to an account, must
    # still keep that person from reviewing the abstract.
    abstract = make_abstract(persons=[('A', 'B', 'rev1@example.com', None)])
    assert is_conflicted(abstract, reviewers[1])


def test_declined_reviewer_is_conflicted(make_abstract, reviewers, track, dummy_user):
    abstract = make_abstract()
    assignment = assign(abstract, track, reviewers[0], dummy_user)
    declare_conflict(assignment, COIReason.same_institution)
    assert assignment.state == AssignmentState.declined_coi
    assert is_conflicted(abstract, reviewers[0])
    with pytest.raises(AssignmentError):
        assign(abstract, track, reviewers[0], dummy_user)


def test_manual_assign_refuses_outsiders_and_duplicates(make_abstract, reviewers, track, dummy_user, create_user):
    abstract = make_abstract()
    outsider = create_user(200, email='outsider@example.com')
    with pytest.raises(AssignmentError):
        assign(abstract, track, outsider, dummy_user)
    assign(abstract, track, reviewers[0], dummy_user)
    with pytest.raises(AssignmentError):
        assign(abstract, track, reviewers[0], dummy_user)


def test_auto_assign_is_even_and_deterministic(make_abstract, reviewers, track):
    for __ in range(3):
        make_abstract()
    first, shortfalls = plan_auto_assign(track, per_abstract=2)
    second, __ = plan_auto_assign(track, per_abstract=2)
    assert [(a.id, u.id) for a, u in first] == [(a.id, u.id) for a, u in second]
    assert not shortfalls
    counts = {}
    for __, user in first:
        counts[user.id] = counts.get(user.id, 0) + 1
    # 3 abstracts x 2 reviews over 3 reviewers: exactly 2 each.
    assert sorted(counts.values()) == [2, 2, 2]
    # Never the same reviewer twice on one abstract.
    assert len({(a.id, u.id) for a, u in first}) == len(first)


def test_auto_assign_prefers_lowest_load(make_abstract, reviewers, track, dummy_user):
    busy = make_abstract()
    assign(busy, track, reviewers[0], dummy_user)
    assign(busy, track, reviewers[1], dummy_user)
    fresh = make_abstract()
    pairs, __ = plan_auto_assign(track, per_abstract=1)
    assert pairs == [(fresh, reviewers[2])]


def test_auto_assign_respects_cap_and_reports_shortfall(make_abstract, reviewers, track):
    for __ in range(4):
        make_abstract()
    pairs, shortfalls = plan_auto_assign(track, per_abstract=2, cap=2)
    assert len(pairs) == 6
    assert sum(missing for __, missing in shortfalls) == 2


def test_auto_assign_skips_conflicts_and_small_pools(make_abstract, reviewers, track):
    abstract = make_abstract(persons=[('A', 'B', 'rev0@example.com', None)])
    pairs, shortfalls = plan_auto_assign(track, per_abstract=3)
    assert reviewers[0] not in {u for __, u in pairs}
    assert shortfalls == [(abstract, 1)]


def test_rerunning_auto_assign_adds_only_what_is_missing(make_abstract, reviewers, track, dummy_user):
    make_abstract()
    make_abstract()
    pairs, __ = plan_auto_assign(track, per_abstract=2)
    apply_plan(pairs, track, dummy_user)
    again, shortfalls = plan_auto_assign(track, per_abstract=2)
    assert again == []
    assert shortfalls == []
    assert sum(reviewer_load(track.event, u) for u in reviewers) == 4


@pytest.fixture
def question(db, dummy_event):
    q = AbstractReviewQuestion(event=dummy_event, field_type='rating', title='Topic', is_required=True)
    db.session.add(q)
    db.session.flush()
    return q


@pytest.mark.usefixtures('request_context')
@pytest.mark.parametrize(('recommendation', 'action'), (
    (Recommendation.accept, AbstractAction.accept),
    (Recommendation.waitlist, AbstractAction.accept),
    (Recommendation.request_revisions, AbstractAction.accept),
    (Recommendation.reject, AbstractAction.reject),
))
def test_submit_review_maps_to_core(make_abstract, reviewers, track, dummy_user, question, recommendation, action):
    abstract = make_abstract()
    assignment = assign(abstract, track, reviewers[0], dummy_user)
    review = submit_review(assignment, recommendation, 'Solid work.', {f'question_{question.id}': 4})
    assert review.proposed_action == action
    assert review.track == track
    assert review.user == reviewers[0]
    assert review.comment.startswith('[Recommendation: ')
    assert review.comment.endswith('Solid work.')
    assert review.reviewassign_recommendation.comment == 'Solid work.'
    assert assignment.state == AssignmentState.completed
    assert abstract.state == AbstractState.submitted
    assert recommendation_counts(abstract) == {recommendation: 1}


@pytest.mark.usefixtures('request_context')
def test_resubmitting_updates_the_same_review(make_abstract, reviewers, track, dummy_user, question):
    from indico_reviewassign.plugin import ReviewAssignPlugin
    ReviewAssignPlugin.event_settings.set(track.event, 'lock_after_submit', False)
    abstract = make_abstract()
    assignment = assign(abstract, track, reviewers[0], dummy_user)
    first = submit_review(assignment, Recommendation.accept, '', {f'question_{question.id}': 2})
    second = submit_review(assignment, Recommendation.reject, 'Changed my mind', {f'question_{question.id}': 1})
    assert first == second
    assert len(abstract.reviews) == 1
    assert second.reviewassign_recommendation.recommendation == Recommendation.reject


def test_declined_assignment_cannot_be_reviewed(make_abstract, reviewers, track, dummy_user, question):
    assignment = assign(make_abstract(), track, reviewers[0], dummy_user)
    declare_conflict(assignment, COIReason.other, 'Former student')
    with pytest.raises(AssignmentError):
        submit_review(assignment, Recommendation.accept, '', {f'question_{question.id}': 3})


def test_needs_replacement_until_refilled(make_abstract, reviewers, track, dummy_user):
    abstract = make_abstract()
    a0 = assign(abstract, track, reviewers[0], dummy_user)
    assign(abstract, track, reviewers[1], dummy_user)
    declare_conflict(a0, COIReason.recent_collaborator)
    assert needs_replacement(track, per_abstract=2) == [a0]
    assign(abstract, track, reviewers[2], dummy_user)
    assert needs_replacement(track, per_abstract=2) == []


def test_reviewer_numbers_are_stable(make_abstract, reviewers, track, dummy_user):
    abstract = make_abstract()
    a0 = assign(abstract, track, reviewers[0], dummy_user)
    assign(abstract, track, reviewers[1], dummy_user)
    declare_conflict(a0, COIReason.other)
    assign(abstract, track, reviewers[2], dummy_user)
    assert reviewer_numbers(abstract) == {reviewers[0].id: 1, reviewers[1].id: 2, reviewers[2].id: 3}


def test_workload_counts_assigned_and_completed(make_abstract, reviewers, track, dummy_user, question,
                                               request_context):
    a1 = assign(make_abstract(), track, reviewers[0], dummy_user)
    assign(make_abstract(), track, reviewers[0], dummy_user)
    submit_review(a1, Recommendation.accept, '', {f'question_{question.id}': 3})
    assert workload(track.event, [reviewers[0], reviewers[1]]) == {reviewers[0]: (2, 1), reviewers[1]: (0, 0)}


def test_reviewing_closes_when_core_decides(make_abstract, reviewers, track, dummy_user, question):
    abstract = make_abstract()
    assignment = assign(abstract, track, reviewers[0], dummy_user)
    abstract.state = AbstractState.withdrawn
    with pytest.raises(AssignmentError):
        submit_review(assignment, Recommendation.accept, '', {f'question_{question.id}': 3})
    with pytest.raises(AssignmentError):
        declare_conflict(assignment, COIReason.other)
